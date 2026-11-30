from datetime import datetime, timezone

from fastapi.testclient import TestClient

from radar import db
from radar.api.main import app
from radar.etl import noticias

cliente = TestClient(app)


def test_estado_y_capas(bd):
    e = cliente.get("/api/estado").json()
    assert e["incidentes"]["total"] > 0 and len(e["modelos"]) == 2
    assert e["incidentes"]["nivel_1"] > 0 and e["incidentes"]["nivel_3"] > 0
    z = cliente.get("/api/zonas-riesgo", params={"dia": 4, "hora": 21}).json()
    assert z["type"] == "FeatureCollection" and z["features"]
    assert all(0 < f["properties"]["score"] <= 100 for f in z["features"])
    assert cliente.get("/api/puntos-negros").json()["features"]
    alertas = cliente.get("/api/alertas", params={"horas": 72}).json()["features"]
    assert alertas and all("nivel_confianza" in a["properties"] and a["properties"]["fuentes"] for a in alertas)
    solo3 = cliente.get("/api/alertas", params={"horas": 72, "niveles": "3"}).json()["features"]
    assert solo3 and all(a["properties"]["nivel_confianza"] == 3 for a in solo3)
    assert cliente.get("/api/alertas", params={"niveles": "7"}).status_code == 422


def test_riesgo_cambia_con_la_hora(bd):
    def total(hora):
        fs = cliente.get("/api/zonas-riesgo", params={"dia": 4, "hora": hora, "min_score": 1}).json()["features"]
        return sum(f["properties"]["score"] for f in fs)
    assert total(20) != total(3)


def test_consulta_punto_y_ruta(bd):
    r = cliente.get("/api/predecir-punto", params={"lat": 19.2225, "lon": -97.8215, "hora": 21, "dia": 4}).json()
    assert 0 <= r["score"] <= 100 and len(r["riesgo_por_hora"]) == 24
    assert r["inferencia"] == "modelo_serializado" and r["versiones_modelo"]["vial"]
    assert cliente.get("/api/predecir-punto", params={"lat": 20.5, "lon": -99.0}).status_code == 422
    ruta = cliente.post("/api/predecir-ruta", json={"puntos": [[19.2225, -97.8215], [19.2466, -97.7965]], "hora": 21})
    assert ruta.status_code == 200 and ruta.json()["celdas_recorridas"] > 5


def test_inferencia_en_linea_coincide_con_tabla(bd):
    """El modelo serializado que carga la API reproduce la tabla calculada por lotes."""
    from radar.ml import riesgo
    pred = riesgo.predictor("vial")
    with db.conexion() as con:
        fila = con.execute("SELECT h3, dia_semana, hora, score FROM riesgo_celda WHERE categoria = 'vial' "
                           "ORDER BY score DESC LIMIT 1").fetchone()
    assert pred.curva(fila["h3"], fila["dia_semana"])[fila["hora"]] == fila["score"]


def test_reportes_y_corroboracion(bd):
    lat, lon = 19.2001, -97.8003
    datos = {"tipo": "bache_peligroso", "lat": lat, "lon": lon, "descripcion": "prueba"}
    r1 = cliente.post("/api/reportes", json=datos, headers={"x-forwarded-for": "10.9.9.1"})
    assert r1.status_code == 201 and r1.json()["nivel_confianza"] == 3 and r1.json()["resultado"] == "nuevo"
    # La misma persona otra vez: no cuenta como fuente independiente
    r2 = cliente.post("/api/reportes", json=datos, headers={"x-forwarded-for": "10.9.9.1"})
    assert r2.json()["resultado"] == "repetido" and r2.json()["nivel_confianza"] == 3
    # Otra persona a ~20 m: corrobora y sube a nivel 2
    r3 = cliente.post("/api/reportes", json={**datos, "lat": lat + 0.0002},
                      headers={"x-forwarded-for": "10.9.9.2"})
    assert r3.json()["resultado"] == "corroborado" and r3.json()["nivel_confianza"] == 2
    assert r3.json()["id"] == r1.json()["id"]
    assert cliente.post("/api/reportes", json={**datos, "tipo": "inventado"}).status_code == 422
    assert cliente.post("/api/reportes", json={**datos, "lat": 25.0, "lon": -100.0}).status_code == 422
    assert cliente.get("/api/admin/incidentes").status_code == 401
    with db.conexion() as con:
        emisores = con.execute("SELECT emisor FROM fuentes_incidente WHERE incidente_id = %s",
                               (r1.json()["id"],)).fetchall()
        assert all(e["emisor"] and "10.9.9" not in e["emisor"] for e in emisores)   # nunca la IP
        con.execute("DELETE FROM incidentes WHERE id = %s", (r1.json()["id"],))


