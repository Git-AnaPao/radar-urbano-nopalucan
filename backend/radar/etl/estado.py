"""
Datos de todo el estado de Puebla para ENTRENAR los modelos de riesgo.

Nopalucan tiene muy pocos incidentes con ubicación para entrenar por sí solo. Los modelos aprenden
entonces con casos de todo el estado (cómo se relacionan el tipo de vía, los cruces, las luminarias,
la cercanía a carreteras y la hora con los incidentes) y después ese conocimiento se aplica a las
celdas de Nopalucan. El mapa, el panel y la moderación siguen mostrando solo Nopalucan.

  incidentes_estado   casos con coordenadas (ATUS georreferenciado, noticias, registros oficiales)
  celdas_estado       hexágonos H3 alrededor de esos casos, con atributos viales de OpenStreetMap

Para no descargar la red vial de todo el estado, solo se toman las celdas con casos y sus vecinas
(anillo H3 de `estado_anillo`), que sirven de controles: zonas cercanas donde no hubo incidente.
"""
import csv
import logging
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import h3
import numpy as np
import pandas as pd

from .. import dw
from ..config import ajustes
from ..db import guardar_meta
from ..geo import normalizar
from . import cuadricula, osm

log = logging.getLogger("radar.estado")

# Municipios que aparecen en la base georreferenciada de ATUS para Puebla (clave INEGI -> nombre)
MUNICIPIOS_ATUS = {114: "Puebla", 19: "Atlixco", 119: "San Andrés Cholula", 41: "Cuautlancingo",
                   140: "San Pedro Cholula", 156: "Tehuacán", 104: "Nopalucan"}
CAMPOS = ("categoria", "tipo", "ocurrido_en", "hora_conocida", "lat", "lon", "h3", "municipio", "lugar_texto",
          "confianza_geo", "nivel_confianza", "tipo_fuente", "nombre_fuente", "titulo", "url", "huella")


def en_estado(lat: float, lon: float) -> bool:
    s, o, n, e = ajustes().caja_estado
    return s <= lat <= n and o <= lon <= e


# ----------------------------------------------------------------------------- incidentes
def guardar_incidentes(con, filas: list[dict]) -> dict:
    """Inserta casos estatales; los que ya estaban (misma huella) se ignoran."""
    res = ajustes().h3_res
    validas, descartadas = [], 0
    for f in filas:
        try:
            lat, lon = float(f["lat"]), float(f["lon"])
        except (TypeError, ValueError):
            descartadas += 1
            continue
        if not en_estado(lat, lon) or f.get("categoria") not in ("vial", "delito") or not f.get("huella"):
            descartadas += 1
            continue
        g = {k: f.get(k) for k in CAMPOS}
        g.update(lat=lat, lon=lon, h3=h3.latlng_to_cell(lat, lon, res))
        g.setdefault("hora_conocida", True)
        g["hora_conocida"] = bool(g["hora_conocida"])
        g["nivel_confianza"] = int(g.get("nivel_confianza") or 2)
        validas.append(g)
    nuevos = 0
    with con.cursor() as cur:
        for i in range(0, len(validas), 2000):
            bloque = validas[i:i + 2000]
            cur.executemany(
                f"""INSERT INTO incidentes_estado ({", ".join(CAMPOS)})
                    VALUES ({", ".join("%(" + c + ")s" for c in CAMPOS)})
                    ON CONFLICT (huella) DO NOTHING""",
                bloque,
            )
            nuevos += max(cur.rowcount, 0)
    con.commit()
    return {"recibidos": len(filas), "nuevos": nuevos, "repetidos": len(validas) - nuevos,
            "descartados": descartadas}


