# Radar Urbano Nopalucan: documento técnico

Metodología **CRISP-DM**. Cada fase indica qué se hizo y en qué parte del código está.

![Arquitectura](arquitectura.png)

---

## 1. Comprensión del problema (Business Understanding)

**Contexto.** Nopalucan de la Granja (Puebla, clave INEGI 21104) tenía 32,772 habitantes en 2020,
un 20.1 % más que en 2010, y un traslado promedio al trabajo de 42.6 minutos (Censo 2020, vía Data
México). La movilidad diaria une la cabecera, las juntas auxiliares (Santa María Ixtiyucan, Rincón
Citlaltépetl, entre otras), caminos vecinales y la carretera federal Amozoc–Oriental, con tránsito
de carga, cruces ferroviarios y neblina.

**Cifras oficiales (SESNSP, carpetas de investigación del fuero común en Nopalucan):**

| Año | 2015 | 2016 | 2017 | 2018 | 2019 | 2020 | 2021 | 2022 | 2023 | 2024 | 2026* |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Carpetas | 88 | 111 | 96 | 184 | 202 | 197 | 173 | 152 | 184 | 129 | 150 |

\*Enero–octubre, con la nueva metodología RNID; no es comparable con la serie anterior. El SESNSP no
ofrece el archivo municipal de 2025 a la fecha de consulta.

Lectura de la serie:

* **Tendencia:** la incidencia se duplicó entre 2017 y 2019 y desde entonces oscila entre 130 y 200
  carpetas al año. En 2024 hubo 129, unas 394 por cada 100 mil habitantes.
* **Robo de vehículo:** fue el delito más frecuente en 2017, 2018 (65 carpetas) y 2020.
* **Robo a transportista:** apareció entre los principales en 2019 y 2020 (18 cada año), coherente con
  el tránsito de carga en la carretera federal.
* **2024:** dominaron las lesiones dolosas (24), el robo de vehículo (18), la violencia familiar (17) y
  las amenazas (16).

**Problema.** Las cifras oficiales llegan agregadas por municipio y con meses de retraso:

* ATUS-INEGI cuenta accidentes en zonas urbanas, pero no los de carreteras federales, que registra
  la Guardia Nacional y publica el IMT.
* SESNSP publica carpetas de investigación por municipio y mes, sin calle ni hora.

Nadie puede responder con datos *en qué tramo y a qué hora* conviene intervenir.

**Objetivo.** Identificar, estimar y mostrar en un mapa los patrones espacio-temporales de la
**inseguridad** dentro del municipio, con alertas recientes y un panel para quienes toman decisiones.

**Complemento: siniestralidad vial.** El mismo sistema detecta choques y volcaduras a partir de noticias
y reportes. Comparte los mismos lugares críticos (carretera, cruceros, paradas) y las mismas
autoridades responsables. ATUS no tiene registros georreferenciados de Nopalucan, así que la parte
vial se apoya en noticias y reportes, y ATUS se usa solo si está disponible.

**Criterios de éxito** (ver `SEAES_Y_GOBERNANZA.md`):

* Modelo de riesgo que supere a una línea base sin aprendizaje en PR-AUC, medido en zonas no vistas.
* Alertas en el mapa en menos de 2 horas tras su publicación (indicador I1).
* Al menos 80 % de los incidentes con nivel de confianza 1 o 2 (I2).
* Ninguna localidad sin registros (I4).

## 2. Comprensión de los datos (Data Understanding)

