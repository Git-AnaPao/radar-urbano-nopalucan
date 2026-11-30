"""
Clasificador supervisado de noticias: vial | delito | irrelevante.

Modelo: TF-IDF (palabras y n-gramas de caracteres) + regresión logística, entrenado con
un corpus semilla de titulares. Para mejorarlo, agrega titulares reales etiquetados en
`datos/noticias_etiquetadas.csv` (columnas: texto,etiqueta) y vuelve a entrenar.
El subtipo (choque, asalto, ...) se asigna con reglas de palabras clave.
"""
import csv
import itertools
import random
from functools import lru_cache
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import classification_report
from sklearn.model_selection import GridSearchCV, StratifiedKFold, cross_val_predict, cross_val_score
from sklearn.pipeline import FeatureUnion, Pipeline

from ..geo import normalizar

ETIQUETADAS = Path(__file__).resolve().parents[2] / "datos" / "noticias_etiquetadas.csv"

LUGARES = ["Nopalucan", "Santa María Ixtiyucan", "la carretera Amozoc-Oriental", "Rincón Citlaltépetl",
           "la federal Amozoc-Teziutlán", "el crucero de Nopalucan", "Ixtiyucan", "la cabecera de Nopalucan",
           # Lugares de otros municipios: las noticias de todo el estado también entrenan los modelos
           "la colonia San Manuel", "San Pedro Cholula", "Tehuacán", "la autopista México-Puebla",
           "el bulevar 5 de Mayo", "Atlixco", "San Martín Texmelucan", "la junta auxiliar San Francisco Totimehuacán"]
VIAL = [
    "Choque entre tráiler y camioneta deja dos heridos en {l}", "Volcadura de camión de carga en {l}",
    "Muere motociclista tras derrapar en {l}", "Atropellan a adulto mayor en {l}",
    "Carambola por neblina en {l} deja daños materiales", "Tráiler se queda sin frenos y choca en {l}",
    "Tren embiste a camioneta en cruce ferroviario de {l}", "Accidente vial en {l}: automóvil se sale del camino",
    "Vuelca pipa en {l}; cierran la circulación", "Camioneta choca contra autobús de pasajeros en {l}",
    "Fuerte accidente en {l} deja un muerto y tres lesionados", "Motociclista lesionado al chocar contra taxi en {l}",
    "Vuelca tractocamión cargado de cemento en {l}", "Exceso de velocidad provoca choque frontal en {l}",
    "Ciclista pierde la vida arrollado por camión en {l}", "Colisión múltiple en {l} por pavimento mojado",
]
DELITO = [
    "Asaltan a transportista en {l} y lo despojan de su unidad", "Roban motocicleta con violencia en {l}",
    "Sujetos armados asaltan tienda en {l}", "Despojan de camioneta a comerciante en {l}",
    "Asalto a pasajeros de transporte público en {l}", "Roban tráiler con mercancía en {l}",
    "Vecinos de {l} denuncian robos a transeúntes por la noche", "Detienen a presunto ladrón de vehículos en {l}",
    "Roban ganado en rancho de {l}", "Balean a hombre durante intento de asalto en {l}",
    "Asaltan a mano armada a repartidor en {l}", "Ladrones saquean vivienda en {l}",
    "Huachicoleros son sorprendidos en {l}", "Reportan intento de secuestro en {l}",
    "Roban autopartes de vehículos estacionados en {l}", "Encuentran camioneta robada abandonada en {l}",
]
IRRELEVANTE = [
    "Inauguran pavimentación de calle en {l}", "Feria patronal de {l} espera miles de visitantes",
    "Entregan apoyos al campo a productores de {l}", "Alcalde de {l} rinde informe de gobierno",
    "Jornada de vacunación en {l} este fin de semana", "Equipo de futbol de {l} gana torneo regional",
    "Rehabilitan el sistema de agua potable en {l}", "Productores de {l} esperan buena cosecha de maíz",
    "Escuela primaria de {l} recibe mobiliario nuevo", "Pronostican heladas para {l} y la región",
    "Realizan desfile cívico en {l}", "Candidatos visitan {l} en cierre de campaña",
    "Abren convocatoria de becas para estudiantes de {l}", "Festival gastronómico reúne a familias de {l}",
    "Instalan nuevas luminarias en {l}", "Ayuntamiento de {l} anuncia programa de reforestación",
    "Capacitan a policías de {l} en derechos humanos", "Sismo se percibe ligeramente en {l}; sin daños",
    "Bloquean vecinos de {l} para exigir obras", "Precio del maíz preocupa a campesinos de {l}",
]
FUERA = [  # hechos reales de otros lugares: no deben entrar aunque hablen de choques o robos
    "Sube el precio de la gasolina en todo el país", "La selección mexicana gana su partido amistoso",
    "Receta fácil de mole poblano para el fin de semana", "Nuevo teléfono sale a la venta en México",
    "Banco de México mantiene la tasa de interés", "Estrenan película mexicana en festival internacional",
]

