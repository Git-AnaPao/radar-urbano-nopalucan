# Radar Urbano Nopalucan

Aplicación web progresiva (PWA) que muestra en un mapa los patrones de **inseguridad por zona y por
hora** en Nopalucan, Puebla (clave INEGI 21104), con alertas recientes clasificadas en **tres niveles
de confianza** y un **panel para tomadores de decisiones**.

* **Eje principal: inseguridad.** La problemática se sustenta con la serie oficial municipal del
  SESNSP (2015–2024 y 2026).
* **Complemento: siniestralidad vial.** Choques y volcaduras en la carretera Amozoc–Oriental y en los
  cruceros, alimentados con noticias y reportes.
* **Entrenamiento con todo Puebla.** Los modelos aprenden con accidentes georreferenciados de
  ATUS-INEGI y noticias de todo el estado, y el índice se calcula solo para Nopalucan.

## Demo en producción (AWS EC2)

| | URL |
|---|---|
| Mapa (PWA) | http://100.62.124.153/ |
| Panel de decisiones | http://100.62.124.153/panel |
| API (Swagger / OpenAPI) | http://100.62.124.153/docs |
| Repositorio | https://github.com/Git-AnaPao/radar-urbano-nopalucan |

La instancia corre en AWS Academy (Learner Lab): solo está encendida mientras la sesión del laboratorio
está activa. La dirección es una IP elástica, así que no cambia entre sesiones.

![Arquitectura](docs/arquitectura.png)

| Capa | Tecnología | Carpeta |
|---|---|---|
| Web (PWA) | Next.js 14, React, Leaflet, Tailwind CSS | `frontend/` |
| API REST | FastAPI + Uvicorn, esquemas Pydantic, OpenAPI en `/docs` | `backend/radar/api/` |
| Persistencia | PostgreSQL 16 + PostGIS con **SQLAlchemy 2 / GeoAlchemy2** | `backend/radar/models.py` |
| Data Warehouse | **AWS S3** (boto3): `crudo/`, `procesado/` (Parquet), `modelos/` (joblib) | `backend/radar/dw.py` |
| Aprendizaje supervisado | Regresión logística, Random Forest, XGBoost con búsqueda de hiperparámetros | `backend/radar/ml/riesgo.py` |
| Aprendizaje no supervisado | HDBSCAN (haversine) con barrido Silueta / Davies-Bouldin | `backend/radar/ml/puntos_negros.py` |
| NLP | TF-IDF + regresión logística, spaCy (reconocimiento de lugares) | `backend/radar/nlp/` |
| Despliegue | **AWS EC2**, Docker Compose, Caddy, systemd | `deploy/` |

## Documentación

| Documento | Para qué |
|---|---|
| [`docs/DOCUMENTACION.md`](docs/DOCUMENTACION.md) | Documento técnico por fases CRISP-DM, modelos y supuestos matemáticos |
| [`docs/MANUAL_TECNICO.md`](docs/MANUAL_TECNICO.md) | Estructura, variables, comandos, base de datos, API y pruebas |
| [`docs/DESPLIEGUE_AWS.md`](docs/DESPLIEGUE_AWS.md) | Paso a paso: S3, IAM, EC2, Security Group, HTTPS |
| [`docs/SEAES_Y_GOBERNANZA.md`](docs/SEAES_Y_GOBERNANZA.md) | Criterios SEAES con indicadores, privacidad y mitigación de sesgos |
| [`docs/esquema.sql`](docs/esquema.sql) | Esquema SQL generado desde los modelos SQLAlchemy |

## Arranque rápido (Docker)

