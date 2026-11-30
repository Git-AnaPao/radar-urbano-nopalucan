# Manual técnico

## 1. Estructura del repositorio

```
radar-urbano-nopalucan/
├── backend/                     Python 3.13 (todo el ETL, el ML y la API)
│   ├── radar/
│   │   ├── config.py            Configuración (variables RADAR_*)
│   │   ├── models.py            Modelo relacional SQLAlchemy / GeoAlchemy2 (fuente del esquema)
│   │   ├── db.py                Motor, Session del ORM y conexión para SQL espacial
│   │   ├── confianza.py         Niveles de confianza 1-3 y corroboración entre fuentes
│   │   ├── dw.py                Data Warehouse: S3 (boto3) o carpeta local
│   │   ├── analitica.py         Panel, narrativa, indicadores SEAES, auditoría de sesgo
│   │   ├── cli.py               Comandos `python -m radar ...`
│   │   ├── etl/                 osm, cuadricula, lugares, oficiales, noticias, limpieza
│   │   ├── nlp/                 clasificador (TF-IDF + regresión logística), geocodificador (spaCy)
│   │   ├── ml/                  puntos_negros (HDBSCAN), riesgo (LR / RF / XGBoost + búsqueda)
│   │   └── api/                 main.py (FastAPI) y esquemas.py (Pydantic)
│   ├── datos/                   lugares_semilla.json, noticias_etiquetadas.csv
│   ├── tests/                   pruebas unitarias y de integración (pytest)
│   ├── requirements.txt         versiones fijas
│   └── Dockerfile
├── frontend/                    Next.js 14 + Leaflet + Tailwind (PWA)
│   ├── app/page.tsx             Mapa
│   ├── app/panel/page.tsx       Panel de decisiones
│   ├── app/privacidad/page.tsx  Aviso de privacidad
│   ├── app/admin/page.tsx       Captura de publicaciones de redes sociales y moderación (equipo)
│   └── components/              Mapa, gráficas SVG, utilidades
├── deploy/                      Producción en EC2: Caddyfile, compose de producción, systemd, scripts, IAM
├── docs/                        Documentación (este manual, CRISP-DM, AWS, SEAES)
├── datos_oficiales/             CSV de INEGI, SESNSP, IMT (no se suben al repositorio)
├── docker-compose.yml
└── .env.example
```

## 2. Entornos

| Entorno | Cómo | URL |
|---|---|---|
| Local con Docker | `docker compose up --build` | http://localhost:3000 · API http://localhost:8000/docs |
| Local sin Docker | ver README | igual |
| Producción | `deploy/instalar_ec2.sh` (ver `DESPLIEGUE_AWS.md`) | http://IP-o-dominio/ |

## 3. Variables de entorno

| Variable | Por defecto | Uso |
|---|---|---|
| `RADAR_DATABASE_URL` | `postgresql://radar:radar@localhost:5432/radar` | Conexión (se convierte a `postgresql+psycopg` para SQLAlchemy) |
| `POSTGRES_PASSWORD` | `radar` | Contraseña de la base de datos en Docker |
| `RADAR_ADMIN_TOKEN` | `cambia-este-token` | Token de moderación; con el valor por defecto la moderación queda desactivada |
| `RADAR_SAL_PRIVACIDAD` | `cambia-esta-sal` | Sal para el hash de quien reporta |
| `RADAR_MODERAR_REPORTES` | `false` | `true` deja los reportes pendientes hasta que se publiquen |
| `RADAR_DW_BACKEND` | `local` | `local`, `s3` o `ninguno` |
| `RADAR_S3_BUCKET`, `RADAR_S3_PREFIJO`, `AWS_REGION` | (vacío), `radar-urbano`, `us-east-1` | Data Warehouse en S3 |
| `RADAR_NIVELES_PARA_MODELOS` | `2` | Niveles de confianza que alimentan los modelos (1 = solo oficiales) |
| `RADAR_BUSQUEDA_ITERACIONES` | `10` | Combinaciones de hiperparámetros por modelo |
| `RADAR_HDBSCAN_BARRIDO` | `5,8,10,15,20` | Valores de `min_cluster_size` comparados |
| `RADAR_CORROBORACION_M`, `RADAR_CORROBORACION_HORAS` | `300`, `24` | Radio y ventana para considerar que dos fuentes describen el mismo hecho |
| `RADAR_FEEDS_EXTRA` | (vacío) | Feeds RSS adicionales, separados por coma |
| `RADAR_ENTRENAR_CON_ESTADO` | `true` | Los modelos de riesgo aprenden también con casos de otros municipios de Puebla |
| `RADAR_ESTADO_ANILLO`, `RADAR_ESTADO_MAX_CELDAS` | `2`, `12000` | Vecinas que entran como controles y tope de celdas estatales |
| `RADAR_MAX_FILAS_ENTRENAMIENTO` | `150000` | Filas (celda, hora) máximas; arriba se muestrean los ceros |
| `DOMINIO` | (vacío) | Dominio para HTTPS automático (Caddy) |

