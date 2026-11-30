import numpy as np
from shapely.geometry import box

from radar.etl import cuadricula, osm
from radar.geo import densificar, haversine_m, normalizar
from radar.ml.puntos_negros import detectar
from radar.nlp import clasificador
from radar.nlp.geocodificador import Geocodificador, extraer_hora

LUGARES = [
    {"nombre": "Nopalucan", "alias": [], "tipo": "municipio", "lat": 19.22, "lon": -97.82},
    {"nombre": "Santa María Ixtiyucan", "alias": ["ixtiyucan"], "tipo": "localidad", "lat": 19.2466, "lon": -97.7965},
    {"nombre": "Nopalucan de la Granja", "alias": ["cabecera municipal"], "tipo": "localidad", "lat": 19.2225, "lon": -97.8215},
    {"nombre": "Calle 5 de Mayo", "alias": [], "tipo": "calle", "localidad": "Santa María Ixtiyucan", "lat": 19.2470, "lon": -97.7960},
    {"nombre": "Calle 5 de Mayo", "alias": [], "tipo": "calle", "localidad": "Nopalucan de la Granja", "lat": 19.2230, "lon": -97.8210},
    {"nombre": "Carretera Amozoc-Oriental", "alias": ["amozoc-oriental"], "tipo": "carretera", "lat": 19.21, "lon": -97.87},
    {"nombre": "Carretera Amozoc-Oriental", "alias": ["amozoc-oriental"], "tipo": "carretera", "lat": 19.2360, "lon": -97.7850},
]


def test_normalizar_y_distancia():
    assert normalizar("  Santa  María IXTIYUCÁN ") == "santa maria ixtiyucan"
    assert 1100 < haversine_m(19.22, -97.82, 19.23, -97.82) < 1125
    pts = densificar([(19.22, -97.82), (19.23, -97.82)], 100)
    assert 11 <= len(pts) <= 13


def test_clasificador_distingue_categorias():
    casos = {
        "Volcadura de tráiler en la carretera Amozoc-Oriental deja un lesionado": ("vial", "volcadura"),
        "Asaltan a mano armada a comerciante en Santa María Ixtiyucan": ("delito", None),
        "Atropellan a mujer en el centro de Nopalucan": ("vial", "atropellamiento"),
        "Nopalucan celebra su feria patronal con baile popular": ("irrelevante", None),
    }
    for texto, (categoria, tipo) in casos.items():
        r = clasificador.clasificar(texto)
        assert r["categoria"] == categoria, texto
        if tipo:
            assert r["tipo"] == tipo
    assert clasificador.evaluar() > 0.85


def test_geocodificador_reglas():
    g = Geocodificador(LUGARES)
    u = g.geocodificar("Choque en la calle 5 de Mayo de Santa María Ixtiyucan")
    assert u.confianza == 0.85 and abs(u.lat - 19.2470) < 1e-6
    u = g.geocodificar("Volcadura en la carretera Amozoc-Oriental a la altura de Ixtiyucán")
    assert u.confianza == 0.60 and abs(u.lon + 97.7850) < 1e-6      # tramo más cercano a la localidad
    u = g.geocodificar("Asalto en la cabecera municipal")
    assert u.confianza == 0.45
    assert g.geocodificar("Choque en la calle 5 de Mayo") is None  # ambigua: existe en dos localidades
    assert g.geocodificar("Accidente en Nopalucan") is None        # solo municipio: sin punto
    assert g.geocodificar("Accidente en Tehuacán") is None


def test_extraer_hora():
    assert extraer_hora("El choque ocurrió alrededor de las 21:30 horas") == 21
    assert extraer_hora("ocurrió a las 9 de la noche") == 21
    assert extraer_hora("Durante la madrugada de este lunes") == 3
    assert extraer_hora("Vecinos piden más patrullas") is None


def test_osm_interpretar_y_cuadricula():
    datos = {"elements": [
        {"type": "node", "id": 1, "lat": 19.220, "lon": -97.825},
        {"type": "node", "id": 2, "lat": 19.220, "lon": -97.815},
        {"type": "node", "id": 3, "lat": 19.225, "lon": -97.820},
        {"type": "node", "id": 4, "lat": 19.215, "lon": -97.820},
        {"type": "node", "id": 5, "lat": 19.220, "lon": -97.820},
        {"type": "node", "id": 6, "lat": 19.221, "lon": -97.820, "tags": {"place": "village", "name": "Pueblo Prueba"}},
        {"type": "node", "id": 7, "lat": 19.2205, "lon": -97.820, "tags": {"highway": "street_lamp"}},
        {"type": "way", "id": 10, "nodes": [1, 5, 2], "tags": {"highway": "primary", "ref": "MEX 129"}},
        {"type": "way", "id": 11, "nodes": [3, 5, 4], "tags": {"highway": "residential", "name": "Calle Reforma"}},
    ]}
    red = osm.interpretar(datos)
    assert len(red["vias"]) == 2 and red["cruces"] == [(19.220, -97.820)] and len(red["lamparas"]) == 1
    poligono = box(-97.83, 19.21, -97.81, 19.23)
    filas = cuadricula.construir(poligono, red["vias"], red["cruces"], red["ferro"], red["lamparas"], red["localidades"])
    tipos = {f["tipo_vialidad"] for f in filas}
    assert {"carretera", "calle", "sin_via"} <= tipos
    assert sum(f["n_cruces"] for f in filas) == 1
    assert min(f["dist_carretera_m"] for f in filas) < 200
    lugares = osm.construir_lugares(red, poligono)
    assert any(l["tipo"] == "carretera" and l["nombre"] == "Carretera Amozoc-Oriental" for l in lugares)
    assert any(l["tipo"] == "calle" and l["localidad"] == "Pueblo Prueba" for l in lugares)