| Fuente | Contenido | Ubicación | Periodicidad | Uso |
|---|---|---|---|---|
| OpenStreetMap (Nominatim + Overpass) | Límite municipal, vías, cruces, luminarias, cruces ferroviarios, localidades y calles | Sí | Bajo demanda | Cuadrícula y variables de infraestructura; diccionario de lugares |
| SESNSP (eje principal) | Carpetas de investigación por subtipo y mes, 2015–2024 y 2026 | No (municipio) | Mensual | Delimitación del problema, tendencia y contexto |
| ATUS-INEGI, base georreferenciada | Accidentes con hora, día, tipo y coordenadas. En Puebla cubre 6 municipios urbanos (Puebla, San Andrés y San Pedro Cholula, Cuautlancingo, Atlixco y Tehuacán): unos 9 a 10 mil accidentes por año; Nopalucan no aparece | Sí (otros municipios) | Anual | Perfil por día y hora de lo vial; **casos estatales para entrenar** |
| IMT / Guardia Nacional / Protección Civil | Accidentes con carretera y kilómetro, o coordenadas | Sí | Anual o por oficio | Incidentes de nivel 1 (`radar oficial-geo`) |
| Medios regionales (RSS, Google News) | Titulares y resúmenes | Texto | Cada hora | Incidentes de nivel 2 tras NLP |
| Medios de todo Puebla (Google News por mes) | Titulares de inseguridad y accidentes del estado | Texto → Nominatim | Diario (últimos 24 meses la primera vez) | **Casos estatales para entrenar** (nivel 2) |
| Redes sociales (Facebook, X…) | Publicaciones de páginas locales, capturadas por el equipo en `/admin` | Texto + punto marcado | Continuo | Incidentes de nivel 3 tras NLP (sube con corroboración o verificación) |
| Reportes ciudadanos | Tipo, punto, hora | Sí | Continuo | Incidentes de nivel 3 |

Hallazgos de la exploración:

* Las fuentes con coordenadas son pocas, así que la mayoría de los hexágonos tendrá cero registros.
* Las noticias rara vez dicen la hora exacta.
* La prensa cubre más la carretera que los caminos vecinales (sesgo de cobertura, ver §6).
* **Nopalucan por sí solo no alcanza para entrenar.** En una revisión de medios de noviembre de 2026
  se encontraron alrededor de 5 hechos de inseguridad y 4 viales con ubicación en los últimos 24
  meses, cuando un modelo supervisado necesita al menos unos 50 por categoría. Por eso los modelos
  aprenden con casos de todo el estado (§3.6).

## 3. Preparación de los datos (Data Preparation)

### 3.1 Proceso ETL (`backend/radar/etl/`)

| Paso | Módulo | Qué hace |
|---|---|---|
| Extracción geográfica | `osm.py` | Descarga el límite y la red vial; guarda la respuesta cruda en el Data Warehouse |
| Cuadrícula | `cuadricula.py` | Hexágonos H3 de resolución 9 (≈0.1 km²) con tipo de vía, metros de vía, cruces, cruce ferroviario, luminarias, distancia a la carretera y localidad |
| Oficiales | `oficiales.py` | Lee SESNSP y ATUS (UTF-8 o Latin-1), filtra el municipio, descarta horas `99` y días vacíos, suaviza el perfil horario municipal con el estatal |
| Noticias | `noticias.py` | RSS → clasificación → extracción de lugar y hora → registro con corroboración |
| Casos estatales | `estado.py` | ATUS georreferenciado de Puebla, CSV oficiales de cualquier municipio, celdas estatales con atributos de OSM |
| Noticias estatales | `noticias_estado.py` | Google News por mes → clasificación → lugares (colonia, calle, junta auxiliar) → Nominatim dentro de Puebla |
| Limpieza para el modelo | `limpieza.py` | Nulos, atípicos espaciales (fuera de la cuadrícula), atípicos temporales (fechas futuras) y duplicados (misma celda, tipo y hora). Cada regla registra cuántas filas quitó |

### 3.2 Niveles de confianza y corroboración (`backend/radar/confianza.py`)

Cada incidente tiene una o más **fuentes** (tabla `fuentes_incidente`):

| Nivel | Nombre | Regla |
|---|---|---|
| 1 | Oficial o verificado | Alguna fuente oficial, o un moderador lo confirmó |
| 2 | Medio o varias fuentes | Publicado por un medio, o 2+ fuentes independientes |
| 3 | Sin verificar | Una sola publicación de redes o un solo reporte ciudadano |

Una nueva fuente se suma a un incidente existente si es de la misma categoría, está a menos de 300 m
y ocurrió en ±24 h (36 h si no se conoce la hora). Dos reportes de la misma persona (mismo hash de
emisor) no cuentan como independientes. **Los modelos aprenden solo de los niveles 1 y 2**
(`RADAR_NIVELES_PARA_MODELOS=2`): el nivel 3 aparece como alerta, pero no mueve el índice hasta que se
corrobora.

### 3.3 Ingeniería de atributos (`backend/radar/ml/riesgo.py`, `_historia` y `_matriz`)

