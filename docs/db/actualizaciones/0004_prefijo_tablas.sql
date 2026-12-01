-- ====================================================================================================================
-- Nexora: actualización 0004_prefijo_tablas
-- Fecha de la migración: 2026-11-26
-- Aplica sobre: una base con Nexora en la versión 0003_login
-- Deja la base en la versión: 0004_prefijo_tablas
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   prefijo en tablas, índices, restricciones únicas y llaves foráneas (usuarios → nexora_usuarios, fk_... → nexora_fk_...)
--
--   Por qué: la base del cliente es compartida (unas 400 tablas propias); lo de Nexora debe distinguirse a simple vista
--   y no chocar con lo suyo (en MySQL el nombre de una llave foránea es único en toda la base). El prefijo sale de
--   NEXORA_PREFIJO_TABLAS (por defecto nexora_).
--
--   No copia ni borra datos en MySQL (compatible con 5.6, que no tiene RENAME INDEX):
--     1. un único RENAME TABLE de las 6 tablas (atómico: se renombran todas o ninguna);
--     2. se quitan todas las llaves foráneas (DROP FOREIGN KEY) para poder tocar sus índices;
--     3. los índices (ix_) y las restricciones únicas (uq_, que en MySQL son índices) se quitan y se vuelven a crear con
--        el nombre nuevo (DROP INDEX + ADD INDEX / ADD UNIQUE INDEX);
--     4. cada llave foránea se vuelve a crear igual con el nombre nuevo. Si MySQL le había creado un índice implícito con
--        el nombre de la llave (columna sin otro índice), ese índice también se quita y se crea con el nombre nuevo.
--   Los pasos 2 a 4 no son atómicos (MySQL no deshace DDL): respalda antes. downgrade regresa todos los nombres.
--
--   La tabla de versiones (alembic_version → nexora_alembic_version) no la renombra esta migración: Alembic la lee antes
--   de correr nada. Ver docs/db/LEEME.md (un solo RENAME TABLE antes de upgrade head).
--
-- ANTES DE CORRERLO: si la base se migró antes de la 0004, su tabla de versiones aún se llama alembic_version.
-- Revísalo y, solo si es la de Nexora (contiene 0003_login), renómbrala una vez:
--     SELECT version_num FROM alembic_version;
--     RENAME TABLE alembic_version TO nexora_alembic_version;
-- El RENAME TABLE de abajo es uno solo: se renombran las 6 tablas o ninguna. No copia ni borra datos.
-- Lo que sigue (DROP/ADD de índices, únicas y llaves foráneas) no es atómico: si algo falla a la mitad, no lo
-- vuelvas a correr completo; restaura el respaldo o termina a mano los pasos que faltaron.
-- Compatible con MySQL 5.6.23+ / MariaDB 10.5+: no usa RENAME INDEX.
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0004_prefijo_tablas.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0004_prefijo_tablas
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0003_login -> 0004_prefijo_tablas

RENAME TABLE `usuarios` TO `nexora_usuarios`, `cuentas_correo` TO `nexora_cuentas_correo`, `documentos` TO `nexora_documentos`, `envios` TO `nexora_envios`, `eventos` TO `nexora_eventos`, `sesiones` TO `nexora_sesiones`;

ALTER TABLE `nexora_cuentas_correo` DROP FOREIGN KEY `fk_cuentas_usuario`;

ALTER TABLE `nexora_documentos` DROP FOREIGN KEY `fk_documentos_cuenta`;

ALTER TABLE `nexora_envios` DROP FOREIGN KEY `fk_envios_documento`;

ALTER TABLE `nexora_envios` DROP FOREIGN KEY `fk_envios_usuario`;

ALTER TABLE `nexora_eventos` DROP FOREIGN KEY `fk_eventos_documento`;

ALTER TABLE `nexora_eventos` DROP FOREIGN KEY `fk_eventos_cuenta`;

ALTER TABLE `nexora_eventos` DROP FOREIGN KEY `fk_eventos_usuario`;

ALTER TABLE `nexora_sesiones` DROP FOREIGN KEY `fk_sesiones_usuario`;

ALTER TABLE `nexora_usuarios` DROP INDEX `uq_usuarios_usuario`, ADD UNIQUE INDEX `nexora_uq_usuarios_usuario` (`usuario`);

ALTER TABLE `nexora_cuentas_correo` DROP INDEX `uq_cuentas_usuario_correo`, ADD UNIQUE INDEX `nexora_uq_cuentas_usuario_correo` (`usuario_id`, `correo`);

