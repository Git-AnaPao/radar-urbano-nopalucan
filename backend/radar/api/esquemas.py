"""Esquemas Pydantic de entrada y salida de la API (validación y documentación OpenAPI)."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

TipoReporte = Literal["choque", "bache_peligroso", "falta_senalizacion", "via_obstruida", "asalto_reciente",
                      "robo_vehiculo", "persona_sospechosa", "falta_iluminacion"]


class ReporteEntrada(BaseModel):
    tipo: TipoReporte
    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)
    descripcion: str = Field("", max_length=500)


class ReporteSalida(BaseModel):
    id: int
    estado: Literal["pendiente", "publicado", "rechazado"]
    nivel_confianza: int = Field(..., ge=1, le=3)
    n_fuentes: int
    resultado: Literal["nuevo", "corroborado", "repetido"]
    mensaje: str


class RutaEntrada(BaseModel):
    puntos: list[tuple[float, float]] = Field(..., min_length=2, max_length=50, description="[(lat, lon), ...]")
    dia: int | None = Field(None, ge=0, le=6)
    hora: int | None = Field(None, ge=0, le=23)


class DetalleRiesgo(BaseModel):
    vial: int
    delito: int


class PrediccionPunto(BaseModel):
    h3: str
    dia: int
    hora: int
    score: int = Field(..., ge=0, le=100)
    nivel: str
    detalle: DetalleRiesgo
    riesgo_por_hora: list[int] = Field(..., min_length=24, max_length=24)
    en_cuadricula: bool
    contexto: dict | None
    puntos_negros_cercanos: list[dict]
    alertas_recientes_500m: list[dict]
    incidentes_registrados_zona: dict[str, int]
    inferencia: Literal["modelo_serializado", "tabla_precalculada"]
    versiones_modelo: dict[str, str | None]
    aviso: str


class FuenteSalida(BaseModel):
    tipo_fuente: str
    nombre: str | None
    url: str | None
    publicado_en: datetime | None


class IncidenteModeracion(BaseModel):
    id: int
    categoria: str
    tipo: str
    titulo: str | None
    descripcion: str | None
    estado: str
    nivel_confianza: int
    n_fuentes: int
    verificado: bool
    ocurrido_en: datetime
    lat: float | None
    lon: float | None
    fuentes: list[FuenteSalida]


class CapturaEntrada(BaseModel):
    """Publicación de redes sociales (p. ej. Facebook) pegada por una persona del equipo."""
    texto: str = Field(..., min_length=10, max_length=5000, description="Texto de la publicación")
    url: str | None = Field(None, max_length=1000, description="Enlace a la publicación")
    nombre_fuente: str = Field(..., min_length=2, max_length=200, description="Página o perfil que la publicó")
    red: Literal["Facebook", "X", "Instagram", "TikTok", "WhatsApp", "Otra"] = "Facebook"
    publicado_en: datetime | None = Field(None, description="Fecha y hora de la publicación")
    # Correcciones manuales (si el sistema no detecta bien la categoría, el tipo o el lugar)
    categoria: Literal["vial", "delito"] | None = None
    tipo: str | None = Field(None, max_length=60)
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    hora: int | None = Field(None, ge=0, le=23)
    confirmar: bool = Field(False, description="false = solo vista previa; true = registrar")
