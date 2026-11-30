"""
Carga de datos oficiales agregados (sin coordenadas):

* SESNSP, incidencia delictiva municipal: CSV "Municipal-Delitos-..." del Secretariado Ejecutivo.
* ATUS-INEGI, accidentes de tránsito en zonas urbanas y suburbanas: CSV anual de microdatos.

Ninguna de las dos fuentes indica calle ni coordenadas. Se usan para (1) mostrar el
contexto mensual del municipio y (2) estimar el perfil por día y hora de los accidentes.
"""
import logging

import numpy as np
import pandas as pd

from pathlib import Path

from .. import db, dw
from ..config import ajustes
from ..geo import normalizar

log = logging.getLogger("radar.oficiales")
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]
DIAS = {"lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3, "viernes": 4, "sabado": 5, "domingo": 6}
PESO_PREVIO = 200  # accidentes "virtuales" del perfil estatal que suavizan el municipal


def _codificacion(ruta: str) -> str:
    """UTF-8 si todo el archivo es UTF-8 válido; si no, Latin-1 (los CSV del SESNSP usan ambas)."""
    try:
        with open(ruta, encoding="utf-8") as f:
            while f.read(1 << 20):
                pass
        return "utf-8"
    except UnicodeDecodeError:
        return "latin-1"


def _leer(ruta: str, **kw):
    return pd.read_csv(ruta, encoding=_codificacion(ruta), low_memory=False, **kw)


def _columnas(df) -> dict:
    return {normalizar(c).replace(".", "").replace(" ", "_"): c for c in df.columns}


class NoMunicipal(ValueError):
    """El archivo no es de incidencia delictiva municipal del SESNSP."""


def cargar_sesnsp(con, ruta: str) -> dict:
    """
    Carga el CSV de incidencia delictiva del fuero común A NIVEL MUNICIPAL del SESNSP
    (columnas Año, Cve. Municipio, Subtipo de delito y una por mes) y guarda solo Nopalucan.
    Rechaza los archivos estatales. Cada carga reemplaza solo los años que trae el archivo.

    Meses aún no publicados: el SESNSP los rellena con 0. Si un mes suma 0 en TODO el país,
    se considera no publicado y se descarta (no es un cero real).
    """
    a = ajustes()
    clave_mun = a.cve_ent * 1000 + a.cve_mun
    partes, suma_nacional, meses_col = [], None, None
    for trozo in _leer(ruta, chunksize=200_000):
        col = _columnas(trozo)
        c_mun = col.get("cve_municipio") or col.get("clave_municipio") or col.get("cve_mun")
        c_anio, c_sub = col.get("ano") or col.get("anio"), col.get("subtipo_de_delito")
        if not (c_anio and c_sub):
            raise NoMunicipal(f"No parece un archivo de incidencia delictiva del SESNSP. Columnas: {list(trozo.columns)}")
        if not c_mun:
            raise NoMunicipal("Es un archivo ESTATAL (no tiene la columna «Cve. Municipio»). Descarga el archivo de "
                              "incidencia delictiva del fuero común a nivel MUNICIPAL.")
        meses_col = [col[m] for m in MESES if m in col]
        valores = trozo[meses_col].apply(pd.to_numeric, errors="coerce").fillna(0)
        suma_nacional = valores.sum() if suma_nacional is None else suma_nacional + valores.sum()
        sel = trozo[pd.to_numeric(trozo[c_mun], errors="coerce") == clave_mun]
        if len(sel):
            largo = sel.melt(id_vars=[c_anio, c_sub], value_vars=meses_col, var_name="mes", value_name="total")
            largo.columns = ["anio", "concepto", "mes", "total"]
            partes.append(largo)
    if not partes:
        raise ValueError(f"No se encontraron filas del municipio {clave_mun} en {ruta}")
    publicados = {m for m in meses_col if suma_nacional[m] > 0}
    total = pd.concat(partes)
    total = total[total["mes"].isin(publicados)]
    total["mes"] = total["mes"].map(lambda m: MESES.index(normalizar(m)) + 1)
    total["total"] = pd.to_numeric(total["total"], errors="coerce")
    total = total.dropna(subset=["total"]).groupby(["anio", "mes", "concepto"], as_index=False)["total"].sum()
    anios = sorted(int(x) for x in total["anio"].unique())
    dw.guardar_crudo("sesnsp", Path(ruta).stem, Path(ruta).read_bytes(), "csv")
    con.execute("DELETE FROM estadistica_mensual WHERE fuente = 'sesnsp_estatal'")   # restos de versiones previas
    con.execute("DELETE FROM estadistica_mensual WHERE fuente = 'sesnsp' AND anio = ANY(%s)", (anios,))
    with con.cursor() as cur:
        cur.executemany(
            "INSERT INTO estadistica_mensual (fuente, anio, mes, concepto, total) VALUES ('sesnsp', %s, %s, %s, %s)",
            [(int(r.anio), int(r.mes), str(r.concepto), int(r.total)) for r in total.itertuples()],
        )
    con.commit()
    return {"archivo": Path(ruta).name, "anios": anios, "meses_publicados": len(publicados),
            "delitos_nopalucan": int(total["total"].sum()),
            "metodologia": "RNID (nueva, desde 2026)" if min(anios) >= 2026 else "anterior (hasta 2025)"}


class NoATUS(ValueError):
    """El archivo no es de microdatos ATUS-INEGI."""


COLUMNAS_ATUS = {"id", "id_entidad", "id_municipio", "cve_ent", "cve_mun", "anio", "mes", "dia", "id_dia", "id_hora", "hora",
                 "diasemana",
                 "tipaccid", "latitud", "longitud", "calle1", "calle2", "carretera"}
# Catálogo TIPACCID de ATUS-INEGI
TIPOS_ACCIDENTE = {
    1: ("Colisión con vehículo automotor", "choque"), 2: ("Colisión con peatón (atropellamiento)", "atropellamiento"),
    3: ("Colisión con animal", "choque"), 4: ("Colisión con objeto fijo", "choque"), 5: ("Volcadura", "volcadura"),
    6: ("Caída de pasajero", "otro"), 7: ("Salida del camino", "salida_de_camino"), 8: ("Incendio", "otro"),
    9: ("Colisión con ferrocarril", "choque_tren"), 10: ("Colisión con motocicleta", "choque_moto"),
    11: ("Colisión con ciclista", "choque"), 12: ("Otro", "otro"),
}


def _norm_col(c: str) -> str:
    return normalizar(c).replace(".", "").replace(" ", "_")


def _tabla_dia_hora(d: pd.DataFrame) -> list[list[int]]:
    t = np.zeros((7, 24), dtype=int)
    for (dia, hora), n in d.groupby(["dia", "hora"]).size().items():
        t[int(dia), int(hora)] = n
    return t.tolist()


def _dia(valor) -> int | None:
    """DIASEMANA viene como texto ("Lunes") en los microdatos y como número 1-7 (1 = lunes) en la base georreferenciada."""
    t = normalizar(str(valor))
    if t.isdigit():
        n = int(t)
        return n - 1 if 1 <= n <= 7 else None
    return DIAS.get(t)


def _tipo_accidente(valor) -> tuple[str, str]:
    try:
        return TIPOS_ACCIDENTE.get(int(float(valor)), (str(valor), "otro"))
    except (TypeError, ValueError):
        return (str(valor), "otro")


def cargar_atus_archivo(con, ruta: str) -> dict:
    """
    Carga UN archivo anual de ATUS-INEGI en cualquiera de sus dos formatos:
      * microdatos:          ID_ENTIDAD, ID_MUNICIPIO, ID_HORA, DIASEMANA (texto)...
      * base georreferenciada: CVE_ENT, CVE_MUN, HORA, DIASEMANA (1-7), LATITUD, LONGITUD...
    Guarda los conteos de ese año y recalcula el perfil por día y hora con TODOS los años cargados.
    En la base georreferenciada, los accidentes dentro del municipio se registran como incidentes
    oficiales (nivel de confianza 1).
    """
    a = ajustes()
    encabezado = {_norm_col(c) for c in pd.read_csv(ruta, encoding=_codificacion(ruta), nrows=0).columns}
    if {"id_entidad", "id_municipio", "id_hora", "diasemana"} <= encabezado:
        formato, c_ent, c_mun, c_hora = "microdatos", "id_entidad", "id_municipio", "id_hora"
    elif {"cve_ent", "cve_mun", "hora", "diasemana", "tipaccid"} <= encabezado:
        formato, c_ent, c_mun, c_hora = "georreferenciado", "cve_ent", "cve_mun", "hora"
    else:
        raise NoATUS("No es un archivo de ATUS-INEGI (ni microdatos ni base georreferenciada).")
    df = _leer(ruta, usecols=lambda c: _norm_col(c) in COLUMNAS_ATUS, dtype=str)
    df.columns = [_norm_col(c) for c in df.columns]
    df = df[pd.to_numeric(df[c_ent], errors="coerce") == a.cve_ent].copy()
    if df.empty:
        raise ValueError(f"{Path(ruta).name} no tiene registros de la entidad {a.cve_ent}.")
    df["anio"] = pd.to_numeric(df["anio"], errors="coerce")
    df["mes"] = pd.to_numeric(df["mes"], errors="coerce")
    df["hora"] = pd.to_numeric(df[c_hora], errors="coerce")
    c_dia_mes = "dia" if "dia" in df.columns else ("id_dia" if "id_dia" in df.columns else None)
    df["dia_mes"] = pd.to_numeric(df[c_dia_mes], errors="coerce") if c_dia_mes else 15
    df["dia"] = df["diasemana"].map(_dia)
    df = df.dropna(subset=["anio", "mes"])
    n_ent = len(df)
    # Limpieza: ATUS codifica la hora desconocida como 99 y puede traer días vacíos
    validos = df[df["hora"].between(0, 23) & df["dia"].notna()]
    es_mun = pd.to_numeric(df[c_mun], errors="coerce") == a.cve_mun
    mun_todos = df[es_mun]
    mun = validos[pd.to_numeric(validos[c_mun], errors="coerce") == a.cve_mun]
    anios = sorted(int(x) for x in df["anio"].unique())

    conteos = db.leer_meta(con, "atus_conteos", {}) or {}
    for anio in anios:
        conteos[str(anio)] = {"estado": _tabla_dia_hora(validos[validos["anio"] == anio]),
                              "municipio": _tabla_dia_hora(mun[mun["anio"] == anio]),
                              "registros_estado": int((df["anio"] == anio).sum()),
                              "registros_municipio": int((mun_todos["anio"] == anio).sum()), "formato": formato}
    db.guardar_meta(con, "atus_conteos", conteos)

    con.execute("DELETE FROM estadistica_mensual WHERE fuente = 'atus' AND anio = ANY(%s)", (anios,))
    if len(mun_todos):
        g = mun_todos.assign(concepto=mun_todos["tipaccid"].map(lambda v: _tipo_accidente(v)[0])) \
            .groupby(["anio", "mes", "concepto"]).size().reset_index(name="total")
        with con.cursor() as cur:
            cur.executemany(
                "INSERT INTO estadistica_mensual (fuente, anio, mes, concepto, total) VALUES ('atus', %s, %s, %s, %s)",
                [(int(r["anio"]), int(r["mes"]), r["concepto"], int(r["total"])) for _, r in g.iterrows()],
            )
    _recalcular_perfil_atus(con, conteos)
    con.commit()
    georref = _incidentes_georreferenciados(df, ruta) if formato == "georreferenciado" else None
    entrenamiento = None
    if formato == "georreferenciado":
        # Todos los accidentes con coordenadas de Puebla sirven para entrenar (no se muestran en el mapa)
        from . import estado
        entrenamiento = estado.guardar_incidentes(con, estado.desde_atus(df, ruta, _tipo_accidente))
    dw.guardar_crudo("atus", Path(ruta).stem, Path(ruta).read_bytes(), "csv")
    return {"archivo": Path(ruta).name, "formato": formato, "anios": anios, "accidentes_estado": n_ent,
            "accidentes_nopalucan": int(len(mun_todos)), "descartados_sin_hora_o_dia": int(n_ent - len(validos)),
            "incidentes_oficiales_en_mapa": georref, "casos_estatales_para_entrenar": entrenamiento}


def _incidentes_georreferenciados(df: pd.DataFrame, ruta: str) -> dict:
    """Accidentes con coordenadas dentro del municipio -> incidentes de nivel 1 en el mapa."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from .. import confianza
    from ..geo import en_bbox
    a = ajustes()
    tz = ZoneInfo(a.zona_horaria)
    df = df.assign(lat=pd.to_numeric(df["latitud"], errors="coerce"), lon=pd.to_numeric(df["longitud"], errors="coerce"))
    dentro = df[df["lat"].notna() & df["lon"].notna()]
    dentro = dentro[[en_bbox(la, lo) for la, lo in zip(dentro["lat"], dentro["lon"])]]
    r = {"dentro_del_municipio": int(len(dentro)), "nuevos": 0, "corroborados": 0, "repetidos": 0}
    if dentro.empty:
        return r
    with db.sesion() as s:
        for i, f in dentro.iterrows():
            nombre, tipo = _tipo_accidente(f["tipaccid"])
            hora_ok = 0 <= (f["hora"] if pd.notna(f["hora"]) else 99) <= 23
            dia = int(f["dia_mes"]) if pd.notna(f.get("dia_mes")) and 1 <= f["dia_mes"] <= 31 else 15
            ts = datetime(int(f["anio"]), int(f["mes"]), dia, int(f["hora"]) if hora_ok else 12, tzinfo=tz)
            lugar = " y ".join(x for x in (f.get("calle1"), f.get("calle2")) if isinstance(x, str) and x.strip()) \
                or (f.get("carretera") if isinstance(f.get("carretera"), str) else None)
            ev = confianza.Evidencia(
                categoria="vial", tipo=tipo, tipo_fuente="oficial", ocurrido_en=ts, lat=float(f["lat"]),
                lon=float(f["lon"]), hora_conocida=hora_ok, titulo=f"ATUS-INEGI: {nombre.lower()}",
                lugar_texto=lugar, confianza_geo=0.95, nombre_fuente="ATUS-INEGI georreferenciado",
                huella=f"atus-{Path(ruta).stem}-{i}")
            _, res = confianza.registrar(s, ev)
            r[{"nuevo": "nuevos", "corroborado": "corroborados", "repetido": "repetidos"}[res]] += 1
    return r


def _recalcular_perfil_atus(con, conteos: dict) -> None:
    """Perfil vial por día y hora con todos los años: municipio suavizado con la forma del estado."""
    estatal = sum(np.array(c["estado"], dtype=float) for c in conteos.values())
    municipal = sum(np.array(c["municipio"], dtype=float) for c in conteos.values())
    if estatal.sum() == 0:
        return
    mezcla = municipal + PESO_PREVIO * estatal / estatal.sum()
    peso = mezcla / mezcla.mean()
    con.execute("DELETE FROM perfil_temporal WHERE categoria = 'vial'")
    anios = ", ".join(sorted(conteos))
    with con.cursor() as cur:
        cur.executemany(
            "INSERT INTO perfil_temporal (categoria, dia_semana, hora, peso, fuente) VALUES ('vial', %s, %s, %s, %s)",
            [(d, h, float(peso[d, h]), f"ATUS-INEGI {anios}") for d in range(7) for h in range(24)],
        )
    dw.guardar_tabla("atus_perfil_horario", pd.DataFrame(
        [{"dia_semana": d, "hora": h, "peso": float(peso[d, h])} for d in range(7) for h in range(24)]))


def cargar_atus(con, rutas: list[str]) -> list[dict]:
    """Compatibilidad: carga varios archivos ATUS uno tras otro."""
    return [cargar_atus_archivo(con, r) for r in rutas]


def cargar_oficial_georreferenciado(ruta: str, nombre_fuente: str) -> dict:
    """
    Registros oficiales CON ubicación (nivel de confianza 1): por ejemplo accidentes del IMT /
    Guardia Nacional convertidos a coordenadas, ATUS georreferenciado o bitácoras de Protección Civil.

    Columnas: fecha (AAAA-MM-DD), hora (opcional, 0-23 o HH:MM), lat, lon, categoria (vial|delito),
              tipo, descripcion (opcional).
    """
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from .. import confianza, db
    from ..geo import en_bbox

    dw.guardar_crudo("oficial_geo", Path(ruta).stem, Path(ruta).read_bytes(), "csv")
    df = _leer(ruta)
    df.columns = [normalizar(c) for c in df.columns]
    faltan = {"fecha", "lat", "lon", "categoria", "tipo"} - set(df.columns)
    if faltan:
        raise ValueError(f"Faltan columnas: {sorted(faltan)}")
    tz = ZoneInfo(ajustes().zona_horaria)
    r = {"filas": len(df), "nuevos": 0, "corroborados": 0, "repetidos": 0, "descartados": 0}
    with db.sesion() as s:
        for i, f in df.iterrows():
            try:
                lat, lon = float(f["lat"]), float(f["lon"])
                fecha = pd.to_datetime(f["fecha"]).date()
                hora_txt = str(f.get("hora", "") or "").strip()
                hora = int(hora_txt.split(":")[0]) if hora_txt and hora_txt.lower() != "nan" else None
                if not en_bbox(lat, lon, margen=0.02) or f["categoria"] not in ("vial", "delito"):
                    raise ValueError
            except (ValueError, TypeError):
                r["descartados"] += 1
                continue
            ts = datetime(fecha.year, fecha.month, fecha.day, hora if hora is not None else 12, tzinfo=tz)
            ev = confianza.Evidencia(
                categoria=f["categoria"], tipo=str(f["tipo"]), tipo_fuente="oficial", ocurrido_en=ts, lat=lat, lon=lon,
                hora_conocida=hora is not None, titulo=f"Registro oficial: {str(f['tipo']).replace('_', ' ')}",
                descripcion=str(f.get("descripcion", "") or "")[:1000], confianza_geo=0.9,
                nombre_fuente=nombre_fuente, huella=f"oficial-{Path(ruta).stem}-{i}")
            _, res = confianza.registrar(s, ev)
            r[{"nuevo": "nuevos", "corroborado": "corroborados", "repetido": "repetidos"}[res]] += 1
    return r
