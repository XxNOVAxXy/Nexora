-- ====================================================================================================================
-- Nexora: actualización 0002_recepcion_origen_detalle
-- Fecha de la migración: 2026-11-24
-- Aplica sobre: una base con Nexora en la versión 0001_baseline
-- Deja la base en la versión: 0002_recepcion_origen_detalle
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   columnas documentos.recepcion, eventos.origen y eventos.detalle
--
--   Solo agrega columnas que admiten NULL: no cambia ni borra nada de lo existente. Además mueve a
--   documentos.recepcion lo que la versión anterior guardaba en datos["recepcion"]; datos queda solo para la
--   extracción (si no tenía nada más, queda en NULL).
--
--   Aplicar: alembic -c backend/alembic.ini upgrade head.
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0002_recepcion_origen_detalle.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0002_recepcion_origen_detalle
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0001_baseline -> 0002_recepcion_origen_detalle

ALTER TABLE documentos ADD COLUMN recepcion JSON;

ALTER TABLE eventos ADD COLUMN origen VARCHAR(15);

ALTER TABLE eventos ADD COLUMN detalle JSON;

UPDATE documentos SET recepcion = CASE WHEN JSON_TYPE(JSON_EXTRACT(datos, '$.recepcion')) = 'NULL' THEN NULL ELSE JSON_EXTRACT(datos, '$.recepcion') END, datos = CASE WHEN JSON_LENGTH(datos) = 1 THEN NULL ELSE JSON_REMOVE(datos, '$.recepcion') END WHERE JSON_TYPE(datos) = 'OBJECT' AND JSON_CONTAINS_PATH(datos, 'one', '$.recepcion');

UPDATE nexora_alembic_version SET version_num='0002_recepcion_origen_detalle' WHERE nexora_alembic_version.version_num = '0001_baseline';