## 4. Comandos

`docker compose exec api python -m radar <comando>`. En producción, con el prefijo de
`DESPLIEGUE_AWS.md`.

| Comando | Qué hace |
|---|---|
| `iniciar` | Primer arranque: tablas, geografía real (OpenStreetMap) y modelos |
| `init-db` / `esquema-sql` | Crear tablas desde los modelos SQLAlchemy / imprimir el SQL generado |
| `osm` | Descargar límite municipal, red vial y lugares de OpenStreetMap |
| `sesnsp <csv o carpeta...>` | Cargar incidencia delictiva MUNICIPAL del SESNSP (rechaza los archivos estatales; acepta varios años o una carpeta) |
| `atus <csv o carpeta...>` | Cargar uno o varios años de ATUS, en formato de microdatos o de base georreferenciada (se acumulan). Recalcula el perfil vial por día y hora; los accidentes georreferenciados dentro del municipio entran al mapa como nivel 1, y los de todo Puebla se guardan como casos estatales para entrenar |
| `oficial-geo <csv> --fuente "IMT"` | Cargar registros oficiales con coordenadas (nivel 1). Columnas: `fecha, hora, lat, lon, categoria, tipo, descripcion` |
| `noticias` | Leer los feeds una vez |
| `estado-noticias [--meses 24]` | Noticias de inseguridad y accidentes de todo Puebla, mes por mes, ubicadas con Nominatim (para entrenar). La primera vez tarda (Nominatim permite 1 consulta por segundo); después usa la caché |
| `estado-celdas` | Atributos de OpenStreetMap de las celdas alrededor de los casos estatales. Si Overpass falla en algún grupo, se vuelve a correr y solo descarga lo que falta |
| `estado-csv <csv> --fuente "FGE"` | Registros con coordenadas de cualquier municipio de Puebla (nivel 1). Columnas: `fecha, hora, lat, lon, categoria, tipo, municipio, descripcion` |
| `estado-resumen` | Cuántos casos estatales entran a los modelos, por categoría y municipio |
| `estado-exportar <archivo.csv> [--categoria delito]` | CSV para revisar los casos estatales a mano |
| `estado-descartar <id> ...` | Quitar casos estatales que no sean reales o estén mal ubicados |
| `modelos` | Puntos negros (barrido HDBSCAN), riesgo (búsqueda + comparación de variantes) y clasificador de noticias |
| `reporte` | Imprime en Markdown hallazgos, métricas, indicadores SEAES y auditoría |
| `dw-exportar` | Copia tablas procesadas (sin datos personales) al Data Warehouse |
| `programador` | Ciclo continuo: noticias cada hora; una vez al día, noticias del estado del último mes, celdas estatales nuevas, modelos y exportación |

**Orden para entrenar con todo el estado (una sola vez):**

```
docker compose exec api python -m radar atus /datos_oficiales      # ATUS georreferenciado de Puebla
docker compose exec api python -m radar estado-noticias            # 24 meses de noticias del estado
docker compose exec api python -m radar estado-celdas              # atributos de OSM de esas zonas
docker compose exec api python -m radar estado-resumen             # revisar cuántos casos hay
docker compose exec api python -m radar modelos                    # entrenar
```

Para entrenar solo con Nopalucan: `RADAR_ENTRENAR_CON_ESTADO=false`.

## 5. Base de datos

El esquema está definido en `backend/radar/models.py`; el SQL generado está en `docs/esquema.sql`.

| Tabla | Contenido |
|---|---|
| `celdas` | Hexágonos H3 con atributos de infraestructura |
| `lugares` | Diccionario para geocodificar |
| `incidentes` | Hechos con `nivel_confianza`, `n_fuentes`, `verificado`, `estado` |
| `fuentes_incidente` | Cada nota, reporte o registro oficial que respalda un incidente (relación 1 a N) |
| `puntos_negros` | Polígonos de HDBSCAN |
| `riesgo_celda` | Índice por celda, categoría, día y hora (inferencia por lotes) |
| `perfil_temporal`, `estadistica_mensual` | Datos oficiales agregados |
| `entrenamientos`, `metricas` | Bitácora de modelos: versión, hiperparámetros, ruta del `.joblib`, métricas por variante |
| `catalogo_dw` | Metadatos de cada archivo del Data Warehouse |
| `metadatos` | Estado de cargas y calidad de datos |