def desde_atus(df: pd.DataFrame, ruta: str, tipo_accidente) -> dict:
    """Base georreferenciada de ATUS (ya filtrada a Puebla) -> casos viales de nivel 1."""
    tz = ZoneInfo(ajustes().zona_horaria)
    lat = pd.to_numeric(df["latitud"], errors="coerce")
    lon = pd.to_numeric(df["longitud"], errors="coerce")
    filas = []
    for i, f in df[lat.notna() & lon.notna()].iterrows():
        hora_ok = pd.notna(f["hora"]) and 0 <= f["hora"] <= 23
        dia = int(f["dia_mes"]) if pd.notna(f.get("dia_mes")) and 1 <= f["dia_mes"] <= 31 else 15
        try:
            ts = datetime(int(f["anio"]), int(f["mes"]), dia, int(f["hora"]) if hora_ok else 12, tzinfo=tz)
        except ValueError:      # p. ej. 31 de un mes de 30 días
            ts = datetime(int(f["anio"]), int(f["mes"]), 28, int(f["hora"]) if hora_ok else 12, tzinfo=tz)
        cve = pd.to_numeric(f.get("cve_mun"), errors="coerce")
        nombre, tipo = tipo_accidente(f.get("tipaccid"))
        filas.append({
            "categoria": "vial", "tipo": tipo, "ocurrido_en": ts, "hora_conocida": hora_ok,
            "lat": lat[i], "lon": lon[i], "municipio": MUNICIPIOS_ATUS.get(int(cve), f"Clave {int(cve)}")
            if pd.notna(cve) else None, "confianza_geo": 0.95, "nivel_confianza": 1, "tipo_fuente": "oficial",
            "nombre_fuente": "ATUS-INEGI georreferenciado", "titulo": f"ATUS-INEGI: {nombre.lower()}",
            "huella": f"atus-{Path(ruta).stem}-{f.get('id') if pd.notna(f.get('id')) else i}",
        })
    return filas


def cargar_csv(con, ruta: str, nombre_fuente: str, nivel: int = 1) -> dict:
    """
    Registros con coordenadas de cualquier municipio de Puebla (p. ej. respuesta de una solicitud de
    transparencia a la Fiscalía o a Seguridad Pública).

    Columnas: fecha (AAAA-MM-DD), hora (opcional), lat, lon, categoria (vial|delito), tipo,
              municipio (opcional), descripcion (opcional).
    """
    from .oficiales import _leer
    dw.guardar_crudo("estado_csv", Path(ruta).stem, Path(ruta).read_bytes(), "csv")
    df = _leer(ruta)
    df.columns = [normalizar(c) for c in df.columns]
    faltan = {"fecha", "lat", "lon", "categoria", "tipo"} - set(df.columns)
    if faltan:
        raise ValueError(f"Faltan columnas: {sorted(faltan)}")
    tz = ZoneInfo(ajustes().zona_horaria)
    filas, malas = [], 0
    for i, f in df.iterrows():
        try:
            fecha = pd.to_datetime(f["fecha"], dayfirst=False).date()
            hora_txt = str(f.get("hora", "") or "").strip()
            hora = int(hora_txt.split(":")[0]) if hora_txt and hora_txt.lower() != "nan" else None
            if hora is not None and not 0 <= hora <= 23:
                hora = None
        except (ValueError, TypeError):
            malas += 1
            continue
        filas.append({
            "categoria": str(f["categoria"]).strip().lower(), "tipo": str(f["tipo"]).strip(),
            "ocurrido_en": datetime(fecha.year, fecha.month, fecha.day, hora if hora is not None else 12, tzinfo=tz),
            "hora_conocida": hora is not None, "lat": f["lat"], "lon": f["lon"],
            "municipio": str(f.get("municipio") or "") or None, "confianza_geo": 0.9, "nivel_confianza": nivel,
            "tipo_fuente": "oficial", "nombre_fuente": nombre_fuente,
            "titulo": str(f.get("descripcion") or "")[:300] or None, "huella": f"csv-{Path(ruta).stem}-{i}",
        })
    r = guardar_incidentes(con, filas)
    r["descartados"] += malas
    return r


# ----------------------------------------------------------------------------- celdas
def _casos_para_modelos(con) -> pd.DataFrame:
    a = ajustes()
    return pd.DataFrame(con.execute(
        """SELECT h3, categoria FROM incidentes_estado
           WHERE nivel_confianza <= %s AND COALESCE(confianza_geo, 1) >= 0.4
             AND ocurrido_en >= now() - make_interval(months => %s)""",
        (a.niveles_para_modelos, a.meses_historial),
    ).fetchall(), columns=["h3", "categoria"])


