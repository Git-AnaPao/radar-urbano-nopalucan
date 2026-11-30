CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE catalogo_dw (
	id BIGSERIAL NOT NULL, 
	capa TEXT NOT NULL, 
	conjunto TEXT NOT NULL, 
	ruta TEXT NOT NULL, 
	formato TEXT NOT NULL, 
	filas INTEGER, 
	bytes BIGINT NOT NULL, 
	sha256 TEXT NOT NULL, 
	columnas JSONB, 
	creado_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id)
);

CREATE INDEX ix_catalogo_dw_conjunto ON catalogo_dw (conjunto);

CREATE TABLE celdas (
	h3 TEXT NOT NULL, 
	geom geometry(POLYGON,4326) NOT NULL, 
	centro geometry(POINT,4326) NOT NULL, 
	tipo_vialidad TEXT DEFAULT 'sin_via' NOT NULL, 
	dist_carretera_m FLOAT DEFAULT '99999' NOT NULL, 
	long_vias_m FLOAT DEFAULT '0' NOT NULL, 
	n_cruces INTEGER DEFAULT '0' NOT NULL, 
	cruce_ferroviario BOOLEAN DEFAULT 'false' NOT NULL, 
	luminarias INTEGER DEFAULT '0' NOT NULL, 
	localidad TEXT, 
	PRIMARY KEY (h3)
);

CREATE INDEX idx_celdas_geom ON celdas USING gist (geom);

CREATE TABLE celdas_estado (
	h3 TEXT NOT NULL, 
	lat FLOAT NOT NULL, 
	lon FLOAT NOT NULL, 
	grupo TEXT NOT NULL, 
	tipo_vialidad TEXT DEFAULT 'sin_via' NOT NULL, 
	dist_carretera_m FLOAT DEFAULT '99999' NOT NULL, 
	long_vias_m FLOAT DEFAULT '0' NOT NULL, 
	n_cruces INTEGER DEFAULT '0' NOT NULL, 
	cruce_ferroviario BOOLEAN DEFAULT 'false' NOT NULL, 
	luminarias INTEGER DEFAULT '0' NOT NULL, 
	localidad TEXT, 
	PRIMARY KEY (h3)
);

CREATE INDEX ix_celdas_estado_grupo ON celdas_estado (grupo);

CREATE TABLE entrenamientos (
	id BIGSERIAL NOT NULL, 
	modelo TEXT NOT NULL, 
	version TEXT NOT NULL, 
	entrenado_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	modo TEXT, 
	algoritmo TEXT NOT NULL, 
	hiperparametros JSONB DEFAULT '{}' NOT NULL, 
	n_incidentes INTEGER DEFAULT '0' NOT NULL, 
	n_con_hora INTEGER DEFAULT '0' NOT NULL, 
	variacion_horaria BOOLEAN DEFAULT 'false' NOT NULL, 
	ruta_artefacto TEXT, 
	notas TEXT, 
	activo BOOLEAN DEFAULT 'true' NOT NULL, 
	PRIMARY KEY (id)
);

CREATE INDEX ix_entrenamientos_modelo ON entrenamientos (modelo);

CREATE TABLE estadistica_mensual (
	fuente TEXT NOT NULL, 
	anio SMALLINT NOT NULL, 
	mes SMALLINT NOT NULL, 
	concepto TEXT NOT NULL, 
	total INTEGER NOT NULL, 
	PRIMARY KEY (fuente, anio, mes, concepto)
);

CREATE TABLE geocache (
	consulta TEXT NOT NULL, 
	resultado JSONB, 
	creado_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (consulta)
);

CREATE TABLE incidentes (
	id BIGSERIAL NOT NULL, 
	categoria TEXT NOT NULL, 
	tipo TEXT NOT NULL, 
	titulo TEXT, 
	descripcion TEXT, 
	fuente TEXT NOT NULL, 
	url TEXT, 
	ocurrido_en TIMESTAMP WITH TIME ZONE NOT NULL, 
	hora_conocida BOOLEAN DEFAULT 'true' NOT NULL, 
	geom geometry(POINT,4326), 
	h3 TEXT, 
	lugar_texto TEXT, 
	confianza_geo FLOAT, 
	nivel_confianza SMALLINT DEFAULT '3' NOT NULL, 
	n_fuentes INTEGER DEFAULT '1' NOT NULL, 
	verificado BOOLEAN DEFAULT 'false' NOT NULL, 
	estado TEXT DEFAULT 'publicado' NOT NULL, 
	creado_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	actualizado_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_incidente_categoria CHECK (categoria IN ('vial', 'delito', 'infraestructura')), 
	CONSTRAINT ck_incidente_fuente CHECK (fuente IN ('oficial', 'medio', 'red_social', 'reporte')), 
	CONSTRAINT ck_incidente_estado CHECK (estado IN ('pendiente', 'publicado', 'rechazado')), 
	CONSTRAINT ck_incidente_nivel CHECK (nivel_confianza BETWEEN 1 AND 3)
);

