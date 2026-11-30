"""API REST (FastAPI). Todas las respuestas geográficas son GeoJSON (EPSG:4326)."""
import json
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

import h3
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from .. import analitica, confianza, db
from ..config import ajustes
from ..geo import celda, densificar, en_bbox
from ..ml import riesgo
from ..models import NIVELES, Entrenamiento, Incidente
from .esquemas import (CapturaEntrada, IncidenteModeracion, PrediccionPunto, ReporteEntrada, ReporteSalida,
                       RutaEntrada)

Categoria = Literal["vial", "delito", "todas"]
TIPOS_REPORTE = {
    "choque": "vial", "bache_peligroso": "vial", "falta_senalizacion": "vial", "via_obstruida": "vial",
    "asalto_reciente": "delito", "robo_vehiculo": "delito", "persona_sospechosa": "delito",
    "falta_iluminacion": "infraestructura",
}
NIVELES_RIESGO = [(75, "muy alto"), (50, "alto"), (25, "medio"), (1, "bajo"), (0, "sin registros")]
AVISO = ("Índice relativo entre zonas y horarios del municipio. No es una probabilidad ni sustituye "
         "la información de las autoridades.")

app = FastAPI(
    title="Radar Urbano Nopalucan", version="2.0.0",
    description="Patrones espacio-temporales de siniestralidad vial e inseguridad en Nopalucan, Puebla. "
                "Niveles de confianza: " + "; ".join(f"{k} = {v}" for k, v in NIVELES.items()) + ".",
)
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(CORSMiddleware, allow_origins=ajustes().cors_origenes.split(","), allow_methods=["*"],
                   allow_headers=["*"])


def nivel(score: int) -> str:
    return next(n for umbral, n in NIVELES_RIESGO if score >= umbral)


def ahora_local() -> datetime:
    return datetime.now(ZoneInfo(ajustes().zona_horaria))


def dia_hora(dia: int | None, hora: int | None) -> tuple[int, int]:
    t = ahora_local()
    return (t.weekday() if dia is None else dia, t.hour if hora is None else hora)


def _cats(categoria: str) -> list[str]:
    return ["vial", "delito"] if categoria == "todas" else [categoria]


def _niveles(texto: str) -> list[int]:
    try:
        valores = sorted({int(v) for v in texto.split(",") if v.strip()})
    except ValueError:
        raise HTTPException(422, "niveles debe ser una lista como 1,2,3")
    if not valores or any(v not in (1, 2, 3) for v in valores):
        raise HTTPException(422, "niveles válidos: 1, 2 y 3")
    return valores


def coleccion(features: list[dict], **extra) -> dict:
    return {"type": "FeatureCollection", "features": features, **extra}


@app.get("/api/estado", summary="Estado de los datos y de los modelos")
def estado():
    with db.conexion() as con:
        conteos = con.execute(
            """SELECT count(*) AS total,
                      count(*) FILTER (WHERE fuente = 'medio') AS noticias,
                      count(*) FILTER (WHERE fuente IN ('reporte', 'red_social')) AS reportes,
                      count(*) FILTER (WHERE fuente = 'oficial') AS oficiales,
                      count(*) FILTER (WHERE nivel_confianza = 1) AS nivel_1,
                      count(*) FILTER (WHERE nivel_confianza = 2) AS nivel_2,
                      count(*) FILTER (WHERE nivel_confianza = 3) AS nivel_3,
                      max(ocurrido_en) AS ultimo
               FROM incidentes WHERE estado = 'publicado'"""
        ).fetchone()
        geografia = db.leer_meta(con, "geografia", {})
        noticias = db.leer_meta(con, "noticias")
        oficiales = con.execute(
            "SELECT fuente, min(anio) AS desde, max(anio) AS hasta, sum(total) AS total FROM estadistica_mensual GROUP BY fuente"
        ).fetchall()
        modelos = [m for m in analitica._modelos(con) if m["modelo"].startswith("riesgo-")]
    a = ajustes()
    for m in modelos:
        m["categoria"] = m["modelo"].split("-", 1)[1]
        m["metricas_elegida"] = m["variantes"].get(m["elegida"] or "", {})
    return {
        "municipio": a.municipio, "centro": [a.centro_lat, a.centro_lon], "bbox": a.bbox,
        "incidentes": conteos,
        "geografia": geografia, "modelos": modelos, "ultima_lectura_noticias": noticias,
        "datos_oficiales": oficiales, "hora_local": ahora_local().isoformat(),
        "tipos_reporte": TIPOS_REPORTE, "niveles_confianza": NIVELES, "niveles_para_modelos": a.niveles_para_modelos,
        "data_warehouse": a.dw_backend,
    }


