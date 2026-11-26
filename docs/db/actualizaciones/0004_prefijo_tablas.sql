-- ====================================================================================================================
-- Nexora: actualización 0004_prefijo_tablas
-- Fecha de la migración: 2026-11-26
-- Aplica sobre: una base con Nexora en la versión 0003_login
-- Deja la base en la versión: 0004_prefijo_tablas
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   prefijo en las tablas: usuarios → nexora_usuarios, cuentas_correo → nexora_cuentas_correo, etc.
--
--   Por qué: la base del cliente es compartida (unas 400 tablas propias); las de Nexora deben distinguirse a simple vista
--   y no chocar con las suyas. El prefijo sale de NEXORA_PREFIJO_TABLAS (por defecto nexora_).
--
--   Solo RENOMBRA: no copia ni borra datos. En MySQL es un único RENAME TABLE (atómico: se renombran las 6 o
--   ninguna); los índices, las restricciones únicas, los AUTO_INCREMENT y las llaves foráneas se quedan como están y
--   siguen apuntando a la tabla correcta (InnoDB las actualiza solo). Los nombres de índices y llaves no cambian.
--   downgrade regresa los nombres originales.
--
--   La tabla de versiones (alembic_version → nexora_alembic_version) no la renombra esta migración: Alembic la
--   lee antes de correr nada. Ver docs/db/LEEME.md (un solo RENAME TABLE antes de upgrade head).
--
-- ANTES DE CORRERLO: si la base se migró antes de la 0004, su tabla de versiones aún se llama alembic_version.
-- Revísalo y, solo si es la de Nexora (contiene 0003_login), renómbrala una vez:
--     SELECT version_num FROM alembic_version;
--     RENAME TABLE alembic_version TO nexora_alembic_version;
-- El RENAME TABLE de abajo es uno solo: se renombran las 6 tablas o ninguna. No copia ni borra datos.
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0004_prefijo_tablas.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0004_prefijo_tablas
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0003_login -> 0004_prefijo_tablas

RENAME TABLE `usuarios` TO `nexora_usuarios`, `cuentas_correo` TO `nexora_cuentas_correo`, `documentos` TO `nexora_documentos`, `envios` TO `nexora_envios`, `eventos` TO `nexora_eventos`, `sesiones` TO `nexora_sesiones`;

UPDATE nexora_alembic_version SET version_num='0004_prefijo_tablas' WHERE nexora_alembic_version.version_num = '0003_login';