Por celda: tipo de vía (ordinal), distancia a la carretera, metros de vía, cruces, cruce
ferroviario, luminarias, pertenencia a localidad, tasa mensual histórica de la celda, de sus 6
vecinas (anillo H3) y de la otra categoría.

Por celda y hora: seno y coseno de la hora (codificación cíclica), noche, tasa histórica de la
celda en esa hora con ventana de ±1 h, la misma tasa en las vecinas y la distribución horaria
del municipio.

### 3.4 Particiones

* **Temporal:** las variables históricas usan el 70 % más antiguo de los incidentes y la variable
  objetivo (¿hubo incidente en esa celda y hora?) el 30 % más reciente. Así el modelo nunca ve el
  futuro.
* **Espacial:** el 20 % de las celdas (de Nopalucan y del estado) es el **conjunto de prueba** y no interviene en ninguna decisión.
  El 80 % restante se usa para la búsqueda de hiperparámetros y la validación cruzada. Los pliegues
  se agrupan por celda (`GroupKFold`) para que una misma zona no quede en entrenamiento y validación.

### 3.6 Aprender con todo el estado y predecir en Nopalucan

El mapa, las alertas, el panel y la moderación siguen siendo **solo de Nopalucan**. Lo que cambia es
con qué datos aprenden los modelos de riesgo:

1. **Casos estatales** (`incidentes_estado`), en una tabla aparte para que no aparezcan en el mapa:
   * ATUS georreferenciado de todo Puebla (nivel 1), al cargar `radar atus`.
   * Noticias de inseguridad y accidentes de todo Puebla (`radar estado-noticias`, nivel 2). Se
     descartan notas de detenciones, sentencias o de otros estados, y las que solo ubican el
     municipio completo; la misma nota en varios medios (misma categoría, <300 m, <24 h) cuenta una vez.
   * Registros con coordenadas que se obtengan por transparencia (`radar estado-csv`, nivel 1).
2. **Celdas estatales** (`celdas_estado`): para no descargar la red vial de todo el estado, se toman
   las celdas con casos y sus vecinas en un anillo H3 de 2 (zonas cercanas sin incidente que sirven
   de **controles**), con un tope de 12 000 celdas repartido entre inseguridad y vial. Sus atributos
   (tipo de vía, cruces, luminarias, distancia a carretera, localidad) se calculan con OpenStreetMap
   exactamente igual que los de Nopalucan (`radar estado-celdas`).
3. **Entrenamiento:** el modelo se ajusta con las celdas de Nopalucan **y** las estatales. Las
   variables no dependen del lugar, así que lo aprendido (por ejemplo, que los cruces de carretera
   sin luminarias concentran asaltos de noche) se puede aplicar a Nopalucan.
4. **Predicción:** el predictor serializado se recorta a las celdas de Nopalucan; la escala 0–100 y la
   tabla `riesgo_celda` se calculan solo con ellas.
5. **Tamaño:** si la matriz celda × hora pasa de 150 000 filas, se conservan todos los positivos y una
   muestra aleatoria de los ceros (`max_filas_entrenamiento`). El orden de las predicciones no cambia,
   pero la prevalencia de prueba sí: la fracción muestreada se registra con las métricas.

Las celdas de Nopalucan se quitan de las estatales y viceversa, para que ningún caso cuente dos veces.

### 3.5 Data Warehouse (`backend/radar/dw.py`)

AWS S3 (o carpeta local en desarrollo), en tres zonas particionadas por fecha:

```
crudo/<fuente>/fecha=AAAA-MM-DD/...        OSM, RSS, CSV oficiales sin modificar
procesado/<conjunto>/fecha=.../*.parquet   celdas, datasets de entrenamiento (con columna objetivo),
procesado/<conjunto>/actual.parquet        incidentes sin datos personales, riesgo, puntos negros
modelos/<nombre>/<versión>.joblib + .json  modelos serializados y su ficha (métricas, hiperparámetros)
```

Cada archivo se registra en la tabla `catalogo_dw` (capa, conjunto, ruta, formato, filas, columnas,
bytes y SHA-256). En S3 los objetos se cifran con AES-256 y el acceso es por rol IAM.

## 4. Modelado (Modeling)

### 4.1 Clasificación de noticias (supervisado)

TF-IDF de palabras (1–2 gramas) y de caracteres (3–5 gramas) + **regresión logística** multinomial
con tres clases (vial, delito, irrelevante) y pesos balanceados.

