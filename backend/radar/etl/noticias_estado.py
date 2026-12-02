"""
Noticias de inseguridad y accidentes de TODO Puebla para entrenar los modelos.

1. Se consulta Google News RSS por mes (operadores after:/before:) para cubrir los últimos meses,
   no solo los días recientes que devuelve el RSS normal.
2. El clasificador de noticias descarta lo que no es un hecho de inseguridad o vial; también se
   descartan notas de detenciones, sentencias y vinculaciones (la fecha no es la del hecho).
3. Se extraen del texto los lugares (colonia, calle, junta auxiliar, localidad) y se buscan en
   Nominatim (OpenStreetMap) dentro del estado de Puebla. Solo se guardan las notas con una
   ubicación más precisa que un municipio completo (confianza geográfica >= 0.45).
4. Se guardan en `incidentes_estado` como nivel 2 (medio de comunicación). Las respuestas de
   Nominatim quedan en `geocache`, así que volver a correr el comando es rápido.
"""
import hashlib
import json
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from time import mktime
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import feedparser
import requests
from bs4 import BeautifulSoup

from .. import dw
from ..config import ajustes
from ..db import guardar_meta
from ..geo import haversine_m, normalizar
from ..nlp import clasificador
from ..nlp.geocodificador import extraer_hora
from . import estado

log = logging.getLogger("radar.noticias_estado")
GOOGLE_NEWS = "https://news.google.com/rss/search?q={q}&hl=es-419&gl=MX&ceid=MX:es-419"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
VIALES = "choque carretera,volcadura,atropellado,muere motociclista"
NO_ES_HECHO = ("vinculan a proceso", "sentencian", "sentencia", "detienen", "capturan", "aprehenden",
               "cumplimentan", "orden de aprehension", "dan prision", "imputan", "estadistica", "cifras",
               "encuesta", "percepcion")
OTROS_ESTADOS = ("tlaxcala", "veracruz", "oaxaca", "hidalgo", "guerrero", "morelos", "cdmx", "ciudad de mexico",
                 "estado de mexico", "edomex", "queretaro")

NO_SON_LUGARES = {"puebla", "mexico", "la capital", "capital", "ciudad", "la ciudad", "angelopolis", "estado",
                  "entidad", "region", "zona metropolitana", "zona conurbada", "municipio", "junta auxiliar"}
_PALABRA = r"[A-ZÁÉÍÓÚÑ0-9][\wáéíóúñü\.\-]*"
_CONECTOR = r"(?:\s(?:de|del|la|las|los|el|y)\s|\s)"
_NOMBRE = rf"({_PALABRA}(?:{_CONECTOR}{_PALABRA}){{0,5}})"
PATRONES = [
    # (tipo de lugar, expresión, confianza si Nominatim lo encuentra)
    ("colonia", re.compile(rf"\b(?i:colonia|col\.|fraccionamiento|fracc\.|unidad habitacional|U\.\s?H\.|barrio|"
                           rf"residencial|infonavit)\s+{_NOMBRE}"), 0.55),
    ("junta", re.compile(rf"\b(?i:junta auxiliar(?: de)?|comunidad de|localidad de|pueblo de|inspector[ií]a de)\s+"
                         rf"{_NOMBRE}"), 0.5),
    # La calle se busca con su tipo ("Periférico Ecológico", "Avenida Juárez"): Nominatim lo entiende mejor
    ("calle", re.compile(rf"\b((?i:calle|avenida|av\.|bulevar|boulevard|blvd\.|calzada|prolongaci[oó]n|"
                         rf"perif[eé]rico|v[ií]a)\s+{_PALABRA}(?:{_CONECTOR}{_PALABRA}){{0,5}})"), 0.6),
    # Nomenclatura de Puebla capital, Atlixco o Tehuacán: "la 11 Sur", "la 14 Oriente"
    ("calle", re.compile(r"\b(\d{1,3}\s(?i:sur|norte|oriente|poniente|nte\.?|ote\.?|pte\.?))\b"), 0.6),
    ("municipio", re.compile(rf"\b(?i:municipio de|en el municipio de)\s+{_NOMBRE}"), 0.0),
    # Referencias con artículo: "en la Romero Vargas", "sobre el Periférico Ecológico", "en la Central de Abasto"
    ("referencia", re.compile(rf"\b(?i:en|sobre|cerca de|a la altura de|frente a|afuera de)\s"
                              rf"(?i:la|el|las|los)\s{_NOMBRE}"), 0.55),
    ("lugar", re.compile(rf"\ben\s+{_NOMBRE}"), 0.45),
]
# Confianza según lo que devuelve Nominatim (addresstype)
PRECISION = {"road": 0.6, "neighbourhood": 0.55, "suburb": 0.55, "quarter": 0.55, "residential": 0.55,
             "hamlet": 0.5, "village": 0.45, "town": 0.3, "city": 0.2, "municipality": 0.15, "county": 0.15,
             "state": 0.0}


