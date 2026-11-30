"""
Modelo relacional (SQLAlchemy 2 + GeoAlchemy2). Es la fuente de verdad del esquema:
`radar init-db` crea las tablas a partir de estas clases.

Niveles de confianza de un incidente (columna `nivel_confianza`):
  1  Oficial o verificado   fuente oficial, o confirmado por un moderador
  2  Medio o corroborado    publicado por un medio, o reportado por 2+ fuentes independientes
  3  Sin verificar          una sola publicación de redes sociales o un solo reporte ciudadano
"""
from datetime import datetime

from geoalchemy2 import Geometry
from sqlalchemy import (BigInteger, Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer,
                        SmallInteger, Text, func)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

CATEGORIAS = ("vial", "delito", "infraestructura")
TIPOS_FUENTE = ("oficial", "medio", "red_social", "reporte")
NIVELES = {1: "Oficial o verificado", 2: "Medio o varias fuentes", 3: "Sin verificar"}


class Base(DeclarativeBase):
    pass


class Celda(Base):
    """Hexágono H3 del municipio con atributos de infraestructura vial (OpenStreetMap)."""
    __tablename__ = "celdas"
    h3: Mapped[str] = mapped_column(Text, primary_key=True)
    geom = mapped_column(Geometry("POLYGON", 4326, spatial_index=True), nullable=False)
    centro = mapped_column(Geometry("POINT", 4326, spatial_index=False), nullable=False)
    tipo_vialidad: Mapped[str] = mapped_column(Text, default="sin_via", server_default="sin_via")
    dist_carretera_m: Mapped[float] = mapped_column(Float, default=99999, server_default="99999")
    long_vias_m: Mapped[float] = mapped_column(Float, default=0, server_default="0")
    n_cruces: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cruce_ferroviario: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    luminarias: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    localidad: Mapped[str | None] = mapped_column(Text)


class Lugar(Base):
    """Diccionario local para geocodificar textos (localidades, calles, carreteras, referencias)."""
    __tablename__ = "lugares"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    nombre: Mapped[str] = mapped_column(Text)
    alias: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")
    tipo: Mapped[str] = mapped_column(Text)
    localidad: Mapped[str | None] = mapped_column(Text)
    geom = mapped_column(Geometry("POINT", 4326, spatial_index=True), nullable=False)
    aproximado: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    origen: Mapped[str] = mapped_column(Text, default="semilla", server_default="semilla")


