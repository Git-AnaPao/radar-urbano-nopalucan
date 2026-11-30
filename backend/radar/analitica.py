"""
Analítica para tomadores de decisiones: indicadores, tendencias, zonas prioritarias,
desempeño de modelos, auditoría de sesgo e indicadores SEAES, con narrativa en texto.
La usan el endpoint /api/panel y el comando `radar reporte`.
"""
from collections import defaultdict
from datetime import datetime, timezone

import numpy as np

from . import db
from .config import ajustes
from .models import NIVELES

NOMBRE_VARIANTE_BASE = "Línea base: historial (sin aprendizaje)"


def _hora(h: int | None) -> str:
    return "sin dato" if h is None else f"{int(h):02d}:00"


def _etiqueta(t: str | None) -> str:
    return (t or "").replace("_", " ")


def recomendacion(categoria: str, z: dict) -> str:
    franja = f"{_hora((z['hora_pico'] - 1) % 24)}–{_hora((z['hora_pico'] + 2) % 24)}" if z.get("hora_pico") is not None else ""
    if categoria == "vial":
        if z.get("cruce_ferroviario"):
            return "Señalizar y vigilar el cruce ferroviario; revisar visibilidad y barreras."
        if z.get("tipo_frecuente") == "atropellamiento":
            return "Habilitar cruce peatonal seguro, iluminación y reductores de velocidad."
        if z.get("tipo_vialidad") == "carretera":
            return f"Control de velocidad y señalización preventiva en el tramo, sobre todo de {franja}."
        return "Revisar señalización, visibilidad y prioridad de paso en el crucero."
    if (z.get("luminarias") or 0) == 0:
        return f"Revisar el alumbrado público y reforzar el patrullaje de {franja}."
    return f"Patrullaje preventivo y vigilancia en paradas de transporte de {franja}."


def _modelos(con) -> list[dict]:
    filas = con.execute(
        """SELECT e.id, e.modelo, e.version, e.entrenado_en, e.modo, e.algoritmo, e.hiperparametros, e.n_incidentes,
                  e.n_con_hora, e.variacion_horaria, e.ruta_artefacto, e.notas
           FROM entrenamientos e WHERE e.activo ORDER BY e.modelo"""
    ).fetchall()
    mets = con.execute(
        """SELECT m.entrenamiento_id, m.variante, m.conjunto, m.metrica, m.valor, m.seleccionada
           FROM metricas m JOIN entrenamientos e ON e.id = m.entrenamiento_id WHERE e.activo ORDER BY m.id"""
    ).fetchall()
    por = defaultdict(list)
    for m in mets:
        por[m["entrenamiento_id"]].append(m)
    salida = []
    for f in filas:
        variantes, cv_var, cv, datos = defaultdict(dict), defaultdict(dict), {}, {}
        elegida = None
        for m in por[f["id"]]:
            if m["conjunto"] == "busqueda_hiperparametros":
                cv[m["metrica"]] = m["valor"]
            elif m["conjunto"] == "validacion_cruzada":
                cv_var[m["variante"]][m["metrica"]] = m["valor"]
                if m["seleccionada"]:
                    elegida = m["variante"]
            elif m["variante"] == "datos":
                datos[m["metrica"]] = m["valor"]
            else:
                variantes[m["variante"]][m["metrica"]] = m["valor"]
                if m["seleccionada"]:
                    elegida = m["variante"]
        salida.append({**f, "variantes": dict(variantes), "validacion_cruzada": dict(cv_var),
                       "busqueda_hiperparametros": cv, "datos_prueba": datos, "elegida": elegida})
    return salida