# ----------------------------------------------------------------------------- RSS
def _rss(consulta: str) -> list[dict]:
    url = GOOGLE_NEWS.format(q=quote_plus(consulta))
    r = requests.get(url, headers={"User-Agent": ajustes().user_agent}, timeout=25)
    r.raise_for_status()
    notas = []
    for e in feedparser.parse(r.content).entries:
        titulo = BeautifulSoup(e.get("title", ""), "html.parser").get_text(" ", strip=True)
        resumen = BeautifulSoup(e.get("summary", ""), "html.parser").get_text(" ", strip=True)
        fecha = e.get("published_parsed") or e.get("updated_parsed")
        if titulo:
            notas.append({"titulo": titulo, "resumen": resumen, "url": e.get("link"),
                          "fecha": datetime.fromtimestamp(mktime(fecha), timezone.utc) if fecha else None})
    return notas


def ventanas(meses: int, hoy: date | None = None) -> list[tuple[date, date]]:
    """Periodos mensuales [inicio, fin) desde hace `meses` meses hasta hoy, del más reciente al más antiguo."""
    fin = (hoy or date.today()) + timedelta(days=1)
    salida = []
    for _ in range(meses):
        inicio = fin.replace(day=1)
        if inicio == fin:
            inicio = (fin - timedelta(days=1)).replace(day=1)
        salida.append((inicio, fin))
        fin = inicio
    return salida


def leer(meses: int, consultas: list[str] | None = None, aviso=print) -> list[dict]:
    a = ajustes()
    consultas = consultas or [c.strip() for c in f"{a.consultas_estado},{VIALES}".split(",") if c.strip()]
    vistas, notas = set(), []
    lista = ventanas(meses)
    for k, (ini, fin) in enumerate(lista, 1):
        nuevas = 0
        for c in consultas:
            q = f'{c} Puebla after:{ini.isoformat()} before:{fin.isoformat()}'
            try:
                for n in _rss(q):
                    clave = huella(n["titulo"])
                    if clave not in vistas:
                        vistas.add(clave)
                        notas.append(n)
                        nuevas += 1
            except Exception as exc:
                log.warning("RSS falló (%s): %s", q, exc)
            time.sleep(1.0)
        aviso(f"  [{k}/{len(lista)}] {ini:%Y-%m}: {nuevas} notas")
    return notas


def huella(titulo: str) -> str:
    base = normalizar(titulo.rsplit(" - ", 1)[0])
    return "nota-" + hashlib.sha1(base.encode()).hexdigest()


# ----------------------------------------------------------------------------- lugares
def candidatos(texto: str) -> list[tuple[str, str, float]]:
    """Lugares mencionados, del más al menos específico: [(tipo, nombre, confianza máxima)]."""
    salida, vistos = [], set()
    for tipo, patron, conf in PATRONES:
        for m in patron.finditer(texto):
            nombre = m.group(1).strip(" .,-")
            # se corta en verbos o conectores frecuentes que no son parte del nombre
            nombre = re.split(r"\s(?:tras|luego|cuando|donde|para|por|con|sin|que|al|a|se)\s", nombre)[0].strip()
            nombre = re.sub(r"\s(?:de|en) (?:la ciudad de )?Puebla$", "", nombre)
            # "Tienda de Sanctorum", "Gasolinera de San Andrés Cholula" -> el lugar es lo que sigue
            nombre = re.sub(r"^(?i:tienda|gasolinera|inmediaciones|sucursal|banco|negocio|taller|minis[uú]per|"
                            r"miscel[aá]nea|panader[ií]a|farmacia|escuela|casa|vivienda|domicilio)\s(?:de|del)\s",
                            "", nombre)
            clave = (tipo, normalizar(nombre))
            if len(nombre) < 4 or clave in vistos or normalizar(nombre) in NO_SON_LUGARES:
                continue
            vistos.add(clave)
            salida.append((tipo, nombre, conf))
    return salida


