"""Línea de comandos:  python -m radar <comando>"""
import argparse
import json
import logging
import time

from . import db
from .config import ajustes

log = logging.getLogger("radar")


def _geografia(con) -> bool:
    """Descarga la geografía real (OpenStreetMap). Devuelve False si no se pudo."""
    from .etl import osm
    try:
        r = osm.importar(con)
        log.info("Geografía de OpenStreetMap: %s", r)
        return True
    except Exception as exc:
        con.rollback()
        log.error("No se pudo descargar OpenStreetMap (%s). El mapa quedará vacío hasta ejecutar "
                  "`python -m radar osm` con conexión a internet.", exc)
        return False


def _imprimir(obj):
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def cmd_init_db(_):
    db.init_db()
    print("Esquema creado.")


def cmd_esquema(_):
    print(db.ddl())


def cmd_osm(_):
    from .etl import osm
    with db.conexion() as con:
        _imprimir(osm.importar(con))
    print("Ejecuta `python -m radar modelos` para recalcular el riesgo sobre la nueva cuadrícula.")


def cmd_sesnsp(args):
    """Acepta uno o varios CSV, o una carpeta (carga todos los CSV municipales que encuentre)."""
    from pathlib import Path

    import pandas as pd

    from . import dw
    from .etl import oficiales
    archivos = []
    for r in args.csv:
        p = Path(r)
        archivos += sorted(p.glob("*.csv")) if p.is_dir() else [p]
    cargados, omitidos = [], []
    for f in archivos:
        try:
            with db.conexion() as con:
                res = oficiales.cargar_sesnsp(con, str(f))
            cargados.append(res)
            print(f"OK       {f.name}: años {res['anios']}, {res['meses_publicados']} meses, "
                  f"{res['delitos_nopalucan']} delitos en Nopalucan · metodología {res['metodologia']}")
        except oficiales.NoMunicipal as exc:
            omitidos.append(f.name)
            print(f"OMITIDO  {f.name}: {exc}")
        except FileNotFoundError:
            omitidos.append(f.name)
            print(f"NO EXISTE {f}: revisa el nombre; si tiene espacios, escríbelo entre comillas, "
                  f"o carga la carpeta completa: python -m radar sesnsp /datos_oficiales")
    with db.conexion() as con:
        filas = con.execute("""SELECT anio, sum(total)::int AS total, count(DISTINCT mes) AS meses
                               FROM estadistica_mensual WHERE fuente = 'sesnsp' GROUP BY anio ORDER BY anio""").fetchall()
        df = pd.DataFrame(con.execute("SELECT * FROM estadistica_mensual WHERE fuente = 'sesnsp'").fetchall())
    if len(df):
        dw.guardar_tabla("sesnsp_mensual_nopalucan", df)
    print("\nSerie del SESNSP guardada para Nopalucan:")
    for f in filas:
        print(f"   {f['anio']}: {f['total']:>5} delitos ({f['meses']} meses)")
    faltan = sorted(set(range(min((f["anio"] for f in filas), default=0), max((f["anio"] for f in filas), default=-1) + 1))
                    - {f["anio"] for f in filas})
    if faltan:
        print(f"Faltan los años {faltan}: descarga sus archivos municipales.")
    if omitidos and not cargados:
        raise SystemExit(1)


