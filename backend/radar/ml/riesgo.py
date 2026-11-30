"""
Aprendizaje supervisado: índice de riesgo 0-100 por celda, día de la semana y hora.

El índice es RELATIVO (compara zonas y horarios dentro del municipio); no es la
probabilidad de sufrir un incidente.

Datos: Nopalucan tiene pocos incidentes con ubicación, así que el modelo también aprende con casos de
otros municipios de Puebla (tablas `celdas_estado` e `incidentes_estado`, ver radar.etl.estado).
Las variables son las mismas en todo el estado (tipo de vía, cruces, luminarias, distancia a
carretera, historial y hora); después del entrenamiento el predictor se recorta a las celdas de
Nopalucan y solo para ellas se calcula la tabla de índices.

Proceso por categoría (vial, delito):
  1. Limpieza (radar.etl.limpieza) y filtro por nivel de confianza (por defecto niveles 1 y 2).
  2. Partición temporal: las variables históricas se calculan con el 70 % más antiguo de los
     incidentes y la variable objetivo (¿hubo incidente?) con el 30 % más reciente.
  3. Partición espacial: el 20 % de las celdas se reserva como conjunto de PRUEBA.
  4. Búsqueda aleatoria de hiperparámetros de XGBoost con validación cruzada agrupada por celda
     (GroupKFold, 3 pliegues) sobre el 80 % restante, optimizando PR-AUC.
  5. Comparación de variantes (línea base sin aprendizaje, regresión logística, Random Forest,
     XGBoost base y XGBoost optimizado) con validación cruzada de 5 pliegues agrupados por celda
     sobre el 80 %. Se elige la de mayor PR-AUC media. El 20 % de PRUEBA, que no interviene en
     ninguna decisión, da la estimación final de desempeño.
  6. La variante elegida se reentrena con todas las celdas, se serializa (joblib) en el Data
     Warehouse y se calcula la tabla completa de índices (inferencia por lotes).

Modos según los datos:
  espaciotemporal  >= min_incidentes_con_hora incidentes con hora: P(incidente | celda, hora) x factor
                   del día de la semana. El día se modela como factor del municipio (no por celda)
                   porque los datos de un municipio no alcanzan para estimar 168 combinaciones por celda.
  espacial+perfil  pocos con hora: P(incidente | celda) x perfil horario oficial (ATUS)
  densidad         muy pocos datos: densidad suavizada, sin entrenamiento
"""
import io
import logging
import time
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

import h3
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, average_precision_score, f1_score, precision_score, recall_score,
                             roc_auc_score)
from sklearn.model_selection import GroupKFold, RandomizedSearchCV, StratifiedKFold, cross_val_score, cross_validate
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

from .. import db, dw
from ..config import ajustes
from ..etl.limpieza import limpiar_incidentes
from ..models import Entrenamiento, Metrica

log = logging.getLogger("radar.riesgo")
ORDEN_VIA = {"sin_via": 0, "camino": 1, "calle": 2, "primaria": 3, "carretera": 4}
ESPACIALES = ["tipo_via", "dist_carretera_m", "long_vias_m", "n_cruces", "cruce_ferroviario", "luminarias",
              "en_localidad", "hist_celda", "hist_vecinas", "hist_otra_categoria"]
TEMPORALES = ["hora_sin", "hora_cos", "noche", "hist_celda_hora", "hist_vecinas_hora", "hist_hora_municipio"]
MIN_POSITIVOS = 8
LINEA_BASE = "Línea base: historial (sin aprendizaje)"
ESPACIO_BUSQUEDA = {
    "max_depth": [2, 3, 4, 5, 6],
    "learning_rate": [0.03, 0.05, 0.08, 0.12],
    "n_estimators": [150, 250, 400],
    "min_child_weight": [1, 2, 5, 10],
    "subsample": [0.7, 0.8, 1.0],
    "colsample_bytree": [0.6, 0.8, 1.0],
    "reg_lambda": [0.5, 1.0, 2.0, 5.0],
}


# ----------------------------------------------------------------------------- variables
def _xgb(pos: int, neg: int, **params) -> XGBClassifier:
    base = dict(n_estimators=250, max_depth=4, learning_rate=0.06, subsample=0.8, colsample_bytree=0.8,
                min_child_weight=2, reg_lambda=2.0)
    base.update(params)
    return XGBClassifier(**base, scale_pos_weight=min(30.0, max(1.0, neg / max(pos, 1)) ** 0.5),
                         tree_method="hist", eval_metric="logloss", n_jobs=4, random_state=104)