@app.get("/api/limite", summary="Límite municipal (si se importó de OpenStreetMap)")
def limite():
    with db.conexion() as con:
        g = db.leer_meta(con, "limite_municipal")
    return coleccion([{"type": "Feature", "geometry": g, "properties": {}}] if g else [])


@app.get("/api/zonas-riesgo", summary="Hexágonos con índice de riesgo para un día y hora (inferencia por lotes)")
def zonas_riesgo(categoria: Categoria = "todas", dia: int | None = Query(None, ge=0, le=6),
                 hora: int | None = Query(None, ge=0, le=23), min_score: int = Query(8, ge=0, le=100)):
    dia, hora = dia_hora(dia, hora)
    with db.conexion() as con:
        filas = con.execute(
            """SELECT c.h3, ST_AsGeoJSON(c.geom, 5)::json AS g, c.localidad, c.tipo_vialidad,
                      max(r.score) AS score,
                      max(r.score) FILTER (WHERE r.categoria = 'vial') AS vial,
                      max(r.score) FILTER (WHERE r.categoria = 'delito') AS delito
               FROM riesgo_celda r JOIN celdas c USING (h3)
               WHERE r.dia_semana = %s AND r.hora = %s AND r.categoria = ANY(%s)
               GROUP BY c.h3 HAVING max(r.score) >= %s""",
            (dia, hora, _cats(categoria), min_score),
        ).fetchall()
    return coleccion(
        [{"type": "Feature", "geometry": f["g"],
          "properties": {"h3": f["h3"], "score": f["score"], "nivel": nivel(f["score"]), "vial": f["vial"] or 0,
                         "delito": f["delito"] or 0, "localidad": f["localidad"], "vialidad": f["tipo_vialidad"]}}
         for f in filas],
        dia=dia, hora=hora, categoria=categoria,
    )


@app.get("/api/puntos-negros", summary="Polígonos de alta concentración de incidentes (HDBSCAN)")
def puntos_negros(categoria: Categoria = "todas"):
    with db.conexion() as con:
        filas = con.execute(
            """SELECT id, categoria, ST_AsGeoJSON(geom, 5)::json AS g, n_incidentes, tipo_frecuente, hora_pico,
                      referencia, calculado_en
               FROM puntos_negros WHERE categoria = ANY(%s) ORDER BY n_incidentes DESC""",
            (_cats(categoria),),
        ).fetchall()
    return coleccion([{"type": "Feature", "geometry": f.pop("g"), "properties": f} for f in filas])


@app.get("/api/alertas", summary="Incidentes recientes con su nivel de confianza y sus fuentes")
def alertas(horas: int = Query(None, ge=1, le=24 * 60),
            categoria: Literal["vial", "delito", "infraestructura", "todas"] = "todas",
            niveles: str = Query("1,2,3", description="Niveles de confianza a incluir, p. ej. 1,2")):
    horas = horas or ajustes().horas_alerta_reciente
    cats = ["vial", "delito", "infraestructura"] if categoria == "todas" else [categoria]
    desde = datetime.now(timezone.utc) - timedelta(hours=horas)
    with db.sesion() as s:
        filas = s.execute(
            select(Incidente, func.ST_AsGeoJSON(Incidente.geom, 5))
            .options(selectinload(Incidente.fuentes))
            .where(Incidente.estado == "publicado", Incidente.categoria.in_(cats),
                   Incidente.nivel_confianza.in_(_niveles(niveles)), Incidente.ocurrido_en >= desde)
            .order_by(Incidente.ocurrido_en.desc()).limit(300)
        ).all()
        features = [{
            "type": "Feature", "geometry": json.loads(g) if g else None,
            "properties": {
                "id": i.id, "categoria": i.categoria, "tipo": i.tipo, "titulo": i.titulo, "fuente": i.fuente,
                "url": i.url, "ocurrido_en": i.ocurrido_en, "hora_conocida": i.hora_conocida,
                "lugar_texto": i.lugar_texto, "confianza_geo": i.confianza_geo,
                "nivel_confianza": i.nivel_confianza, "nivel_nombre": NIVELES[i.nivel_confianza],
                "n_fuentes": i.n_fuentes, "verificado": i.verificado,
                "fuentes": [{"tipo": f.tipo_fuente, "nombre": f.nombre, "url": f.url} for f in i.fuentes],
            }} for i, g in filas]
    return coleccion(features, horas=horas)


