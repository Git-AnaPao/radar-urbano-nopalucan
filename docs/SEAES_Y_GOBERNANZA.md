# Criterios SEAES, ética y gobernanza de datos

## 1. Criterio rector: Responsabilidad social

**Qué atiende.** Una necesidad real del municipio: saber dónde y cuándo ocurren los delitos para
prevenirlos. El SESNSP registró entre 88 y 202 carpetas de investigación al año en Nopalucan entre
2015 y 2024, pero sin calle ni hora. De forma complementaria, el sistema también atiende los
accidentes en la carretera y los cruceros.

**Cómo se materializa en el sistema:**

* **En los datos:** combina fuentes oficiales, medios y ciudadanía, cada una con su nivel de
  confianza. Usa datos abiertos (OpenStreetMap, INEGI, SESNSP).
* **En el algoritmo:**
  * Índice relativo, no probabilidad.
  * Los modelos solo aprenden de información de nivel 1 y 2.
  * La auditoría por localidad evita leer "sin datos" como "seguro".
* **En la interfaz:**
  * Recomendaciones concretas por zona: señalización, alumbrado, patrullaje en una franja horaria.
  * Aviso visible cuando aún hay pocos registros («sin registros» no significa «seguro»).
  * Aviso de privacidad y recordatorio del 911.

## 2. Criterio complementario: Innovación social

Es una herramienta de bajo costo y replicable: código abierto, datos abiertos y una sola instancia
EC2 pequeña. Cualquier municipio de Puebla la adapta cambiando la clave INEGI, la caja geográfica y
el diccionario de lugares (`backend/radar/config.py` y `backend/datos/lugares_semilla.json`). La
ciudadanía participa con reportes que el sistema corrobora.

## 3. Indicadores medibles

El sistema los calcula y los muestra en `/panel` (sección "Indicadores de impacto social"). También
salen en `radar reporte`.

| Id | Indicador | Cálculo | Meta |
|---|---|---|---|
| I1 | Oportunidad | Mediana de horas entre la publicación de una nota y su registro en el sistema | ≤ 2 h |
| I2 | Confiabilidad | % de incidentes del último año en nivel 1 o 2 | ≥ 80 % |
| I3 | Participación | Reportes ciudadanos en 30 días y % corroborados por otra fuente | Creciente; ≥ 30 % corroborados |
| I4 | Cobertura territorial | Localidades con al menos un registro / localidades del municipio | Todas |
| I5 | Focalización | % de incidentes dentro de puntos negros frente a % del territorio que ocupan | Concentración alta = intervención barata y focalizada |

## 4. Tecnología emergente

**Analítica geoespacial avanzada:**

* Indexación hexagonal H3.
* PostGIS para consultas espaciales.
* Agrupamiento por densidad con distancia geodésica (HDBSCAN haversine).
* Inferencia espacio-temporal.

**Procesamiento de lenguaje natural:**

* Clasificación de noticias.
* Reconocimiento de lugares con spaCy y un diccionario local.
* Geocodificación jerárquica.

**Prácticas de MLOps:**

* Modelos versionados en S3 con su ficha.
* Bitácora de entrenamientos y métricas en la base de datos.
* Reentrenamiento diario automático.
* Recarga del modelo en la API cuando cambia la versión.
* Pruebas automatizadas.

## 5. Privacidad y normatividad

* **Marco:** Ley Federal de Protección de Datos Personales en Posesión de los Particulares (DOF
  20-03-2025). Si lo opera el ayuntamiento: Ley General de Protección de Datos Personales en
  Posesión de Sujetos Obligados.
* **Minimización:**
  * No se piden nombre, teléfono ni cuenta.
  * La IP solo se usa en memoria para limitar envíos.
  * En la base de datos se guarda un hash con sal secreta (`RADAR_SAL_PRIVACIDAD`), que sirve para
    no contar dos veces a la misma persona y no permite recuperar la IP.
  * De las noticias se guardan titular, enlace y medio; no fotografías.
  * Las publicaciones de redes sociales no se extraen con scripts (lo prohíben los términos de uso);
    una persona del equipo las captura en `/admin` copiando solo el texto del hecho, la página y el
    enlace, sin fotos ni nombres de personas.
* **Aviso de privacidad** en `/privacidad`, enlazado desde el formulario de reporte. Hay que completar
  los datos del responsable antes de publicar.
* **Seguridad:**
  * Base de datos sin puertos expuestos en producción.
  * Secretos en `.env` con permisos 600.
  * S3 con cifrado AES-256 y acceso por rol IAM, sin claves en el código.
  * HTTPS automático con dominio.
  * Moderación con token.
* **Datos publicados:** el Data Warehouse (`radar dw-exportar`) excluye textos libres y emisores.

## 6. Mitigación de sesgos

| Riesgo | Mitigación implementada |
|---|---|
| Sesgo de cobertura mediática (se reporta más la carretera que los caminos vecinales) | Auditoría por localidad (incidentes por km de vía y % de medios) con alerta de subregistro; avisos en la app |
| Estigmatización de colonias | Índice relativo, sin datos de personas, recomendaciones de infraestructura y prevención (no de "zonas peligrosas") |
| Reportes falsos o malintencionados | Nivel 3 no entrena los modelos; corroboración por fuentes independientes; límite de envíos por hora; moderación opcional |
| Retroalimentación (más patrullaje → más registros → más patrullaje) | Se documenta; los modelos se reentrenan con ventana de 24 meses y se comparan contra la línea base |
| Sesgo urbano al entrenar con todo Puebla (la mayoría de los casos viene de la capital y su zona conurbada; Nopalucan es semirrural) | Mismas variables de infraestructura en todo el estado; el índice se escala solo dentro de Nopalucan; las fuentes estatales se pueden revisar y descartar (`estado-exportar`, `estado-descartar`); se documenta como limitación |
| Clasificador entrenado con plantillas | Reportado como limitación; corpus de titulares reales etiquetados en `noticias_etiquetadas.csv` |