Requisito: [Docker Desktop](https://www.docker.com/products/docker-desktop/) abierto.

```bash
cd radar-urbano-nopalucan
docker compose up --build
```

La primera vez tarda varios minutos. Después:

* Mapa: http://localhost:3000
* Panel de decisiones: http://localhost:3000/panel
* Captura de publicaciones y moderación (equipo): http://localhost:3000/admin
* API (Swagger): http://localhost:8000/docs

**Primer arranque:**

1. Crea las tablas desde los modelos SQLAlchemy.
2. Descarga la red vial real de OpenStreetMap (necesita internet; si falla, repite con `osm`).
3. Entrena los modelos con los datos que haya y guarda los artefactos en el Data Warehouse.

**El sistema trabaja solo con datos reales.** Al inicio el mapa tiene pocos puntos y se va llenando
con noticias, publicaciones capturadas, reportes ciudadanos y registros oficiales. Si tu base de
datos tenía datos de demostración de una versión anterior, se borran solos al arrancar.

Para desplegar en la nube sigue [`docs/DESPLIEGUE_AWS.md`](docs/DESPLIEGUE_AWS.md).

## Publicaciones de Facebook y otras redes sociales

No se leen de forma automática: la API de Meta exige un permiso especial que se otorga tras una
revisión, y extraer datos con un script viola sus términos de uso. Por eso hay **captura asistida**:

1. Entra a http://localhost:3000/admin con el token `RADAR_ADMIN_TOKEN` del archivo `.env`.
2. En «Capturar publicación» pega el texto, el nombre de la página y el enlace.
3. Pulsa «Analizar». El sistema detecta la categoría, el tipo, el lugar y la hora; corrige lo que haga
   falta (el lugar se ajusta tocando el mapa) y registra.

Cada publicación entra con **nivel 3 (sin verificar)**. Sube a nivel 2 si otra fuente reporta el
mismo hecho, y a nivel 1 si la verificas en la pestaña «Moderar». Solo se guarda el texto, el
enlace y el nombre de la página: nunca fotos ni datos de las personas involucradas.

## Niveles de confianza

| Nivel | Significado | En el mapa |
|---|---|---|
| 1 · Oficial o verificado | Fuente oficial o confirmado por un moderador | círculo sólido |
| 2 · Medio o varias fuentes | Medio de comunicación, o 2+ fuentes independientes | círculo semitransparente |
| 3 · Sin verificar | Una sola publicación o un solo reporte ciudadano | círculo hueco punteado |

Un reporte sube de nivel cuando otra fuente describe el mismo hecho: misma categoría, a menos de
300 m y dentro de 24 h. Dos reportes de la misma persona no cuentan como independientes. Los modelos
aprenden solo de los niveles 1 y 2.

## Cargar datos reales

Comandos con `docker compose exec api python -m radar <comando>`:

| Paso | Comando | Fuente |
|---|---|---|
| Geografía real | `osm` | OpenStreetMap |
| Delitos (obligatorio) | `sesnsp /datos_oficiales` (carga todos los CSV municipales de la carpeta) | Datos abiertos de incidencia delictiva municipal del SESNSP |
| Accidentes urbanos (opcional) | `atus /datos_oficiales` (carga todos los CSV de ATUS de la carpeta, también en subcarpetas) | https://www.inegi.org.mx/programas/accidentes/ |
| Registros oficiales con ubicación (nivel 1) | `oficial-geo /datos_oficiales/<archivo>.csv --fuente "IMT"` | IMT, Guardia Nacional, Protección Civil |
| Noticias | `noticias` (también automático cada hora) | Google News RSS + `RADAR_FEEDS_EXTRA` |
| Publicaciones de Facebook y otras redes | Página `/admin` → «Capturar publicación» | Páginas de noticias locales |
| Casos de todo Puebla para entrenar | `estado-noticias`, después `estado-celdas` y `estado-resumen` | Google News + Nominatim + OpenStreetMap (y el ATUS georreferenciado que ya cargaste con `atus`) |
| Reentrenar y ver resultados | `modelos` y luego `reporte` | |

**Entrenamiento con todo el estado.** Nopalucan tiene muy pocos hechos con ubicación para entrenar
por sí solo, así que los modelos de riesgo aprenden también con casos de otros municipios de Puebla
(accidentes georreferenciados de ATUS y noticias del estado). Esos casos no aparecen en el mapa ni en el
panel: el índice se calcula solo para las zonas de Nopalucan. Detalles en `docs/DOCUMENTACION.md` §3.6.

Copia los CSV a la carpeta `datos_oficiales/`. INEGI y SESNSP publican totales **sin
coordenadas**: alimentan la tendencia y el perfil horario. Los puntos del mapa vienen de registros
georreferenciados, noticias y reportes.

## Desarrollo sin Docker

Necesitas PostgreSQL con PostGIS, Python 3.13 y Node 20+.

```bash
# Backend
cd backend
python -m venv .venv && .venv\Scripts\activate          # Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt
set RADAR_DATABASE_URL=postgresql://radar:radar@localhost:5432/radar
python -m radar iniciar
uvicorn radar.api.main:app --reload --port 8000

# Frontend (otra terminal)
cd frontend
npm install
npm run dev
```

## Pruebas

```bash
cd backend
python -m pytest -q tests/test_unidad.py                    # sin base de datos
RADAR_DATABASE_URL=postgresql://.../radar_pruebas python -m pytest -q   # todas, en una base de pruebas
```

## Publicar el repositorio

```bash
git init
git add .
git commit -m "Radar Urbano Nopalucan: proyecto final"
git branch -M main
git remote add origin https://github.com/<usuario>/radar-urbano-nopalucan.git
git push -u origin main
```

El `.gitignore` excluye `.env`, los CSV oficiales, `node_modules` y la carpeta local del Data
Warehouse.

## Sobre la interfaz

La rúbrica permite otra herramienta en lugar de Streamlit. Se usó Next.js porque la ciudadanía
necesita una PWA en el celular (mapa a pantalla completa, GPS, instalación como app). El ETL, el
entrenamiento, la inferencia y la API están íntegramente en Python.