* **Supuestos:** las clases se separan linealmente en el espacio TF-IDF.
* **Función de pérdida:** entropía cruzada con regularización L2:
  `min_w  −Σ log softmax(w·x_i)[y_i] + ‖w‖² / (2C)`.
* **Ajuste:** `C` se elige con `GridSearchCV` (5 pliegues, F1 macro).
* **Subtipo:** el tipo de hecho (choque, volcadura, asalto…) se asigna con reglas de palabras clave.

### 4.2 Extracción de lugares y geocodificación

spaCy en español con un `EntityRuler` construido desde el diccionario `lugares`. Reglas de mayor a
menor precisión:

| Mención | Confianza |
|---|---|
| Calle + localidad | 0.85 |
| Calle única | 0.70 |
| Carretera + localidad | 0.60 (punto de la carretera más cercano a la localidad) |
| Localidad | 0.45 |
| Solo carretera | 0.25 |

Los modelos usan solo incidentes con confianza ≥ 0.4.

### 4.3 Puntos negros (no supervisado): HDBSCAN

HDBSCAN construye un árbol de densidad con la **distancia de alcanzabilidad mutua**
`d_mreach(a,b) = max(core_k(a), core_k(b), d(a,b))`, donde `d` es la distancia haversine y `core_k`
la distancia al k-ésimo vecino (`k = min_samples`). Después extrae los grupos estables
(selección por hojas, para focos compactos).

* **Supuestos:** un punto negro es una región de mayor densidad que su entorno. No se asume número
  de grupos ni forma convexa. Los puntos aislados se tratan como ruido.
* **Selección de `min_cluster_size`:** barrido de {5, 8, 10, 15, 20}. Se elige el valor con mayor
  **Silueta** entre los que dan al menos 2 grupos compactos (≤ 700 m) y ≤ 85 % de ruido. También
  se reporta **Davies-Bouldin**.
* **Resultado:** cada grupo se convierte en un polígono (casco convexo + 75 m) con su tipo de hecho
  más frecuente y su hora pico.

### 4.4 Índice de riesgo (supervisado)

**Objetivo:** `P(incidente en la celda c a la hora h)` en el periodo de prueba temporal.

**Variantes comparadas:**

| Variante | Supuestos / justificación |
|---|---|
| Línea base: historial | Sin aprendizaje: `hist_celda_hora + 0.3·hist_vecinas_hora + 0.05·hist_celda`. Referencia mínima |
| Regresión logística | Efectos aditivos en el logit; variables estandarizadas; pesos balanceados |
| Random Forest | Interacciones no lineales; promedio de árboles con hojas de al menos 20 casos |
| XGBoost (base) | Boosting de árboles: minimiza la log-pérdida `Σ ℓ(y_i, ŷ_i) + Σ_k (γT_k + ½λ‖w_k‖²)` añadiendo árboles por gradiente de segundo orden |
| XGBoost (optimizado) | Igual, con hiperparámetros de `RandomizedSearchCV` |

* **Desbalance:** los incidentes son raros. Se usa `scale_pos_weight = √(neg/pos)` (máximo 30) en
  XGBoost y `class_weight="balanced"` en los demás.
* **Selección:** mayor PR-AUC media en validación cruzada (5 pliegues agrupados por celda). Después
  la variante elegida se reentrena con todas las celdas.
* **Día de la semana:** se modela como un factor multiplicativo del municipio,
  `P(c, d, h) = P(c, h) · w_d`, donde `w_d` es la frecuencia relativa del día con suavizado de
  Laplace. Con los datos de un municipio no se puede estimar 7 × 24 combinaciones por celda.

**Escala 0–100:** `índice = 100 · √clip((p − p50)/(p99.9 − p50), 0, 1)`, con los percentiles
calculados sobre todo el municipio. Es un índice **relativo**, no una probabilidad.

**Modos según los datos disponibles:**

| Modo | Condición |
|---|---|
| Espaciotemporal | ≥ 80 incidentes con hora |
| Espacial + perfil ATUS | Pocos incidentes con hora |
| Densidad | Sin datos para entrenar |

**Inferencia:**

* Por lotes: tabla `riesgo_celda`, para el mapa.
* En línea: la API carga el `.joblib` activo del Data Warehouse y calcula el índice de un punto o un
  trayecto. Una prueba automática verifica que ambos coinciden.