def _scores_celdas(celdas: list[str], dia: int) -> tuple[dict, str, dict]:
    """
    Índice por celda para las 24 horas de un día, por categoría. Usa el modelo serializado
    (joblib) cargado del Data Warehouse; si no está disponible, la tabla precalculada.
    """
    salida, versiones, fuente = {}, {}, "modelo_serializado"
    for cat in ("vial", "delito"):
        pred = riesgo.predictor(cat)
        versiones[cat] = pred.version if pred else None
        if pred is not None:
            idx = pred.indices(celdas)
            sc = pred.scores(idx)[:, dia, :] if idx else []
            salida[cat] = {pred.h3[i]: list(map(int, fila)) for i, fila in zip(idx, sc)}
        else:
            fuente = "tabla_precalculada"
            with db.conexion() as con:
                filas = con.execute(
                    "SELECT h3, hora, score FROM riesgo_celda WHERE categoria = %s AND dia_semana = %s AND h3 = ANY(%s)",
                    (cat, dia, celdas)).fetchall()
            tabla = defaultdict(lambda: [0] * 24)
            for f in filas:
                tabla[f["h3"]][f["hora"]] = f["score"]
            salida[cat] = dict(tabla)
    return salida, fuente, versiones


@app.get("/api/predecir-punto", response_model=PrediccionPunto,
         summary="¿Qué tan riesgoso es este punto a esta hora? (inferencia en línea)")
def predecir_punto(lat: float, lon: float, dia: int | None = Query(None, ge=0, le=6),
                   hora: int | None = Query(None, ge=0, le=23)):
    if not en_bbox(lat, lon, margen=0.03):
        raise HTTPException(422, "El punto está fuera del municipio.")
    dia, hora = dia_hora(dia, hora)
    h = celda(lat, lon)
    curvas, inferencia, versiones = _scores_celdas([h], dia)
    vial = curvas["vial"].get(h, [0] * 24)
    delito = curvas["delito"].get(h, [0] * 24)
    with db.conexion() as con:
        en_cuadricula = con.execute(
            "SELECT localidad, tipo_vialidad, luminarias, cruce_ferroviario FROM celdas WHERE h3 = %s", (h,)
        ).fetchone()
        negros = con.execute(
            """SELECT categoria, n_incidentes, tipo_frecuente, hora_pico, referencia FROM puntos_negros
               WHERE ST_DWithin(geom::geography, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, 150)""",
            (lon, lat),
        ).fetchall()
        recientes = con.execute(
            """SELECT categoria, tipo, titulo, ocurrido_en, fuente, nivel_confianza FROM incidentes
               WHERE estado = 'publicado' AND geom IS NOT NULL
                 AND ocurrido_en >= now() - make_interval(hours => %s)
                 AND ST_DWithin(geom::geography, ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, 500)
               ORDER BY ocurrido_en DESC LIMIT 10""",
            (ajustes().horas_alerta_reciente, lon, lat),
        ).fetchall()
        historial = con.execute(
            """SELECT categoria, count(*) AS n FROM incidentes
               WHERE estado = 'publicado' AND h3 = ANY(%s) GROUP BY categoria""",
            (list(h3.grid_disk(h, 1)),),
        ).fetchall()
    detalle = {"vial": vial[hora], "delito": delito[hora]}
    score = max(detalle.values())
    return {
        "h3": h, "dia": dia, "hora": hora, "score": score, "nivel": nivel(score), "detalle": detalle,
        "riesgo_por_hora": [max(a, b) for a, b in zip(vial, delito)],
        "en_cuadricula": en_cuadricula is not None, "contexto": en_cuadricula,
        "puntos_negros_cercanos": negros, "alertas_recientes_500m": recientes,
        "incidentes_registrados_zona": {f["categoria"]: f["n"] for f in historial},
        "inferencia": inferencia, "versiones_modelo": versiones, "aviso": AVISO,
    }


