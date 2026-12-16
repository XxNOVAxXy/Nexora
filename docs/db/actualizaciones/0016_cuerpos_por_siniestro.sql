-- ====================================================================================================================
-- Nexora: actualización 0016_cuerpos_por_siniestro
-- Fecha de la migración: 2026-12-16
-- Aplica sobre: una base con Nexora en la versión 0015_correos_vistos
-- Deja la base en la versión: 0016_cuerpos_por_siniestro
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   cuerpos_por_siniestro: el Aviso de siniestro tiene conector y estructura del cuerpo POR TIPO DE SINIESTRO
--
--   Por qué: cada tipo de siniestro (Colisión, Daños, GMM…) se manda a su propio servicio (/V3/Conector/Autos, /Danos,
--   /GMM…) con su propia estructura. Hasta la 0015 había una sola estructura para todo el Aviso de siniestro.
--
--   Cambia <prefijo>cuerpos:
--     - Columna nueva siniestro VARCHAR(40) NOT NULL DEFAULT '': la clave del tipo de siniestro (sin-gmm…). Vacío = la
--       estructura del tipo de documento, como hasta ahora (todos los renglones existentes quedan así: no cambian).
--     - La única <prefijo>uq_cuerpos_tipo (cuenta, tipo_id) se cambia por <prefijo>uq_cuerpos_tipo_siniestro
--       (cuenta, tipo_id, siniestro). Cabe en MySQL 5.6 sin large_prefix: cada columna ≤ 767 bytes (VARCHAR(191) utf8mb4)
--       y el índice suma 1084 bytes (< 3072). No usa RENAME INDEX.
--
--   Datos (solo conectado a la base, no con --sql): copia la estructura compartida actual del Aviso de siniestro (su
--   conector, su etiqueta raíz y su versión activa) a cada tipo de siniestro de la cuenta como su v1, con la nota «Copia
--   de la estructura compartida…». No borra ni cambia la compartida: queda de respaldo para los tipos sin estructura
--   propia. El id del tipo «Aviso de siniestro» se lee (solo lectura) de los archivos de tipos de documento de Nexora
--   (<datos>/tipos_documento); si no se encuentran, no se copia nada y Nexora usa la compartida (el envío no cambia).
--
--   downgrade borra las estructuras por tipo de siniestro y regresa la única anterior.
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0016_cuerpos_por_siniestro.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0016_cuerpos_por_siniestro
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0015_correos_vistos -> 0016_cuerpos_por_siniestro

ALTER TABLE nexora_cuerpos ADD COLUMN siniestro VARCHAR(40) NOT NULL COMMENT 'Aviso de siniestro: clave del tipo de siniestro (sin-gmm…); vacío = la estructura del tipo de documento (compartida)' DEFAULT '';

ALTER TABLE nexora_cuerpos DROP INDEX nexora_uq_cuerpos_tipo;

ALTER TABLE nexora_cuerpos ADD CONSTRAINT nexora_uq_cuerpos_tipo_siniestro UNIQUE (cuenta, tipo_id, siniestro);

-- 0016: la copia de la estructura compartida del Aviso de siniestro a cada tipo de siniestro se hace solo con 'alembic upgrade head' (lee los tipos de documento de Nexora). Sin ella Nexora usa la compartida.;

UPDATE nexora_alembic_version SET version_num='0016_cuerpos_por_siniestro' WHERE nexora_alembic_version.version_num = '0015_correos_vistos';