SUBTIPOS = {
    "vial": [
        ("atropellamiento", ["atropell", "arroll", "embiste a peaton", "peaton"]),
        ("volcadura", ["volcadura", "vuelca", "volco", "volcar"]),
        ("choque_tren", ["tren", "ferroviari", "locomotora"]),
        ("choque_moto", ["motociclista", "motocicleta", "moto "]),
        ("salida_de_camino", ["sale del camino", "salio del camino", "barranca", "derrap"]),
        ("choque", ["choque", "choca", "choco", "colision", "carambola", "impact", "accidente"]),
    ],
    "delito": [
        ("robo_vehiculo", ["robo de vehiculo", "roban camioneta", "roban trailer", "roban auto", "despojan de",
                           "camioneta robada", "robo de camion", "vehiculo robado", "roban tractocamion"]),
        ("robo_motocicleta", ["roban motocicleta", "robo de motocicleta", "roban moto"]),
        ("asalto_transporte", ["transportista", "transporte publico", "pasajeros", "repartidor", "combi"]),
        ("robo_negocio", ["tienda", "negocio", "comercio", "gasolinera", "farmacia"]),
        ("robo_casa", ["vivienda", "casa habitacion", "domicilio"]),
        ("asalto_transeunte", ["asalt", "transeunte", "despoj", "robo", "roban", "ladron"]),
    ],
}


def corpus() -> tuple[list[str], list[str]]:
    rnd = random.Random(7)
    textos, etiquetas = [], []
    for plantillas, etiqueta in ((VIAL, "vial"), (DELITO, "delito"), (IRRELEVANTE, "irrelevante")):
        for p, l in itertools.product(plantillas, LUGARES):
            if rnd.random() < 0.6:
                textos.append(p.format(l=l))
                etiquetas.append(etiqueta)
    textos += FUERA
    etiquetas += ["irrelevante"] * len(FUERA)
    if ETIQUETADAS.exists():
        with ETIQUETADAS.open(encoding="utf-8") as f:
            for fila in csv.DictReader(f):
                if fila.get("texto") and fila.get("etiqueta") in ("vial", "delito", "irrelevante"):
                    textos.append(fila["texto"])
                    etiquetas.append(fila["etiqueta"])
    return textos, etiquetas


def _pipeline() -> Pipeline:
    return Pipeline([
        ("tfidf", FeatureUnion([
            ("palabras", TfidfVectorizer(preprocessor=normalizar, ngram_range=(1, 2), sublinear_tf=True)),
            ("caracteres", TfidfVectorizer(preprocessor=normalizar, analyzer="char_wb", ngram_range=(3, 5),
                                           sublinear_tf=True)),
        ])),
        ("clf", LogisticRegression(max_iter=2000, C=8.0, class_weight="balanced")),
    ])


@lru_cache
def modelo() -> Pipeline:
    x, y = corpus()
    return _pipeline().fit(x, y)


