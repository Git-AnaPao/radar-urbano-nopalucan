"""
Acceso a PostgreSQL + PostGIS mediante SQLAlchemy.

* `sesion()`   Session del ORM: altas, cambios y consultas de entidades (incidentes, fuentes,
               reportes, entrenamientos, métricas, catálogo del Data Warehouse).
* `conexion()` Conexión del mismo pool de SQLAlchemy para consultas espaciales y cargas
               masivas (COPY), donde el SQL de PostGIS es más claro y rápido que el ORM.
"""
import json
from contextlib import contextmanager
from pathlib import Path

from psycopg.rows import dict_row, tuple_row
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.schema import CreateIndex, CreateTable

from .config import ajustes
from .models import Base

_engine: Engine | None = None
_fabrica: sessionmaker | None = None


def engine() -> Engine:
    global _engine, _fabrica
    if _engine is None:
        _engine = create_engine(ajustes().sqlalchemy_url, pool_size=5, max_overflow=5, pool_pre_ping=True)
        _fabrica = sessionmaker(_engine, expire_on_commit=False)
    return _engine


@contextmanager
def sesion() -> Session:
    """Session del ORM; confirma al salir sin error y deshace si hay excepción."""
    engine()
    s = _fabrica()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


@contextmanager
def conexion():
    """Conexión psycopg (filas como dict) tomada del pool de SQLAlchemy."""
    crudo = engine().raw_connection()
    pg = crudo.driver_connection
    pg.row_factory = dict_row
    try:
        yield pg
        crudo.commit()
    except Exception:
        crudo.rollback()
        raise
    finally:
        pg.row_factory = tuple_row
        crudo.close()


def cerrar():
    global _engine, _fabrica
    if _engine is not None:
        _engine.dispose()
        _engine, _fabrica = None, None


def init_db():
    with engine().begin() as c:
        c.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
    Base.metadata.create_all(engine())
    _migrar()


def _migrar():
    """Versiones previas tenían datos sintéticos de demostración (columna es_demo): se eliminan."""
    with engine().begin() as c:
        for tabla in ("incidentes", "puntos_negros"):
            existe = c.execute(text(
                "SELECT 1 FROM information_schema.columns WHERE table_name = :t AND column_name = 'es_demo'"),
                {"t": tabla}).first()
            if existe:
                c.execute(text(f"DELETE FROM {tabla} WHERE es_demo"))
                c.execute(text(f"ALTER TABLE {tabla} DROP COLUMN es_demo"))
                if tabla == "incidentes":
                    # Si la cuadrícula era la aproximada de demostración, se descarta para bajar la real
                    geo = c.execute(text("SELECT valor->>'origen' FROM metadatos WHERE clave = 'geografia'")).scalar()
                    if geo == "demo":
                        c.execute(text("DELETE FROM celdas"))
                        c.execute(text("DELETE FROM lugares WHERE origen = 'semilla'"))
                        c.execute(text("DELETE FROM metadatos WHERE clave = 'geografia'"))
                    # Los modelos entrenados con datos sintéticos dejan de ser válidos
                    c.execute(text("DELETE FROM riesgo_celda"))
                    c.execute(text("DELETE FROM puntos_negros"))
                    c.execute(text("UPDATE entrenamientos SET activo = false"))


def ddl() -> str:
    """Esquema SQL generado desde los modelos (para documentación)."""
    e = engine()
    partes = ["CREATE EXTENSION IF NOT EXISTS postgis;"]
    for t in Base.metadata.sorted_tables:
        partes.append(str(CreateTable(t).compile(e)).strip() + ";")
        for i in t.indexes:
            partes.append(str(CreateIndex(i).compile(e)).strip() + ";")
    return "\n\n".join(partes) + "\n"


def guardar_meta(con, clave: str, valor) -> None:
    con.execute(
        """INSERT INTO metadatos (clave, valor) VALUES (%s, %s)
           ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor, actualizado_en = now()""",
        (clave, json.dumps(valor, default=str)),
    )


def leer_meta(con, clave: str, defecto=None):
    fila = con.execute("SELECT valor FROM metadatos WHERE clave = %s", (clave,)).fetchone()
    return fila["valor"] if fila else defecto
