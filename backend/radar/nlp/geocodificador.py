"""
Extracción de lugares (NER) y geocodificación local.

Se usa spaCy en español con un EntityRuler alimentado por el diccionario de lugares del
municipio (tabla `lugares`). Reglas de resolución, de más a menos precisa:

  calle + localidad  ->  punto de esa calle en esa localidad        (confianza 0.85)
  calle              ->  punto de la calle                          (0.70)
  carretera + localidad -> punto de la carretera más cercano a la localidad (0.60)
  localidad          ->  centro de la localidad                     (0.45)
  carretera          ->  punto medio del tramo dentro del municipio (0.25)
  solo municipio     ->  sin ubicación (no se dibuja en el mapa)
"""
import re
from dataclasses import dataclass

import numpy as np
import spacy

from ..geo import haversine_m, normalizar

GENERICOS = {"calle", "avenida", "camino", "carretera", "privada", "callejon", "centro", "principal"}
RE_HORA = re.compile(r"\b(?:a|alrededor de|cerca de|pasadas?)\s+las?\s+(\d{1,2})(?::(\d{2}))?\s*(horas|hrs|am|pm|de la (?:manana|tarde|noche|madrugada))?")
RE_KM = re.compile(r"\b(?:km|kilometro)\s*(\d{1,3})")


@dataclass
class Ubicacion:
    lat: float
    lon: float
    texto: str
    confianza: float


class Geocodificador:
    def __init__(self, lugares: list[dict]):
        """lugares: filas con nombre, alias, tipo, localidad, lat, lon."""
        self.por_clave: dict[str, list[dict]] = {}
        patrones = []
        self.nlp = spacy.blank("es")
        for l in lugares:
            for nombre in [l["nombre"], *(l.get("alias") or [])]:
                clave = normalizar(nombre)
                if len(clave) < 4 or clave in GENERICOS:
                    continue
                if clave not in self.por_clave:
                    patrones.append({"label": l["tipo"].upper(), "id": clave,
                                     "pattern": [{"LOWER": t.text} for t in self.nlp.make_doc(clave)]})
                self.por_clave.setdefault(clave, []).append(l)
        regla = self.nlp.add_pipe("entity_ruler")
        regla.add_patterns(patrones)

    def entidades(self, texto: str) -> dict[str, list[str]]:
        doc = self.nlp(normalizar(texto))
        encontrado: dict[str, list[str]] = {}
        for ent in doc.ents:
            lista = encontrado.setdefault(ent.label_.lower(), [])
            if ent.ent_id_ not in lista:
                lista.append(ent.ent_id_)
        return encontrado

    def menciona_municipio(self, texto: str) -> bool:
        return bool(self.entidades(texto))

    def _puntos(self, clave: str) -> list[dict]:
        return self.por_clave.get(clave, [])

    def geocodificar(self, texto: str) -> Ubicacion | None:
        e = self.entidades(texto)
        localidades = [self._puntos(k)[0] for k in e.get("localidad", [])]
        loc = localidades[0] if localidades else None

        for clave in e.get("calle", []):
            candidatas = self._puntos(clave)
            if loc:
                misma = [c for c in candidatas if normalizar(c.get("localidad") or "") == normalizar(loc["nombre"])]
                if misma:
                    c = misma[0]
                    return Ubicacion(c["lat"], c["lon"], f"{c['nombre']}, {loc['nombre']}", 0.85)
            if len(candidatas) == 1:
                c = candidatas[0]
                return Ubicacion(c["lat"], c["lon"], c["nombre"], 0.70)

        for clave in e.get("referencia", []):
            c = self._puntos(clave)[0]
            return Ubicacion(c["lat"], c["lon"], c["nombre"], 0.80)

        carretera = self._puntos(e["carretera"][0]) if e.get("carretera") else None
        if carretera and loc:
            d = haversine_m(loc["lat"], loc["lon"], np.array([p["lat"] for p in carretera]),
                            np.array([p["lon"] for p in carretera]))
            p = carretera[int(np.argmin(d))]
            return Ubicacion(p["lat"], p["lon"], f"{p['nombre']}, a la altura de {loc['nombre']}", 0.60)
        if loc:
            return Ubicacion(loc["lat"], loc["lon"], loc["nombre"], 0.45)
        if carretera:
            p = carretera[len(carretera) // 2]
            return Ubicacion(p["lat"], p["lon"], f"{p['nombre']} (tramo sin precisar)", 0.25)
        return None


def extraer_hora(texto: str) -> int | None:
    """Hora del hecho (0-23) si el texto la menciona de forma explícita."""
    t = normalizar(texto)
    m = RE_HORA.search(t)
    if m:
        h, sufijo = int(m.group(1)), (m.group(3) or "")
        if h > 23:
            return None
        if ("tarde" in sufijo or "noche" in sufijo or sufijo == "pm") and h < 12:
            h += 12
        if "madrugada" in sufijo and h == 12:
            h = 0
        if sufijo or m.group(2):
            return h
    for palabra, hora in (("madrugada", 3), ("esta manana", 8), ("mediodia", 12),
                          ("esta tarde", 16), ("esta noche", 21), ("anoche", 22)):
        if palabra in t:
            return hora
    return None


def cargar_desde_bd(con) -> Geocodificador:
    filas = con.execute(
        "SELECT nombre, alias, tipo, localidad, ST_Y(geom) AS lat, ST_X(geom) AS lon FROM lugares ORDER BY id"
    ).fetchall()
    return Geocodificador(filas)