def test_moderador_verifica_nivel_1(bd, monkeypatch):
    from radar.config import ajustes
    monkeypatch.setattr(ajustes(), "admin_token", "token-de-prueba")
    r = cliente.post("/api/reportes", json={"tipo": "via_obstruida", "lat": 19.2101, "lon": -97.8103},
                     headers={"x-forwarded-for": "10.9.9.3"}).json()
    h = {"x-admin-token": "token-de-prueba"}
    assert any(i["id"] == r["id"] for i in cliente.get("/api/admin/incidentes", params={"estado": "publicado"}, headers=h).json())
    v = cliente.post(f"/api/admin/incidentes/{r['id']}/verificar", headers=h).json()
    assert v["nivel_confianza"] == 1
    with db.conexion() as con:
        con.execute("DELETE FROM incidentes WHERE id = %s", (r["id"],))


def test_panel_y_reporte(bd):
    p = cliente.get("/api/panel").json()
    assert p["narrativa"] and p["zonas_criticas"]["vial"] and p["indicadores_seaes"] and p["auditoria"]
    nombres = {m["modelo"] for m in p["modelos"]}
    assert {"riesgo-vial", "riesgo-delito", "hdbscan-vial", "hdbscan-delito"} <= nombres
    m = next(m for m in p["modelos"] if m["modelo"] == "riesgo-vial")
    assert m["elegida"] and m["validacion_cruzada"] and m["variantes"]
    from radar import analitica
    assert "## Indicadores SEAES" in analitica.reporte_markdown()


def test_noticias_clasifica_ubica_y_no_duplica(bd):
    ahora = datetime.now(timezone.utc)
    notas = [
        {"titulo": "Volcadura de tráiler en la carretera Amozoc-Oriental a la altura de Ixtiyucan - Diario Prueba",
         "resumen": "El accidente ocurrió alrededor de las 6:30 horas.", "url": "https://ejemplo.test/1", "fecha": ahora},
        {"titulo": "Vuelca tráiler en la Amozoc-Oriental, cerca de Santa María Ixtiyucan - Otro Medio",
         "resumen": "", "url": "https://ejemplo.test/2", "fecha": ahora},
        {"titulo": "Feria patronal de Nopalucan espera miles de visitantes - Diario Prueba", "resumen": "",
         "url": "https://ejemplo.test/3", "fecha": ahora},
        {"titulo": "Choque en Tehuacán deja dos heridos - Diario Prueba", "resumen": "", "url": "https://ejemplo.test/4",
         "fecha": ahora},
    ]
    with db.conexion() as con:
        con.execute("DELETE FROM incidentes WHERE url LIKE 'https://ejemplo.test/%'")
        r = noticias.procesar(con, notas)
        # Dos medios publican el mismo hecho: un incidente con dos fuentes
        assert r["relevantes"] == 2 and r["insertadas"] == 1 and r["corroboradas"] == 1
        fila = con.execute("""SELECT categoria, tipo, hora_conocida, confianza_geo, h3, nivel_confianza, n_fuentes
                              FROM incidentes WHERE url = 'https://ejemplo.test/1'""").fetchone()
        assert fila["categoria"] == "vial" and fila["tipo"] == "volcadura" and fila["hora_conocida"] and fila["h3"]
        assert fila["nivel_confianza"] == 2 and fila["n_fuentes"] == 2
        nombres = {f["nombre"] for f in con.execute("SELECT nombre FROM fuentes_incidente f JOIN incidentes i "
                                                   "ON i.id = f.incidente_id WHERE i.url = 'https://ejemplo.test/1'").fetchall()}
        assert nombres == {"Diario Prueba", "Otro Medio"}
        assert noticias.procesar(con, notas)["insertadas"] == 0
        con.execute("DELETE FROM incidentes WHERE url LIKE 'https://ejemplo.test/%'")


def test_sesnsp_solo_municipal(bd, tmp_path):
    import pandas as pd
    import pytest
    from radar.etl import oficiales
    meses = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre",
             "Noviembre", "Diciembre"]
    base = ["Año", "Clave_Ent", "Entidad", "Bien jurídico afectado", "Tipo de delito", "Subtipo de delito", "Modalidad"]
    # Municipal 2026: publicado hasta octubre (noviembre y diciembre vienen en 0 en todo el país)
    filas = [[2026, 21, "Puebla", cve, mun, "x", "Robo", "Robo de vehículo automotor", "Con violencia",
              *[2 if i < 10 else 0 for i in range(12)]] for cve, mun in ((21104, "Nopalucan"), (21114, "Puebla"))]
    pd.DataFrame(filas, columns=base[:3] + ["Cve. Municipio", "Municipio"] + base[3:] + meses).to_csv(
        tmp_path / "mun.csv", index=False, encoding="utf-8")
    pd.DataFrame([[2025, 21, "Puebla", "x", "Robo", "Robo de vehículo automotor", "C/v", *range(12)]],
                 columns=base + meses).to_csv(tmp_path / "est.csv", index=False, encoding="latin-1")
    with db.conexion() as con:
        r = oficiales.cargar_sesnsp(con, str(tmp_path / "mun.csv"))
        assert r["anios"] == [2026] and r["meses_publicados"] == 10 and r["delitos_nopalucan"] == 20
        with pytest.raises(oficiales.NoMunicipal):
            oficiales.cargar_sesnsp(con, str(tmp_path / "est.csv"))
        con.execute("DELETE FROM estadistica_mensual WHERE fuente = 'sesnsp'")