def cmd_atus(args):
    """Acepta uno o varios CSV de ATUS, o una carpeta (omite los archivos que no sean ATUS)."""
    from pathlib import Path

    from .etl import oficiales
    archivos = []
    for r in args.csv:
        p = Path(r)
        archivos += sorted(p.rglob("*.csv")) if p.is_dir() else [p]
    cargados = 0
    for f in archivos:
        try:
            with db.conexion() as con:
                r = oficiales.cargar_atus_archivo(con, str(f))
            cargados += 1
            print(f"OK       {f.name} ({r['formato']}): años {r['anios']}, {r['accidentes_estado']} accidentes en Puebla, "
                  f"{r['accidentes_nopalucan']} en Nopalucan ({r['descartados_sin_hora_o_dia']} sin hora o día)")
            g = r.get("incidentes_oficiales_en_mapa")
            if g and g["dentro_del_municipio"]:
                print(f"         {g['dentro_del_municipio']} con coordenadas dentro del municipio -> al mapa como nivel 1 "
                      f"({g['nuevos']} nuevos, {g['corroborados']} corroboraron un incidente existente)")
        except oficiales.NoATUS:
            print(f"OMITIDO  {f.name}: no es un archivo de ATUS")
        except FileNotFoundError:
            print(f"NO EXISTE {f}: revisa el nombre; si tiene espacios, escríbelo entre comillas, "
                  f"o carga la carpeta completa: python -m radar atus /datos_oficiales")
        except ValueError as exc:
            print(f"ERROR    {f.name}: {exc}")
    with db.conexion() as con:
        conteos = db.leer_meta(con, "atus_conteos", {}) or {}
    if conteos:
        print("\nAños de ATUS guardados (accidentes en Nopalucan / en Puebla):")
        for anio in sorted(conteos):
            c = conteos[anio]
            print(f"   {anio}: {c['registros_municipio']:>4} / {c['registros_estado']}")
        if sum(c["registros_municipio"] for c in conteos.values()) == 0:
            print("Nopalucan no tiene registros en ATUS: el perfil horario vial se toma de todo Puebla.")
    if not cargados:
        raise SystemExit(1)


def cmd_oficial_geo(args):
    from .etl import oficiales
    _imprimir(oficiales.cargar_oficial_georreferenciado(args.csv, args.fuente))


def cmd_noticias(_):
    from .etl import noticias
    with db.conexion() as con:
        _imprimir(noticias.ejecutar(con))


def cmd_modelos(_):
    from .ml import puntos_negros, riesgo
    from .nlp import clasificador
    t0 = time.time()
    with db.conexion() as con:
        for cat, r in puntos_negros.recalcular(con).items():
            print(f"Puntos negros {cat}: {r['puntos_negros']} (min_cluster_size={r['min_cluster_size']}, "
                  f"silueta={r['silueta']}, Davies-Bouldin={r['davies_bouldin']})")
    with db.conexion() as con:
        for r in riesgo.entrenar(con):
            ev = r["evaluacion"]
            print(f"Riesgo {r['categoria']}: modo {r['modo']}, modelo elegido: {r['algoritmo']}")
            print(f"   Casos para entrenar: {r['n_nopalucan']} de Nopalucan + {r['n_estado']} de otros municipios")
            print(f"   {'Variante':42s} {'CV PR-AUC (5 pliegues)':>24s} | prueba: ROC-AUC  PR-AUC  F1@5%  captura@10%")
            for nombre, m in ev.get("variantes", {}).items():
                c = ev.get("cv_variantes", {}).get(nombre, {})
                if m and c:
                    marca = "*" if nombre == ev.get("elegida") else " "
                    print(f" {marca} {nombre:42s} {c['pr_auc_media']:>15.3f} ± {c['pr_auc_desv']:.3f} | "
                          f"        {m['roc_auc']:.3f}   {m['pr_auc']:.3f}   {m['f1_top5']:.3f}   {m['captura_top10']:.2f}")
            if ev.get("cv"):
                cv = ev["cv"]
                print(f"   Validación cruzada PR-AUC: base {cv['pr_auc_cv_base_media']:.3f} ± {cv['pr_auc_cv_base_desv']:.3f}"
                      f" -> optimizado {cv['pr_auc_cv_optimizado_media']:.3f} ± {cv['pr_auc_cv_optimizado_desv']:.3f}")
    r = clasificador.evaluar_completo()
    print(f"Clasificador de noticias: F1 macro (CV) {r['f1_macro_cv']:.3f}, C={r['mejor_C']}")
    print(f"Listo en {time.time() - t0:.0f} s.")


def cmd_estado_noticias(args):
    """Noticias de inseguridad y accidentes de todo Puebla (para entrenar)."""
    from .etl import estado, noticias_estado
    with db.conexion() as con:
        _imprimir(noticias_estado.ejecutar(con, meses=args.meses, reprocesar=args.reprocesar, muestra=args.muestra))
        print("Siguiente paso: `python -m radar estado-celdas` y después `python -m radar modelos`.")
        _imprimir(estado.resumen(con)["para_modelos"])


def cmd_estado_celdas(_):
    """Descarga de OpenStreetMap los atributos viales de las celdas estatales que falten."""
    from .etl import estado
    with db.conexion() as con:
        r = estado.descargar_celdas(con)
    _imprimir(r)
    if r["grupos_fallidos"]:
        print(f"{r['grupos_fallidos']} grupos fallaron (Overpass ocupado). Vuelve a correr el comando: "
              "solo descarga lo que falta.")
    else:
        print("Listo. Ejecuta `python -m radar modelos` para reentrenar.")


