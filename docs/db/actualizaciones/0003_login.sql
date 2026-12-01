-- ====================================================================================================================
-- Nexora: actualización 0003_login
-- Fecha de la migración: 2026-11-25
-- Aplica sobre: una base con Nexora en la versión 0002_recepcion_origen_detalle
-- Deja la base en la versión: 0003_login
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   login: bloqueo y doble factor en usuarios, y la tabla sesiones
--
--   Por qué hace falta: la tabla usuarios ya tiene usuario, nombre, correo, hash, rol, activo y último acceso, pero
--   no tiene dónde contar los intentos fallidos (bloqueo temporal tras 5), ni dónde guardar el doble factor (secreto
--   TOTP cifrado, último código usado y códigos de respaldo). Las sesiones necesitan su propia tabla: la cookie solo
--   lleva un token aleatorio y aquí se guarda su sha256, el usuario y la última actividad (vencen por inactividad).
--
--   Solo agrega: columnas que admiten NULL o tienen DEFAULT y una tabla nueva. No cambia ni borra nada de lo
--   existente. En MySQL 5.6 codigos_respaldo es LONGTEXT (JSON serializado en Python). La tabla sesiones se crea
--   InnoDB y utf8mb4_unicode_ci. Aplicar: alembic -c backend/alembic.ini upgrade head.
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0003_login.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0003_login
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0002_recepcion_origen_detalle -> 0003_login

ALTER TABLE usuarios ADD COLUMN intentos_fallidos INTEGER NOT NULL DEFAULT 0;

ALTER TABLE usuarios ADD COLUMN bloqueado_hasta DATETIME;

ALTER TABLE usuarios ADD COLUMN totp_secreto TEXT;

ALTER TABLE usuarios ADD COLUMN totp_activo BOOL NOT NULL DEFAULT false;

ALTER TABLE usuarios ADD COLUMN totp_ultimo_paso BIGINT;

ALTER TABLE usuarios ADD COLUMN codigos_respaldo LONGTEXT;

CREATE TABLE sesiones (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    token_hash CHAR(64) NOT NULL, 
    usuario_id BIGINT NOT NULL, 
    estado VARCHAR(20) NOT NULL DEFAULT 'activa', 
    creada DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    ultima_actividad DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    ip VARCHAR(45), 
    agente VARCHAR(255), 
    PRIMARY KEY (id), 
    CONSTRAINT fk_sesiones_usuario FOREIGN KEY(usuario_id) REFERENCES usuarios (id), 
    CONSTRAINT uq_sesiones_token UNIQUE (token_hash)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE INDEX ix_sesiones_usuario ON sesiones (usuario_id);

CREATE INDEX ix_sesiones_actividad ON sesiones (ultima_actividad);

UPDATE nexora_alembic_version SET version_num='0003_login' WHERE nexora_alembic_version.version_num = '0002_recepcion_origen_detalle';