def _zonas_criticas(con, categoria: str, n: int = 10) -> list[dict]:
    filas = con.execute(
        """WITH s AS (SELECT h3, avg(score) AS media, max(score) AS maximo FROM riesgo_celda
                      WHERE categoria = %(c)s GROUP BY h3 ORDER BY 2 DESC LIMIT %(n)s),
                hp AS (SELECT DISTINCT ON (h3) h3, hora FROM riesgo_celda
                       WHERE categoria = %(c)s AND h3 IN (SELECT h3 FROM s)
                       GROUP BY h3, hora ORDER BY h3, avg(score) DESC)
           SELECT s.h3, round(s.media::numeric, 1)::float AS media, s.maximo, hp.hora AS hora_pico, c.localidad,
                  c.tipo_vialidad, c.cruce_ferroviario, c.luminarias, ST_Y(c.centro) AS lat, ST_X(c.centro) AS lon,
                  (SELECT count(*) FROM incidentes i WHERE i.h3 = s.h3 AND i.categoria = %(c)s
                     AND i.estado = 'publicado') AS incidentes,
                  (SELECT i.tipo FROM incidentes i WHERE i.h3 = s.h3 AND i.categoria = %(c)s AND i.estado = 'publicado'
                     GROUP BY i.tipo ORDER BY count(*) DESC LIMIT 1) AS tipo_frecuente
           FROM s JOIN hp USING (h3) JOIN celdas c USING (h3) ORDER BY s.media DESC""",
        {"c": categoria, "n": n},
    ).fetchall()
    for z in filas:
        z["recomendacion"] = recomendacion(categoria, z)
    return filas


def _franja_pico(conteo24: np.ndarray, ancho: int = 4) -> tuple[int, float]:
    total = conteo24.sum()
    if total == 0:
        return 0, 0.0
    sumas = [sum(conteo24[(i + k) % 24] for k in range(ancho)) for i in range(24)]
    i = int(np.argmax(sumas))
    return i, float(sumas[i] / total)


def _resumen_sesnsp(anual: list[dict], subtipos: list[dict], poblacion: int) -> dict:
    """Cifras oficiales del SESNSP para Nopalucan (carpetas de investigación del fuero común)."""
    completos = [f for f in anual if f["meses"] == 12 and f["anio"] < 2026]   # metodología anterior
    datos = {"anual": anual, "poblacion": poblacion}
    narrativa = []
    if not completos:
        return {"datos": datos, "narrativa": narrativa}
    ult = completos[-1]
    tasa = 100_000 * ult["total"] / poblacion
    pico = max(completos, key=lambda f: f["total"])
    top = [f for f in subtipos if f["anio"] == ult["anio"]][:3]
    datos.update(ultimo_anio=ult["anio"], ultimo_total=ult["total"], tasa_100k=round(tasa, 1), pico=pico,
                 principales=top, serie_desde=completos[0]["anio"])
    previo = next((f for f in completos if f["anio"] == ult["anio"] - 1), None)
    cambio = f", {100 * (ult['total'] - previo['total']) / previo['total']:+.0f} % frente a {previo['anio']}" if previo else ""
    narrativa.append({"tipo": "hallazgo", "texto":
        f"Según el SESNSP, en {ult['anio']} se abrieron {ult['total']} carpetas de investigación en Nopalucan "
        f"({tasa:.0f} por cada 100 mil habitantes{cambio}). El año más alto de la serie {completos[0]['anio']}–"
        f"{ult['anio']} fue {pico['anio']}, con {pico['total']}."})
    if top:
        narrativa.append({"tipo": "hallazgo", "texto": "Delitos más frecuentes en " + str(ult["anio"]) + ": " +
                          ", ".join(f"{t['concepto'].lower()} ({t['total']})" for t in top) +
                          ". Las cifras oficiales no dicen dónde ni a qué hora ocurrieron: eso es lo que estima el mapa."})
    actual = next((f for f in anual if f["anio"] >= 2026), None)
    if actual:
        narrativa.append({"tipo": "advertencia", "texto":
            f"{actual['anio']} ({actual['meses']} meses publicados, {actual['total']} carpetas) usa la nueva metodología "
            f"del SESNSP (RNID); no es directamente comparable con la serie anterior."})
    return {"datos": datos, "narrativa": narrativa}


