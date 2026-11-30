"""
Aprendizaje no supervisado: HDBSCAN agrupa incidentes por densidad y dibuja polígonos.

Selección de `min_cluster_size` (barrido): para cada valor se calculan Silueta (distancia
haversine, sin ruido), Davies-Bouldin (coordenadas proyectadas en metros) y porcentaje de ruido.
Se elige el valor con mayor Silueta entre los que dejan al menos 2 grupos compactos (de no más
de `punto_negro_max_m` de extensión) y no más de 85 % de ruido; si ninguno cumple, se usa el
valor configurado.
"""
from collections import Counter
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from shapely.geometry import MultiPoint, mapping
from sklearn.cluster import HDBSCAN
from sklearn.metrics import davies_bouldin_score, silhouette_score

from .. import db, dw
from ..config import ajustes
from ..geo import haversine_m
from ..models import Entrenamiento, Metrica

MARGEN_GRADOS = 0.0007  # ~75 m alrededor de los puntos
RUIDO_MAX = 0.85


def detectar(puntos: np.ndarray, min_cluster: int) -> np.ndarray:
    """puntos: (n, 2) en grados (lat, lon). Devuelve etiquetas; -1 es ruido."""
    if len(puntos) < min_cluster:
        return np.full(len(puntos), -1)
    modelo = HDBSCAN(
        min_cluster_size=min_cluster, min_samples=max(3, min_cluster // 2), metric="haversine",
        cluster_selection_method="leaf",   # focos compactos en lugar de un solo grupo grande
        copy=True,
    )
    return modelo.fit_predict(np.radians(puntos))


def _extension_m(pts: np.ndarray) -> float:
    return float(haversine_m(pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()))


def evaluar(puntos: np.ndarray, etiquetas: np.ndarray, max_m: float | None = None) -> dict:
    """Métricas internas de calidad del agrupamiento (el ruido, -1, se excluye)."""
    grupos = sorted(set(etiquetas) - {-1})
    max_m = max_m or ajustes().punto_negro_max_m
    compactos = sum(_extension_m(puntos[etiquetas == g]) <= max_m for g in grupos)
    r = {"grupos": len(grupos), "grupos_compactos": int(compactos),
         "ruido_pct": float((etiquetas == -1).mean()) if len(etiquetas) else 1.0,
         "silueta": None, "davies_bouldin": None}
    m = etiquetas != -1
    if len(grupos) >= 2 and m.sum() > len(grupos):
        r["silueta"] = float(silhouette_score(np.radians(puntos[m]), etiquetas[m], metric="haversine"))
        lat0 = np.radians(puntos[m, 0].mean())
        xy = np.column_stack([puntos[m, 1] * 111_320 * np.cos(lat0), puntos[m, 0] * 110_540])
        r["davies_bouldin"] = float(davies_bouldin_score(xy, etiquetas[m]))
    return r


def barrido(puntos: np.ndarray, valores: list[int], defecto: int) -> tuple[int, dict]:
    resultados = {v: evaluar(puntos, detectar(puntos, v)) for v in valores}
    validos = {v: r for v, r in resultados.items()
               if r["silueta"] is not None and r["grupos_compactos"] >= 2 and r["ruido_pct"] <= RUIDO_MAX}
    elegido = max(validos, key=lambda v: validos[v]["silueta"]) if validos else defecto
    return elegido, resultados


def recalcular(con) -> dict:
    a = ajustes()
    tz = ZoneInfo(a.zona_horaria)
    valores = [int(v) for v in a.hdbscan_barrido.split(",") if v.strip()]
    resumen, geojson = {}, []
    con.execute("DELETE FROM puntos_negros")
    for categoria in ("vial", "delito"):
        filas = con.execute(
            """SELECT ST_Y(geom) AS lat, ST_X(geom) AS lon, tipo, ocurrido_en, hora_conocida, lugar_texto
               FROM incidentes
               WHERE categoria = %s AND estado = 'publicado' AND geom IS NOT NULL
                 AND nivel_confianza <= %s AND COALESCE(confianza_geo, 1) >= 0.4
                 AND ocurrido_en >= now() - make_interval(months => %s)""",
            (categoria, a.niveles_para_modelos, a.meses_historial),
        ).fetchall()
        puntos = np.array([(f["lat"], f["lon"]) for f in filas]) if filas else np.empty((0, 2))
        elegido, resultados = barrido(puntos, valores, a.hdbscan_min_cluster)
        etiquetas = detectar(puntos, elegido)
        n = 0
        for e in sorted(set(etiquetas) - {-1}):
            grupo = [filas[i] for i in np.where(etiquetas == e)[0]]
            casco = MultiPoint([(f["lon"], f["lat"]) for f in grupo]).convex_hull
            o, s, e_, n_ = casco.bounds
            if float(haversine_m(s, o, n_, e_)) > a.punto_negro_max_m:
                continue  # demasiado disperso: es un corredor, no un punto
            poligono = casco.buffer(MARGEN_GRADOS, 8)
            horas = [f["ocurrido_en"].astimezone(tz).hour for f in grupo if f["hora_conocida"]]
            lugares = Counter(f["lugar_texto"] for f in grupo if f["lugar_texto"])
            props = dict(categoria=categoria, n_incidentes=len(grupo),
                         tipo_frecuente=Counter(f["tipo"] for f in grupo).most_common(1)[0][0],
                         hora_pico=Counter(horas).most_common(1)[0][0] if horas else None,
                         referencia=lugares.most_common(1)[0][0] if lugares else None)
            con.execute(
                """INSERT INTO puntos_negros (categoria, geom, n_incidentes, tipo_frecuente, hora_pico, referencia)
                   VALUES (%(categoria)s, ST_GeomFromText(%(wkt)s, 4326), %(n_incidentes)s, %(tipo_frecuente)s,
                           %(hora_pico)s, %(referencia)s)""",
                {**props, "wkt": poligono.wkt},
            )
            geojson.append({"type": "Feature", "geometry": mapping(poligono), "properties": props})
            n += 1
        final = evaluar(puntos, etiquetas)
        resumen[categoria] = {"incidentes": len(filas), "min_cluster_size": elegido, "puntos_negros": n, **final}
        _bitacora(categoria, elegido, resultados, len(filas), n)
    con.commit()
    dw.guardar_documento("puntos_negros", {"type": "FeatureCollection", "features": geojson}, "geojson")
    dw.guardar_tabla("barrido_hdbscan", pd.DataFrame(
        [{"categoria": c, **v} for c, v in resumen.items()]))
    return resumen


def _bitacora(categoria: str, elegido: int, resultados: dict, n_incidentes: int, n_poligonos: int) -> None:
    nombre = f"hdbscan-{categoria}"
    with db.sesion() as s:
        s.query(Entrenamiento).filter(Entrenamiento.modelo == nombre).update({"activo": False})
        e = Entrenamiento(modelo=nombre, version=pd.Timestamp.now("UTC").strftime("%Y%m%dT%H%M%SZ"),
                          modo="no_supervisado", algoritmo="HDBSCAN (haversine, selección por hojas)",
                          hiperparametros={"min_cluster_size": elegido, "min_samples": max(3, elegido // 2),
                                           "barrido": list(resultados)},
                          n_incidentes=n_incidentes, notas=f"{n_poligonos} polígonos de punto negro")
        for v, r in resultados.items():
            for k in ("grupos", "grupos_compactos", "ruido_pct", "silueta", "davies_bouldin"):
                e.metricas.append(Metrica(variante=f"min_cluster_size={v}", conjunto="datos", metrica=k,
                                          valor=r[k], seleccionada=v == elegido))
        s.add(e)