class Incidente(Base):
    """Un hecho (choque, asalto, bache...) que puede estar respaldado por varias fuentes."""
    __tablename__ = "incidentes"
    __table_args__ = (
        CheckConstraint("categoria IN ('vial', 'delito', 'infraestructura')", name="ck_incidente_categoria"),
        CheckConstraint("fuente IN ('oficial', 'medio', 'red_social', 'reporte')", name="ck_incidente_fuente"),
        CheckConstraint("estado IN ('pendiente', 'publicado', 'rechazado')", name="ck_incidente_estado"),
        CheckConstraint("nivel_confianza BETWEEN 1 AND 3", name="ck_incidente_nivel"),
        Index("ix_incidentes_ocurrido", "ocurrido_en"),
        Index("ix_incidentes_h3", "h3"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    categoria: Mapped[str] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(Text)
    titulo: Mapped[str | None] = mapped_column(Text)
    descripcion: Mapped[str | None] = mapped_column(Text)
    fuente: Mapped[str] = mapped_column(Text, comment="Tipo de la primera fuente que lo registró")
    url: Mapped[str | None] = mapped_column(Text)
    ocurrido_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    hora_conocida: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    geom = mapped_column(Geometry("POINT", 4326, spatial_index=True), nullable=True)
    h3: Mapped[str | None] = mapped_column(Text)
    lugar_texto: Mapped[str | None] = mapped_column(Text)
    confianza_geo: Mapped[float | None] = mapped_column(Float, comment="Precisión de la ubicación (0-1)")
    nivel_confianza: Mapped[int] = mapped_column(SmallInteger, default=3, server_default="3")
    n_fuentes: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    verificado: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    estado: Mapped[str] = mapped_column(Text, default="publicado", server_default="publicado")
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actualizado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                     onupdate=func.now())
    fuentes: Mapped[list["FuenteIncidente"]] = relationship(back_populates="incidente", cascade="all, delete-orphan",
                                                            order_by="FuenteIncidente.recibido_en")


class FuenteIncidente(Base):
    """Cada publicación, reporte o registro oficial que respalda un incidente."""
    __tablename__ = "fuentes_incidente"
    __table_args__ = (
        CheckConstraint("tipo_fuente IN ('oficial', 'medio', 'red_social', 'reporte')", name="ck_fuente_tipo"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    incidente_id: Mapped[int] = mapped_column(ForeignKey("incidentes.id", ondelete="CASCADE"), index=True)
    tipo_fuente: Mapped[str] = mapped_column(Text)
    nombre: Mapped[str | None] = mapped_column(Text, comment="Medio, institución o red social")
    url: Mapped[str | None] = mapped_column(Text)
    titulo: Mapped[str | None] = mapped_column(Text)
    emisor: Mapped[str | None] = mapped_column(Text, comment="Hash irreversible de quien reporta; nunca la IP")
    publicado_en: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    recibido_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    huella: Mapped[str | None] = mapped_column(Text, unique=True)
    incidente: Mapped[Incidente] = relationship(back_populates="fuentes")


class PuntoNegro(Base):
    __tablename__ = "puntos_negros"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    categoria: Mapped[str] = mapped_column(Text)
    geom = mapped_column(Geometry("POLYGON", 4326, spatial_index=True), nullable=False)
    n_incidentes: Mapped[int] = mapped_column(Integer)
    tipo_frecuente: Mapped[str | None] = mapped_column(Text)
    hora_pico: Mapped[int | None] = mapped_column(SmallInteger)
    referencia: Mapped[str | None] = mapped_column(Text)
    calculado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CeldaEstado(Base):
    """
    Hexágono H3 de OTRO municipio de Puebla, usado solo para ENTRENAR (no se muestra en el mapa).
    Tiene los mismos atributos viales que `celdas` para que el modelo aprenda con casos de todo el
    estado y después prediga en Nopalucan.
    """
    __tablename__ = "celdas_estado"
    h3: Mapped[str] = mapped_column(Text, primary_key=True)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    grupo: Mapped[str] = mapped_column(Text, index=True, comment="Hexágono H3 padre con el que se descargó de OSM")
    tipo_vialidad: Mapped[str] = mapped_column(Text, default="sin_via", server_default="sin_via")
    dist_carretera_m: Mapped[float] = mapped_column(Float, default=99999, server_default="99999")
    long_vias_m: Mapped[float] = mapped_column(Float, default=0, server_default="0")
    n_cruces: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cruce_ferroviario: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    luminarias: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    localidad: Mapped[str | None] = mapped_column(Text)


class IncidenteEstado(Base):
    """
    Incidente de cualquier municipio de Puebla para entrenar los modelos. Va aparte de `incidentes`
    para que el mapa, el panel y la moderación sigan mostrando solo Nopalucan.
    """
    __tablename__ = "incidentes_estado"
    __table_args__ = (
        CheckConstraint("categoria IN ('vial', 'delito')", name="ck_inc_estado_categoria"),
        CheckConstraint("nivel_confianza BETWEEN 1 AND 3", name="ck_inc_estado_nivel"),
        Index("ix_inc_estado_ocurrido", "ocurrido_en"),
        Index("ix_inc_estado_h3", "h3"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    categoria: Mapped[str] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(Text)
    ocurrido_en: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    hora_conocida: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    h3: Mapped[str] = mapped_column(Text)
    municipio: Mapped[str | None] = mapped_column(Text)
    lugar_texto: Mapped[str | None] = mapped_column(Text)
    confianza_geo: Mapped[float | None] = mapped_column(Float)
    nivel_confianza: Mapped[int] = mapped_column(SmallInteger, default=2, server_default="2")
    tipo_fuente: Mapped[str] = mapped_column(Text, comment="oficial | medio")
    nombre_fuente: Mapped[str | None] = mapped_column(Text)
    titulo: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    huella: Mapped[str] = mapped_column(Text, unique=True, comment="Evita cargar dos veces el mismo registro")
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GeoCache(Base):
    """Respuestas de Nominatim ya consultadas (se respeta el límite de 1 consulta por segundo)."""
    __tablename__ = "geocache"
    consulta: Mapped[str] = mapped_column(Text, primary_key=True)
    resultado: Mapped[dict | None] = mapped_column(JSONB)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RiesgoCelda(Base):
    """Índice 0-100 por celda, categoría, día (0 = lunes) y hora: inferencia por lotes."""
    __tablename__ = "riesgo_celda"
    categoria: Mapped[str] = mapped_column(Text, primary_key=True)
    dia_semana: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    hora: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    h3: Mapped[str] = mapped_column(Text, primary_key=True)
    score: Mapped[int] = mapped_column(SmallInteger)


class PerfilTemporal(Base):
    """Peso relativo por día y hora (media 1) estimado con ATUS-INEGI."""
    __tablename__ = "perfil_temporal"
    categoria: Mapped[str] = mapped_column(Text, primary_key=True)
    dia_semana: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    hora: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    peso: Mapped[float] = mapped_column(Float)
    fuente: Mapped[str] = mapped_column(Text)


class EstadisticaMensual(Base):
    """Conteos oficiales del municipio sin ubicación (SESNSP, ATUS)."""
    __tablename__ = "estadistica_mensual"
    fuente: Mapped[str] = mapped_column(Text, primary_key=True)
    anio: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    mes: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    concepto: Mapped[str] = mapped_column(Text, primary_key=True)
    total: Mapped[int] = mapped_column(Integer)


class Entrenamiento(Base):
    """Bitácora de cada entrenamiento (riesgo, puntos negros, clasificador de noticias)."""
    __tablename__ = "entrenamientos"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    modelo: Mapped[str] = mapped_column(Text, index=True, comment="riesgo-vial, riesgo-delito, hdbscan-vial, nlp...")
    version: Mapped[str] = mapped_column(Text)
    entrenado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    modo: Mapped[str | None] = mapped_column(Text)
    algoritmo: Mapped[str] = mapped_column(Text)
    hiperparametros: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    n_incidentes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    n_con_hora: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    variacion_horaria: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    ruta_artefacto: Mapped[str | None] = mapped_column(Text, comment="Ubicación del .joblib en el Data Warehouse")
    notas: Mapped[str | None] = mapped_column(Text)
    activo: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    metricas: Mapped[list["Metrica"]] = relationship(back_populates="entrenamiento", cascade="all, delete-orphan")


class Metrica(Base):
    """Métricas de cada variante evaluada en un entrenamiento."""
    __tablename__ = "metricas"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    entrenamiento_id: Mapped[int] = mapped_column(ForeignKey("entrenamientos.id", ondelete="CASCADE"), index=True)
    variante: Mapped[str] = mapped_column(Text)
    conjunto: Mapped[str] = mapped_column(Text, comment="prueba | validacion_cruzada | datos")
    metrica: Mapped[str] = mapped_column(Text)
    valor: Mapped[float | None] = mapped_column(Float)
    seleccionada: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    entrenamiento: Mapped[Entrenamiento] = relationship(back_populates="metricas")


class ArchivoDW(Base):
    """Catálogo de metadatos del Data Warehouse (qué se guardó, dónde, cuándo y con qué huella)."""
    __tablename__ = "catalogo_dw"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    capa: Mapped[str] = mapped_column(Text, comment="crudo | procesado | modelos")
    conjunto: Mapped[str] = mapped_column(Text, index=True)
    ruta: Mapped[str] = mapped_column(Text)
    formato: Mapped[str] = mapped_column(Text)
    filas: Mapped[int | None] = mapped_column(Integer)
    bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(Text)
    columnas: Mapped[list | None] = mapped_column(JSONB)
    creado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Metadato(Base):
    __tablename__ = "metadatos"
    clave: Mapped[str] = mapped_column(Text, primary_key=True)
    valor: Mapped[dict] = mapped_column(JSONB)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