def _leer(con):
    """
    Celdas e incidentes para entrenar. Las celdas de Nopalucan llevan `objetivo = True`; si hay casos
    de otros municipios de Puebla (tablas *_estado), se agregan con `objetivo = False`: el modelo
    aprende con todos y el índice solo se calcula y se muestra para Nopalucan.
    """
    a = ajustes()
    columnas = ["h3", "tipo_vialidad", "dist_carretera_m", "long_vias_m", "n_cruces", "cruce_ferroviario",
                "luminarias", "en_localidad"]
    celdas = pd.DataFrame(con.execute(
        """SELECT h3, tipo_vialidad, dist_carretera_m, long_vias_m, n_cruces, cruce_ferroviario, luminarias,
                  localidad IS NOT NULL AS en_localidad
           FROM celdas
           WHERE tipo_vialidad <> 'sin_via' OR h3 IN (SELECT h3 FROM incidentes WHERE h3 IS NOT NULL)
           ORDER BY h3"""
    ).fetchall(), columns=columnas).assign(objetivo=True)
    filtro = """WHERE {estado} categoria IN ('vial', 'delito')
                  AND nivel_confianza <= %s AND COALESCE(confianza_geo, 1) >= 0.4
                  AND ocurrido_en >= now() - make_interval(months => %s)"""
    cols_inc = ["h3", "categoria", "tipo", "ocurrido_en", "hora_conocida"]
    inc = pd.DataFrame(con.execute(
        "SELECT h3, categoria, tipo, ocurrido_en, hora_conocida FROM incidentes "
        + filtro.format(estado="estado = 'publicado' AND"),
        (a.niveles_para_modelos, a.meses_historial),
    ).fetchall(), columns=cols_inc).assign(objetivo=True)

    info_estado = {"usado": False}
    if a.entrenar_con_estado:
        propias = set(celdas["h3"])
        c_est = pd.DataFrame(con.execute(
            """SELECT h3, tipo_vialidad, dist_carretera_m, long_vias_m, n_cruces, cruce_ferroviario, luminarias,
                      localidad IS NOT NULL AS en_localidad
               FROM celdas_estado
               WHERE tipo_vialidad <> 'sin_via' OR h3 IN (SELECT h3 FROM incidentes_estado)
               ORDER BY h3"""
        ).fetchall(), columns=columnas)
        i_est = pd.DataFrame(con.execute(
            "SELECT h3, categoria, tipo, ocurrido_en, hora_conocida, municipio FROM incidentes_estado "
            + filtro.format(estado=""),
            (a.niveles_para_modelos, a.meses_historial),
        ).fetchall(), columns=cols_inc + ["municipio"])
        c_est = c_est[~c_est["h3"].isin(propias)]
        i_est = i_est[i_est["h3"].isin(set(c_est["h3"]))]
        if len(c_est) and len(i_est):
            info_estado = {"usado": True, "celdas": int(len(c_est)), "incidentes": int(len(i_est)),
                           "municipios": int(i_est["municipio"].nunique())}
            celdas = pd.concat([celdas, c_est.assign(objetivo=False)], ignore_index=True)
            inc = pd.concat([inc, i_est.drop(columns="municipio").assign(objetivo=False)], ignore_index=True)

    objetivo = inc["objetivo"].to_numpy() if len(inc) else np.array([], dtype=bool)
    inc, calidad = limpiar_incidentes(inc, set(celdas["h3"]) if len(celdas) else set())
    calidad["estado"] = info_estado
    calidad["incidentes_nopalucan"] = int(objetivo.sum())
    if len(inc):
        local = pd.to_datetime(inc["ocurrido_en"], utc=True).dt.tz_convert(ZoneInfo(a.zona_horaria))
        inc["ts"], inc["hora"], inc["dia"] = local, local.dt.hour, local.dt.weekday
    db.guardar_meta(con, "calidad_datos", calidad)
    return celdas.reset_index(drop=True), inc, calidad