@app.post("/api/predecir-ruta", summary="Riesgo a lo largo de un trayecto trazado en el mapa")
def predecir_ruta(ruta: RutaEntrada):
    dia, hora = dia_hora(ruta.dia, ruta.hora)
    orden: list[str] = []
    for lat, lon in densificar(ruta.puntos, 60):
        h = celda(lat, lon)
        if not orden or orden[-1] != h:
            orden.append(h)
    with db.conexion() as con:
        geoms = {f["h3"]: f["g"] for f in con.execute(
            "SELECT h3, ST_AsGeoJSON(geom, 5)::json AS g FROM celdas WHERE h3 = ANY(%s)", (orden,)).fetchall()}
    tramo = [h for h in orden if h in geoms]
    if not tramo:
        raise HTTPException(422, "El trayecto está fuera del municipio.")
    curvas, inferencia, _ = _scores_celdas(tramo, dia)
    filas = []
    for h in tramo:
        v, d = curvas["vial"].get(h, [0] * 24)[hora], curvas["delito"].get(h, [0] * 24)[hora]
        filas.append({"h3": h, "score": max(v, d), "vial": v, "delito": d})
    scores = [f["score"] for f in filas]
    peor = max(filas, key=lambda t: t["score"])
    return {
        "dia": dia, "hora": hora, "score_maximo": max(scores), "score_promedio": round(sum(scores) / len(scores)),
        "nivel": nivel(max(scores)), "celdas_recorridas": len(filas), "celdas_riesgo_alto": sum(s >= 50 for s in scores),
        "tramo_mas_riesgoso": peor, "inferencia": inferencia,
        "celdas": coleccion([{"type": "Feature", "geometry": geoms[f["h3"]],
                              "properties": {"h3": f["h3"], "score": f["score"], "nivel": nivel(f["score"])}}
                             for f in filas]),
    }


_reportes_ip: dict[str, deque] = defaultdict(deque)


@app.post("/api/reportes", status_code=201, response_model=ReporteSalida, summary="Reporte ciudadano geolocalizado")
def crear_reporte(r: ReporteEntrada, request: Request):
    a = ajustes()
    if not en_bbox(r.lat, r.lon):
        raise HTTPException(422, "La ubicación está fuera del municipio.")
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "?")).split(",")[0].strip()
    cola, t = _reportes_ip[ip], time.time()
    while cola and t - cola[0] > 3600:
        cola.popleft()
    if len(cola) >= a.reportes_por_hora_ip:
        raise HTTPException(429, "Demasiados reportes en la última hora. Intenta más tarde.")
    cola.append(t)
    ev = confianza.Evidencia(
        categoria=TIPOS_REPORTE[r.tipo], tipo=r.tipo, tipo_fuente="reporte", ocurrido_en=datetime.now(timezone.utc),
        lat=r.lat, lon=r.lon, titulo=f"Reporte ciudadano: {r.tipo.replace('_', ' ')}", descripcion=r.descripcion.strip(),
        lugar_texto="Ubicación marcada por la persona que reporta", confianza_geo=1.0,
        nombre_fuente="Reporte ciudadano", emisor=confianza.hash_emisor(ip),
        estado="pendiente" if a.moderar_reportes else "publicado",
    )
    with db.sesion() as s:
        inc, resultado = confianza.registrar(s, ev)
        salida = {"id": inc.id, "estado": inc.estado, "nivel_confianza": inc.nivel_confianza, "n_fuentes": inc.n_fuentes,
                  "resultado": resultado}
    salida["mensaje"] = {
        "nuevo": "Reporte recibido. Aparece como «sin verificar» hasta que otra fuente lo confirme.",
        "corroborado": "Gracias: otra fuente ya había reportado este hecho y ahora queda confirmado.",
        "repetido": "Ya habías reportado este hecho.",
    }[resultado]
    if salida["estado"] == "pendiente":
        salida["mensaje"] = "Reporte recibido. Se publicará cuando sea revisado."
    return salida


def admin(x_admin_token: str = Header("")):
    if x_admin_token != ajustes().admin_token or ajustes().admin_token == "cambia-este-token":
        raise HTTPException(401, "Token de administración inválido (configura RADAR_ADMIN_TOKEN).")


@app.get("/api/admin/incidentes", dependencies=[Depends(admin)], response_model=list[IncidenteModeracion],
         summary="Incidentes para moderar (por estado y nivel)")
