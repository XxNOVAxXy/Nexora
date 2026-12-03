-- ====================================================================================================================
-- Nexora: actualización 0012_ia_llamadas
-- Fecha de la migración: 2026-12-03
-- Aplica sobre: una base con Nexora en la versión 0011_conector_por_defecto
-- Deja la base en la versión: 0012_ia_llamadas
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   ia_llamadas: registro de cada llamada a la IA (proveedor, modelo, milisegundos, resultado y código de error)
--
--   Por qué: la bitácora de eventos solo guarda el resultado final de cada documento, ya con los reintentos y los modelos
--   de respaldo; el tiempo de cada intento solo salía en la consola. Sin eso no se puede medir la confiabilidad de cada
--   modelo (tasa de éxito, tiempo promedio, 503 / 404 / tiempo agotado).
--
--   Crea <prefijo>ia_llamadas: un renglón por intento (también la prueba de conexión y la consulta de modelos). Nunca guarda
--   el contenido de los documentos, los prompts, las respuestas ni la API key: solo proveedor, modelo, operación, número de
--   intento, milisegundos, resultado, código de error, estado HTTP y, en detalle (JSON como LONGTEXT en MySQL 5.6),
--   los tokens usados. downgrade borra la tabla (es solo un registro).
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0012_ia_llamadas.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0012_ia_llamadas
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0011_conector_por_defecto -> 0012_ia_llamadas

CREATE TABLE nexora_ia_llamadas (
    id BIGINT NOT NULL COMMENT 'Identificador del renglón' AUTO_INCREMENT, 
    fecha DATETIME NOT NULL COMMENT 'Cuándo terminó el intento (UTC)' DEFAULT CURRENT_TIMESTAMP, 
    proveedor VARCHAR(20) NOT NULL COMMENT 'Proveedor de IA: gemini', 
    modelo VARCHAR(100) NOT NULL COMMENT 'Modelo que se llamó (gemini-3.1-flash-lite…)', 
    operacion VARCHAR(20) NOT NULL COMMENT 'extraccion, clasificacion, campo, estructura, prueba o modelos', 
    intento INTEGER NOT NULL COMMENT 'Número de intento con ese modelo: 1, 2, 3' DEFAULT 1, 
    milisegundos INTEGER NOT NULL COMMENT 'Duración del intento en milisegundos', 
    resultado VARCHAR(10) NOT NULL COMMENT 'ok o error', 
    codigo VARCHAR(40) COMMENT 'Código del error: authentication, model_unavailable, unavailable, quota, timeout…', 
    estado_http INTEGER COMMENT 'Estado HTTP que respondió el proveedor (401, 404, 429, 503…), si lo hubo', 
    detalle LONGTEXT COMMENT 'JSON (texto): tokens de entrada, salida y razonamiento. Nunca contenido ni la API key', 
    PRIMARY KEY (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COMMENT='Nexora: registro de llamadas a la IA (un renglón por intento, sin contenido de documentos ni llaves)' COLLATE utf8mb4_unicode_ci;

CREATE INDEX nexora_ix_ia_llamadas_fecha ON nexora_ia_llamadas (fecha);

CREATE INDEX nexora_ix_ia_llamadas_modelo ON nexora_ia_llamadas (proveedor, modelo, fecha);

UPDATE nexora_alembic_version SET version_num='0012_ia_llamadas' WHERE nexora_alembic_version.version_num = '0011_conector_por_defecto';