def cmd_estado_csv(args):
    from .etl import estado
    with db.conexion() as con:
        _imprimir(estado.cargar_csv(con, args.csv, args.fuente))


def cmd_estado_resumen(_):
    from .etl import estado
    with db.conexion() as con:
        r = estado.resumen(con)
    print("Casos estatales que entran a los modelos (últimos meses configurados, niveles 1 y 2):")
    for f in r["para_modelos"]:
        print(f"  {f['categoria']:7s} {f['n']:>7d} casos ({f['con_hora']} con hora) en {f['municipios']} municipios")
    print(f"Celdas estatales con atributos de OpenStreetMap: {r['celdas_estado']}")
    print("\nMunicipios con más casos:")
    for f in r["por_municipio"]:
        print(f"  {f['categoria']:7s} {f['municipio']:35s} {f['n']:>6d}")


def cmd_estado_exportar(args):
    from .etl import estado
    with db.conexion() as con:
        n = estado.exportar(con, args.archivo, args.categoria)
    print(f"{n} casos en {args.archivo}. Para quitar los que no sean reales: "
          "python -m radar estado-descartar <id> <id> ...")


def cmd_estado_descartar(args):
    from .etl import estado
    with db.conexion() as con:
        print(f"{estado.descartar(con, args.ids)} casos eliminados.")


def cmd_evaluar_nlp(_):
    from .nlp import clasificador
    _imprimir(clasificador.evaluar_completo())


def cmd_reporte(_):
    from . import analitica
    print(analitica.reporte_markdown())


def cmd_dw_exportar(_):
    """Copia al Data Warehouse las tablas procesadas actuales (sin datos personales)."""
    import pandas as pd

    from . import dw
    with db.conexion() as con:
        consultas = {
            "incidentes": """SELECT id, categoria, tipo, fuente, ocurrido_en, hora_conocida, h3, ST_Y(geom) AS lat,
                                    ST_X(geom) AS lon, confianza_geo, nivel_confianza, n_fuentes, verificado,
                                    estado FROM incidentes""",
            "puntos_negros": "SELECT id, categoria, ST_AsText(geom) AS wkt, n_incidentes, tipo_frecuente, hora_pico, "
                             "referencia, calculado_en FROM puntos_negros",
            "riesgo_celda": "SELECT * FROM riesgo_celda",
            "estadistica_mensual": "SELECT * FROM estadistica_mensual",
        }
        for nombre, sql in consultas.items():
            df = pd.DataFrame(con.execute(sql).fetchall())
            print(nombre, len(df), dw.guardar_tabla(nombre, df))


def cmd_iniciar(_):
    """Primer arranque: esquema, geografía real (OpenStreetMap) y modelos. Solo datos reales."""
    for _intento in range(30):
        try:
            db.init_db()
            break
        except Exception as exc:
            log.info("Esperando a la base de datos (%s)...", exc.__class__.__name__)
            time.sleep(2)
    else:
        raise SystemExit("No se pudo conectar a la base de datos.")
    with db.conexion() as con:
        hay_celdas = con.execute("SELECT count(*) AS n FROM celdas").fetchone()["n"] > 0
        if not hay_celdas:
            hay_celdas = _geografia(con)
            con.commit()
        sin_modelo = con.execute(
            "SELECT count(*) AS n FROM entrenamientos WHERE modelo LIKE 'riesgo-%%' AND activo").fetchone()["n"] == 0
    if hay_celdas and sin_modelo:
        cmd_modelos(None)
    print("Sistema listo.")


