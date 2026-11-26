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
--   No copia ni borra datos en MySQL:
--     1. un único RENAME TABLE de las 6 tablas (atómico: se renombran todas o ninguna);
--     2. RENAME INDEX de los índices (ix_) y de las restricciones únicas (uq_, que en MySQL son índices);
--     3. las llaves foráneas no se pueden renombrar en MySQL: se quita cada una (DROP FOREIGN KEY) y se vuelve a crear
--        igual con el nombre nuevo. Si MySQL le había creado un índice implícito con el nombre de la llave (columna sin
--        otro índice), ese índice también se renombra.
--   Los pasos 2 y 3 no son atómicos (MySQL no deshace DDL): respalda antes. downgrade regresa todos los nombres.
--
--   La tabla de versiones (alembic_version → nexora_alembic_version) no la renombra esta migración: Alembic la lee antes
--   de correr nada. Ver docs/db/LEEME.md (un solo RENAME TABLE antes de upgrade head).
--
-- ANTES DE CORRERLO: si la base se migró antes de la 0004, su tabla de versiones aún se llama alembic_version.
-- Revísalo y, solo si es la de Nexora (contiene 0003_login), renómbrala una vez:
--     SELECT version_num FROM alembic_version;
--     RENAME TABLE alembic_version TO nexora_alembic_version;
-- El RENAME TABLE de abajo es uno solo: se renombran las 6 tablas o ninguna. No copia ni borra datos.
-- Lo que sigue (RENAME INDEX; DROP/ADD de cada llave foránea) no es atómico: si algo falla a la mitad, no lo
-- vuelvas a correr completo; restaura el respaldo o termina a mano los pasos que faltaron.
-- Requiere MySQL 5.7+ / MariaDB 10.5.2+ (RENAME INDEX).
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0004_prefijo_tablas.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0004_prefijo_tablas
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0003_login -> 0004_prefijo_tablas

RENAME TABLE `usuarios` TO `nexora_usuarios`, `cuentas_correo` TO `nexora_cuentas_correo`, `documentos` TO `nexora_documentos`, `envios` TO `nexora_envios`, `eventos` TO `nexora_eventos`, `sesiones` TO `nexora_sesiones`;

ALTER TABLE `nexora_usuarios` RENAME INDEX `uq_usuarios_usuario` TO `nexora_uq_usuarios_usuario`;

ALTER TABLE `nexora_cuentas_correo` RENAME INDEX `uq_cuentas_usuario_correo` TO `nexora_uq_cuentas_usuario_correo`;

ALTER TABLE `nexora_documentos` RENAME INDEX `uq_documentos_adjunto` TO `nexora_uq_documentos_adjunto`, RENAME INDEX `ix_documentos_estado` TO `nexora_ix_documentos_estado`, RENAME INDEX `ix_documentos_sha256` TO `nexora_ix_documentos_sha256`, RENAME INDEX `ix_documentos_tipo` TO `nexora_ix_documentos_tipo`;

ALTER TABLE `nexora_envios` RENAME INDEX `ix_envios_documento` TO `nexora_ix_envios_documento`, RENAME INDEX `ix_envios_estado` TO `nexora_ix_envios_estado`;

ALTER TABLE `nexora_eventos` RENAME INDEX `ix_eventos_documento` TO `nexora_ix_eventos_documento`, RENAME INDEX `ix_eventos_fecha` TO `nexora_ix_eventos_fecha`, RENAME INDEX `ix_eventos_codigo` TO `nexora_ix_eventos_codigo`;

ALTER TABLE `nexora_sesiones` RENAME INDEX `uq_sesiones_token` TO `nexora_uq_sesiones_token`, RENAME INDEX `ix_sesiones_usuario` TO `nexora_ix_sesiones_usuario`, RENAME INDEX `ix_sesiones_actividad` TO `nexora_ix_sesiones_actividad`;