def _historia(celdas: pd.DataFrame, inc: pd.DataFrame, otra: pd.DataFrame, meses: float):
    """Ingeniería de atributos: tasas mensuales por celda, vecinas (anillo H3) y franja horaria."""
    pos = {h: i for i, h in enumerate(celdas["h3"])}
    n = len(celdas)
    vecinas = [[pos[v] for v in h3.grid_disk(h, 1) if v != h and v in pos] for h in celdas["h3"]]

    def conteo(df):
        c = np.zeros(n)
        if len(df):
            for h, k in df["h3"].value_counts().items():
                if h in pos:
                    c[pos[h]] = k
        return c

    cel, cel_otra = conteo(inc), conteo(otra)
    vec = np.array([cel[v].sum() if v else 0.0 for v in vecinas])
    hora = np.zeros((n, 24))
    con_hora = inc[inc["hora_conocida"]] if len(inc) else inc
    for h, hr in zip(con_hora.get("h3", []), con_hora.get("hora", [])):
        if h in pos:
            hora[pos[h], int(hr)] += 1
    hora_s = hora + 0.6 * (np.roll(hora, 1, axis=1) + np.roll(hora, -1, axis=1))   # ventana circular de ±1 h
    hora_vec = np.array([hora_s[v].sum(axis=0) if v else np.zeros(24) for v in vecinas])
    mun = hora.sum(axis=0)
    mun = (mun + 1) / (mun.sum() + 24)
    esp = pd.DataFrame({
        "tipo_via": celdas["tipo_vialidad"].map(ORDEN_VIA).astype(float),
        "dist_carretera_m": celdas["dist_carretera_m"].astype(float).clip(upper=20000),
        "long_vias_m": celdas["long_vias_m"].astype(float),
        "n_cruces": celdas["n_cruces"].astype(float),
        "cruce_ferroviario": celdas["cruce_ferroviario"].astype(float),
        "luminarias": celdas["luminarias"].astype(float),
        "en_localidad": celdas["en_localidad"].astype(float),
        "hist_celda": cel / meses, "hist_vecinas": vec / meses, "hist_otra_categoria": cel_otra / meses,
    })
    return esp, hora_s / meses, hora_vec / meses, mun


def _matriz(esp: pd.DataFrame, hora_s, hora_vec, mun) -> pd.DataFrame:
    """Una fila por (celda, hora), ordenadas celda > hora."""
    n = len(esp)
    x = esp.loc[esp.index.repeat(24)].reset_index(drop=True)
    h = np.tile(np.arange(24), n)
    x["hora_sin"], x["hora_cos"] = np.sin(2 * np.pi * h / 24), np.cos(2 * np.pi * h / 24)
    x["noche"] = ((h >= 20) | (h <= 5)).astype(float)
    x["hist_celda_hora"] = np.asarray(hora_s).ravel()
    x["hist_vecinas_hora"] = np.asarray(hora_vec).ravel()
    x["hist_hora_municipio"] = mun[h]
    return x[ESPACIALES + TEMPORALES]


def _peso_dia(inc: pd.DataFrame) -> np.ndarray:
    """Factor por día de la semana (media 1) a partir de las fechas de todos los incidentes."""
    if not len(inc):
        return np.ones(7)
    c = np.bincount(inc["dia"].astype(int), minlength=7) + 5.0   # suavizado de Laplace
    return c / c.mean()


def _meses(df: pd.DataFrame) -> float:
    if len(df) < 2:
        return 1.0
    return max(1.0, (df["ts"].max() - df["ts"].min()).days / 30.4)


def _perfil(con, categoria: str, inc: pd.DataFrame):
    """Peso por (día, hora) con media 1, su fuente, o (None, None) si no hay base para estimarlo."""
    filas = con.execute(
        "SELECT dia_semana, hora, peso, fuente FROM perfil_temporal WHERE categoria = %s", (categoria,)
    ).fetchall()
    if filas:
        w = np.ones((7, 24))
        for f in filas:
            w[f["dia_semana"], f["hora"]] = f["peso"]
        return w / w.mean(), filas[0]["fuente"]
    con_hora = inc[inc["hora_conocida"]] if len(inc) else inc
    if len(con_hora) >= 30:
        ph = np.bincount(con_hora["hora"], minlength=24) + 2.0
        ph = (ph + np.roll(ph, 1) + np.roll(ph, -1)) / 3
        pd_ = np.bincount(con_hora["dia"], minlength=7) + 5.0
        w = np.outer(pd_ / pd_.mean(), ph / ph.mean())
        return w / w.mean(), "incidentes con hora conocida"
    return None, None


