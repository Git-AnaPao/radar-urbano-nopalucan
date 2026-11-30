"""Configuración central. Cada valor se puede cambiar con una variable RADAR_*."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Ajustes(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RADAR_", env_file=".env", extra="ignore")

    database_url: str = "postgresql://radar:radar@localhost:5432/radar"

    # Delimitación geográfica
    municipio: str = "Nopalucan"
    estado: str = "Puebla"
    cve_ent: int = 21          # Puebla
    cve_mun: int = 104         # Nopalucan (clave geoestadística 21104)
    poblacion: int = 32772     # Censo de Población y Vivienda 2020 (INEGI), para tasas por 100 mil hab.
    h3_res: int = 9            # hexágonos de ~0.1 km² (~350 m de ancho)
    # Caja aproximada del municipio; `radar osm` la sustituye por el límite real.
    bbox_sur: float = 19.140
    bbox_oeste: float = -97.935
    bbox_norte: float = 19.285
    bbox_este: float = -97.745
    centro_lat: float = 19.2225
    centro_lon: float = -97.8215
    zona_horaria: str = "America/Mexico_City"

    # Modelos
    meses_historial: int = 24
    hdbscan_min_cluster: int = 8
    punto_negro_max_m: int = 700        # se descartan grupos más extensos (no son un punto)
    min_incidentes_con_hora: int = 80   # por debajo, la hora sale del perfil ATUS
    hdbscan_barrido: str = "5,8,10,15,20"   # valores de min_cluster_size que se comparan
    horas_alerta_reciente: int = 48
    busqueda_iteraciones: int = 10      # combinaciones de hiperparámetros por modelo (0 = sin búsqueda)
    niveles_para_modelos: int = 2       # se entrena con incidentes de nivel 1 y 2 (no con nivel 3)

    # Entrenamiento con casos de todo el estado (el mapa y el panel siguen siendo de Nopalucan)
    entrenar_con_estado: bool = True
    estado_anillo: int = 2              # vecinas H3 de cada caso que también entran (controles)
    estado_max_celdas: int = 12000      # tope de celdas estatales para que el entrenamiento quepa en una laptop
    estado_res_grupo: int = 6           # se descarga OSM por hexágono padre (~36 km²)
    max_filas_entrenamiento: int = 150000   # filas (celda, hora); arriba de esto se muestrean los ceros
    # Caja de Puebla (sur, oeste, norte, este) para validar coordenadas estatales
    estado_bbox: str = "17.85,-99.10,20.85,-96.70"
    consultas_estado: str = (
        "asalto,robo a transeúnte,robo de vehículo,asalto transporte público,robo a negocio,"
        "robo a casa habitación,balacera,homicidio,robo de motocicleta"
    )

    # Corroboración entre fuentes (niveles de confianza)
    corroboracion_m: int = 300
    corroboracion_horas: int = 24

    # Data Warehouse: "local" (carpeta), "s3" (AWS S3) o "ninguno"
    dw_backend: str = "local"
    dw_carpeta: str = "dw"
    s3_bucket: str = ""
    s3_prefijo: str = "radar-urbano"
    aws_region: str = "us-east-1"

    # API
    cors_origenes: str = "*"
    admin_token: str = "cambia-este-token"
    moderar_reportes: bool = False
    reportes_por_hora_ip: int = 6
    # Secreto para guardar solo un resumen irreversible (hash) de quien reporta
    sal_privacidad: str = "cambia-esta-sal"

    # Noticias: consultas a Google News RSS y feeds RSS adicionales (separados por coma)
    consultas_noticias: str = (
        "Nopalucan choque,Nopalucan accidente,Nopalucan volcadura,Nopalucan asalto,"
        "Nopalucan robo,Ixtiyucan,carretera Amozoc-Oriental accidente"
    )
    feeds_extra: str = ""
    user_agent: str = "RadarUrbanoNopalucan/1.0 (proyecto académico)"

    @property
    def sqlalchemy_url(self) -> str:
        url = self.database_url
        for viejo in ("postgresql://", "postgres://"):
            if url.startswith(viejo):
                return "postgresql+psycopg://" + url[len(viejo):]
        return url

    @property
    def bbox(self) -> tuple[float, float, float, float]:
        """(sur, oeste, norte, este)"""
        return (self.bbox_sur, self.bbox_oeste, self.bbox_norte, self.bbox_este)

    @property
    def caja_estado(self) -> tuple[float, float, float, float]:
        s, o, n, e = (float(x) for x in self.estado_bbox.split(","))
        return (s, o, n, e)


@lru_cache
def ajustes() -> Ajustes:
    return Ajustes()
