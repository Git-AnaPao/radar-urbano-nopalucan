"""Las pruebas de integración necesitan PostgreSQL + PostGIS (RADAR_DATABASE_URL)."""
import os
import tempfile

import pytest

os.environ.setdefault("RADAR_DW_BACKEND", "local")
os.environ.setdefault("RADAR_DW_CARPETA", tempfile.mkdtemp(prefix="radar-dw-"))
os.environ.setdefault("RADAR_BUSQUEDA_ITERACIONES", "3")

from radar import db  # noqa: E402


@pytest.fixture(scope="session")
def bd():
    try:
        db.init_db()
    except Exception as exc:  # sin base de datos: se omiten las pruebas de integración
        pytest.skip(f"Sin base de datos PostGIS: {exc}")
    from radar.ml import puntos_negros, riesgo

    import datos_sinteticos as demo
    with db.conexion() as con:
        if con.execute("SELECT count(*) AS n FROM celdas").fetchone()["n"] == 0:
            demo.geografia_prueba(con)
            con.commit()
        demo.generar_incidentes(con)   # siempre nuevos: las alertas dependen de la fecha actual
    # Se reentrena siempre para que el modelo serializado exista en el Data Warehouse temporal
    with db.conexion() as con:
        puntos_negros.recalcular(con)
    with db.conexion() as con:
        riesgo.entrenar(con)
    yield
    db.cerrar()