# ----------------------------------------------------------------------------- predictor
@dataclass
class PredictorRiesgo:
    """Objeto que se serializa con joblib y que la API carga para hacer inferencia en línea."""
    categoria: str
    modo: str
    algoritmo: str
    h3: list[str]
    esp: pd.DataFrame
    hs: np.ndarray
    hv: np.ndarray
    mun: np.ndarray
    modelo: object | None = None
    usa_temporales: bool = False
    perfil: np.ndarray | None = None
    peso_dia: np.ndarray | None = None
    p_densidad: np.ndarray | None = None
    base: float = 0.0
    tope: float = 1.0
    version: str = ""
    _pos: dict = field(default_factory=dict, repr=False)

    def __post_init__(self):
        self._pos = {h: i for i, h in enumerate(self.h3)}

    def recortar(self, idx) -> None:
        """Se queda solo con las celdas `idx` (las de Nopalucan) antes de guardarse."""
        idx = np.asarray(idx, dtype=int)
        self.h3 = [self.h3[i] for i in idx]
        self.esp = self.esp.iloc[idx].reset_index(drop=True)
        self.hs, self.hv = np.asarray(self.hs)[idx], np.asarray(self.hv)[idx]
        if self.p_densidad is not None:
            self.p_densidad = np.asarray(self.p_densidad)[idx]
        self.__post_init__()

    def indices(self, celdas) -> list[int]:
        return [self._pos[c] for c in celdas if c in self._pos]

    def probabilidad(self, idx) -> np.ndarray:
        idx = np.asarray(idx, dtype=int)
        n = len(idx)
        if n == 0:
            return np.zeros((0, 7, 24))
        if self.modelo is not None and self.usa_temporales:
            x = _matriz(self.esp.iloc[idx].reset_index(drop=True), self.hs[idx], self.hv[idx], self.mun)
            p = self.modelo.predict_proba(x)[:, 1].reshape(n, 24)
            p = 0.5 * p + 0.25 * (np.roll(p, 1, axis=1) + np.roll(p, -1, axis=1))  # suavizado entre horas
            wd = self.peso_dia if self.peso_dia is not None else np.ones(7)
            return p[:, None, :] * wd[None, :, None]
        if self.modelo is not None:
            pc = self.modelo.predict_proba(self.esp.iloc[idx][ESPACIALES])[:, 1]
        else:
            pc = self.p_densidad[idx]
        w = self.perfil if self.perfil is not None else np.ones((7, 24))
        return pc[:, None, None] * w[None, :, :]

    def a_score(self, p: np.ndarray) -> np.ndarray:
        if self.tope <= self.base:
            return np.zeros(p.shape, dtype=int)
        return np.round(100 * np.sqrt(np.clip((p - self.base) / (self.tope - self.base), 0, 1))).astype(int)

    def ajustar_escala(self, p: np.ndarray) -> None:
        """Escala relativa al municipio: la mediana vale 0 y el percentil 99.9 vale 100."""
        self.base, self.tope = float(np.quantile(p, 0.50)), float(np.quantile(p, 0.999))

    def scores(self, idx) -> np.ndarray:
        return self.a_score(self.probabilidad(idx))

    def curva(self, h3_celda: str, dia: int) -> list[int] | None:
        """Índice de las 24 horas de un día para una celda (o None si la celda no se modela)."""
        i = self.indices([h3_celda])
        return self.scores(i)[0, dia].tolist() if i else None


# ----------------------------------------------------------------------------- evaluación
def _metricas(y: np.ndarray, p: np.ndarray) -> dict:
    """Métricas en PRUEBA. Umbral operativo: se marca como alerta el 5 % de filas con mayor índice."""
    corte5, corte10 = np.quantile(p, 0.95), np.quantile(p, 0.90)
    alerta = (p >= corte5).astype(int)
    if y.sum() == 0 or y.sum() == len(y):
        return {}
    return {
        "roc_auc": float(roc_auc_score(y, p)),
        "pr_auc": float(average_precision_score(y, p)),
        "f1_top5": float(f1_score(y, alerta, zero_division=0)),
        "precision_top5": float(precision_score(y, alerta, zero_division=0)),
        "recall_top5": float(recall_score(y, alerta, zero_division=0)),
        "exactitud_top5": float(accuracy_score(y, alerta)),
        "captura_top10": float(y[p >= corte10].sum() / y.sum()),
    }