**Uso del ORM.** El alta y consulta de entidades se hace con SQLAlchemy: reportes, corroboración,
moderación, alertas, bitácora de entrenamientos, métricas y catálogo. Las consultas espaciales
pesadas (agregaciones PostGIS, `COPY` masivo de la tabla de riesgo) usan SQL directo sobre el mismo
pool de conexiones, porque ahí el SQL de PostGIS es más claro y rápido.

## 6. API

Documentación interactiva en `/docs` (Swagger) y `/redoc`. Todas las rutas validan la entrada con
Pydantic.

| Método y ruta | Descripción |
|---|---|
| `GET /api/estado` | Conteos por nivel y fuente, modelos activos y métricas |
| `GET /api/zonas-riesgo?categoria=&dia=&hora=` | Hexágonos con índice (GeoJSON, inferencia por lotes) |
| `GET /api/predecir-punto?lat=&lon=&dia=&hora=` | Índice y curva de 24 h (inferencia en línea con el `.joblib`) |
| `POST /api/predecir-ruta` | Riesgo a lo largo de un trayecto |
| `GET /api/puntos-negros` | Polígonos HDBSCAN |
| `GET /api/alertas?horas=&niveles=1,2,3` | Incidentes recientes con nivel y fuentes |
| `POST /api/reportes` | Reporte ciudadano (devuelve nivel y si fue nuevo, corroborado o repetido) |
| `GET /api/admin/incidentes`, `POST /api/admin/incidentes/{id}/{publicar\|rechazar\|verificar}` | Moderación (cabecera `X-Admin-Token`) |
| `POST /api/admin/captura` | Publicación de redes sociales: con `confirmar=false` devuelve la vista previa (categoría, tipo, lugar, hora); con `confirmar=true` la registra como nivel 3 |
| `GET /api/modelos`, `GET /api/modelos/historial` | Variantes, métricas y bitácora |
| `GET /api/panel` | Datos del panel de decisiones (caché de 5 min) |
| `GET /api/estadisticas` | Series oficiales |

`dia` va de 0 (lunes) a 6; `hora` de 0 a 23, en hora de la Ciudad de México.

## 7. Pruebas

```bash
cd backend
python -m pytest -q tests/test_unidad.py      # sin base de datos
RADAR_DATABASE_URL=postgresql://radar:radar@localhost:5432/radar_pruebas python -m pytest -q   # todas
```

Usa una base de datos **de pruebas** para las de integración: generan datos sintéticos
(`tests/datos_sinteticos.py`), que nunca se usan en la aplicación.

Qué cubren:

* Clasificador y geocodificador.
* Lectura de OpenStreetMap.
* Reglas de limpieza.
* Niveles de confianza y corroboración (incluido que la IP nunca se guarda).
* HDBSCAN y sus métricas.
* Data Warehouse en S3 (simulado con `moto`).
* Coincidencia entre la inferencia en línea y por lotes.
* Endpoints de la API, moderación, panel y flujo completo de noticias.

## 8. Personalizar para otro municipio

1. En `config.py` (o con variables `RADAR_*`) cambia:
   * `municipio`, `cve_ent` y `cve_mun`;
   * la caja `bbox_*` y el centro;
   * `consultas_noticias`.
2. Reemplaza `backend/datos/lugares_semilla.json` (localidades, carreteras y referencias locales).
3. Ejecuta `radar osm` y después `radar modelos`.

## 9. Solución de problemas

| Síntoma | Causa probable | Acción |
|---|---|---|
| El mapa no muestra hexágonos | Aún no hay entrenamiento | `radar modelos` |
| `inferencia: tabla_precalculada` en `/api/predecir-punto` | La API no encontró el `.joblib` en el Data Warehouse | Revisa `RADAR_DW_BACKEND` y permisos de S3; `radar modelos` |
| Error 401 en moderación | Token por defecto o distinto | Define `RADAR_ADMIN_TOKEN` en `.env` y reinicia |
| Noticias sin ubicación | El lugar no está en el diccionario | Agrega la referencia a `lugares_semilla.json` y ejecuta `radar osm` |
| Esquema desactualizado tras actualizar el código | `create_all` no modifica tablas existentes | Respalda los datos, ejecuta `docker compose down -v` y vuelve a levantar |