CREATE INDEX ix_incidentes_h3 ON incidentes (h3);

CREATE INDEX ix_incidentes_ocurrido ON incidentes (ocurrido_en);

CREATE INDEX idx_incidentes_geom ON incidentes USING gist (geom);

CREATE TABLE incidentes_estado (
	id BIGSERIAL NOT NULL, 
	categoria TEXT NOT NULL, 
	tipo TEXT NOT NULL, 
	ocurrido_en TIMESTAMP WITH TIME ZONE NOT NULL, 
	hora_conocida BOOLEAN DEFAULT 'true' NOT NULL, 
	lat FLOAT NOT NULL, 
	lon FLOAT NOT NULL, 
	h3 TEXT NOT NULL, 
	municipio TEXT, 
	lugar_texto TEXT, 
	confianza_geo FLOAT, 
	nivel_confianza SMALLINT DEFAULT '2' NOT NULL, 
	tipo_fuente TEXT NOT NULL, 
	nombre_fuente TEXT, 
	titulo TEXT, 
	url TEXT, 
	huella TEXT NOT NULL, 
	creado_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_inc_estado_categoria CHECK (categoria IN ('vial', 'delito')), 
	CONSTRAINT ck_inc_estado_nivel CHECK (nivel_confianza BETWEEN 1 AND 3), 
	UNIQUE (huella)
);

CREATE INDEX ix_inc_estado_h3 ON incidentes_estado (h3);

CREATE INDEX ix_inc_estado_ocurrido ON incidentes_estado (ocurrido_en);

CREATE TABLE lugares (
	id BIGSERIAL NOT NULL, 
	nombre TEXT NOT NULL, 
	alias TEXT[] DEFAULT '{}' NOT NULL, 
	tipo TEXT NOT NULL, 
	localidad TEXT, 
	geom geometry(POINT,4326) NOT NULL, 
	aproximado BOOLEAN DEFAULT 'false' NOT NULL, 
	origen TEXT DEFAULT 'semilla' NOT NULL, 
	PRIMARY KEY (id)
);

CREATE INDEX idx_lugares_geom ON lugares USING gist (geom);

CREATE TABLE metadatos (
	clave TEXT NOT NULL, 
	valor JSONB NOT NULL, 
	actualizado_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (clave)
);

CREATE TABLE perfil_temporal (
	categoria TEXT NOT NULL, 
	dia_semana SMALLINT NOT NULL, 
	hora SMALLINT NOT NULL, 
	peso FLOAT NOT NULL, 
	fuente TEXT NOT NULL, 
	PRIMARY KEY (categoria, dia_semana, hora)
);

CREATE TABLE puntos_negros (
	id BIGSERIAL NOT NULL, 
	categoria TEXT NOT NULL, 
	geom geometry(POLYGON,4326) NOT NULL, 
	n_incidentes INTEGER NOT NULL, 
	tipo_frecuente TEXT, 
	hora_pico SMALLINT, 
	referencia TEXT, 
	calculado_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	PRIMARY KEY (id)
);

CREATE INDEX idx_puntos_negros_geom ON puntos_negros USING gist (geom);

CREATE TABLE riesgo_celda (
	categoria TEXT NOT NULL, 
	dia_semana SMALLINT NOT NULL, 
	hora SMALLINT NOT NULL, 
	h3 TEXT NOT NULL, 
	score SMALLINT NOT NULL, 
	PRIMARY KEY (categoria, dia_semana, hora, h3)
);

CREATE TABLE fuentes_incidente (
	id BIGSERIAL NOT NULL, 
	incidente_id BIGINT NOT NULL, 
	tipo_fuente TEXT NOT NULL, 
	nombre TEXT, 
	url TEXT, 
	titulo TEXT, 
	emisor TEXT, 
	publicado_en TIMESTAMP WITH TIME ZONE, 
	recibido_en TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	huella TEXT, 
	PRIMARY KEY (id), 
	CONSTRAINT ck_fuente_tipo CHECK (tipo_fuente IN ('oficial', 'medio', 'red_social', 'reporte')), 
	FOREIGN KEY(incidente_id) REFERENCES incidentes (id) ON DELETE CASCADE, 
	UNIQUE (huella)
);

CREATE INDEX ix_fuentes_incidente_incidente_id ON fuentes_incidente (incidente_id);

CREATE TABLE metricas (
	id BIGSERIAL NOT NULL, 
	entrenamiento_id BIGINT NOT NULL, 
	variante TEXT NOT NULL, 
	conjunto TEXT NOT NULL, 
	metrica TEXT NOT NULL, 
	valor FLOAT, 
	seleccionada BOOLEAN DEFAULT 'false' NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(entrenamiento_id) REFERENCES entrenamientos (id) ON DELETE CASCADE
);

CREATE INDEX ix_metricas_entrenamiento_id ON metricas (entrenamiento_id);