def test_hdbscan_encuentra_focos():
    rng = np.random.default_rng(1)
    foco_a = rng.normal((19.22, -97.82), 0.0004, (30, 2))
    foco_b = rng.normal((19.25, -97.79), 0.0004, (30, 2))
    ruido = np.column_stack([rng.uniform(19.14, 19.28, 25), rng.uniform(-97.93, -97.75, 25)])
    etiquetas = detectar(np.vstack([foco_a, foco_b, ruido]), 8)
    assert len(set(etiquetas[:30]) - {-1}) >= 1 and len(set(etiquetas[30:60]) - {-1}) >= 1
    assert set(etiquetas[:30]) - {-1} != set(etiquetas[30:60]) - {-1}
    assert (etiquetas[60:] == -1).mean() >= 0.7


def test_niveles_de_confianza():
    from radar.confianza import calcular_nivel
    assert calcular_nivel([("reporte", None, "a")]) == 3
    assert calcular_nivel([("red_social", "Facebook", None)]) == 3
    assert calcular_nivel([("reporte", None, "a"), ("reporte", None, "a")]) == 3      # misma persona
    assert calcular_nivel([("reporte", None, "a"), ("reporte", None, "b")]) == 2      # dos personas
    assert calcular_nivel([("red_social", "Facebook", None), ("reporte", None, "b")]) == 2
    assert calcular_nivel([("medio", "Diario", None)]) == 2
    assert calcular_nivel([("oficial", "IMT", None)]) == 1
    assert calcular_nivel([("reporte", None, "a")], verificado=True) == 1


def test_limpieza_reporta_cada_regla():
    import pandas as pd
    from datetime import datetime, timedelta, timezone
    from radar.etl.limpieza import limpiar_incidentes
    ahora = datetime.now(timezone.utc)
    df = pd.DataFrame([
        {"h3": "a", "categoria": "vial", "tipo": "choque", "ocurrido_en": ahora - timedelta(days=3), "hora_conocida": True},
        {"h3": "a", "categoria": "vial", "tipo": "choque", "ocurrido_en": ahora - timedelta(days=3), "hora_conocida": True},
        {"h3": None, "categoria": "vial", "tipo": "choque", "ocurrido_en": ahora, "hora_conocida": None},
        {"h3": "zzz", "categoria": "vial", "tipo": "choque", "ocurrido_en": ahora, "hora_conocida": True},
        {"h3": "a", "categoria": "delito", "tipo": "asalto", "ocurrido_en": ahora + timedelta(days=5), "hora_conocida": True},
    ])
    limpio, rep = limpiar_incidentes(df, {"a"})
    assert len(limpio) == 1
    assert rep == {"filas_iniciales": 5, "nulos_ubicacion_o_fecha": 1, "atipicos_fuera_del_municipio": 1,
                   "atipicos_fecha_futura": 1, "duplicados": 1, "filas_finales": 1}


def test_metricas_hdbscan():
    from radar.ml.puntos_negros import barrido, evaluar
    rng = np.random.default_rng(3)
    focos = [rng.normal(c, 0.0004, (25, 2)) for c in ((19.22, -97.82), (19.25, -97.79), (19.17, -97.79))]
    pts = np.vstack(focos + [np.column_stack([rng.uniform(19.14, 19.28, 15), rng.uniform(-97.93, -97.75, 15)])])
    elegido, res = barrido(pts, [5, 8, 15], 8)
    assert elegido in res and res[elegido]["silueta"] > 0.5 and res[elegido]["grupos_compactos"] >= 2
    r = evaluar(pts, np.full(len(pts), -1))
    assert r["grupos"] == 0 and r["silueta"] is None


def test_data_warehouse_s3(monkeypatch):
    """Con moto se simula AWS S3: crudo, tabla Parquet y modelo joblib de ida y vuelta."""
    import boto3
    import pandas as pd
    from moto import mock_aws
    from radar import dw
    from radar.config import ajustes
    with mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="radar-prueba")
        monkeypatch.setattr(ajustes(), "dw_backend", "s3")
        monkeypatch.setattr(ajustes(), "s3_bucket", "radar-prueba")
        monkeypatch.setattr(dw, "_registrar", lambda *a, **k: None)   # sin base de datos en esta prueba
        dw.almacen.cache_clear()
        try:
            assert dw.guardar_crudo("noticias", "rss", [{"titulo": "x"}]).startswith("s3://radar-prueba/radar-urbano/crudo/")
            dw.guardar_tabla("prueba", pd.DataFrame({"a": [1, 2]}))
            assert dw.leer_tabla("prueba")["a"].tolist() == [1, 2]
            ruta, version = dw.guardar_modelo("modelo-prueba", {"pesos": [1, 2, 3]}, {"nota": "x"})
            assert ruta.endswith(f"{version}.joblib") and dw.cargar_modelo("modelo-prueba") == {"pesos": [1, 2, 3]}
            claves = dw.almacen().listar("modelos/modelo-prueba")
            assert any(c.endswith(".json") for c in claves) and any(c.endswith("actual.joblib") for c in claves)
        finally:
            dw.almacen.cache_clear()