## 5. Evaluación (Evaluation)

Métricas en el conjunto de **prueba** (celdas no vistas):

* **ROC-AUC.**
* **PR-AUC.** Es la métrica principal: con prevalencias de 1–3 %, la exactitud no sirve, porque
  marcar todo como "sin incidente" acierta más del 97 %.
* **F1, precisión y exhaustividad** al marcar el 5 % de zonas-hora con mayor índice (umbral
  operativo).
* **Captura en el 10 %:** proporción de incidentes en el 10 % de zonas-hora con mayor índice.
* **Prevalencia,** para interpretar la PR-AUC: un modelo al azar obtiene PR-AUC ≈ prevalencia.

Los resultados de la corrida vigente se consultan en el panel `/panel` (sección «¿Qué tan confiables
son los modelos?») y con `python -m radar reporte`, que los imprime en Markdown.

**Solo datos reales.** El sistema no usa datos sintéticos; los datos simulados existen únicamente en
las pruebas automáticas (`backend/tests/datos_sinteticos.py`). Con pocos incidentes reales ubicados,
la comparación de variantes no se ejecuta (hacen falta al menos 20 incidentes, 8 de ellos en el
periodo de prueba) y el índice se calcula en modo densidad; el panel lo indica. Conforme se acumulen
noticias, publicaciones capturadas, reportes y registros oficiales, `radar modelos` (diario y
automático) pasa a los modos supervisados y reporta las métricas.

### 5.1 Resultados de la corrida en producción (AWS EC2, 1 de diciembre de 2026)

Corrida de `python -m radar modelos` en la instancia EC2, con el Data Warehouse en S3. Se usaron casos
de niveles 1 y 2 de los últimos 24 meses (ver §3.6).

| Datos de entrenamiento | Inseguridad | Vial |
|---|---|---|
| Casos estatales disponibles | 240 (54 municipios) | 10 275 (87 municipios) |
| Casos usados tras limpieza | 212 | 10 079 |
| Casos con hora conocida | 0 | 9 665 |
| Casos de Nopalucan | 0 | 0 |
| Modo de entrenamiento | espacial (por zona) | espaciotemporal (zona × hora) |

**Riesgo vial (modelo principal).** Validación cruzada agrupada por celda de 5 pliegues y prueba en
celdas que ningún modelo vio:

| Variante | PR-AUC (VC, 5 pliegues) | ROC-AUC | PR-AUC | F1@5 % | Captura@10 % |
|---|---|---|---|---|---|
| Línea base: historial (sin aprendizaje) | 0.195 ± 0.028 | 0.890 | 0.140 | 0.217 | 0.64 |
| Regresión logística | 0.206 ± 0.029 | 0.908 | 0.159 | 0.217 | 0.69 |
| Random Forest | 0.211 ± 0.025 | 0.909 | 0.159 | 0.227 | 0.70 |
| XGBoost (base) | 0.212 ± 0.027 | 0.911 | 0.158 | 0.220 | 0.70 |
| **XGBoost (optimizado), elegido** | **0.219 ± 0.023** | **0.916** | **0.165** | **0.229** | **0.72** |

* **Ciclo de optimización.** La búsqueda aleatoria de hiperparámetros (`RandomizedSearchCV`) llevó la
  PR-AUC en validación cruzada de XGBoost de **0.209 ± 0.020 a 0.223 ± 0.020**.
* **Frente a la línea base,** el modelo elegido mejora todas las métricas. El 10 % de zonas-hora que
  marca como más riesgosas concentra el **72 %** de los accidentes de prueba, contra 64 % del
  historial solo.
* La ROC-AUC alta (0.916) se explica en parte porque muchas combinaciones zona-hora nunca tienen
  accidentes. Por eso la métrica de selección es la PR-AUC.

**Riesgo de inseguridad (modelo exploratorio):**

| Variante | PR-AUC (VC, 5 pliegues) | ROC-AUC | PR-AUC | F1@5 % | Captura@10 % |
|---|---|---|---|---|---|
| Línea base: historial (sin aprendizaje) | 0.219 ± 0.111 | 0.670 | 0.118 | 0.091 | 1.00 |
| **Regresión logística, elegida** | **0.264 ± 0.129** | **0.834** | **0.215** | **0.174** | 0.53 |
| Random Forest | 0.232 ± 0.076 | 0.752 | 0.131 | 0.130 | 0.35 |
| XGBoost (base) | 0.172 ± 0.081 | 0.710 | 0.068 | 0.086 | 0.24 |
| XGBoost (optimizado) | 0.222 ± 0.102 | 0.778 | 0.160 | 0.130 | 0.41 |

