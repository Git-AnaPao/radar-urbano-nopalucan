"""Carga y mantenimiento del diccionario de lugares (gazetteer)."""
import json
from pathlib import Path

from ..geo import densificar

SEMILLA = Path(__file__).resolve().parents[2] / "datos" / "lugares_semilla.json"


def leer_semilla() -> dict:
    return json.loads(SEMILLA.read_text(encoding="utf-8"))


def insertar(con, lugares: list[dict]) -> None:
    with con.cursor() as cur:
        cur.executemany(
            """INSERT INTO lugares (nombre, alias, tipo, localidad, geom, aproximado, origen)
               VALUES (%s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s, %s)""",
            [
                (l["nombre"], l.get("alias", []), l["tipo"], l.get("localidad"), l["lon"], l["lat"],
                 l.get("aproximado", False), l.get("origen", "semilla"))
                for l in lugares
            ],
        )


def cargar_semilla(con) -> int:
    """Diccionario mínimo, usado cuando no hay datos de OpenStreetMap."""
    s = leer_semilla()
    con.execute("DELETE FROM lugares WHERE origen = 'semilla'")
    lugares = [dict(l, origen="semilla") for l in s["lugares"]]
    for c in s["carreteras"]:
        trazo = [tuple(p) for p in c["trazo_aproximado"]]
        for lat, lon in densificar(trazo, 800):
            lugares.append({"nombre": c["nombre"], "alias": c["alias"], "tipo": "carretera",
                            "lat": lat, "lon": lon, "aproximado": True, "origen": "semilla"})
    insertar(con, lugares)
    return len(lugares)
