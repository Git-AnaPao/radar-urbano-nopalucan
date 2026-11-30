"""
Datos SINTÉTICOS solo para las pruebas automáticas (se usan en una base de datos de pruebas,
nunca en la aplicación). Generan una geografía esquemática y ~1,000 incidentes con focos y
horarios conocidos para comprobar que el ETL, los modelos y la API funcionan de principio a fin.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
from shapely.geometry import box

from geoalchemy2.elements import WKTElement

from radar import confianza, db
from radar.config import ajustes
from radar.etl import cuadricula, lugares
from radar.geo import celda
from radar.models import FuenteIncidente, Incidente

# Vías esquemáticas para no depender de OpenStreetMap en las pruebas
VIAS_PRUEBA = [
    {"tipo": "primaria", "coords": [[19.2225, -97.8215], [19.2354, -97.8079], [19.2466, -97.7965]]},
    {"tipo": "primaria", "coords": [[19.2225, -97.8215], [19.1960, -97.8050], [19.1700, -97.7900], [19.1525, -97.7671]]},
    {"tipo": "camino", "coords": [[19.2225, -97.8215], [19.2450, -97.8500], [19.2650, -97.8800]]},
]
CRUCE_FERROVIARIO_PRUEBA = [[19.2180, -97.8330]]

TIPOS = {
    "vial": ["choque", "volcadura", "atropellamiento", "choque", "salida_de_camino", "choque_moto"],
    "delito": ["asalto_transeunte", "robo_vehiculo", "robo_motocicleta", "asalto_transporte", "robo_negocio"],
}
# Distribución horaria base (24 valores) por categoría
HORAS = {
    "vial": np.array([2, 1, 1, 1, 2, 4, 8, 9, 7, 5, 4, 4, 5, 6, 6, 6, 7, 8, 10, 10, 8, 6, 4, 3], float),
    "delito": np.array([5, 4, 3, 2, 2, 4, 5, 3, 2, 2, 2, 2, 3, 3, 3, 3, 4, 5, 7, 10, 12, 11, 9, 7], float),
}
DIAS = {
    "vial": np.array([1.0, 0.9, 0.9, 1.0, 1.3, 1.5, 1.2]),
    "delito": np.array([1.0, 1.0, 1.0, 1.0, 1.3, 1.4, 1.0]),
}


def geografia_prueba(con) -> int:
    """Cuadrícula esquemática (sin OpenStreetMap) para las pruebas."""
    s, o, n, e = ajustes().bbox
    sem = lugares.leer_semilla()
    vias = [{"tipo": v["tipo"], "coords": [tuple(p) for p in v["coords"]]} for v in VIAS_PRUEBA]
    for c in sem["carreteras"]:
        vias.append({"tipo": "carretera", "coords": [tuple(p) for p in c["trazo_aproximado"]]})
    locs = [l for l in sem["lugares"] if l["tipo"] == "localidad"]
    # Calles esquemáticas alrededor de cada localidad
    cruces, lamparas = [], []
    for l in locs:
        for d in (-0.004, -0.002, 0.0, 0.002, 0.004):
            vias.append({"tipo": "calle", "coords": [(l["lat"] + d, l["lon"] - 0.005), (l["lat"] + d, l["lon"] + 0.005)]})
            vias.append({"tipo": "calle", "coords": [(l["lat"] - 0.005, l["lon"] + d), (l["lat"] + 0.005, l["lon"] + d)]})
            for d2 in (-0.004, -0.002, 0.0, 0.002, 0.004):
                cruces.append((l["lat"] + d, l["lon"] + d2))
        lamparas += [(l["lat"] + dx, l["lon"] + dy) for dx in (-0.001, 0.001) for dy in (-0.001, 0.001)]
    ferro = [tuple(p) for p in CRUCE_FERROVIARIO_PRUEBA]
    filas = cuadricula.construir(box(o, s, e, n), vias, cruces, ferro, lamparas, locs)
    cuadricula.guardar(con, filas, origen="prueba")
    lugares.cargar_semilla(con)
    return len(filas)


def _elegir_focos(celdas: list[dict], rng) -> dict[str, list[dict]]:
    """Celdas donde se concentran los incidentes sintéticos."""
    con_via = [c for c in celdas if c["tipo_vialidad"] != "sin_via"]
    def top(candidatas, clave, k):
        orden = sorted(candidatas, key=clave, reverse=True)[: max(k * 4, k)]
        idx = rng.choice(len(orden), size=min(k, len(orden)), replace=False)
        return [orden[i] for i in idx]
    vial = top([c for c in con_via if c["tipo_vialidad"] in ("carretera", "primaria")] or con_via,
               lambda c: c["n_cruces"] * 2 + c["cruce_ferroviario"] * 6 + (c["tipo_vialidad"] == "carretera") * 3, 7)
    delito = top([c for c in con_via if c["localidad"]] or con_via,
                 lambda c: c["long_vias_m"] / 100 - c["luminarias"], 6)
    return {"vial": vial, "delito": delito}


def generar_incidentes(con, semilla: int = 104, n_vial: int = 560, n_delito: int = 420) -> int:
    """Genera ~24 meses de incidentes sintéticos sobre la cuadrícula existente."""
    a = ajustes()
    rng = np.random.default_rng(semilla)
    celdas = con.execute(
        """SELECT h3, ST_Y(centro) AS lat, ST_X(centro) AS lon, tipo_vialidad, n_cruces, cruce_ferroviario,
                  luminarias, long_vias_m, localidad FROM celdas"""
    ).fetchall()
    con_via = [c for c in celdas if c["tipo_vialidad"] != "sin_via"]
    if not con_via:
        raise RuntimeError("No hay celdas con vialidades; ejecuta primero geografia_prueba().")
    focos = _elegir_focos(celdas, rng)
    pesos_via = np.array([c["long_vias_m"] + 50 for c in con_via])
    pesos_via = pesos_via / pesos_via.sum()

    tz = ZoneInfo(a.zona_horaria)
    ahora = datetime.now(tz).replace(minute=0, second=0, microsecond=0)
    dias_total = a.meses_historial * 30
    filas = []

    def muestra(cat, n):
        for k in range(n):
            if rng.random() < 0.62:
                j = int(rng.integers(len(focos[cat])))
                c = focos[cat][j]
                # Cada foco tiene su propia hora pico
                ph = HORAS[cat] * np.roll(np.array([3.0] * 3 + [1.0] * 21), (j * 5 + (18 if cat == "vial" else 20)) % 24)
                sigma = 0.0010
            else:
                c = con_via[int(rng.choice(len(con_via), p=pesos_via))]
                ph, sigma = HORAS[cat], 0.0006
            ph = ph / ph.sum()
            for _ in range(20):  # día con el peso semanal correcto
                dia = (ahora - timedelta(days=int(rng.integers(0, dias_total)))).date()
                if rng.random() < DIAS[cat][dia.weekday()] / DIAS[cat].max():
                    break
            ts = datetime(dia.year, dia.month, dia.day, int(rng.choice(24, p=ph)), int(rng.integers(0, 60)), tzinfo=tz)
            if ts > ahora:
                ts -= timedelta(days=1)
            lat = c["lat"] + rng.normal(0, sigma)
            lon = c["lon"] + rng.normal(0, sigma)
            tipo = TIPOS[cat][int(rng.integers(len(TIPOS[cat])))]
            filas.append(dict(cat=cat, tipo=tipo, titulo=f"[PRUEBA] {tipo.replace('_', ' ').capitalize()}", ts=ts,
                              lat=lat, lon=lon, localidad=c["localidad"], fuentes=_fuentes_prueba(rng, None)))

    muestra("vial", n_vial)
    muestra("delito", n_delito)
    # Alertas en las últimas 48 h, con los tres niveles de confianza
    for k in range(12):
        cat = "vial" if k % 2 == 0 else "delito"
        c = focos[cat][k % len(focos[cat])]
        tipo = TIPOS[cat][k % len(TIPOS[cat])]
        filas.append(dict(cat=cat, tipo=tipo, titulo=f"[PRUEBA] Alerta reciente: {tipo.replace('_', ' ')}",
                          ts=ahora - timedelta(hours=int(rng.integers(1, 46))), lat=c["lat"] + rng.normal(0, 0.0006),
                          lon=c["lon"] + rng.normal(0, 0.0006), localidad=c["localidad"],
                          fuentes=_fuentes_prueba(rng, k % 3 + 1)))

    borrar(con)
    with db.sesion() as s:
        for f in filas:
            inc = Incidente(
                categoria=f["cat"], tipo=f["tipo"], titulo=f["titulo"], fuente=f["fuentes"][0][0],
                descripcion="Registro sintético de prueba.",
                ocurrido_en=f["ts"], geom=WKTElement(f"POINT({f['lon']} {f['lat']})", srid=4326),
                h3=celda(f["lat"], f["lon"]), lugar_texto=f["localidad"], confianza_geo=1.0,
                fuentes=[FuenteIncidente(tipo_fuente=t, nombre=n, emisor=e, publicado_en=f["ts"]) for t, n, e in f["fuentes"]],
            )
            confianza.recalcular(inc)
            s.add(inc)
    return len(filas)


def _fuentes_prueba(rng, nivel: int | None) -> list[tuple]:
    """Fuentes simuladas. Históricos: 35 % oficial, 45 % medio, 20 % reportes ciudadanos."""
    if nivel is None:
        r = rng.random()
        nivel = 1 if r < 0.35 else 2 if r < 0.80 else (3 if rng.random() < 0.6 else 4)
    if nivel == 1:
        return [("oficial", "[PRUEBA] Registro oficial", None)]
    if nivel == 2:
        return [("medio", "[PRUEBA] Medio regional", None)]
    if nivel == 4:  # reportado por dos personas distintas: corroborado (nivel 2)
        return [("reporte", None, "prueba-a"), ("reporte", None, "prueba-b")]
    return [("reporte" if rng.random() < 0.5 else "red_social", None, f"prueba-{rng.integers(1e9)}")]


def borrar(con) -> int:
    n = con.execute("DELETE FROM incidentes WHERE titulo LIKE '[PRUEBA]%%'").rowcount
    con.commit()
    return n