def test_atus_varios_anios_se_acumulan(bd, tmp_path):
    import pandas as pd
    from radar.etl import oficiales
    def archivo(anio, n_mun):
        filas = [{"ID_ENTIDAD": 21, "ID_MUNICIPIO": 104 if i < n_mun else 114, "ANIO": anio, "MES": 1 + i % 12,
                  "ID_HORA": 19 if i % 5 else 99, "DIASEMANA": "Viernes", "TIPACCID": "Colisión"} for i in range(50)]
        ruta = tmp_path / f"atus_anual_{anio}.csv"
        pd.DataFrame(filas).to_csv(ruta, index=False, encoding="latin-1")
        return str(ruta)
    with db.conexion() as con:
        con.execute("DELETE FROM metadatos WHERE clave = 'atus_conteos'")
        r1 = oficiales.cargar_atus_archivo(con, archivo(2023, 4))
        r2 = oficiales.cargar_atus_archivo(con, archivo(2024, 2))
        assert r1["accidentes_nopalucan"] == 4 and r2["anios"] == [2024]
        anual = {f["anio"]: f["n"] for f in con.execute(
            "SELECT anio, sum(total)::int AS n FROM estadistica_mensual WHERE fuente = 'atus' GROUP BY anio").fetchall()}
        assert anual == {2023: 4, 2024: 2}            # el segundo archivo no borró el primero
        assert set(db.leer_meta(con, "atus_conteos")) == {"2023", "2024"}
        fuente = con.execute("SELECT DISTINCT fuente FROM perfil_temporal WHERE categoria = 'vial'").fetchone()["fuente"]
        assert "2023" in fuente and "2024" in fuente
        try:
            oficiales.cargar_atus_archivo(con, str(tmp_path / "atus_anual_2023.csv").replace("atus_anual_2023", "no"))
        except FileNotFoundError:
            pass
        con.execute("DELETE FROM estadistica_mensual WHERE fuente = 'atus'")
        con.execute("DELETE FROM perfil_temporal")
        con.execute("DELETE FROM metadatos WHERE clave = 'atus_conteos'")


def test_captura_publicacion_facebook(bd, monkeypatch):
    from radar.config import ajustes
    monkeypatch.setattr(ajustes(), "admin_token", "token-de-prueba")
    h = {"x-admin-token": "token-de-prueba"}
    pub = {"texto": "Asaltan a mano armada a comerciante en Santa María Ixtiyucan alrededor de las 21:00 horas",
           "nombre_fuente": "Noticias Nopalucan", "url": "https://facebook.com/ejemplo/posts/1"}
    assert cliente.post("/api/admin/captura", json=pub).status_code == 401
    vista = cliente.post("/api/admin/captura", json=pub, headers=h).json()
    assert vista["registrado"] is False and vista["categoria"] == "delito" and vista["hora"] == 21
    assert vista["lat"] is not None and "Ixtiyucan" in vista["lugar_detectado"]
    r = cliente.post("/api/admin/captura", json={**pub, "confirmar": True}, headers=h).json()
    assert r["registrado"] and r["nivel_confianza"] == 3
    assert cliente.post("/api/admin/captura", json={**pub, "confirmar": True}, headers=h).status_code == 409
    # Sin lugar detectable: pide marcar el punto, y con coordenadas manuales sí registra
    sin_lugar = {"texto": "Reportan robo de motocicleta esta noche", "nombre_fuente": "Vecinos", "categoria": "delito"}
    assert cliente.post("/api/admin/captura", json={**sin_lugar, "confirmar": True}, headers=h).status_code == 422
    r2 = cliente.post("/api/admin/captura", json={**sin_lugar, "confirmar": True, "lat": 19.2229, "lon": -97.8211},
                      headers=h).json()
    assert r2["registrado"] and r2["tipo"] == "robo_motocicleta"
    with db.conexion() as con:
        fuente = con.execute("SELECT tipo_fuente, nombre FROM fuentes_incidente WHERE incidente_id = %s",
                             (r["id"],)).fetchone()
        assert fuente == {"tipo_fuente": "red_social", "nombre": "Facebook · Noticias Nopalucan"}
        con.execute("DELETE FROM incidentes WHERE id = ANY(%s)", ([r["id"], r2["id"]],))
