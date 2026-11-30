"""
Registro de incidentes con tres niveles de confianza y corroboración entre fuentes.

Cuando llega una publicación, un reporte o un registro oficial, se busca si ya existe el mismo
hecho (misma categoría, a menos de `corroboracion_m` metros y `corroboracion_horas` horas).
Si existe, la nueva fuente se suma a ese incidente y su nivel se recalcula; si no, se crea.

  Nivel 1  Oficial o verificado:  alguna fuente oficial, o confirmado por un moderador.
  Nivel 2  Medio o varias fuentes: publicado por un medio, o 2+ fuentes independientes.
  Nivel 3  Sin verificar:          una sola publicación de redes o un solo reporte ciudadano.

Dos reportes del mismo emisor (mismo hash) no cuentan como fuentes independientes.
"""
import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta

from geoalchemy2 import Geography
from geoalchemy2.elements import WKTElement
from sqlalchemy import cast, func, select
from sqlalchemy.orm import Session

from .config import ajustes
from .geo import celda
from .models import FuenteIncidente, Incidente


@dataclass
class Evidencia:
    categoria: str
    tipo: str
    tipo_fuente: str                 # oficial | medio | red_social | reporte
    ocurrido_en: datetime
    lat: float | None = None
    lon: float | None = None
    hora_conocida: bool = True
    titulo: str | None = None
    descripcion: str | None = None
    lugar_texto: str | None = None
    confianza_geo: float | None = None
    nombre_fuente: str | None = None
    url: str | None = None
    emisor: str | None = None
    publicado_en: datetime | None = None
    huella: str | None = None
    estado: str = "publicado"


def hash_emisor(identificador: str) -> str:
    """Resumen irreversible (no se guarda la IP ni ningún dato que identifique a la persona)."""
    return hashlib.sha256(f"{ajustes().sal_privacidad}|{identificador}".encode()).hexdigest()[:24]


def calcular_nivel(fuentes: list[tuple[str, str | None, str | None]], verificado: bool = False) -> int:
    """fuentes: [(tipo_fuente, nombre, emisor)]"""
    tipos = {t for t, _, _ in fuentes}
    if verificado or "oficial" in tipos:
        return 1
    independientes = {(t, emisor or nombre or f"anon-{i}") for i, (t, nombre, emisor) in enumerate(fuentes)}
    if "medio" in tipos or len(independientes) >= 2:
        return 2
    return 3


def recalcular(inc: Incidente) -> None:
    lista = [(f.tipo_fuente, f.nombre, f.emisor) for f in inc.fuentes]
    inc.n_fuentes = len({(t, e or n or i) for i, (t, n, e) in enumerate(lista)})
    inc.nivel_confianza = calcular_nivel(lista, inc.verificado)


def _punto(lat, lon):
    return WKTElement(f"POINT({lon} {lat})", srid=4326)


def buscar_mismo_hecho(s: Session, ev: Evidencia) -> Incidente | None:
    if ev.lat is None:
        return None
    a = ajustes()
    margen = timedelta(hours=a.corroboracion_horas if ev.hora_conocida else a.corroboracion_horas * 1.5)
    distancia = func.ST_Distance(cast(Incidente.geom, Geography), cast(_punto(ev.lat, ev.lon), Geography))
    consulta = (
        select(Incidente)
        .where(Incidente.categoria == ev.categoria, Incidente.estado != "rechazado",
               Incidente.geom.is_not(None),
               Incidente.ocurrido_en.between(ev.ocurrido_en - margen, ev.ocurrido_en + margen),
               func.ST_DWithin(cast(Incidente.geom, Geography), cast(_punto(ev.lat, ev.lon), Geography),
                               a.corroboracion_m))
        .order_by(distancia)
        .limit(1)
    )
    return s.scalars(consulta).first()


def registrar(s: Session, ev: Evidencia) -> tuple[Incidente | None, str]:
    """Devuelve (incidente, resultado) con resultado: nuevo | corroborado | repetido."""
    if ev.huella and s.scalar(select(FuenteIncidente.id).where(FuenteIncidente.huella == ev.huella)):
        return None, "repetido"
    fuente = FuenteIncidente(tipo_fuente=ev.tipo_fuente, nombre=ev.nombre_fuente, url=ev.url, titulo=ev.titulo,
                             emisor=ev.emisor, publicado_en=ev.publicado_en, huella=ev.huella)
    inc = buscar_mismo_hecho(s, ev)
    if inc is not None:
        if ev.emisor and any(f.emisor == ev.emisor for f in inc.fuentes):
            return inc, "repetido"   # la misma persona reportando dos veces
        inc.fuentes.append(fuente)
        # Se conserva la ubicación más precisa
        if (ev.confianza_geo or 0) > (inc.confianza_geo or 0):
            inc.geom, inc.h3 = _punto(ev.lat, ev.lon), celda(ev.lat, ev.lon)
            inc.confianza_geo, inc.lugar_texto = ev.confianza_geo, ev.lugar_texto or inc.lugar_texto
        if ev.hora_conocida and not inc.hora_conocida:
            inc.ocurrido_en, inc.hora_conocida = ev.ocurrido_en, True
        if inc.estado == "pendiente" and ev.estado == "publicado":
            inc.estado = "publicado"
        recalcular(inc)
        s.flush()
        return inc, "corroborado"
    inc = Incidente(
        categoria=ev.categoria, tipo=ev.tipo, titulo=ev.titulo, descripcion=ev.descripcion, fuente=ev.tipo_fuente,
        url=ev.url, ocurrido_en=ev.ocurrido_en, hora_conocida=ev.hora_conocida,
        geom=_punto(ev.lat, ev.lon) if ev.lat is not None else None,
        h3=celda(ev.lat, ev.lon) if ev.lat is not None else None, lugar_texto=ev.lugar_texto,
        confianza_geo=ev.confianza_geo, estado=ev.estado, fuentes=[fuente],
    )
    recalcular(inc)
    s.add(inc)
    s.flush()
    return inc, "nuevo"