def cmd_programador(_):
    """Proceso continuo: noticias cada 60 min; modelos una vez al día; copia al Data Warehouse."""
    from .etl import noticias
    ultimo_modelo = time.time()
    while True:
        try:
            with db.conexion() as con:
                log.info("Noticias: %s", noticias.ejecutar(con))
            if time.time() - ultimo_modelo > 24 * 3600:
                if ajustes().entrenar_con_estado:
                    from .etl import estado, noticias_estado
                    with db.conexion() as con:
                        log.info("Noticias del estado: %s", noticias_estado.ejecutar(con, meses=1, aviso=log.info))
                        log.info("Celdas del estado: %s", estado.descargar_celdas(con, aviso=log.info))
                cmd_modelos(None)
                cmd_dw_exportar(None)
                ultimo_modelo = time.time()
        except Exception:
            log.exception("Fallo en el ciclo del programador")
        time.sleep(3600)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser(prog="radar", description=f"Radar Urbano {ajustes().municipio}")
    s = p.add_subparsers(dest="comando", required=True)
    s.add_parser("iniciar", help="Primer arranque completo").set_defaults(f=cmd_iniciar)
    s.add_parser("init-db", help="Crear tablas a partir de los modelos SQLAlchemy").set_defaults(f=cmd_init_db)
    s.add_parser("esquema-sql", help="Imprimir el esquema SQL generado por SQLAlchemy").set_defaults(f=cmd_esquema)
    s.add_parser("osm", help="Descargar límite, red vial y lugares de OpenStreetMap").set_defaults(f=cmd_osm)
    x = s.add_parser("sesnsp", help="Cargar CSV municipales del SESNSP (archivos o una carpeta)")
    x.add_argument("csv", nargs="+")
    x.set_defaults(f=cmd_sesnsp)
    x = s.add_parser("atus", help="Cargar uno o más CSV anuales de ATUS (INEGI)")
    x.add_argument("csv", nargs="+")
    x.set_defaults(f=cmd_atus)
    x = s.add_parser("oficial-geo", help="Cargar registros oficiales con coordenadas (nivel de confianza 1)")
    x.add_argument("csv")
    x.add_argument("--fuente", required=True, help='Nombre de la institución, p. ej. "IMT - Guardia Nacional"')
    x.set_defaults(f=cmd_oficial_geo)
    s.add_parser("noticias", help="Leer feeds de noticias una vez").set_defaults(f=cmd_noticias)
    x = s.add_parser("estado-noticias", help="Noticias de todo Puebla para entrenar (Google News + Nominatim)")
    x.add_argument("--meses", type=int, default=24, help="Meses hacia atrás (por defecto 24)")
    x.add_argument("--reprocesar", action="store_true",
                   help="Volver a clasificar y ubicar las notas ya descargadas, sin consultar Google News")
    x.add_argument("--muestra", help="CSV con notas relevantes que no se pudieron ubicar (para revisar)")
    x.set_defaults(f=cmd_estado_noticias)
    s.add_parser("estado-celdas", help="Atributos de OSM de las celdas estatales (se puede reanudar)") \
        .set_defaults(f=cmd_estado_celdas)
    x = s.add_parser("estado-csv", help="Cargar registros con coordenadas de cualquier municipio de Puebla")
    x.add_argument("csv")
    x.add_argument("--fuente", required=True, help='Institución, p. ej. "FGE Puebla (transparencia)"')
    x.set_defaults(f=cmd_estado_csv)
    s.add_parser("estado-resumen", help="Cuántos casos estatales hay para entrenar").set_defaults(f=cmd_estado_resumen)
    x = s.add_parser("estado-exportar", help="CSV de los casos estatales para revisarlos")
    x.add_argument("archivo")
    x.add_argument("--categoria", choices=["vial", "delito"])
    x.set_defaults(f=cmd_estado_exportar)
    x = s.add_parser("estado-descartar", help="Eliminar casos estatales por id (tras revisarlos)")
    x.add_argument("ids", nargs="+", type=int)
    x.set_defaults(f=cmd_estado_descartar)
    s.add_parser("modelos", help="Puntos negros, riesgo (con búsqueda de hiperparámetros) y NLP").set_defaults(f=cmd_modelos)
    s.add_parser("evaluar-nlp", help="Evaluar el clasificador de noticias").set_defaults(f=cmd_evaluar_nlp)
    s.add_parser("reporte", help="Imprimir en Markdown las métricas y hallazgos actuales").set_defaults(f=cmd_reporte)
    s.add_parser("dw-exportar", help="Copiar tablas procesadas al Data Warehouse").set_defaults(f=cmd_dw_exportar)
    s.add_parser("programador", help="Ciclo continuo de noticias y modelos").set_defaults(f=cmd_programador)
    args = p.parse_args()
    try:
        args.f(args)
    finally:
        db.cerrar()


if __name__ == "__main__":
    main()
