"""Utilidades geográficas compartidas."""
import math
import unicodedata

import h3
import numpy as np

from .config import ajustes

R_TIERRA_M = 6_371_000.0


def normalizar(texto: str) -> str:
    """Minúsculas, sin acentos y con espacios simples (para comparar nombres)."""
    t = unicodedata.normalize("NFKD", texto or "")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return " ".join(t.replace("–", "-").replace("—", "-").split())


def haversine_m(lat1, lon1, lat2, lon2):
    """Distancia en metros; acepta escalares o arreglos de numpy."""
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dphi = p2 - p1
    dlmb = np.radians(lon2) - np.radians(lon1)
    a = np.sin(dphi / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dlmb / 2) ** 2
    return 2 * R_TIERRA_M * np.arcsin(np.sqrt(a))


def celda(lat: float, lon: float) -> str:
    return h3.latlng_to_cell(lat, lon, ajustes().h3_res)


def contorno_wkt(h: str) -> str:
    pts = [(lon, lat) for lat, lon in h3.cell_to_boundary(h)]
    pts.append(pts[0])
    return "POLYGON((" + ",".join(f"{x:.7f} {y:.7f}" for x, y in pts) + "))"


def densificar(coords: list[tuple[float, float]], paso_m: float = 40.0) -> list[tuple[float, float]]:
    """Puntos (lat, lon) cada `paso_m` metros a lo largo de una polilínea."""
    salida: list[tuple[float, float]] = []
    for (la1, lo1), (la2, lo2) in zip(coords, coords[1:]):
        d = float(haversine_m(la1, lo1, la2, lo2))
        n = max(1, int(math.ceil(d / paso_m)))
        for i in range(n):
            f = i / n
            salida.append((la1 + (la2 - la1) * f, lo1 + (lo2 - lo1) * f))
    if coords:
        salida.append(coords[-1])
    return salida


def en_bbox(lat: float, lon: float, margen: float = 0.0) -> bool:
    s, o, n, e = ajustes().bbox
    return (s - margen) <= lat <= (n + margen) and (o - margen) <= lon <= (e + margen)