ALTER TABLE `nexora_documentos` DROP INDEX `uq_documentos_adjunto`, DROP INDEX `ix_documentos_estado`, DROP INDEX `ix_documentos_sha256`, DROP INDEX `ix_documentos_tipo`, ADD UNIQUE INDEX `nexora_uq_documentos_adjunto` (`cuenta_id`, `message_id`, `part_id`), ADD INDEX `nexora_ix_documentos_estado` (`estado`), ADD INDEX `nexora_ix_documentos_sha256` (`sha256`), ADD INDEX `nexora_ix_documentos_tipo` (`tipo`, `aseguradora`);

ALTER TABLE `nexora_envios` DROP INDEX `ix_envios_documento`, DROP INDEX `ix_envios_estado`, ADD INDEX `nexora_ix_envios_documento` (`documento_id`, `fecha`), ADD INDEX `nexora_ix_envios_estado` (`estado`);

ALTER TABLE `nexora_eventos` DROP INDEX `ix_eventos_documento`, DROP INDEX `ix_eventos_fecha`, DROP INDEX `ix_eventos_codigo`, ADD INDEX `nexora_ix_eventos_documento` (`documento_id`, `fecha`), ADD INDEX `nexora_ix_eventos_fecha` (`fecha`), ADD INDEX `nexora_ix_eventos_codigo` (`codigo`);

ALTER TABLE `nexora_sesiones` DROP INDEX `uq_sesiones_token`, DROP INDEX `ix_sesiones_usuario`, DROP INDEX `ix_sesiones_actividad`, ADD UNIQUE INDEX `nexora_uq_sesiones_token` (`token_hash`), ADD INDEX `nexora_ix_sesiones_usuario` (`usuario_id`), ADD INDEX `nexora_ix_sesiones_actividad` (`ultima_actividad`);

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_cuentas_correo` DROP INDEX `fk_cuentas_usuario`, ADD INDEX `nexora_fk_cuentas_usuario` (`usuario_id`)', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_cuentas_correo' AND index_name = 'fk_cuentas_usuario');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_documentos` DROP INDEX `fk_documentos_cuenta`, ADD INDEX `nexora_fk_documentos_cuenta` (`cuenta_id`)', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_documentos' AND index_name = 'fk_documentos_cuenta');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_envios` DROP INDEX `fk_envios_documento`, ADD INDEX `nexora_fk_envios_documento` (`documento_id`)', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_envios' AND index_name = 'fk_envios_documento');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_envios` DROP INDEX `fk_envios_usuario`, ADD INDEX `nexora_fk_envios_usuario` (`usuario_id`)', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_envios' AND index_name = 'fk_envios_usuario');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_eventos` DROP INDEX `fk_eventos_documento`, ADD INDEX `nexora_fk_eventos_documento` (`documento_id`)', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_eventos' AND index_name = 'fk_eventos_documento');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_eventos` DROP INDEX `fk_eventos_cuenta`, ADD INDEX `nexora_fk_eventos_cuenta` (`cuenta_id`)', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_eventos' AND index_name = 'fk_eventos_cuenta');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_eventos` DROP INDEX `fk_eventos_usuario`, ADD INDEX `nexora_fk_eventos_usuario` (`usuario_id`)', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_eventos' AND index_name = 'fk_eventos_usuario');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_sesiones` DROP INDEX `fk_sesiones_usuario`, ADD INDEX `nexora_fk_sesiones_usuario` (`usuario_id`)', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_sesiones' AND index_name = 'fk_sesiones_usuario');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

ALTER TABLE `nexora_cuentas_correo` ADD CONSTRAINT `nexora_fk_cuentas_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `nexora_usuarios` (`id`);

ALTER TABLE `nexora_documentos` ADD CONSTRAINT `nexora_fk_documentos_cuenta` FOREIGN KEY (`cuenta_id`) REFERENCES `nexora_cuentas_correo` (`id`);

ALTER TABLE `nexora_envios` ADD CONSTRAINT `nexora_fk_envios_documento` FOREIGN KEY (`documento_id`) REFERENCES `nexora_documentos` (`id`);

ALTER TABLE `nexora_envios` ADD CONSTRAINT `nexora_fk_envios_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `nexora_usuarios` (`id`);

ALTER TABLE `nexora_eventos` ADD CONSTRAINT `nexora_fk_eventos_documento` FOREIGN KEY (`documento_id`) REFERENCES `nexora_documentos` (`id`);

ALTER TABLE `nexora_eventos` ADD CONSTRAINT `nexora_fk_eventos_cuenta` FOREIGN KEY (`cuenta_id`) REFERENCES `nexora_cuentas_correo` (`id`);

ALTER TABLE `nexora_eventos` ADD CONSTRAINT `nexora_fk_eventos_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `nexora_usuarios` (`id`);

ALTER TABLE `nexora_sesiones` ADD CONSTRAINT `nexora_fk_sesiones_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `nexora_usuarios` (`id`);

UPDATE nexora_alembic_version SET version_num='0004_prefijo_tablas' WHERE nexora_alembic_version.version_num = '0003_login';
