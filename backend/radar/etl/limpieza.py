"""Reglas de limpieza aplicadas antes de entrenar (cada regla deja constancia de cuántas filas quitó)."""
from datetime import datetime, timedelta, timezone

import pandas as pd


def limpiar_incidentes(inc: pd.DataFrame, celdas_h3: set[str]) -> tuple[pd.DataFrame, dict]:
    """
    inc: columnas h3, categoria, tipo, ocurrido_en, hora_conocida.
    Devuelve (incidentes limpios, reporte de calidad).
    """
    reporte = {"filas_iniciales": int(len(inc))}
    if inc.empty:
        reporte["filas_finales"] = 0
        return inc, reporte
    df = inc.copy()

    # 1. Valores nulos: sin celda o sin fecha no se pueden ubicar en el espacio ni en el tiempo
    nulos = df["h3"].isna() | df["ocurrido_en"].isna()
    reporte["nulos_ubicacion_o_fecha"] = int(nulos.sum())
    df = df[~nulos]
    df["hora_conocida"] = df["hora_conocida"].fillna(False).astype(bool)

    # 2. Valores atípicos espaciales: puntos fuera de la cuadrícula del municipio
    fuera = ~df["h3"].isin(celdas_h3)
    reporte["atipicos_fuera_del_municipio"] = int(fuera.sum())
    df = df[~fuera]

    # 3. Valores atípicos temporales: fechas en el futuro (errores de captura o de zona horaria)
    futuras = pd.to_datetime(df["ocurrido_en"], utc=True) > datetime.now(timezone.utc) + timedelta(hours=1)
    reporte["atipicos_fecha_futura"] = int(futuras.sum())
    df = df[~futuras]

    # 4. Duplicados: mismo tipo de hecho, en la misma celda y la misma hora
    clave = [df["h3"], df["categoria"], df["tipo"], pd.to_datetime(df["ocurrido_en"], utc=True).dt.floor("h")]
    dup = pd.DataFrame(dict(zip("abcd", clave))).duplicated()
    reporte["duplicados"] = int(dup.sum())
    df = df[~dup.to_numpy()]

    reporte["filas_finales"] = int(len(df))
    return df.reset_index(drop=True), reporte