def admin_listar(estado: Literal["pendiente", "publicado", "rechazado"] = "pendiente",
                 niveles: str = "1,2,3", limite: int = Query(100, ge=1, le=500)):
    with db.sesion() as s:
        filas = s.execute(
            select(Incidente, func.ST_Y(Incidente.geom), func.ST_X(Incidente.geom))
            .options(selectinload(Incidente.fuentes))
            .where(Incidente.estado == estado, Incidente.nivel_confianza.in_(_niveles(niveles)))
            .order_by(Incidente.creado_en.desc()).limit(limite)
        ).all()
        return [{**{k: getattr(i, k) for k in ("id", "categoria", "tipo", "titulo", "descripcion", "estado",
                                                "nivel_confianza", "n_fuentes", "verificado", "ocurrido_en")},
                 "lat": lat, "lon": lon,
                 "fuentes": [{"tipo_fuente": f.tipo_fuente, "nombre": f.nombre, "url": f.url,
                              "publicado_en": f.publicado_en} for f in i.fuentes]} for i, lat, lon in filas]


@app.post("/api/admin/incidentes/{id}/{accion}", dependencies=[Depends(admin)],
          summary="Publicar, rechazar o verificar (verificar = nivel 1)")
def admin_moderar(id: int, accion: Literal["publicar", "rechazar", "verificar"]):
    with db.sesion() as s:
        inc = s.get(Incidente, id, options=[selectinload(Incidente.fuentes)])
        if inc is None:
            raise HTTPException(404, "No existe.")
        if accion == "rechazar":
            inc.estado = "rechazado"
        else:
            inc.estado = "publicado"
            if accion == "verificar":
                inc.verificado = True
        confianza.recalcular(inc)
        return {"id": inc.id, "estado": inc.estado, "nivel_confianza": inc.nivel_confianza}


_geo_cache: dict = {}


def _geocodificador():
    """Diccionario de lugares en memoria (se recarga cada 10 minutos)."""
    from ..nlp.geocodificador import cargar_desde_bd
    if _geo_cache.get("t", 0) < time.time() - 600:
        with db.conexion() as con:
            _geo_cache.update(t=time.time(), geo=cargar_desde_bd(con))
    return _geo_cache["geo"]


@app.post("/api/admin/captura", dependencies=[Depends(admin)],
          summary="Capturar una publicación de redes sociales (vista previa o registro)")