ALTER TABLE `nexora_cuentas_correo` DROP FOREIGN KEY `fk_cuentas_usuario`;

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_cuentas_correo` RENAME INDEX `fk_cuentas_usuario` TO `nexora_fk_cuentas_usuario`', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_cuentas_correo' AND index_name = 'fk_cuentas_usuario');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

ALTER TABLE `nexora_cuentas_correo` ADD CONSTRAINT `nexora_fk_cuentas_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `nexora_usuarios` (`id`);

ALTER TABLE `nexora_documentos` DROP FOREIGN KEY `fk_documentos_cuenta`;

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_documentos` RENAME INDEX `fk_documentos_cuenta` TO `nexora_fk_documentos_cuenta`', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_documentos' AND index_name = 'fk_documentos_cuenta');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

ALTER TABLE `nexora_documentos` ADD CONSTRAINT `nexora_fk_documentos_cuenta` FOREIGN KEY (`cuenta_id`) REFERENCES `nexora_cuentas_correo` (`id`);

ALTER TABLE `nexora_envios` DROP FOREIGN KEY `fk_envios_documento`;

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_envios` RENAME INDEX `fk_envios_documento` TO `nexora_fk_envios_documento`', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_envios' AND index_name = 'fk_envios_documento');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

ALTER TABLE `nexora_envios` ADD CONSTRAINT `nexora_fk_envios_documento` FOREIGN KEY (`documento_id`) REFERENCES `nexora_documentos` (`id`);

ALTER TABLE `nexora_envios` DROP FOREIGN KEY `fk_envios_usuario`;

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_envios` RENAME INDEX `fk_envios_usuario` TO `nexora_fk_envios_usuario`', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_envios' AND index_name = 'fk_envios_usuario');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

ALTER TABLE `nexora_envios` ADD CONSTRAINT `nexora_fk_envios_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `nexora_usuarios` (`id`);

ALTER TABLE `nexora_eventos` DROP FOREIGN KEY `fk_eventos_documento`;

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_eventos` RENAME INDEX `fk_eventos_documento` TO `nexora_fk_eventos_documento`', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_eventos' AND index_name = 'fk_eventos_documento');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

ALTER TABLE `nexora_eventos` ADD CONSTRAINT `nexora_fk_eventos_documento` FOREIGN KEY (`documento_id`) REFERENCES `nexora_documentos` (`id`);

ALTER TABLE `nexora_eventos` DROP FOREIGN KEY `fk_eventos_cuenta`;

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_eventos` RENAME INDEX `fk_eventos_cuenta` TO `nexora_fk_eventos_cuenta`', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_eventos' AND index_name = 'fk_eventos_cuenta');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

ALTER TABLE `nexora_eventos` ADD CONSTRAINT `nexora_fk_eventos_cuenta` FOREIGN KEY (`cuenta_id`) REFERENCES `nexora_cuentas_correo` (`id`);

ALTER TABLE `nexora_eventos` DROP FOREIGN KEY `fk_eventos_usuario`;

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_eventos` RENAME INDEX `fk_eventos_usuario` TO `nexora_fk_eventos_usuario`', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_eventos' AND index_name = 'fk_eventos_usuario');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

ALTER TABLE `nexora_eventos` ADD CONSTRAINT `nexora_fk_eventos_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `nexora_usuarios` (`id`);

ALTER TABLE `nexora_sesiones` DROP FOREIGN KEY `fk_sesiones_usuario`;

SET @nexora_paso = (SELECT IF(COUNT(*) > 0, 'ALTER TABLE `nexora_sesiones` RENAME INDEX `fk_sesiones_usuario` TO `nexora_fk_sesiones_usuario`', 'DO 0') FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'nexora_sesiones' AND index_name = 'fk_sesiones_usuario');

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

ALTER TABLE `nexora_sesiones` ADD CONSTRAINT `nexora_fk_sesiones_usuario` FOREIGN KEY (`usuario_id`) REFERENCES `nexora_usuarios` (`id`);

UPDATE nexora_alembic_version SET version_num='0004_prefijo_tablas' WHERE nexora_alembic_version.version_num = '0003_login';