* La búsqueda de hiperparámetros llevó la PR-AUC en validación cruzada de XGBoost de 0.190 ± 0.022 a
  0.213 ± 0.074. Aun así, la regresión logística, más simple, generaliza mejor con tan pocos casos.
* **La variación entre pliegues es alta** (± 0.13): con 212 casos las cifras son indicativas, no
  concluyentes.
* **Captura@10 % de la línea base = 1.00.** Varias noticias se geocodifican al centro de la misma
  colonia o localidad y caen en las mismas celdas; el historial «adivina» esas celdas y, con pocos
  positivos de prueba, su captura se infla. Por eso el modelo se elige por PR-AUC en validación
  cruzada y no por captura.
* **Por qué hay pocos casos.** De 7 123 notas estatales leídas, 2 898 eran hechos relevantes, pero en
  una revisión de 400 de las no ubicadas, la mitad no menciona ningún lugar más preciso que
  «Puebla». Con colonia, calle o localidad pequeña solo se ubicaron 240 casos de inseguridad.

**Puntos negros (HDBSCAN).** 0 grupos en esta corrida. Se calculan solo con casos de Nopalucan (no
con los estatales) y hacen falta al menos 5 casos a menos de 700 m entre sí; Silueta y Davies-Bouldin
se reportan cuando existe al menos un grupo.

**Clasificador de noticias.** F1 macro en validación cruzada = 1.000 (C = 0.5). Es una métrica
optimista: se evalúa con frases de ejemplo del propio proyecto, más fáciles de separar que los
titulares reales. Falta validarlo con titulares etiquetados a mano.

## 6. Despliegue (Deployment)

FastAPI + Next.js + PostgreSQL/PostGIS en Docker Compose, detrás de Caddy, en una instancia **AWS
EC2**, con el Data Warehouse en **S3** y un servicio **systemd**. Guía paso a paso en
`DESPLIEGUE_AWS.md`; operación diaria en `MANUAL_TECNICO.md`.

**Por qué Next.js y no Streamlit:** la rúbrica permite otra herramienta. Se necesitaba una PWA que
funcione en el celular de la ciudadanía (mapa a pantalla completa, GPS, instalación como app) y un
panel para autoridades. El análisis, los modelos y la inferencia siguen íntegramente en Python.

## 7. Limitaciones

* **Sin ubicación oficial en Nopalucan.** SESNSP no tiene coordenadas y la base georreferenciada de
  ATUS no incluye Nopalucan (solo 6 municipios urbanos de Puebla, que se usan para entrenar). Los
  puntos del mapa vienen de noticias, publicaciones capturadas, reportes y registros oficiales
  georreferenciados que haya que solicitar (IMT, Protección Civil, transparencia).
* **Pocos datos de Nopalucan.** Por eso se entrena con el estado (§3.6). Las métricas de prueba
  describen sobre todo celdas de otros municipios; con los pocos casos de Nopalucan no se puede medir
  por separado qué tan bien predice ahí.
* **Diferencia entre zonas (cambio de dominio).** La mayoría de los casos estatales vienen de zonas
  urbanas (la base de ATUS solo cubre 6 municipios urbanos) y Nopalucan es semirrural. Las variables
  de infraestructura ayudan a trasladar lo aprendido, pero el patrón urbano pesa más; conviene
  sumar noticias de municipios rurales y registros de transparencia de la región.
* **Ubicación de las noticias estatales.** Se ubican por colonia, calle o junta auxiliar con
  Nominatim (confianza 0.45–0.75). Se pueden revisar con `radar estado-exportar` y quitar con
  `radar estado-descartar`.
* **Sesgo de cobertura.** La auditoría por localidad del panel señala posibles subregistros.
* **Clasificador de noticias optimista.** Está entrenado con titulares de plantilla. Hay que agregar
  titulares reales etiquetados en `backend/datos/noticias_etiquetadas.csv`.
* **Trayectos en línea recta.** La predicción de ruta une los puntos marcados en línea recta; no hay
  cálculo de rutas sobre la red vial.
