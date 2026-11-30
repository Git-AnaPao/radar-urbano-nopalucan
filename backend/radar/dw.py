"""
Data Warehouse en la nube (AWS S3) con respaldo local para desarrollo.

Estructura (zonas del lago de datos, particionadas por fecha de carga):

  crudo/<fuente>/fecha=AAAA-MM-DD/<hora>_<nombre>.<ext>   datos tal como llegaron (OSM, RSS, CSV oficiales)
  procesado/<conjunto>/fecha=AAAA-MM-DD/<conjunto>.parquet  tablas limpias y conjuntos de entrenamiento
  procesado/<conjunto>/actual.parquet                       última versión
  modelos/<nombre>/<versión>.joblib  y  actual.joblib       modelos serializados + ficha .json

Cada archivo se registra en la tabla `catalogo_dw` (capa, conjunto, ruta, filas, columnas,
tamaño y huella SHA-256), que funciona como catálogo de metadatos.

Configuración: RADAR_DW_BACKEND = local | s3 | ninguno, RADAR_S3_BUCKET, RADAR_S3_PREFIJO,
RADAR_AWS_REGION. En EC2 las credenciales salen del rol IAM de la instancia (no se escriben claves).
"""
import hashlib
import io
import json
import logging
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import joblib
import pandas as pd

from .config import ajustes

log = logging.getLogger("radar.dw")


class AlmacenLocal:
    nombre = "local"

    def __init__(self, raiz: str):
        self.raiz = Path(raiz).resolve()

    def ubicacion(self, clave: str) -> str:
        return str(self.raiz / clave)

    def poner(self, clave: str, datos: bytes, tipo: str) -> None:
        ruta = self.raiz / clave
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_bytes(datos)

    def leer(self, clave: str) -> bytes | None:
        ruta = self.raiz / clave
        return ruta.read_bytes() if ruta.exists() else None

    def listar(self, prefijo: str) -> list[str]:
        base = self.raiz / prefijo
        if not base.exists():
            return []
        return sorted(str(p.relative_to(self.raiz)).replace("\\", "/") for p in base.rglob("*") if p.is_file())


class AlmacenS3:
    nombre = "s3"

    def __init__(self, bucket: str, prefijo: str, region: str):
        import boto3
        self.bucket, self.prefijo = bucket, prefijo.strip("/")
        self.cliente = boto3.client("s3", region_name=region)

    def _k(self, clave: str) -> str:
        return f"{self.prefijo}/{clave}" if self.prefijo else clave

    def ubicacion(self, clave: str) -> str:
        return f"s3://{self.bucket}/{self._k(clave)}"

    def poner(self, clave: str, datos: bytes, tipo: str) -> None:
        self.cliente.put_object(Bucket=self.bucket, Key=self._k(clave), Body=datos, ContentType=tipo,
                                ServerSideEncryption="AES256")

    def leer(self, clave: str) -> bytes | None:
        try:
            return self.cliente.get_object(Bucket=self.bucket, Key=self._k(clave))["Body"].read()
        except self.cliente.exceptions.NoSuchKey:
            return None

    def listar(self, prefijo: str) -> list[str]:
        claves, pag = [], self.cliente.get_paginator("list_objects_v2")
        for p in pag.paginate(Bucket=self.bucket, Prefix=self._k(prefijo)):
            claves += [o["Key"][len(self.prefijo) + 1:] if self.prefijo else o["Key"] for o in p.get("Contents", [])]
        return sorted(claves)


@lru_cache
def almacen():
    a = ajustes()
    if a.dw_backend == "s3":
        if not a.s3_bucket:
            raise RuntimeError("RADAR_DW_BACKEND=s3 requiere RADAR_S3_BUCKET.")
        return AlmacenS3(a.s3_bucket, a.s3_prefijo, a.aws_region)
    if a.dw_backend == "local":
        return AlmacenLocal(a.dw_carpeta)
    return None


def _ahora():
    return datetime.now(timezone.utc)


def _registrar(capa, conjunto, clave, formato, datos: bytes, filas=None, columnas=None):
    from . import db
    from .models import ArchivoDW
    try:
        with db.sesion() as s:
            s.add(ArchivoDW(capa=capa, conjunto=conjunto, ruta=almacen().ubicacion(clave), formato=formato,
                            filas=filas, bytes=len(datos), sha256=hashlib.sha256(datos).hexdigest(),
                            columnas=columnas))
    except Exception as exc:  # el catálogo no debe detener la carga
        log.warning("No se pudo registrar %s en el catálogo: %s", clave, exc)