def _variantes(pos: int, neg: int) -> dict:
    return {
        "Regresión logística": make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000, C=1.0,
                                                                                class_weight="balanced")),
        # Con muchas filas (datos del estado) cada árbol usa una submuestra para que el tiempo sea razonable
        "Random Forest": RandomForestClassifier(n_estimators=150, min_samples_leaf=20, max_features="sqrt",
                                                max_samples=min(1.0, 30000 / max(1, pos + neg)),
                                                class_weight="balanced_subsample", n_jobs=4, random_state=104),
        "XGBoost (base)": _xgb(pos, neg),
    }


def _comparar(x: pd.DataFrame, y: np.ndarray, grupos: np.ndarray, linea_base: np.ndarray, espaciotemporal: bool):
    """Entrena variantes en el 80 % de las celdas y las evalúa en el 20 % restante."""
    a = ajustes()
    rng = np.random.default_rng(104)
    unicos = np.unique(grupos)
    prueba = np.isin(grupos, rng.choice(unicos, size=max(1, len(unicos) // 5), replace=False))
    tr, te = ~prueba, prueba
    res = {"filas_prueba": int(te.sum()), "positivos_prueba": int(y[te].sum()),
           "prevalencia_prueba": float(y[te].mean()) if te.any() else None, "variantes": {}, "cv": {}}
    if y[te].sum() < 3 or y[tr].sum() < MIN_POSITIVOS:
        res["nota"] = "Pocos positivos para evaluar en un conjunto de prueba independiente."
        return res, None, {}
    pos, neg = int(y[tr].sum()), int((1 - y[tr]).sum())
    res["variantes"][LINEA_BASE] = _metricas(y[te], linea_base[te])
    candidatos = _variantes(pos, neg)

    # Búsqueda de hiperparámetros con validación cruzada (pliegues agrupados por celda)
    mejores = {}
    if a.busqueda_iteraciones > 0 and pos >= 20:
        cv = GroupKFold(n_splits=3) if espaciotemporal else StratifiedKFold(3, shuffle=True, random_state=104)
        kw = {"groups": grupos[tr]} if espaciotemporal else {}
        t0 = time.time()
        base_cv = cross_val_score(_xgb(pos, neg), x[tr], y[tr], cv=cv, scoring="average_precision", **kw)
        busqueda = RandomizedSearchCV(_xgb(pos, neg), ESPACIO_BUSQUEDA, n_iter=a.busqueda_iteraciones,
                                      scoring="average_precision", cv=cv, random_state=104, n_jobs=1, refit=False)
        busqueda.fit(x[tr], y[tr], **kw)
        i = busqueda.best_index_
        mejores = busqueda.best_params_
        res["cv"] = {
            "pliegues": 3, "combinaciones": a.busqueda_iteraciones, "segundos": round(time.time() - t0, 1),
            "pr_auc_cv_base_media": float(base_cv.mean()), "pr_auc_cv_base_desv": float(base_cv.std()),
            "pr_auc_cv_optimizado_media": float(busqueda.cv_results_["mean_test_score"][i]),
            "pr_auc_cv_optimizado_desv": float(busqueda.cv_results_["std_test_score"][i]),
        }
        candidatos["XGBoost (optimizado)"] = _xgb(pos, neg, **mejores)

    # Validación cruzada de todas las variantes (5 pliegues agrupados) para elegir
    cv5 = GroupKFold(n_splits=5) if espaciotemporal else StratifiedKFold(5, shuffle=True, random_state=104)
    kw5 = {"groups": grupos[tr]} if espaciotemporal else {}
    xtr, ytr = x[tr].reset_index(drop=True), y[tr]
    res["cv_variantes"] = {}
    roc_b, pr_b = [], []
    for _, idx_val in cv5.split(xtr, ytr, **kw5):
        if 0 < ytr[idx_val].sum() < len(idx_val):
            roc_b.append(roc_auc_score(ytr[idx_val], linea_base[tr][idx_val]))
            pr_b.append(average_precision_score(ytr[idx_val], linea_base[tr][idx_val]))
    res["cv_variantes"][LINEA_BASE] = {"roc_auc_media": float(np.mean(roc_b)), "roc_auc_desv": float(np.std(roc_b)),
                                       "pr_auc_media": float(np.mean(pr_b)), "pr_auc_desv": float(np.std(pr_b))}
    for nombre, est in candidatos.items():
        cvr = cross_validate(clone(est), xtr, ytr, cv=cv5, scoring=["roc_auc", "average_precision"], **kw5)
        res["cv_variantes"][nombre] = {
            "roc_auc_media": float(cvr["test_roc_auc"].mean()), "roc_auc_desv": float(cvr["test_roc_auc"].std()),
            "pr_auc_media": float(cvr["test_average_precision"].mean()),
            "pr_auc_desv": float(cvr["test_average_precision"].std())}
        modelo = clone(est).fit(x[tr], y[tr])
        res["variantes"][nombre] = _metricas(y[te], modelo.predict_proba(x[te])[:, 1])
    elegida = max(candidatos, key=lambda k: res["cv_variantes"][k]["pr_auc_media"])
    res["elegida"] = elegida
    return res, candidatos[elegida], mejores


def _muestra_controles(y: np.ndarray, maximo: int) -> np.ndarray | None:
    """
    Índices con todos los positivos y una muestra de negativos para no pasar de `maximo` filas.
    Muestrear controles no cambia el ORDEN de las predicciones (el índice es relativo), pero sí la
    prevalencia del conjunto de prueba: la PR-AUC se reporta junto con la fracción muestreada.
    """
    if maximo <= 0 or len(y) <= maximo:
        return None
    pos = np.flatnonzero(y == 1)
    neg = np.flatnonzero(y == 0)
    k = max(maximo - len(pos), len(pos))
    elegidos = np.random.default_rng(104).choice(neg, size=min(k, len(neg)), replace=False)
    return np.sort(np.concatenate([pos, elegidos]))


# ----------------------------------------------------------------------------- entrenamiento
def entrenar_categoria(con, categoria: str, celdas: pd.DataFrame, inc_todos: pd.DataFrame,
                       calidad: dict | None = None) -> dict:
    a = ajustes()
    inc = inc_todos[inc_todos["categoria"] == categoria] if len(inc_todos) else inc_todos
    otra = inc_todos[inc_todos["categoria"] != categoria] if len(inc_todos) else inc_todos
    n, n_hora = len(inc), int(inc["hora_conocida"].sum()) if len(inc) else 0
    n_est = int((~inc["objetivo"].astype(bool)).sum()) if len(inc) and "objetivo" in inc else 0
    nc = len(celdas)
    if nc == 0:
        raise RuntimeError("No hay celdas. Ejecuta `radar osm`.")
    pos = {h: i for i, h in enumerate(celdas["h3"])}
    esp_t, hs_t, hv_t, mun_t = _historia(celdas, inc, otra, _meses(inc))
    pred = PredictorRiesgo(categoria=categoria, modo="sin_datos", algoritmo="ninguno", h3=list(celdas["h3"]),
                           esp=esp_t, hs=hs_t, hv=hv_t, mun=mun_t, p_densidad=np.zeros(nc))
    info = {"categoria": categoria, "n_incidentes": n, "n_con_hora": n_hora, "n_estado": n_est,
            "n_nopalucan": n - n_est, "evaluacion": {}, "hiperparametros": {},
            "variacion_horaria": False, "notas": ""}

    corte = inc["ts"].quantile(0.7) if n >= 20 else None
    antes = inc[inc["ts"] <= corte] if corte is not None else inc
    despues = inc[inc["ts"] > corte] if corte is not None else inc.iloc[0:0]
    otra_antes = otra[otra["ts"] <= corte] if corte is not None and len(otra) else otra
    dataset = None

    if n_hora >= a.min_incidentes_con_hora and corte is not None:
        # ----- Modo espaciotemporal
        esp, hs, hv, mun = _historia(celdas, antes, otra_antes, _meses(antes))
        x = _matriz(esp, hs, hv, mun)
        y = np.zeros((nc, 24), dtype=int)
        dh = despues[despues["hora_conocida"]]
        for h, hr in zip(dh["h3"], dh["hora"]):
            if h in pos:
                y[pos[h], int(hr)] = 1
        y = y.ravel()
        if y.sum() >= MIN_POSITIVOS:
            grupos = np.repeat(np.arange(nc), 24)
            base = (x["hist_celda_hora"] + 0.3 * x["hist_vecinas_hora"] + 0.05 * x["hist_celda"]).to_numpy()
            sel = _muestra_controles(y, a.max_filas_entrenamiento)
            if sel is not None:
                # Con muchas celdas del estado: todos los positivos y una muestra aleatoria de los ceros
                info["muestreo_controles"] = round(float((y[sel] == 0).sum() / max(1, (y == 0).sum())), 4)
                x, y, grupos, base = x.iloc[sel].reset_index(drop=True), y[sel], grupos[sel], base[sel]
            ev, est, mejores = _comparar(x, y, grupos, base, espaciotemporal=True)
            if sel is not None:
                ev["muestreo_controles"] = info["muestreo_controles"]
            est = est if est is not None else _xgb(int(y.sum()), int((1 - y).sum()))
            modelo = clone(est).fit(x, y)
            pred.modelo, pred.usa_temporales, pred.modo = modelo, True, "espaciotemporal"
            pred.peso_dia = _peso_dia(inc)
            pred.algoritmo = ev.get("elegida", "XGBoost (base)")
            info.update(evaluacion=ev, hiperparametros=mejores, variacion_horaria=True)
            dataset = x.astype("float32").assign(objetivo=y, celda=celdas["h3"].to_numpy()[grupos])
    if pred.modelo is None and n > 0:
        # ----- Modo espacial (+ perfil horario) o densidad
        if corte is not None:
            esp, _, _, _ = _historia(celdas, antes, otra_antes, _meses(antes))
            y = np.isin(celdas["h3"], despues["h3"].unique()).astype(int)
            if MIN_POSITIVOS <= y.sum() < nc:
                base = (esp["hist_celda"] + 0.4 * esp["hist_vecinas"]).to_numpy()
                ev, est, mejores = _comparar(esp[ESPACIALES], y, np.arange(nc), base, espaciotemporal=False)
                if est is not None:
                    pred.modelo = clone(est).fit(esp[ESPACIALES], y)
                    pred.algoritmo = ev["elegida"]
                info.update(evaluacion=ev, hiperparametros=mejores)
                dataset = esp[ESPACIALES].astype("float32").assign(objetivo=y, celda=celdas["h3"].to_numpy())
        if pred.modelo is None:
            pred.p_densidad = (esp_t["hist_celda"] + 0.4 * esp_t["hist_vecinas"]).to_numpy()
            pred.algoritmo = "densidad"
        w, fuente = _perfil(con, categoria, inc)
        pred.perfil = w
        pred.modo = "espacial+perfil" if fuente else "espacial"
        info["variacion_horaria"] = fuente is not None
        info["notas"] = (f"Variación por día y hora tomada de: {fuente}." if fuente else
                         "Sin base para estimar la variación por hora: el índice es igual a todas horas.")
    elif n == 0:
        info["notas"] = "Aún no hay incidentes con ubicación para esta categoría."

    # El modelo aprendió con todas las celdas; el índice se calcula y se guarda solo para Nopalucan
    obj = np.where(celdas["objetivo"].to_numpy())[0] if "objetivo" in celdas else np.arange(nc)
    pred.recortar(obj)
    celdas_obj = celdas.iloc[obj].reset_index(drop=True)
    if pred.modo != "sin_datos" and len(obj):
        p = pred.probabilidad(np.arange(len(obj)))
        pred.ajustar_escala(p.ravel())
        scores = pred.a_score(p)
    else:
        scores = np.zeros((len(obj), 7, 24), dtype=int)
    if pred.usa_temporales and hasattr(pred.modelo, "feature_importances_"):
        imp = sorted(zip(ESPACIALES + TEMPORALES, pred.modelo.feature_importances_), key=lambda t: -t[1])[:5]
        info["notas"] = "Variables más importantes: " + ", ".join(f"{k} ({v:.2f})" for k, v in imp)
    info.update(modo=pred.modo, algoritmo=pred.algoritmo)
    if n_est:
        info["notas"] = (f"Entrenado con {n} casos: {n - n_est} de Nopalucan y {n_est} de otros municipios de "
                         f"Puebla ({int((~celdas['objetivo']).sum())} celdas). " + (info["notas"] or ""))

    if dataset is not None:
        dw.guardar_tabla(f"dataset_riesgo_{categoria}", dataset)
    ruta, version = dw.guardar_modelo(f"riesgo-{categoria}", pred, {
        "categoria": categoria, "modo": pred.modo, "algoritmo": pred.algoritmo, "variables": ESPACIALES + TEMPORALES,
        "evaluacion": info["evaluacion"], "hiperparametros": info["hiperparametros"], "calidad_datos": calidad,
        "casos_nopalucan": n - n_est, "casos_otros_municipios": n_est})
    pred.version = version
    info.update(version=version, ruta_artefacto=ruta)
    _guardar_tabla_riesgo(con, celdas_obj, scores, categoria)
    _bitacora(info)
    info["filas"] = int((scores > 0).sum())
    return info


def _guardar_tabla_riesgo(con, celdas: pd.DataFrame, scores: np.ndarray, cat: str) -> None:
    con.execute("DELETE FROM riesgo_celda WHERE categoria = %s", (cat,))
    i, d, h = np.nonzero(scores)
    df = pd.DataFrame({"h3": celdas["h3"].to_numpy()[i], "categoria": cat, "dia": d, "hora": h, "score": scores[i, d, h]})
    bufer = io.StringIO()
    df.to_csv(bufer, index=False, header=False)
    with con.cursor() as cur, cur.copy(
        "COPY riesgo_celda (h3, categoria, dia_semana, hora, score) FROM STDIN (FORMAT csv)"
    ) as copia:
        copia.write(bufer.getvalue())


def _bitacora(info: dict) -> None:
    """Registra el entrenamiento y sus métricas con el ORM; desactiva la versión anterior."""
    nombre = f"riesgo-{info['categoria']}"
    ev = info["evaluacion"]
    with db.sesion() as s:
        s.query(Entrenamiento).filter(Entrenamiento.modelo == nombre).update({"activo": False})
        e = Entrenamiento(modelo=nombre, version=info["version"], modo=info["modo"], algoritmo=info["algoritmo"],
                          hiperparametros=info["hiperparametros"], n_incidentes=info["n_incidentes"],
                          n_con_hora=info["n_con_hora"], variacion_horaria=info["variacion_horaria"],
                          ruta_artefacto=info["ruta_artefacto"], notas=info["notas"], activo=True)
        for variante, mets in ev.get("variantes", {}).items():
            for k, v in mets.items():
                e.metricas.append(Metrica(variante=variante, conjunto="prueba", metrica=k, valor=v,
                                          seleccionada=variante == ev.get("elegida")))
        for k, v in ev.get("cv", {}).items():
            e.metricas.append(Metrica(variante="XGBoost", conjunto="busqueda_hiperparametros", metrica=k, valor=v))
        for variante, mets in ev.get("cv_variantes", {}).items():
            for k, v in mets.items():
                e.metricas.append(Metrica(variante=variante, conjunto="validacion_cruzada", metrica=k, valor=v,
                                          seleccionada=variante == ev.get("elegida")))
        for k in ("filas_prueba", "positivos_prueba", "prevalencia_prueba"):
            if ev.get(k) is not None:
                e.metricas.append(Metrica(variante="datos", conjunto="prueba", metrica=k, valor=ev[k]))
        s.add(e)


def entrenar(con) -> list[dict]:
    celdas, inc, calidad = _leer(con)
    con.commit()
    return [entrenar_categoria(con, c, celdas, inc, calidad) for c in ("vial", "delito")]


_cache: dict[str, PredictorRiesgo] = {}


def predictor(categoria: str) -> PredictorRiesgo | None:
    """Modelo serializado activo; se recarga del Data Warehouse cuando cambia la versión."""
    with db.sesion() as s:
        version = s.query(Entrenamiento.version).filter(Entrenamiento.modelo == f"riesgo-{categoria}",
                                                        Entrenamiento.activo.is_(True)).scalar()
    actual = _cache.get(categoria)
    if version is None:
        return None
    if actual is None or actual.version != version:
        obj = dw.cargar_modelo(f"riesgo-{categoria}")
        if obj is None:
            return None
        obj.version = version
        _cache[categoria] = obj
    return _cache[categoria]