def celdas_necesarias(con) -> tuple[set[str], dict]:
    """Celdas con casos estatales y sus vecinas, sin las de Nopalucan y con un tope de tamaño."""
    a = ajustes()
    casos = _casos_para_modelos(con)
    objetivo = {f["h3"] for f in con.execute("SELECT h3 FROM celdas").fetchall()}
    if casos.empty:
        return set(), {"casos": 0, "celdas_con_casos": 0, "celdas": 0, "muestreo": False}
    # Se reparte el cupo entre categorías para que la inseguridad no quede tapada por los accidentes
    rng = np.random.default_rng(104)
    por_cat = {c: list(g["h3"].value_counts().index) for c, g in casos.groupby("categoria")}
    for c in por_cat:
        rng.shuffle(por_cat[c])
    elegidas: set[str] = set()
    origen: set[str] = set()
    tamano = len(h3.grid_disk(next(iter(casos["h3"])), a.estado_anillo))
    tope_base = max(1, a.estado_max_celdas // tamano)
    muestreo = False
    while any(por_cat.values()):
        for c in list(por_cat):
            if not por_cat[c]:
                continue
            h = por_cat[c].pop()
            if len(elegidas) >= a.estado_max_celdas:
                muestreo = True
                por_cat = {}
                break
            origen.add(h)
            elegidas |= set(h3.grid_disk(h, a.estado_anillo))
    elegidas -= objetivo
    return elegidas, {"casos": int(len(casos)), "celdas_con_casos": int(casos["h3"].nunique()),
                      "celdas_con_casos_usadas": len(origen), "celdas": len(elegidas), "muestreo": muestreo,
                      "tope_aproximado_de_celdas_con_casos": tope_base}


def descargar_celdas(con, aviso=print) -> dict:
    """Atributos de OSM de las celdas estatales que falten (por grupos; se puede reanudar)."""
    a = ajustes()
    necesarias, info = celdas_necesarias(con)
    ya = {f["h3"] for f in con.execute("SELECT h3 FROM celdas_estado").fetchall()}
    faltan = necesarias - ya
    grupos: dict[str, set[str]] = {}
    for h in faltan:
        grupos.setdefault(h3.cell_to_parent(h, a.estado_res_grupo), set()).add(h)
    r = {**info, "ya_descargadas": len(necesarias & ya), "grupos": len(grupos), "grupos_ok": 0,
         "grupos_fallidos": 0, "celdas_nuevas": 0}
    for k, (grupo, celdas) in enumerate(sorted(grupos.items(), key=lambda t: -len(t[1])), 1):
        ok, fallidas = _descargar(con, grupo, celdas, a.estado_res_grupo)
        r["celdas_nuevas"] += ok
        if fallidas:
            r["grupos_fallidos"] += 1
            aviso(f"  [{k}/{len(grupos)}] {ok} de {len(celdas)} celdas listas; {fallidas} fallaron "
                  "(Overpass ocupado), se reintentarán la próxima vez")
        else:
            r["grupos_ok"] += 1
            aviso(f"  [{k}/{len(grupos)}] {len(celdas)} celdas listas")
    guardar_meta(con, "celdas_estado", {**r, "ejecutado_en": datetime.now().isoformat()})
    return r


def _descargar(con, grupo: str, celdas: set[str], res: int) -> tuple[int, int]:
    """
    Descarga OSM para un grupo de celdas. Si Overpass no responde (zonas muy densas como la capital),
    divide el grupo en hexágonos más chicos y lo intenta por partes, hasta resolución 8 (~0.7 km²).
    Devuelve (celdas guardadas, celdas que fallaron).
    """
    bordes = np.array([p for h in celdas for p in h3.cell_to_boundary(h)])
    s, o = bordes.min(axis=0) - 0.004
    n, e = bordes.max(axis=0) + 0.004
    try:
        red = osm.interpretar(osm.descargar_red((float(s), float(o), float(n), float(e))))
    except Exception as exc:
        if res >= 8 or len(celdas) == 1:
            log.warning("Grupo %s sin datos de OSM: %s", grupo, exc)
            return 0, len(celdas)
        partes: dict[str, set[str]] = {}
        for h in celdas:
            partes.setdefault(h3.cell_to_parent(h, res + 1), set()).add(h)
        log.info("Grupo %s: Overpass no respondió, se divide en %d partes", grupo, len(partes))
        ok = mal = 0
        for sub, cs in partes.items():
            o_, m_ = _descargar(con, grupo, cs, res + 1)
            ok, mal = ok + o_, mal + m_
        return ok, mal
    filas = cuadricula.atributos(celdas, red["vias"], red["cruces"], red["ferro"], red["lamparas"],
                                 red["localidades"])
    with con.cursor() as cur:
        cur.executemany(
            """INSERT INTO celdas_estado (h3, lat, lon, grupo, tipo_vialidad, dist_carretera_m, long_vias_m,
                                          n_cruces, cruce_ferroviario, luminarias, localidad)
               VALUES (%(h3)s, %(lat)s, %(lon)s, %(grupo)s, %(tipo_vialidad)s, %(dist_carretera_m)s,
                       %(long_vias_m)s, %(n_cruces)s, %(cruce_ferroviario)s, %(luminarias)s, %(localidad)s)
               ON CONFLICT (h3) DO NOTHING""",
            [dict(f, grupo=grupo) for f in filas],
        )
    con.commit()
    time.sleep(1.0)    # cortesía con los servidores públicos de Overpass
    return len(filas), 0


# ----------------------------------------------------------------------------- consulta
def resumen(con) -> dict:
    a = ajustes()
    por_fuente = con.execute(
        """SELECT categoria, nombre_fuente, nivel_confianza, count(*) AS n,
                  count(*) FILTER (WHERE ocurrido_en >= now() - make_interval(months => %s)) AS recientes
           FROM incidentes_estado GROUP BY 1, 2, 3 ORDER BY 1, 4 DESC""", (a.meses_historial,)).fetchall()
    por_mun = con.execute(
        """SELECT categoria, COALESCE(municipio, 'sin dato') AS municipio, count(*) AS n FROM incidentes_estado
           WHERE ocurrido_en >= now() - make_interval(months => %s) GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 20""",
        (a.meses_historial,)).fetchall()
    para_modelos = con.execute(
        """SELECT categoria, count(*) AS n, count(*) FILTER (WHERE hora_conocida) AS con_hora,
                  count(DISTINCT municipio) AS municipios
           FROM incidentes_estado
           WHERE nivel_confianza <= %s AND COALESCE(confianza_geo, 1) >= 0.4
             AND ocurrido_en >= now() - make_interval(months => %s) GROUP BY 1""",
        (a.niveles_para_modelos, a.meses_historial)).fetchall()
    celdas = con.execute("SELECT count(*) AS n FROM celdas_estado").fetchone()["n"]
    return {"para_modelos": [dict(f) for f in para_modelos], "por_fuente": [dict(f) for f in por_fuente],
            "por_municipio": [dict(f) for f in por_mun], "celdas_estado": celdas}


def exportar(con, ruta: str, categoria: str | None = None) -> int:
    """CSV para revisar a mano los casos estatales (sobre todo los que vienen de noticias)."""
    filas = con.execute(
        """SELECT id, categoria, tipo, ocurrido_en, hora_conocida, municipio, lugar_texto, confianza_geo,
                  nivel_confianza, nombre_fuente, titulo, url, lat, lon
           FROM incidentes_estado WHERE (%s::text IS NULL OR categoria = %s)
           ORDER BY ocurrido_en DESC""", (categoria, categoria)).fetchall()
    with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0].keys()) if filas else ["id"])
        w.writeheader()
        for fila in filas:
            w.writerow(fila)
    return len(filas)


def descartar(con, ids: list[int]) -> int:
    """Quita casos estatales que la persona revisó y no son reales o están mal ubicados."""
    cur = con.execute("DELETE FROM incidentes_estado WHERE id = ANY(%s)", (ids,))
    con.commit()
    return cur.rowcount