def _guardar(capa, conjunto, clave, datos: bytes, tipo, formato, filas=None, columnas=None) -> str | None:
    al = almacen()
    if al is None:
        return None
    try:
        al.poner(clave, datos, tipo)
    except Exception as exc:
        log.error("Data Warehouse (%s): no se pudo guardar %s: %s", al.nombre, clave, exc)
        return None
    _registrar(capa, conjunto, clave, formato, datos, filas, columnas)
    return al.ubicacion(clave)


def guardar_crudo(fuente: str, nombre: str, contenido, extension: str = "json") -> str | None:
    """Guarda datos de origen sin modificar. `contenido`: bytes, str o algo serializable a JSON."""
    t = _ahora()
    if isinstance(contenido, bytes):
        datos = contenido
    elif isinstance(contenido, str):
        datos = contenido.encode("utf-8")
    else:
        datos = json.dumps(contenido, ensure_ascii=False, default=str).encode("utf-8")
    clave = f"crudo/{fuente}/fecha={t:%Y-%m-%d}/{t:%H%M%S}_{nombre}.{extension}"
    tipo = {"json": "application/json", "csv": "text/csv"}.get(extension, "application/octet-stream")
    return _guardar("crudo", fuente, clave, datos, tipo, extension)


def guardar_tabla(conjunto: str, df: pd.DataFrame) -> str | None:
    """Guarda una tabla procesada en Parquet (versión fechada + `actual.parquet`)."""
    if almacen() is None:
        return None
    t = _ahora()
    buf = io.BytesIO()
    df.to_parquet(buf, index=False)
    datos = buf.getvalue()
    columnas = [{"nombre": c, "tipo": str(df[c].dtype)} for c in df.columns]
    ruta = _guardar("procesado", conjunto, f"procesado/{conjunto}/fecha={t:%Y-%m-%d}/{conjunto}.parquet", datos,
                    "application/vnd.apache.parquet", "parquet", len(df), columnas)
    if ruta:
        almacen().poner(f"procesado/{conjunto}/actual.parquet", datos, "application/vnd.apache.parquet")
    return ruta


def guardar_documento(conjunto: str, contenido, extension: str = "json") -> str | None:
    """Resultado procesado que no es tabla (p. ej. GeoJSON de puntos negros)."""
    if almacen() is None:
        return None
    t = _ahora()
    datos = json.dumps(contenido, ensure_ascii=False, default=str).encode("utf-8")
    tipo = "application/geo+json" if extension == "geojson" else "application/json"
    ruta = _guardar("procesado", conjunto, f"procesado/{conjunto}/fecha={t:%Y-%m-%d}/{conjunto}.{extension}", datos,
                    tipo, extension)
    if ruta:
        almacen().poner(f"procesado/{conjunto}/actual.{extension}", datos, tipo)
    return ruta


def leer_tabla(conjunto: str) -> pd.DataFrame | None:
    al = almacen()
    datos = al.leer(f"procesado/{conjunto}/actual.parquet") if al else None
    return pd.read_parquet(io.BytesIO(datos)) if datos else None


def guardar_modelo(nombre: str, objeto, ficha: dict) -> tuple[str | None, str]:
    """Serializa con joblib. Devuelve (ubicación, versión)."""
    version = _ahora().strftime("%Y%m%dT%H%M%SZ")
    if almacen() is None:
        return None, version
    buf = io.BytesIO()
    joblib.dump(objeto, buf, compress=3)
    datos = buf.getvalue()
    ruta = _guardar("modelos", nombre, f"modelos/{nombre}/{version}.joblib", datos, "application/octet-stream", "joblib")
    if ruta:
        al = almacen()
        al.poner(f"modelos/{nombre}/actual.joblib", datos, "application/octet-stream")
        ficha = {"nombre": nombre, "version": version, "ruta": ruta, **ficha}
        al.poner(f"modelos/{nombre}/{version}.json", json.dumps(ficha, ensure_ascii=False, default=str,
                                                               indent=2).encode(), "application/json")
    return ruta, version


def cargar_modelo(nombre: str):
    al = almacen()
    datos = al.leer(f"modelos/{nombre}/actual.joblib") if al else None
    return joblib.load(io.BytesIO(datos)) if datos else None