def panel() -> dict:
    a = ajustes()
    niv = a.niveles_para_modelos
    with db.conexion() as con:
        kpis = con.execute(
            """SELECT categoria, count(*) AS total,
                      count(*) FILTER (WHERE nivel_confianza = 1) AS nivel_1,
                      count(*) FILTER (WHERE nivel_confianza = 2) AS nivel_2,
                      count(*) FILTER (WHERE nivel_confianza = 3) AS nivel_3,
                      count(*) FILTER (WHERE ocurrido_en >= now() - interval '48 hours') AS ultimas_48h
               FROM incidentes WHERE estado = 'publicado' AND ocurrido_en >= now() - interval '12 months'
               GROUP BY categoria ORDER BY categoria"""
        ).fetchall()
        negros = {r["categoria"]: r["n"] for r in con.execute(
            "SELECT categoria, count(*) AS n FROM puntos_negros GROUP BY categoria").fetchall()}
        tendencia = con.execute(
            """SELECT to_char(date_trunc('month', ocurrido_en AT TIME ZONE %s), 'YYYY-MM') AS mes, categoria,
                      count(*) AS total
               FROM incidentes WHERE estado = 'publicado' AND nivel_confianza <= %s
                 AND ocurrido_en >= date_trunc('month', now()) - interval '23 months'
               GROUP BY 1, 2 ORDER BY 1""", (a.zona_horaria, niv)
        ).fetchall()
        oficiales = con.execute(
            """SELECT fuente, to_char(make_date(anio, mes, 1), 'YYYY-MM') AS mes, sum(total)::int AS total FROM estadistica_mensual
               GROUP BY fuente, anio, mes ORDER BY 2"""
        ).fetchall()
        horas = con.execute(
            """SELECT categoria, extract(isodow FROM ocurrido_en AT TIME ZONE %s)::int - 1 AS dia,
                      extract(hour FROM ocurrido_en AT TIME ZONE %s)::int AS hora, count(*) AS n
               FROM incidentes WHERE estado = 'publicado' AND hora_conocida AND nivel_confianza <= %s
                 AND categoria IN ('vial', 'delito') GROUP BY 1, 2, 3""", (a.zona_horaria, a.zona_horaria, niv)
        ).fetchall()
        concentracion = con.execute(
            """SELECT i.categoria, count(*) AS total,
                      count(*) FILTER (WHERE EXISTS (SELECT 1 FROM puntos_negros p WHERE p.categoria = i.categoria
                                                     AND ST_Within(i.geom, p.geom))) AS en_puntos_negros
               FROM incidentes i WHERE i.estado = 'publicado' AND i.geom IS NOT NULL AND i.nivel_confianza <= %s
                 AND i.ocurrido_en >= now() - make_interval(months => %s) AND i.categoria IN ('vial', 'delito')
               GROUP BY 1""", (niv, a.meses_historial)
        ).fetchall()
        areas = con.execute(
            """SELECT (SELECT sum(ST_Area(geom::geography)) FROM celdas) AS municipio,
                      (SELECT sum(ST_Area(geom::geography)) FROM puntos_negros WHERE categoria = 'vial') AS vial,
                      (SELECT sum(ST_Area(geom::geography)) FROM puntos_negros WHERE categoria = 'delito') AS delito"""
        ).fetchone()
        zonas = {c: _zonas_criticas(con, c) for c in ("delito", "vial")}
        auditoria = con.execute(
            """WITH r AS (SELECT h3, max(score) AS s FROM riesgo_celda GROUP BY h3),
                    i AS (SELECT h3, count(*) AS n, count(*) FILTER (WHERE fuente = 'medio') AS medios,
                                 count(*) FILTER (WHERE fuente IN ('reporte', 'red_social')) AS ciudadanos
                          FROM incidentes WHERE estado = 'publicado' AND h3 IS NOT NULL GROUP BY h3)
               SELECT COALESCE(c.localidad, 'Zona rural / fuera de localidades') AS localidad,
                      count(*) AS celdas, round((sum(c.long_vias_m) / 1000)::numeric, 1)::float AS km_vias,
                      COALESCE(sum(i.n), 0)::int AS incidentes, COALESCE(sum(i.medios), 0)::int AS de_medios,
                      COALESCE(sum(i.ciudadanos), 0)::int AS ciudadanos,
                      round(avg(COALESCE(r.s, 0))::numeric, 1)::float AS indice_medio
               FROM celdas c LEFT JOIN r USING (h3) LEFT JOIN i USING (h3)
               WHERE c.tipo_vialidad <> 'sin_via' GROUP BY 1 ORDER BY incidentes DESC"""
        ).fetchall()
        latencia = con.execute(
            """SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM recibido_en - publicado_en) / 3600)
                      AS horas, count(*) AS n
               FROM fuentes_incidente WHERE tipo_fuente IN ('medio', 'red_social') AND publicado_en IS NOT NULL
                 AND recibido_en >= publicado_en AND huella IS NOT NULL"""
        ).fetchone()
        reportes = con.execute(
            """SELECT count(*) AS n, count(*) FILTER (WHERE nivel_confianza <= 2) AS corroborados
               FROM incidentes WHERE fuente = 'reporte' AND creado_en >= now() - interval '30 days'"""
        ).fetchone()
        n_localidades = con.execute("SELECT count(DISTINCT nombre) AS n FROM lugares WHERE tipo = 'localidad'").fetchone()["n"]
        calidad = db.leer_meta(con, "calidad_datos", {})
        sesnsp_anual = con.execute(
            """SELECT anio, sum(total)::int AS total, count(DISTINCT mes) AS meses FROM estadistica_mensual
               WHERE fuente = 'sesnsp' GROUP BY anio ORDER BY anio""").fetchall()
        sesnsp_sub = con.execute(
            """SELECT anio, concepto, sum(total)::int AS total FROM estadistica_mensual
               WHERE fuente = 'sesnsp' GROUP BY anio, concepto HAVING sum(total) > 0 ORDER BY anio, 3 DESC""").fetchall()
        modelos = _modelos(con)

    # --- Mapas de calor día x hora
    calor = {c: np.zeros((7, 24), dtype=int) for c in ("vial", "delito")}
    for h in horas:
        calor[h["categoria"]][h["dia"], h["hora"]] += h["n"]

    # --- Indicadores SEAES
    total12 = sum(k["total"] for k in kpis)
    conf = sum(k["nivel_1"] + k["nivel_2"] for k in kpis)
    loc_con_datos = sum(1 for l in auditoria if l["incidentes"] > 0 and not l["localidad"].startswith("Zona rural"))
    conc = {c["categoria"]: c for c in concentracion}
    area_mun = areas["municipio"] or 1
    indicadores = [
        {"id": "I1", "nombre": "Oportunidad de la información",
         "valor": round(latencia["horas"], 1) if latencia["horas"] is not None else None, "unidad": "horas (mediana)",
         "meta": "≤ 2 h entre la publicación y su aparición en el mapa", "n": latencia["n"]},
        {"id": "I2", "nombre": "Confiabilidad", "valor": round(100 * conf / total12, 1) if total12 else None,
         "unidad": "% de incidentes del último año en nivel 1 o 2", "meta": "≥ 80 %"},
        {"id": "I3", "nombre": "Participación ciudadana", "valor": reportes["n"], "unidad": "reportes en 30 días",
         "meta": "Creciente; % corroborados ≥ 30 %",
         "extra": round(100 * reportes["corroborados"] / reportes["n"], 1) if reportes["n"] else None},
        {"id": "I4", "nombre": "Cobertura territorial", "valor": loc_con_datos, "unidad": f"de {n_localidades} localidades con registros",
         "meta": "Todas las localidades con al menos un registro (evita zonas invisibles)"},
    ]
    for c in ("vial", "delito"):
        if c in conc and conc[c]["total"]:
            indicadores.append({
                "id": "I5" + c[0], "nombre": f"Focalización ({c})",
                "valor": round(100 * conc[c]["en_puntos_negros"] / conc[c]["total"], 1),
                "unidad": f"% de incidentes dentro de puntos negros que ocupan el "
                          f"{100 * (areas[c] or 0) / area_mun:.2f} % del territorio",
                "meta": "Alta concentración = intervención focalizada de bajo costo"})

    # --- Auditoría de sesgo / subregistro
    km_total = sum(l["km_vias"] for l in auditoria) or 1
    total_auditoria = sum(l["incidentes"] for l in auditoria)
    tasa_mun = total_auditoria / km_total
    for l in auditoria:
        l["incidentes_por_km"] = round(l["incidentes"] / l["km_vias"], 2) if l["km_vias"] else None
        l["pct_medios"] = round(100 * l["de_medios"] / l["incidentes"], 1) if l["incidentes"] else None
        # Solo tiene sentido comparar localidades cuando ya hay suficientes registros en el municipio
        l["alerta_subregistro"] = bool(total_auditoria >= 20 and l["km_vias"] >= 1
                                       and (l["incidentes"] / l["km_vias"]) < 0.25 * tasa_mun)

    # --- Narrativa
    narrativa = []
    oficial = _resumen_sesnsp(sesnsp_anual, sesnsp_sub, a.poblacion)
    narrativa += oficial["narrativa"]
    if total12 < 30:
        narrativa.append({"tipo": "advertencia", "texto":
            f"Por ahora hay {total12} incidentes ubicados en el último año. Con tan pocos datos los modelos trabajan "
            "en modo simple y el mapa muestra pocas zonas; se irá llenando con noticias, publicaciones capturadas y "
            "reportes ciudadanos. Una zona sin color significa «sin registros», no «segura»."})
    for c, nombre in (("delito", "delitos"), ("vial", "accidentes viales")):
        por_hora = calor[c].sum(axis=0)
        if por_hora.sum() >= 20:
            ini, prop = _franja_pico(por_hora)
            dias = calor[c].sum(axis=1)
            dia_pico = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"][int(np.argmax(dias))]
            narrativa.append({"tipo": "hallazgo", "texto": f"El {100 * prop:.0f} % de los {nombre} con hora conocida "
                              f"ocurre entre las {_hora(ini)} y las {_hora((ini + 4) % 24)}; el día con más casos es el {dia_pico}."})
        if c in conc and conc[c]["total"] and areas[c]:
            narrativa.append({"tipo": "hallazgo", "texto": f"{100 * conc[c]['en_puntos_negros'] / conc[c]['total']:.0f} % "
                              f"de los {nombre} se concentra en {negros.get(c, 0)} puntos negros que ocupan solo el "
                              f"{100 * areas[c] / area_mun:.2f} % del territorio analizado."})
        if zonas[c]:
            z = zonas[c][0]
            lugar = z["localidad"] or "zona sin localidad"
            narrativa.append({"tipo": "recomendacion", "texto": f"Prioridad {nombre}: hexágono en {lugar} "
                              f"({_etiqueta(z['tipo_vialidad'])}), índice medio {z['media']}, pico a las {_hora(z['hora_pico'])}. "
                              f"{z['recomendacion']}"})
    sub = [l["localidad"] for l in auditoria if l["alerta_subregistro"]]
    if sub:
        narrativa.append({"tipo": "advertencia", "texto": "Posible subregistro en: " + ", ".join(sub[:5]) +
                          ". Tienen vialidades pero muy pocos registros; no deben leerse como zonas seguras."})

    return {
        "generado_en": datetime.now(timezone.utc).isoformat(),
        "niveles": NIVELES, "kpis": kpis, "puntos_negros": negros, "tendencia": tendencia, "oficiales": oficiales,
        "calor": {c: v.tolist() for c, v in calor.items()}, "zonas_criticas": zonas, "modelos": modelos,
        "calidad_datos": calidad, "auditoria": auditoria, "indicadores_seaes": indicadores, "narrativa": narrativa,
        "sesnsp": oficial["datos"], "eje_principal": "delito",
    }


