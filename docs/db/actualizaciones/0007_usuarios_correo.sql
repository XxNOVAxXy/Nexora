-- ====================================================================================================================
-- Nexora: actualización 0007_usuarios_correo
-- Fecha de la migración: 2026-11-30
-- Aplica sobre: una base con Nexora en la versión 0006_indices_mysql56
-- Deja la base en la versión: 0007_usuarios_correo
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   usuarios_correo: login con correo (único), SuperAdmin y borrado lógico de usuarios (P-0)
--
--   Por qué: desde P-0 se inicia sesión con el correo, no con el nombre de usuario. El primer administrador es el
--   SuperAdmin (no se puede eliminar, dar de baja ni cambiarle el rol, y solo él administra a los administradores).
--   Eliminar un usuario es un borrado lógico: el renglón se queda para que la bitácora siga diciendo quién hizo cada cosa.
--
--   Cambios en <prefijo>usuarios:
--     1. correo: se normaliza (sin espacios y en minúsculas; vacío = NULL). Si dos usuarios tenían el mismo correo, se
--        queda con el más antiguo (id menor) y a los demás se les deja en NULL: siguen entrando con su nombre de usuario
--        hasta que el administrador les capture un correo. Pasa a VARCHAR(191) (índice único en MySQL 5.6) y se le pone
--        el índice único <prefijo>ix_usuarios_correo (varios NULL sí se permiten). Si algún correo pasa de 191
--        caracteres, se detiene sin cambiar nada.
--     2. superadmin (BOOLEAN, FALSE): se marca al primer administrador (el de id menor; activo si hay alguno).
--     3. eliminado_en (DATETIME NULL): cuándo se eliminó (borrado lógico). Al eliminar, el correo queda en NULL para que
--        se pueda volver a usar.
--   No borra datos de nadie. downgrade quita el índice y las dos columnas y regresa correo a VARCHAR(255).
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0007_usuarios_correo.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0007_usuarios_correo
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0006_indices_mysql56 -> 0007_usuarios_correo

UPDATE nexora_usuarios SET correo = NULLIF(LOWER(TRIM(correo)), '') WHERE correo IS NOT NULL;

UPDATE `nexora_usuarios` AS repetido JOIN `nexora_usuarios` AS primero ON primero.correo = repetido.correo AND primero.id < repetido.id SET repetido.correo = NULL;

SET @nexora_paso = (SELECT IF(COUNT(*) = 0, 'ALTER TABLE `nexora_usuarios` MODIFY `correo` VARCHAR(191) NULL COMMENT ''Correo para iniciar sesión (único, sin espacios y en minúsculas); NULL en usuarios antiguos sin correo o eliminados''', 'SELECT 1 FROM `ERROR correo pasa de 191: no se cambio nada`') FROM `nexora_usuarios` WHERE CHAR_LENGTH(`correo`) > 191);

PREPARE nexora_paso FROM @nexora_paso;

EXECUTE nexora_paso;

DEALLOCATE PREPARE nexora_paso;

ALTER TABLE `nexora_usuarios` ADD COLUMN `superadmin` BOOLEAN NOT NULL DEFAULT FALSE COMMENT 'El primer administrador: no se puede eliminar, dar de baja ni cambiarle el rol', ADD COLUMN `eliminado_en` DATETIME NULL COMMENT 'Borrado lógico: cuándo se eliminó (UTC). NULL = no eliminado';

CREATE UNIQUE INDEX nexora_ix_usuarios_correo ON nexora_usuarios (correo);

SET @nexora_superadmin = (SELECT COALESCE((SELECT MIN(id) FROM `nexora_usuarios` WHERE rol = 'admin' AND usuario <> 'sistema' AND activo = TRUE), (SELECT MIN(id) FROM `nexora_usuarios` WHERE rol = 'admin' AND usuario <> 'sistema')));

UPDATE `nexora_usuarios` SET superadmin = TRUE WHERE id = @nexora_superadmin;

UPDATE nexora_alembic_version SET version_num='0007_usuarios_correo' WHERE nexora_alembic_version.version_num = '0006_indices_mysql56';