def admin_captura(c: CapturaEntrada):
    """
    Captura asistida: una persona del equipo pega el texto de una publicación (por ejemplo de una
    página de noticias local en Facebook). El sistema la clasifica (NLP), detecta el lugar y la hora,
    y con `confirmar=true` la registra como fuente «red_social» (nivel 3 hasta que otra fuente la
    corrobore o un moderador la verifique). Solo se guarda texto, enlace y nombre de la página: nunca
    fotografías ni datos de las personas involucradas.
    """
    from ..nlp import clasificador
    from ..nlp.geocodificador import extraer_hora
    from ..etl.noticias import huella
    auto = clasificador.clasificar(c.texto)
    ub = _geocodificador().geocodificar(c.texto)
    if ub and not en_bbox(ub.lat, ub.lon, margen=0.02):
        ub = None
    hora_txt = extraer_hora(c.texto)
    categoria = c.categoria or (auto["categoria"] if auto["relevante"] else None)
    tipo = c.tipo or (auto["tipo"] if auto["relevante"] and (c.categoria in (None, auto["categoria"])) else None)
    if categoria and not tipo:
        tipo = clasificador.subtipo(categoria, c.texto)
    lat, lon = (c.lat, c.lon) if c.lat is not None and c.lon is not None else ((ub.lat, ub.lon) if ub else (None, None))
    hora = c.hora if c.hora is not None else hora_txt
    publicado = c.publicado_en or datetime.now(timezone.utc)
    if publicado.tzinfo is None:
        publicado = publicado.replace(tzinfo=ZoneInfo(ajustes().zona_horaria))
    ocurrido = publicado
    if hora is not None:
        local = publicado.astimezone(ZoneInfo(ajustes().zona_horaria)).replace(hour=hora, minute=0, second=0,
                                                                             microsecond=0)
        ocurrido = local - timedelta(days=1) if local > publicado else local
    vista = {
        "clasificacion_automatica": auto, "categoria": categoria, "tipo": tipo,
        "lugar_detectado": ub.texto if ub else None, "confianza_ubicacion": ub.confianza if ub else None,
        "lat": lat, "lon": lon, "hora": hora, "ocurrido_en": ocurrido,
        "advertencias": [m for m, cond in (
            ("No parece un hecho vial ni delictivo; corrige la categoría si sí lo es.", not categoria),
            ("No se detectó el lugar: marca el punto en el mapa.", lat is None),
            ("No se detectó la hora: se usa la de la publicación y no servirá para el patrón horario.", hora is None),
        ) if cond],
    }
    if not c.confirmar:
        return {"registrado": False, **vista}
    if not categoria or not tipo:
        raise HTTPException(422, "Indica la categoría (vial o delito) antes de registrar.")
    if lat is None or not en_bbox(lat, lon, margen=0.02):
        raise HTTPException(422, "Marca en el mapa dónde ocurrió (dentro del municipio).")
    ev = confianza.Evidencia(
        categoria=categoria, tipo=tipo, tipo_fuente="red_social", ocurrido_en=ocurrido, lat=lat, lon=lon,
        hora_conocida=hora is not None, titulo=c.texto.strip().split("\n")[0][:200],
        descripcion=c.texto.strip()[:1000], lugar_texto=ub.texto if ub and c.lat is None else "Ubicación marcada al capturar",
        confianza_geo=ub.confianza if ub and c.lat is None else 0.9, nombre_fuente=f"{c.red} · {c.nombre_fuente}",
        url=c.url, publicado_en=publicado, huella=huella(f"{c.red}|{c.url or c.texto}"),
    )
    with db.sesion() as s:
        inc, resultado = confianza.registrar(s, ev)
        if inc is None:
            raise HTTPException(409, "Esta publicación ya estaba capturada.")
        salida = {"id": inc.id, "nivel_confianza": inc.nivel_confianza, "n_fuentes": inc.n_fuentes,
                  "resultado": resultado}
    _cache_panel.clear()
    return {"registrado": True, **vista, **salida}


@app.get("/api/modelos", summary="Modelos activos, variantes comparadas y métricas")
def modelos():
    with db.conexion() as con:
        return analitica._modelos(con)


@app.get("/api/modelos/historial", summary="Bitácora de entrenamientos (ORM)")
def modelos_historial(modelo: str | None = None, limite: int = Query(30, ge=1, le=200)):
    with db.sesion() as s:
        q = select(Entrenamiento).order_by(Entrenamiento.entrenado_en.desc()).limit(limite)
        if modelo:
            q = q.where(Entrenamiento.modelo == modelo)
        return [{"id": e.id, "modelo": e.modelo, "version": e.version, "entrenado_en": e.entrenado_en,
                 "algoritmo": e.algoritmo, "modo": e.modo, "activo": e.activo, "ruta_artefacto": e.ruta_artefacto}
                for e in s.scalars(q)]


_cache_panel: dict = {}


@app.get("/api/panel", summary="Panel para tomadores de decisiones: indicadores, tendencias y narrativa")
def panel():
    if _cache_panel.get("t", 0) > time.time() - 300:
        return _cache_panel["datos"]
    datos = analitica.panel()
    _cache_panel.update(t=time.time(), datos=datos)
    return datos


@app.get("/api/estadisticas", summary="Conteos oficiales mensuales (SESNSP / ATUS) y perfil horario")
def estadisticas():
    with db.conexion() as con:
        mensual = con.execute(
            """SELECT fuente, anio, mes, sum(total) AS total FROM estadistica_mensual
               GROUP BY fuente, anio, mes ORDER BY fuente, anio, mes"""
        ).fetchall()
        conceptos = con.execute(
            """SELECT fuente, concepto, sum(total) AS total FROM estadistica_mensual
               GROUP BY fuente, concepto HAVING sum(total) > 0 ORDER BY total DESC LIMIT 25"""
        ).fetchall()
        perfil = con.execute(
            "SELECT categoria, hora, avg(peso) AS peso FROM perfil_temporal GROUP BY categoria, hora ORDER BY 1, 2"
        ).fetchall()
    return {"mensual": mensual, "conceptos": conceptos, "perfil_horario": perfil}


@app.get("/salud", include_in_schema=False)
def salud():
    with db.conexion() as con:
        con.execute("SELECT 1")
    return {"ok": True}
