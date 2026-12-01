-- ====================================================================================================================
-- Nexora: actualización 0006_indices_mysql56
-- Fecha de la migración: 2026-11-30
-- Aplica sobre: una base con Nexora en la versión 0005_usuario_pestanas
-- Deja la base en la versión: 0006_indices_mysql56
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   indices_mysql56: correo y message_id a VARCHAR(191) para que sus índices únicos quepan en MySQL 5.6
--
--   Por qué: en MySQL 5.6 (sin innodb_large_prefix, que es lo de fábrica) una columna de un índice no puede pasar de
--   767 bytes; con utf8mb4 (4 bytes por carácter) eso es VARCHAR(191). Dos columnas de índices únicos eran VARCHAR(255):
--   <prefijo>cuentas_correo.correo (<prefijo>uq_cuentas_usuario_correo) y <prefijo>documentos.message_id
--   (<prefijo>uq_documentos_adjunto). Las demás columnas con índice ya caben (la más larga es aseguradora, VARCHAR(150)).
--
--   No pierde datos: antes de cambiar nada revisa que ningún valor pase de 191 caracteres y, si alguno pasa, se detiene sin
--   tocar la tabla (message_id siempre se valida a 128 como máximo). Conserva NOT NULL y el comentario de cada columna.
--   En una base nueva la 0001 ya crea las columnas con 191 y esta migración no cambia nada.
--   downgrade las regresa a VARCHAR(255) (en MySQL 5.6 sin large_prefix eso no se puede: el índice no cabría).
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0006_indices_mysql56.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0006_indices_mysql56
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0005_usuario_pestanas -> 0006_indices_mysql56

SET @nexora_paso = (SELECT IF(COUNT(*) = 0, 'ALTER TABLE `nexora_cuentas_correo` MODIFY `correo` VARCHAR(191) NOT NULL COMMENT ''Dirección de correo del buzón''', 'SELECT 1 FROM `ERROR correo pasa de 191: no se cambio nada`') FROM `nexora_cuentas_correo` WHERE CHAR_LENGTH(`correo`) > 191);

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

SET @nexora_paso = (SELECT IF(COUNT(*) = 0, 'ALTER TABLE `nexora_documentos` MODIFY `message_id` VARCHAR(191) NOT NULL COMMENT ''Identificador del correo en el buzón''', 'SELECT 1 FROM `ERROR message_id pasa de 191: no se cambio nada`') FROM `nexora_documentos` WHERE CHAR_LENGTH(`message_id`) > 191);

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

UPDATE nexora_alembic_version SET version_num='0006_indices_mysql56' WHERE nexora_alembic_version.version_num = '0005_usuario_pestanas';
