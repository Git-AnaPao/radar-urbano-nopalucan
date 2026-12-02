"""Descarga el límite municipal y la red vial desde OpenStreetMap (Nominatim + Overpass)."""
import logging
import time
from collections import Counter, defaultdict

import requests
from shapely.geometry import Point, box, shape

import pandas as pd
from shapely.geometry import mapping

from .. import dw
from ..config import ajustes
from ..db import guardar_meta
from ..geo import densificar, haversine_m, normalizar
from . import cuadricula, lugares

log = logging.getLogger("radar.osm")

NOMINATIM = "https://nominatim.openstreetmap.org/search"
OVERPASS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
CLASE_VIA = {
    "motorway": "carretera", "motorway_link": "carretera", "trunk": "carretera", "trunk_link": "carretera",
    "primary": "carretera", "primary_link": "carretera",
    "secondary": "primaria", "secondary_link": "primaria", "tertiary": "primaria", "tertiary_link": "primaria",
    "residential": "calle", "unclassified": "calle", "living_street": "calle", "service": "calle",
    "pedestrian": "calle", "road": "calle",
    "track": "camino", "path": "camino", "footway": "camino", "cycleway": "camino",
}
LOCALIDADES_OSM = {"city", "town", "village", "hamlet", "suburb", "neighbourhood", "locality"}


def descargar_limite():
    """Polígono administrativo del municipio, o None si Nominatim no lo devuelve."""
    a = ajustes()
    r = requests.get(
        NOMINATIM,
        params={"q": f"{a.municipio}, {a.estado}, México", "format": "jsonv2", "polygon_geojson": 1, "limit": 5},
        headers={"User-Agent": a.user_agent}, timeout=30,
    )
    r.raise_for_status()
    for res in r.json():
        gj = res.get("geojson") or {}
        if gj.get("type") in ("Polygon", "MultiPolygon") and res.get("category") == "boundary":
            return shape(gj)
    return None


def descargar_red(bbox: tuple[float, float, float, float]) -> dict:
    s, o, n, e = bbox
    caja = f"({s},{o},{n},{e})"
    consulta = f"""[out:json][timeout:120];
(
  way["highway"]{caja};
  node["highway"="street_lamp"]{caja};
  node["railway"="level_crossing"]{caja};
  node["place"]{caja};
);
out body; >; out skel qt;"""
    error = None
    for url in OVERPASS:
        try:
            r = requests.post(url, data={"data": consulta},
                              headers={"User-Agent": ajustes().user_agent}, timeout=150)
            r.raise_for_status()
            return r.json()
        except Exception as exc:  # se intenta con el siguiente servidor
            error = exc
            log.warning("Overpass falló en %s: %s", url, exc)
            time.sleep(2)
    raise RuntimeError(f"No se pudo consultar Overpass: {error}")


def interpretar(overpass: dict) -> dict:
    """Convierte la respuesta de Overpass en vías, cruces, luminarias, localidades y nombres."""
    nodos, etiquetas = {}, {}
    for el in overpass.get("elements", []):
        if el["type"] == "node":
            nodos[el["id"]] = (el["lat"], el["lon"])
            if el.get("tags"):
                etiquetas[el["id"]] = el["tags"]

    vias, uso = [], Counter()
    for el in overpass.get("elements", []):
        if el["type"] != "way":
            continue
        tags = el.get("tags", {})
        tipo = CLASE_VIA.get(tags.get("highway", ""))
        coords = [nodos[i] for i in el.get("nodes", []) if i in nodos]
        if not tipo or len(coords) < 2:
            continue
        vias.append({"tipo": tipo, "coords": coords, "nombre": tags.get("name"), "ref": tags.get("ref", "")})
        if tipo != "camino":
            for i in set(el["nodes"]):
                uso[i] += 1

    cruces = [nodos[i] for i, c in uso.items() if c >= 2 and i in nodos]
    lamparas = [nodos[i] for i, t in etiquetas.items() if t.get("highway") == "street_lamp"]
    ferro = [nodos[i] for i, t in etiquetas.items() if t.get("railway") == "level_crossing"]
    localidades = [
        {"nombre": t["name"], "lat": nodos[i][0], "lon": nodos[i][1]}
        for i, t in etiquetas.items() if t.get("place") in LOCALIDADES_OSM and t.get("name")
    ]
    return {"vias": vias, "cruces": cruces, "lamparas": lamparas, "ferro": ferro, "localidades": localidades}