def reporte_markdown() -> str:
    p = panel()
    l = [f"# Resultados de Radar Urbano {ajustes().municipio}", "",
         f"Generado: {p['generado_en'][:16].replace('T', ' ')} UTC", ""]
    nombres = {"hallazgo": "Hallazgo", "recomendacion": "Recomendación", "advertencia": "Atención"}
    l += ["## Hallazgos", ""] + [f"- **{nombres[n['tipo']]}:** {n['texto']}" for n in p["narrativa"]] + [""]
    l += ["## Calidad de datos (limpieza antes de entrenar)", "", "| Regla | Filas |", "|---|---|"]
    l += [f"| {k.replace('_', ' ')} | {v} |" for k, v in p["calidad_datos"].items()] + [""]
    for m in p["modelos"]:
        l += [f"## Modelo `{m['modelo']}`", "",
              f"Algoritmo: {m['algoritmo']} · modo: {m['modo']} · versión {m['version']}  ",
              f"Hiperparámetros: `{m['hiperparametros']}`", ""]
        if m["variantes"]:
            l.append("Conjunto de prueba (celdas no vistas):" if m["modelo"].startswith("riesgo") else "Variantes:")
            l.append("")
            claves = sorted({k for v in m["variantes"].values() for k in v})
            l += ["| Variante | " + " | ".join(claves) + " |", "|---|" + "---|" * len(claves)]
            for nombre, v in m["variantes"].items():
                marca = " **(elegida)**" if nombre == m["elegida"] else ""
                l.append(f"| {nombre}{marca} | " + " | ".join(
                    "" if v.get(k) is None else f"{v[k]:.3f}" for k in claves) + " |")
            l.append("")
        if m["validacion_cruzada"]:
            claves = sorted({k for v in m["validacion_cruzada"].values() for k in v})
            l += ["Validación cruzada:", "", "| Variante | " + " | ".join(claves) + " |", "|---|" + "---|" * len(claves)]
            for nombre, v in m["validacion_cruzada"].items():
                l.append(f"| {nombre} | " + " | ".join("" if v.get(k) is None else f"{v[k]:.3f}" for k in claves) + " |")
            l.append("")
        if m["busqueda_hiperparametros"]:
            l += ["Búsqueda de hiperparámetros: " + ", ".join(
                f"{k} = {v:.4f}" for k, v in m["busqueda_hiperparametros"].items()), ""]
        if m["datos_prueba"]:
            l += ["Conjunto de prueba: " + ", ".join(f"{k} = {v:.4g}" for k, v in m["datos_prueba"].items()), ""]
        if m["notas"]:
            l += [m["notas"], ""]
    l += ["## Indicadores SEAES", "", "| Indicador | Valor | Unidad | Meta |", "|---|---|---|---|"]
    l += [f"| {i['id']} {i['nombre']} | {i['valor']} | {i['unidad']} | {i['meta']} |" for i in p["indicadores_seaes"]]
    l += ["", "## Auditoría de sesgo por localidad", "",
          "| Localidad | km de vías | Incidentes | Incid./km | % de medios | Índice medio | ¿Subregistro? |",
          "|---|---|---|---|---|---|---|"]
    l += [f"| {a['localidad']} | {a['km_vias']} | {a['incidentes']} | {a['incidentes_por_km']} | {a['pct_medios']} | "
          f"{a['indice_medio']} | {'sí' if a['alerta_subregistro'] else 'no'} |" for a in p["auditoria"]]
    return "\n".join(l) + "\n"