def _nominatim(con, consulta: str) -> dict | None:
    """Consulta con caché en la base (Nominatim pide máximo 1 consulta por segundo)."""
    fila = con.execute("SELECT resultado FROM geocache WHERE consulta = %s", (consulta,)).fetchone()
    if fila is not None:
        return fila["resultado"]
    s, o, n, e = ajustes().caja_estado
    try:
        r = requests.get(NOMINATIM, params={
            "q": consulta, "format": "jsonv2", "addressdetails": 1, "limit": 3, "countrycodes": "mx",
            "viewbox": f"{o},{n},{e},{s}", "bounded": 1,
        }, headers={"User-Agent": ajustes().user_agent}, timeout=20)
        r.raise_for_status()
        resultados = r.json()
    except Exception as exc:
        log.warning("Nominatim falló (%s): %s", consulta, exc)
        return None      # no se guarda en caché: se reintentará
    finally:
        time.sleep(1.1)
    elegido = next((x for x in resultados if (x.get("address") or {}).get("state") == "Puebla"), None)
    con.execute("INSERT INTO geocache (consulta, resultado) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                (consulta, json.dumps(elegido)))
    con.commit()
    return elegido


def _precision(r: dict) -> float:
    """
    Confianza de la ubicación según el TAMAÑO de lo encontrado (no solo su tipo): una localidad
    pequeña que OSM marca como "town" ubica bien el hecho; una avenida de 10 km o una ciudad, no.
    """
    tipo = r.get("addresstype") or r.get("type")
    if tipo in ("state", "county", "municipality"):
        return 0.0
    # Los puntos (nodos) traen una caja artificial según su tipo: ahí se usa solo el tipo
    tam = 0.0 if r.get("osm_type") == "node" else _tamano_m(r)
    if tam == 0.0:
        return PRECISION.get(tipo, 0.3)
    if tam <= 600:
        return 0.65
    if tam <= 1500:
        return 0.55
    if tam <= 2500:
        return 0.45
    return 0.35


def _tamano_m(r: dict) -> float:
    """Diagonal de la caja que devuelve Nominatim (una avenida de 10 km no sirve para ubicar)."""
    try:
        sur, norte, oeste, este = (float(x) for x in r["boundingbox"])
    except (KeyError, ValueError, TypeError):
        return 0.0
    return float(haversine_m(sur, oeste, norte, este))


def _municipio(direccion: dict) -> str | None:
    for k in ("city", "town", "municipality", "county", "village"):
        if direccion.get(k):
            return direccion[k]
    return None


def ubicar(con, texto: str) -> dict | None:
    """Mejor ubicación del texto dentro de Puebla, o None si solo se sabe el municipio."""
    cands = candidatos(texto)
    # Contexto: el municipio mencionado, o el último "en X" (suele ser el municipio o la ciudad)
    contexto = next((n for t, n, _ in cands if t == "municipio"), None) \
        or next((n for t, n, _ in reversed(cands) if t == "lugar"), None)
    calle = next((n for t, n, _ in cands if t == "calle"), None)
    colonia = next((n for t, n, _ in cands if t in ("colonia", "junta")), None)
    especificos = [(f"{calle}, {colonia}", 0.75)] if calle and colonia else []
    especificos += [(n, c) for t, n, c in cands if t != "municipio"]
    for nombre, tope in especificos:
        consultas = [f"{nombre}, {contexto}, Puebla, México"] if contexto and contexto != nombre else []
        consultas.append(f"{nombre}, Puebla, México")
        for q in consultas:
            r = _nominatim(con, q)
            if not r:
                continue
            precision = min(tope, _precision(r))
            if precision < 0.45:
                break      # el lugar existe pero es demasiado grande (un municipio o una ciudad)
            return {"lat": float(r["lat"]), "lon": float(r["lon"]), "confianza": precision,
                    "texto": r.get("display_name", nombre)[:200], "municipio": _municipio(r.get("address") or {})}
    return None


def _es_hecho(texto: str) -> bool:
    t = normalizar(texto)
    return not any(p in t for p in NO_ES_HECHO) and not any(p in t for p in OTROS_ESTADOS)


def procesar(con, notas: list[dict], aviso=print) -> dict:
    tz = ZoneInfo(ajustes().zona_horaria)
    r = {"leidas": len(notas), "relevantes": 0, "sin_ubicacion": 0, "no_es_hecho": 0, "mismo_hecho": 0}
    filas = []
    ya = {f["huella"] for f in con.execute(
        "SELECT huella FROM incidentes_estado WHERE tipo_fuente = 'medio'").fetchall()}
    for k, n in enumerate(notas, 1):
        if k % 100 == 0:
            aviso(f"  {k}/{len(notas)} notas revisadas")
        h = huella(n["titulo"])
        if h in ya:
            n["_ubicada"] = True
            continue
        texto = f"{n['titulo']}. {n.get('resumen', '')}"
        if not _es_hecho(n["titulo"]):
            r["no_es_hecho"] += 1
            continue
        c = clasificador.clasificar(texto)
        if not c["relevante"]:
            continue
        r["relevantes"] += 1
        ub = ubicar(con, n["titulo"]) or ubicar(con, n.get("resumen", ""))
        n["_ubicada"] = bool(ub)
        if not ub:
            r["sin_ubicacion"] += 1
            continue
        fecha = n["fecha"] or datetime.now(timezone.utc)
        hora = extraer_hora(texto)
        ocurrido = fecha
        if hora is not None:
            local = fecha.astimezone(tz).replace(hour=hora, minute=0, second=0, microsecond=0)
            ocurrido = local - timedelta(days=1) if local > fecha.astimezone(tz) else local
        if _mismo_hecho(con, filas, c["categoria"], ub["lat"], ub["lon"], ocurrido):
            r["mismo_hecho"] += 1
            continue
        titulo, _, medio = n["titulo"].rpartition(" - ") if " - " in n["titulo"] else (n["titulo"], "", "")
        filas.append({
            "categoria": c["categoria"], "tipo": c["tipo"], "ocurrido_en": ocurrido, "hora_conocida": hora is not None,
            "lat": ub["lat"], "lon": ub["lon"], "municipio": ub["municipio"], "lugar_texto": ub["texto"],
            "confianza_geo": ub["confianza"], "nivel_confianza": 2, "tipo_fuente": "medio",
            "nombre_fuente": medio or None, "titulo": titulo[:300], "url": n.get("url"), "huella": h,
        })
        ya.add(h)
    r.update(estado.guardar_incidentes(con, filas))
    return r


def _mismo_hecho(con, nuevas: list[dict], categoria, lat, lon, ts) -> bool:
    """La misma noticia en varios medios: misma categoría a <300 m y <24 h."""
    d = 0.003
    for f in nuevas:
        if f["categoria"] == categoria and abs(f["lat"] - lat) < d and abs(f["lon"] - lon) < d \
                and abs((f["ocurrido_en"] - ts).total_seconds()) < 86400:
            return True
    return con.execute(
        """SELECT 1 FROM incidentes_estado WHERE categoria = %s AND abs(lat - %s) < %s AND abs(lon - %s) < %s
             AND ocurrido_en BETWEEN %s AND %s LIMIT 1""",
        (categoria, lat, d, lon, d, ts - timedelta(hours=24), ts + timedelta(hours=24))).fetchone() is not None


def guardadas() -> list[dict]:
    """Notas que ya se descargaron antes (zona cruda del Data Warehouse), sin volver a Google News."""
    alm = dw.almacen()
    if alm is None:
        return []
    notas, vistas = [], set()
    for clave in alm.listar("crudo/noticias_estado/"):
        try:
            lote = json.loads(alm.leer(clave) or b"[]")
        except ValueError:
            continue
        for n in lote:
            h = huella(n.get("titulo", ""))
            if not n.get("titulo") or h in vistas:
                continue
            vistas.add(h)
            try:
                n["fecha"] = datetime.fromisoformat(n["fecha"]) if n.get("fecha") else None
            except ValueError:
                n["fecha"] = None
            notas.append(n)
    return notas


def muestra_sin_ubicacion(notas: list[dict], ruta: str, maximo: int = 400) -> int:
    """CSV con notas relevantes que no se pudieron ubicar, con los lugares detectados (para revisar)."""
    import csv
    filas = []
    for n in notas:
        if len(filas) >= maximo:
            break
        if not _es_hecho(n["titulo"]) or not clasificador.clasificar(n["titulo"])["relevante"]:
            continue
        if n.get("_ubicada"):
            continue
        filas.append({"titulo": n["titulo"], "lugares_detectados": "; ".join(
            f"{t}: {nombre}" for t, nombre, _ in candidatos(n["titulo"])), "url": n.get("url")})
    with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["titulo", "lugares_detectados", "url"])
        w.writeheader()
        w.writerows(filas)
    return len(filas)


def ejecutar(con, meses: int = 24, aviso=print, reprocesar: bool = False, muestra: str | None = None) -> dict:
    if reprocesar:
        notas = guardadas()
        aviso(f"Reprocesando {len(notas)} notas ya descargadas (sin volver a consultar Google News)...")
    else:
        aviso(f"Leyendo Google Noticias de Puebla ({meses} meses)...")
        notas = leer(meses, aviso=aviso)
        dw.guardar_crudo("noticias_estado", f"rss_{date.today():%Y%m%d}", notas)
    aviso(f"Clasificando y ubicando {len(notas)} notas (Nominatim: ~1 por segundo la primera vez)...")
    r = procesar(con, notas, aviso=aviso)
    if muestra:
        r["muestra_sin_ubicacion"] = muestra_sin_ubicacion(notas, muestra)
    guardar_meta(con, "noticias_estado", {**r, "meses": meses, "ejecutado_en": datetime.now(timezone.utc).isoformat()})
    return r