def evaluar() -> float:
    """Exactitud con validación cruzada sobre el corpus (optimista: son titulares de plantilla)."""
    x, y = corpus()
    return float(cross_val_score(_pipeline(), x, y, cv=StratifiedKFold(5, shuffle=True, random_state=7)).mean())


def evaluar_completo() -> dict:
    """
    Ajuste de C con validación cruzada (GridSearchCV) y reporte por clase (precisión,
    exhaustividad y F1) con predicciones fuera de pliegue. Registra el resultado en la bitácora.
    """
    from .. import db, dw
    from ..models import Entrenamiento, Metrica
    x, y = corpus()
    cv = StratifiedKFold(5, shuffle=True, random_state=7)
    rejilla = GridSearchCV(_pipeline(), {"clf__C": [0.5, 2.0, 8.0, 32.0]}, cv=cv, scoring="f1_macro").fit(x, y)
    mejor = rejilla.best_estimator_
    pred = cross_val_predict(_pipeline().set_params(**rejilla.best_params_), x, y, cv=cv)
    rep = classification_report(y, pred, output_dict=True, zero_division=0)
    n_reales = sum(1 for _ in open(ETIQUETADAS, encoding="utf-8")) - 1 if ETIQUETADAS.exists() else 0
    resultado = {"mejor_C": rejilla.best_params_["clf__C"], "f1_macro_cv": float(rejilla.best_score_),
                 "exactitud": float(rep["accuracy"]), "n_textos": len(x), "n_titulares_reales": max(0, n_reales),
                 "por_clase": {k: rep[k] for k in ("vial", "delito", "irrelevante")}}
    ruta, version = dw.guardar_modelo("nlp-noticias", mejor, {"evaluacion": resultado})
    with db.sesion() as s:
        s.query(Entrenamiento).filter(Entrenamiento.modelo == "nlp-noticias").update({"activo": False})
        e = Entrenamiento(modelo="nlp-noticias", version=version, modo="supervisado",
                          algoritmo="TF-IDF + regresión logística", hiperparametros=rejilla.best_params_,
                          n_incidentes=len(x), ruta_artefacto=ruta,
                          notas=f"{resultado['n_titulares_reales']} titulares reales etiquetados en el corpus")
        for C, m, d in zip(rejilla.cv_results_["param_clf__C"], rejilla.cv_results_["mean_test_score"],
                           rejilla.cv_results_["std_test_score"]):
            e.metricas.append(Metrica(variante=f"C={C}", conjunto="validacion_cruzada", metrica="f1_macro_media",
                                      valor=float(m), seleccionada=C == rejilla.best_params_["clf__C"]))
        for clase, vals in resultado["por_clase"].items():
            for k in ("precision", "recall", "f1-score"):
                e.metricas.append(Metrica(variante=clase, conjunto="validacion_cruzada", metrica=k.replace("-score", ""),
                                          valor=float(vals[k])))
        e.metricas.append(Metrica(variante="global", conjunto="validacion_cruzada", metrica="exactitud",
                                  valor=resultado["exactitud"]))
        s.add(e)
    return resultado


def subtipo(categoria: str, texto: str) -> str:
    t = normalizar(texto)
    for nombre, claves in SUBTIPOS.get(categoria, []):
        if any(c in t for c in claves):
            return nombre
    return "otro"


def clasificar(texto: str, umbral: float = 0.55) -> dict:
    m = modelo()
    proba = dict(zip(m.classes_, m.predict_proba([texto])[0]))
    etiqueta = max(proba, key=proba.get)
    if etiqueta != "irrelevante" and proba[etiqueta] < umbral:
        etiqueta = "irrelevante"
    return {
        "categoria": etiqueta,
        "relevante": etiqueta != "irrelevante",
        "confianza": round(float(proba[etiqueta]), 3),
        "tipo": subtipo(etiqueta, texto) if etiqueta != "irrelevante" else None,
    }
