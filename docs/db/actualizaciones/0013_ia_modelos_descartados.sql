-- ====================================================================================================================
-- Nexora: actualización 0013_ia_modelos_descartados
-- Fecha de la migración: 2026-12-03
-- Aplica sobre: una base con Nexora en la versión 0012_ia_llamadas
-- Deja la base en la versión: 0013_ia_modelos_descartados
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   ia_modelos_descartados: modelos de IA que respondieron 404 o están retirados (persistente, no solo en memoria)
--
--   Por qué: un modelo que da 404 («no longer available to new users») o que ya no aparece en la lista del proveedor se
--   descartaba solo en memoria; al reiniciar el backend se volvía a intentar en cada documento (y a fallar).
--
--   Crea <prefijo>ia_modelos_descartados: un renglón por (proveedor, modelo) con el motivo y el código (model_unavailable o
--   retirado). Se borra al guardar otra API key o cambiar de proveedor; una prueba de conexión correcta con un modelo lo
--   quita. downgrade borra la tabla (los modelos se vuelven a probar).
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0013_ia_modelos_descartados.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0013_ia_modelos_descartados
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0012_ia_llamadas -> 0013_ia_modelos_descartados

CREATE TABLE nexora_ia_modelos_descartados (
    id BIGINT NOT NULL COMMENT 'Identificador del renglón' AUTO_INCREMENT, 
    proveedor VARCHAR(20) NOT NULL COMMENT 'Proveedor de IA: gemini', 
    modelo VARCHAR(100) NOT NULL COMMENT 'Modelo que ya no se intenta (gemini-2.5-flash-lite…)', 
    codigo VARCHAR(40) NOT NULL COMMENT 'Por qué: model_unavailable (respondió 404) o retirado (ya no está en la lista del proveedor)' DEFAULT 'model_unavailable', 
    motivo VARCHAR(300) COMMENT 'Mensaje del error, sin la API key', 
    creado DATETIME NOT NULL COMMENT 'Cuándo se descartó (UTC)' DEFAULT CURRENT_TIMESTAMP, 
    PRIMARY KEY (id), 
    CONSTRAINT nexora_uq_ia_modelos_descartados UNIQUE (proveedor, modelo)
)ENGINE=InnoDB CHARSET=utf8mb4 COMMENT='Nexora: modelos de IA no disponibles (404 o retirados), se limpia al cambiar de llave o de proveedor' COLLATE utf8mb4_unicode_ci;

UPDATE nexora_alembic_version SET version_num='0013_ia_modelos_descartados' WHERE nexora_alembic_version.version_num = '0012_ia_llamadas';
