"""Entrenamiento con casos de todo Puebla: carga, celdas estatales, noticias y predicción en Nopalucan."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from radar import db
from radar.etl import estado, noticias_estado

CENTRO = (19.045, -98.205)     # ciudad de Puebla


def test_candidatos_y_ventanas():
    c = noticias_estado.candidatos("Balean a hombre sobre la calle 5 de Mayo de la colonia Centro en Tehuacán")
    assert ("calle", "calle 5 de Mayo", 0.6) in c and ("colonia", "Centro", 0.55) in c
    assert noticias_estado.candidatos("Asaltan a joven en la colonia San Manuel de Puebla")[0][1] == "San Manuel"
    assert not noticias_estado._es_hecho("Vinculan a proceso a ladrón de autos en Puebla")
    assert not noticias_estado._es_hecho("Asaltan a transeúnte en Apizaco, Tlaxcala")
    v = noticias_estado.ventanas(3, date(2026, 11, 24))
    assert v[0] == (date(2026, 11, 1), date(2026, 11, 25)) and v[2] == (date(2026, 9, 1), date(2026, 10, 1))


def test_ubicar_prefiere_lo_mas_preciso(monkeypatch):
    def falso(_con, q):
        if q.startswith("calle 5 de Mayo, Centro"):
            return {"lat": "18.46", "lon": "-97.39", "addresstype": "road", "display_name": "5 de Mayo",
                    "address": {"state": "Puebla", "city": "Tehuacán"}}
        if q.startswith("Tehuacán"):
            return {"lat": "18.46", "lon": "-97.39", "addresstype": "city", "address": {"state": "Puebla"}}
        return None
    monkeypatch.setattr(noticias_estado, "_nominatim", falso)
    u = noticias_estado.ubicar(None, "Balean a hombre en la calle 5 de Mayo de la colonia Centro en Tehuacán")
    assert u["confianza"] == 0.6 and u["municipio"] == "Tehuacán"
    # Solo el municipio: no es suficiente para ubicar el hecho
    assert noticias_estado.ubicar(None, "Asaltan tienda en Tehuacán") is None


def _overpass_ciudad(lat0, lon0, n=14, paso=0.004):
    """Retícula de calles con una carretera: suficiente para calcular atributos por celda."""
    nodos, vias, k = [], [], 1

    def nodo(lat, lon, tags=None):
        nonlocal k
        nodos.append({"type": "node", "id": k, "lat": lat, "lon": lon, **({"tags": tags} if tags else {})})
        k += 1
        return k - 1
    for i in range(n):
        for eje in ("h", "v"):
            ids = [nodo(lat0 + (i if eje == "h" else j) * paso - n * paso / 2,
                        lon0 + (j if eje == "h" else i) * paso - n * paso / 2) for j in range(n)]
            vias.append({"type": "way", "id": 10_000 + len(vias), "nodes": ids,
                         "tags": {"highway": "trunk" if (eje == "h" and i == n // 2) else "residential"}})
    for i in range(0, n, 3):
        nodo(lat0 + i * paso - n * paso / 2, lon0, {"highway": "street_lamp"})
    return {"elements": nodos + vias}


def test_entrena_con_estado_y_predice_solo_nopalucan(bd, monkeypatch, tmp_path):
    from radar.etl import oficiales, osm
    from radar.ml import riesgo
    tz = ZoneInfo("America/Mexico_City")
    rng = np.random.default_rng(5)
    hoy = datetime.now(tz)
    with db.conexion() as con:
        con.execute("DELETE FROM incidentes_estado")
        con.execute("DELETE FROM celdas_estado")
        con.commit()

        # 1. ATUS georreferenciado: los puntos de Puebla capital van al almacén estatal
        filas = []
        for i in range(400):
            cerca = i % 4 != 0
            lat = CENTRO[0] + (rng.normal(0, 0.004) if cerca else rng.uniform(-0.025, 0.025))
            lon = CENTRO[1] + (rng.normal(0, 0.004) if cerca else rng.uniform(-0.025, 0.025))
            f = hoy - timedelta(days=int(rng.integers(1, 600)))
            filas.append({"ID": i, "CVE_ENT": 21, "CVE_MUN": 114, "ANIO": f.year, "MES": f.month, "DIA": f.day,
                          "HORA": int(rng.choice([8, 14, 19, 20, 21])), "DIASEMANA": 1 + f.weekday(), "TIPACCID": 1,
                          "LATITUD": lat, "LONGITUD": lon})
        ruta = tmp_path / "BASE_MUNICIPAL_ACCIDENTES_GEORREFERENCIADOS_PRUEBA.csv"
        pd.DataFrame(filas).to_csv(ruta, index=False)
        r = oficiales.cargar_atus_archivo(con, str(ruta))
        assert r["casos_estatales_para_entrenar"]["nuevos"] == 400
        assert oficiales.cargar_atus_archivo(con, str(ruta))["casos_estatales_para_entrenar"]["nuevos"] == 0

        # 2. Delitos de otros municipios (como los de noticias o de un CSV de transparencia)
        delitos = []
        for i in range(250):
            f = hoy - timedelta(days=int(rng.integers(1, 600)), hours=int(rng.integers(0, 24)))
            delitos.append({"categoria": "delito", "tipo": "asalto_transeunte", "ocurrido_en": f,
                            "hora_conocida": True, "lat": CENTRO[0] + rng.normal(0, 0.006),
                            "lon": CENTRO[1] + rng.normal(0, 0.006), "municipio": "Puebla", "confianza_geo": 0.55,
                            "nivel_confianza": 2, "tipo_fuente": "medio", "huella": f"prueba-delito-{i}"})
        delitos.append(dict(delitos[0], huella="fuera", lat=25.6, lon=-100.3))   # Monterrey: se descarta
        g = estado.guardar_incidentes(con, delitos)
        assert g["nuevos"] == 250 and g["descartados"] == 1

        # 3. Celdas estatales con atributos de OSM (Overpass simulado)
        necesarias, info = estado.celdas_necesarias(con)
        propias = {f["h3"] for f in con.execute("SELECT h3 FROM celdas").fetchall()}
        assert necesarias and not (necesarias & propias) and info["casos"] == 650
        def overpass_lento(bbox):
            # Como Overpass con la capital: las cajas grandes no responden, las chicas sí
            if bbox[2] - bbox[0] > 0.03 or bbox[3] - bbox[1] > 0.03:
                raise RuntimeError("Read timed out")
            return _overpass_ciudad(*CENTRO)
        monkeypatch.setattr(osm, "descargar_red", overpass_lento)
        monkeypatch.setattr(estado.time, "sleep", lambda s: None)
        d = estado.descargar_celdas(con, aviso=lambda *_: None)
        assert d["grupos_fallidos"] == 0 and d["celdas_nuevas"] == len(necesarias)
        assert estado.descargar_celdas(con, aviso=lambda *_: None)["celdas_nuevas"] == 0   # se reanuda
        tipos = {f["tipo_vialidad"] for f in con.execute("SELECT DISTINCT tipo_vialidad FROM celdas_estado")}
        assert "carretera" in tipos and "calle" in tipos
        res = estado.resumen(con)
        assert {f["categoria"] for f in res["para_modelos"]} == {"vial", "delito"}

    # 4. Entrenamiento: aprende con el estado, el índice y el predictor quedan solo en Nopalucan
    with db.conexion() as con:
        infos = {i["categoria"]: i for i in riesgo.entrenar(con)}
        en_tabla = {f["h3"] for f in con.execute("SELECT DISTINCT h3 FROM riesgo_celda").fetchall()}
        propias = {f["h3"] for f in con.execute("SELECT h3 FROM celdas").fetchall()}
        calidad = db.leer_meta(con, "calidad_datos")
    for cat in ("vial", "delito"):
        assert infos[cat]["n_estado"] > 0 and infos[cat]["n_nopalucan"] > 0
        assert "otros municipios de Puebla" in infos[cat]["notas"]
    assert en_tabla and en_tabla <= propias
    assert calidad["estado"]["usado"] and calidad["estado"]["incidentes"] == 650
    p = riesgo.predictor("delito")
    assert set(p.h3) <= propias and len(p.h3) == len(p.esp)

    # 5. Exportar para revisión y descartar
    archivo = tmp_path / "revision.csv"
    with db.conexion() as con:
        assert estado.exportar(con, str(archivo), "delito") == 250
        ids = [int(x) for x in pd.read_csv(archivo)["id"][:3]]
        assert estado.descartar(con, ids) == 3

    # 6. Noticias estatales: clasifica, ubica y junta la misma nota de varios medios
    def ubicar_falso(_con, texto):
        return {"lat": 19.03, "lon": -98.19, "confianza": 0.55, "texto": "San Manuel", "municipio": "Puebla"} \
            if "San Manuel" in texto else None
    monkeypatch.setattr(noticias_estado, "ubicar", ubicar_falso)
    ahora = datetime.now(timezone.utc)
    notas = [
        {"titulo": "Asaltan a estudiante en la colonia San Manuel - Medio A", "resumen": "", "url": "a", "fecha": ahora},
        {"titulo": "Roban celular a joven en la colonia San Manuel - Medio B", "resumen": "", "url": "b", "fecha": ahora},
        {"titulo": "Detienen a ladrón en la colonia San Manuel - Medio C", "resumen": "", "url": "c", "fecha": ahora},
        {"titulo": "Asaltan tienda en Tehuacán - Medio D", "resumen": "", "url": "d", "fecha": ahora},
        {"titulo": "Inauguran parque en la colonia San Manuel - Medio E", "resumen": "", "url": "e", "fecha": ahora},
    ]
    with db.conexion() as con:
        r = noticias_estado.procesar(con, notas, aviso=lambda *_: None)
        assert r["nuevos"] == 1 and r["mismo_hecho"] == 1 and r["no_es_hecho"] == 1 and r["sin_ubicacion"] == 1
        assert noticias_estado.procesar(con, notas, aviso=lambda *_: None)["nuevos"] == 0

    # Limpieza: el resto de las pruebas usan solo Nopalucan
    with db.conexion() as con:
        con.execute("DELETE FROM incidentes_estado")
        con.execute("DELETE FROM celdas_estado")
        con.commit()
        riesgo.entrenar(con)
