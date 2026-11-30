"""
Monitor de noticias: lee Google News RSS y feeds adicionales, clasifica cada nota,
extrae el lugar y la inserta como incidente (si no está repetida).
"""
import hashlib
import logging
from datetime import datetime, timedelta, timezone
from time import mktime
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import feedparser
import requests
from bs4 import BeautifulSoup

from ..config import ajustes
from .. import confianza, db, dw
from ..db import guardar_meta
from ..geo import en_bbox, normalizar
from ..nlp import clasificador
from ..nlp.geocodificador import cargar_desde_bd, extraer_hora

log = logging.getLogger("radar.noticias")
GOOGLE_NEWS = "https://news.google.com/rss/search?q={q}&hl=es-419&gl=MX&ceid=MX:es-419"
PALABRAS_MUNICIPIO = ("nopalucan", "ixtiyucan", "citlaltepetl", "amozoc-oriental", "amozoc oriental")


def urls_feeds() -> list[str]:
    a = ajustes()
    urls = [GOOGLE_NEWS.format(q=quote_plus(q.strip())) for q in a.consultas_noticias.split(",") if q.strip()]
    urls += [u.strip() for u in a.feeds_extra.split(",") if u.strip()]
    return urls


def leer_feeds() -> list[dict]:
    notas, vistas = [], set()
    for url in urls_feeds():
        try:
            r = requests.get(url, headers={"User-Agent": ajustes().user_agent}, timeout=25)
            r.raise_for_status()
            feed = feedparser.parse(r.content)
        except Exception as exc:
            log.warning("No se pudo leer %s: %s", url, exc)
            continue
        for e in feed.entries:
            titulo = BeautifulSoup(e.get("title", ""), "html.parser").get_text(" ", strip=True)
            resumen = BeautifulSoup(e.get("summary", ""), "html.parser").get_text(" ", strip=True)
            fecha = e.get("published_parsed") or e.get("updated_parsed")
            clave = normalizar(titulo)
            if not titulo or clave in vistas:
                continue
            vistas.add(clave)
            notas.append({
                "titulo": titulo, "resumen": resumen, "url": e.get("link"),
                "fecha": datetime.fromtimestamp(mktime(fecha), timezone.utc) if fecha else datetime.now(timezone.utc),
            })
    return notas


def huella(titulo: str) -> str:
    # Google News añade " - Medio" al final del titular
    base = normalizar(titulo.rsplit(" - ", 1)[0])
    return hashlib.sha1(base.encode()).hexdigest()


def procesar(con, notas: list[dict], dias_max: int = 30) -> dict:
    """Clasifica, geocodifica e inserta. Devuelve un resumen del lote."""
    a = ajustes()
    tz = ZoneInfo(a.zona_horaria)
    geo = cargar_desde_bd(con)
    limite = datetime.now(timezone.utc) - timedelta(days=dias_max)
    r = {"leidas": len(notas), "relevantes": 0, "insertadas": 0, "corroboradas": 0, "sin_ubicacion": 0,
         "repetidas": 0}
    for n in notas:
        texto = f"{n['titulo']}. {n.get('resumen', '')}"
        if n["fecha"] < limite or not any(p in normalizar(texto) for p in PALABRAS_MUNICIPIO):
            continue
        c = clasificador.clasificar(texto)
        if not c["relevante"]:
            continue
        r["relevantes"] += 1
        ub = geo.geocodificar(texto)
        if ub and not en_bbox(ub.lat, ub.lon, margen=0.02):
            ub = None
        hora = extraer_hora(texto)
        ocurrido = n["fecha"]
        if hora is not None:
            local = ocurrido.astimezone(tz).replace(hour=hora, minute=0, second=0, microsecond=0)
            if local > ocurrido.astimezone(tz):
                local -= timedelta(days=1)
            ocurrido = local
        titulo, _, medio = n["titulo"].rpartition(" - ") if " - " in n["titulo"] else (n["titulo"], "", "")
        ev = confianza.Evidencia(
            categoria=c["categoria"], tipo=c["tipo"], tipo_fuente="medio", ocurrido_en=ocurrido,
            lat=ub.lat if ub else None, lon=ub.lon if ub else None, hora_conocida=hora is not None,
            titulo=titulo[:300], descripcion=(n.get("resumen") or "")[:1000], lugar_texto=ub.texto if ub else None,
            confianza_geo=ub.confianza if ub else None, nombre_fuente=medio or n.get("medio"), url=n.get("url"),
            publicado_en=n["fecha"], huella=huella(n["titulo"]),
        )
        with db.sesion() as s:
            inc, resultado = confianza.registrar(s, ev)
        if resultado == "repetido":
            r["repetidas"] += 1
        elif resultado == "corroborado":
            r["corroboradas"] += 1
        else:
            r["insertadas"] += 1
            r["sin_ubicacion"] += ub is None
    guardar_meta(con, "noticias", {**r, "ejecutado_en": datetime.now(timezone.utc).isoformat()})
    return r


def ejecutar(con) -> dict:
    notas = leer_feeds()
    dw.guardar_crudo("noticias", "rss", notas)
    return procesar(con, notas)
