"""Construye la cuadrícula H3 del municipio y calcula atributos viales por celda."""
from collections import defaultdict

import h3
import numpy as np
from shapely.geometry import mapping

from ..config import ajustes
from ..db import guardar_meta
from ..geo import celda, contorno_wkt, densificar, haversine_m

PASO_M = 40.0
RANGO = {"sin_via": 0, "camino": 1, "calle": 2, "primaria": 3, "carretera": 4}


def construir(poligono, vias, cruces, ferro, lamparas, localidades) -> list[dict]:
    """
    poligono:    shapely Polygon/MultiPolygon del municipio (lon, lat)
    vias:        [{"tipo": "carretera|primaria|calle|camino", "coords": [(lat, lon), ...]}]
    cruces, ferro, lamparas: [(lat, lon), ...]
    localidades: [{"nombre": str, "lat": float, "lon": float}]
    """
    res = ajustes().h3_res
    geoms = list(poligono.geoms) if poligono.geom_type == "MultiPolygon" else [poligono]
    celdas: set[str] = set()
    for g in geoms:
        celdas |= set(h3.geo_to_cells(mapping(g), res))
    return atributos(celdas, vias, cruces, ferro, lamparas, localidades)


def atributos(celdas: set[str], vias, cruces, ferro, lamparas, localidades) -> list[dict]:
    """Atributos viales de un conjunto cualquiera de celdas H3 (del municipio o de otra zona del estado)."""
    res = ajustes().h3_res
    datos = {h: {"tipo": "sin_via", "long": 0.0, "cruces": 0, "ferro": False, "lum": 0} for h in celdas}
    pts_carretera: list[tuple[float, float]] = []
    for via in vias:
        for lat, lon in densificar(via["coords"], PASO_M):
            h = h3.latlng_to_cell(lat, lon, res)
            if via["tipo"] == "carretera":
                pts_carretera.append((lat, lon))
            if h not in datos:
                continue
            d = datos[h]
            d["long"] += PASO_M
            if RANGO[via["tipo"]] > RANGO[d["tipo"]]:
                d["tipo"] = via["tipo"]

    def contar(puntos, campo, booleano=False):
        for lat, lon in puntos:
            h = h3.latlng_to_cell(lat, lon, res)
            if h in datos:
                datos[h][campo] = True if booleano else datos[h][campo] + 1

    contar(cruces, "cruces")
    contar(ferro, "ferro", booleano=True)
    contar(lamparas, "lum")

    orden = sorted(celdas)
    centros = np.array([h3.cell_to_latlng(h) for h in orden]).reshape(-1, 2)
    dist = np.full(len(orden), 99999.0)
    if pts_carretera and len(orden):
        car = np.array(pts_carretera[::3])
        for i in range(0, len(orden), 2000):   # por bloques para no agotar la memoria
            bloque = centros[i:i + 2000]
            dist[i:i + 2000] = np.min(haversine_m(bloque[:, None, 0], bloque[:, None, 1],
                                                  car[None, :, 0], car[None, :, 1]), axis=1)

    loc_nombres = [l["nombre"] for l in localidades]
    loc_xy = np.array([(l["lat"], l["lon"]) for l in localidades]) if localidades else None

    filas = []
    for i, h in enumerate(orden):
        d = datos[h]
        localidad = None
        if loc_xy is not None:
            dl = haversine_m(centros[i, 0], centros[i, 1], loc_xy[:, 0], loc_xy[:, 1])
            j = int(np.argmin(dl))
            if dl[j] <= 1500:
                localidad = loc_nombres[j]
        filas.append(
            {
                "h3": h, "lat": float(centros[i, 0]), "lon": float(centros[i, 1]),
                "tipo_vialidad": d["tipo"], "dist_carretera_m": float(min(dist[i], 99999.0)),
                "long_vias_m": d["long"], "n_cruces": d["cruces"], "cruce_ferroviario": d["ferro"],
                "luminarias": d["lum"], "localidad": localidad,
            }
        )
    return filas


def guardar(con, filas: list[dict], origen: str, poligono=None) -> None:
    con.execute("DELETE FROM celdas")
    with con.cursor() as cur:
        cur.executemany(
            """INSERT INTO celdas (h3, geom, centro, tipo_vialidad, dist_carretera_m, long_vias_m,
                                   n_cruces, cruce_ferroviario, luminarias, localidad)
               VALUES (%s, ST_GeomFromText(%s, 4326), ST_SetSRID(ST_MakePoint(%s, %s), 4326),
                       %s, %s, %s, %s, %s, %s, %s)""",
            [
                (f["h3"], contorno_wkt(f["h3"]), f["lon"], f["lat"], f["tipo_vialidad"], f["dist_carretera_m"],
                 f["long_vias_m"], f["n_cruces"], f["cruce_ferroviario"], f["luminarias"], f["localidad"])
                for f in filas
            ],
        )
    # Las celdas de los incidentes existentes no cambian: H3 es determinista.
    guardar_meta(con, "geografia", {"origen": origen, "celdas": len(filas)})
    if poligono is not None:
        guardar_meta(con, "limite_municipal", mapping(poligono))


def celdas_vecinas(h: str, k: int = 1) -> list[str]:
    return [v for v in h3.grid_disk(h, k) if v != h]


__all__ = ["construir", "atributos", "guardar", "celdas_vecinas", "celda", "defaultdict"]