def _localidad_cercana(lat, lon, localidades, max_m=2000):
    mejor, dist = None, max_m
    for l in localidades:
        d = float(haversine_m(lat, lon, l["lat"], l["lon"]))
        if d < dist:
            mejor, dist = l["nombre"], d
    return mejor


def construir_lugares(red: dict, poligono) -> list[dict]:
    """Diccionario de lugares a partir de OSM: localidades, calles con nombre y carreteras."""
    semilla = lugares.leer_semilla()
    dentro = lambda lat, lon: poligono.buffer(0.01).contains(Point(lon, lat))
    locs = [l for l in red["localidades"] if dentro(l["lat"], l["lon"])]
    alias_semilla = {normalizar(l["nombre"]): l.get("alias", []) for l in semilla["lugares"]}

    salida = [dict(l, origen="semilla") for l in semilla["lugares"] if l["tipo"] == "municipio"]
    centro = poligono.representative_point()
    salida[0].update(lat=centro.y, lon=centro.x, aproximado=False)
    for l in locs:
        salida.append({"nombre": l["nombre"], "alias": alias_semilla.get(normalizar(l["nombre"]), []),
                       "tipo": "localidad", "lat": l["lat"], "lon": l["lon"], "origen": "osm"})

    calles = defaultdict(list)
    for v in red["vias"]:
        refs = normalizar(v["ref"])
        carretera = next(
            (c for c in semilla["carreteras"] if any(r in refs.split(";") or f" {r}" in f" {refs}" for r in c["ref_osm"])),
            None,
        ) if refs else None
        if carretera or (v["tipo"] == "carretera" and v["nombre"]):
            nombre = carretera["nombre"] if carretera else v["nombre"]
            alias = carretera["alias"] if carretera else []
            for lat, lon in densificar(v["coords"], 800):
                if dentro(lat, lon):
                    salida.append({"nombre": nombre, "alias": alias, "tipo": "carretera",
                                   "lat": lat, "lon": lon, "origen": "osm"})
        elif v["nombre"]:
            medio = v["coords"][len(v["coords"]) // 2]
            if dentro(*medio):
                calles[(v["nombre"], _localidad_cercana(*medio, locs))].append(medio)
    for (nombre, localidad), pts in calles.items():
        lat, lon = pts[len(pts) // 2]
        salida.append({"nombre": nombre, "alias": [], "tipo": "calle", "localidad": localidad,
                       "lat": lat, "lon": lon, "origen": "osm"})
    return salida


def importar(con) -> dict:
    """Descarga OSM, reconstruye la cuadrícula y el diccionario de lugares."""
    a = ajustes()
    poligono = descargar_limite()
    limite_real = poligono is not None
    if poligono is None:
        log.warning("Nominatim no devolvió el límite municipal; se usa la caja configurada.")
        s, o, n, e = a.bbox
        poligono = box(o, s, e, n)
    o, s, e, n = poligono.bounds
    crudo = descargar_red((s, o, n, e))
    dw.guardar_crudo("osm", "overpass_red_vial", crudo)
    dw.guardar_crudo("osm", "limite_municipal", mapping(poligono))
    red = interpretar(crudo)
    if not red["vias"]:
        raise RuntimeError("Overpass no devolvió vías para el municipio.")

    filas = cuadricula.construir(poligono, red["vias"], red["cruces"], red["ferro"], red["lamparas"],
                                 [l for l in red["localidades"]])
    cuadricula.guardar(con, filas, origen="osm", poligono=poligono)
    dw.guardar_tabla("celdas", pd.DataFrame(filas))
    con.execute("DELETE FROM lugares WHERE origen IN ('osm', 'semilla')")
    lista = construir_lugares(red, poligono)
    lugares.insertar(con, lista)
    resumen = {"limite_real": limite_real, "celdas": len(filas), "vias": len(red["vias"]),
               "cruces": len(red["cruces"]), "luminarias": len(red["lamparas"]), "lugares": len(lista)}
    guardar_meta(con, "osm", resumen)
    return resumen
