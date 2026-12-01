-- ====================================================================================================================
-- Nexora: actualización 0001_baseline
-- Fecha de la migración: 2026-11-24
-- Aplica sobre: una base SIN tablas de Nexora (instalación por migraciones)
-- Deja la base en la versión: 0001_baseline
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   baseline: las 5 tablas del esquema inicial (sin prefijo; la 0004 se los pone)
--
--   En la base que ya existe (tablas creadas a mano) esta migración NO se ejecuta: se marca con
--   alembic -c backend/alembic.ini stamp. upgrade solo sirve para una base vacía (p. ej. PostgreSQL nuevo)
--   y se niega a correr si encuentra alguna de las tablas, con o sin prefijo; downgrade nunca borra tablas.
--   Una instalación nueva en MySQL se hace con docs/db/instalacion_completa.sql. Las tablas se crean como InnoDB,
--   utf8mb4_unicode_ci. Ninguna columna de un índice pasa de VARCHAR(191) (767 bytes en utf8mb4:
--   el límite de MySQL 5.6 sin large_prefix); correo y message_id nacen así en una base nueva y la 0006 las ajusta
--   en una base que ya existía.
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0001_baseline.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0001_baseline
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

CREATE TABLE nexora_alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT nexora_alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> 0001_baseline

CREATE TABLE usuarios (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    usuario VARCHAR(80) NOT NULL, 
    nombre VARCHAR(150) NOT NULL, 
    correo VARCHAR(191), 
    hash_contrasena VARCHAR(255) NOT NULL, 
    rol VARCHAR(20) NOT NULL DEFAULT 'operador', 
    activo BOOL NOT NULL DEFAULT true, 
    ultimo_acceso DATETIME, 
    creado DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    actualizado DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_usuarios_usuario UNIQUE (usuario)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE TABLE cuentas_correo (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    usuario_id BIGINT NOT NULL, 
    proveedor VARCHAR(10) NOT NULL, 
    correo VARCHAR(191) NOT NULL, 
    servidor_imap VARCHAR(255), 
    puerto_imap INTEGER, 
    credencial_cifrada TEXT NOT NULL, 
    automatico_activo BOOL NOT NULL DEFAULT false, 
    ultima_revision DATETIME, 
    activo BOOL NOT NULL DEFAULT true, 
    creado DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    actualizado DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_cuentas_usuario FOREIGN KEY(usuario_id) REFERENCES usuarios (id), 
    CONSTRAINT uq_cuentas_usuario_correo UNIQUE (usuario_id, correo)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE TABLE documentos (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    cuenta_id BIGINT NOT NULL, 
    message_id VARCHAR(191) NOT NULL, 
    part_id VARCHAR(100) NOT NULL, 
    remitente VARCHAR(255), 
    asunto VARCHAR(500), 
    fecha_correo DATETIME, 
    nombre_archivo VARCHAR(255) NOT NULL, 
    ruta_original VARCHAR(500) NOT NULL, 
    sha256 CHAR(64) NOT NULL, 
    tamano_bytes BIGINT, 
    tipo VARCHAR(10), 
    aseguradora VARCHAR(150), 
    estructura VARCHAR(150), 
    version INTEGER, 
    modo VARCHAR(10), 
    estado VARCHAR(30) NOT NULL DEFAULT 'leido', 
    motivo VARCHAR(50), 
    datos LONGTEXT, 
    creado DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    actualizado DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_documentos_cuenta FOREIGN KEY(cuenta_id) REFERENCES cuentas_correo (id), 
    CONSTRAINT uq_documentos_adjunto UNIQUE (cuenta_id, message_id, part_id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE INDEX ix_documentos_estado ON documentos (estado);

CREATE INDEX ix_documentos_sha256 ON documentos (sha256);

CREATE INDEX ix_documentos_tipo ON documentos (tipo, aseguradora);

CREATE TABLE envios (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    documento_id BIGINT NOT NULL, 
    usuario_id BIGINT, 
    origen VARCHAR(15) NOT NULL, 
    estado VARCHAR(15) NOT NULL, 
    intento INTEGER NOT NULL DEFAULT 1, 
    codigo_http INTEGER, 
    respuesta TEXT, 
    datos_enviados LONGTEXT, 
    fecha DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_envios_documento FOREIGN KEY(documento_id) REFERENCES documentos (id), 
    CONSTRAINT fk_envios_usuario FOREIGN KEY(usuario_id) REFERENCES usuarios (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE INDEX ix_envios_documento ON envios (documento_id, fecha);

CREATE INDEX ix_envios_estado ON envios (estado);

CREATE TABLE eventos (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    documento_id BIGINT, 
    cuenta_id BIGINT, 
    usuario_id BIGINT, 
    etapa VARCHAR(15) NOT NULL, 
    resultado VARCHAR(10) NOT NULL, 
    codigo VARCHAR(50), 
    mensaje VARCHAR(1000), 
    fecha DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    PRIMARY KEY (id), 
    CONSTRAINT fk_eventos_documento FOREIGN KEY(documento_id) REFERENCES documentos (id), 
    CONSTRAINT fk_eventos_cuenta FOREIGN KEY(cuenta_id) REFERENCES cuentas_correo (id), 
    CONSTRAINT fk_eventos_usuario FOREIGN KEY(usuario_id) REFERENCES usuarios (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE INDEX ix_eventos_documento ON eventos (documento_id, fecha);

CREATE INDEX ix_eventos_fecha ON eventos (fecha);

CREATE INDEX ix_eventos_codigo ON eventos (codigo);

INSERT INTO nexora_alembic_version (version_num) VALUES ('0001_baseline');
