-- ====================================================================================================================
-- Nexora: actualización 0005_usuario_pestanas
-- Fecha de la migración: 2026-11-27
-- Aplica sobre: una base con Nexora en la versión 0004_prefijo_tablas
-- Deja la base en la versión: 0005_usuario_pestanas
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   usuario_pestanas: qué pestañas ve cada operador (permisos por pestaña)
--
--   Por qué: hasta ahora solo había dos roles (admin y operador). Ahora el administrador marca, por usuario, qué pestañas
--   ve (Correos, Extracción, Captura manual, Envíos, cada sección de Configuración, Cuentas IMAP). El backend lo revisa
--   en cada endpoint (403 sin la pestaña). Los administradores ven todo y no tienen renglones aquí.
--
--   Crea la tabla <prefijo>usuario_pestanas (ya con el prefijo, igual que sus índices y llaves) y, para que nadie pierda
--   acceso, le da a cada operador que ya existe las pestañas que hoy ve por su rol: correos, extraccion, captura y envios.
--   No cambia ni borra nada de lo existente. downgrade borra la tabla (los operadores vuelven a verlo todo por rol).
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0005_usuario_pestanas.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0005_usuario_pestanas
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0004_prefijo_tablas -> 0005_usuario_pestanas

CREATE TABLE nexora_usuario_pestanas (
    id BIGINT NOT NULL COMMENT 'Identificador del renglón' AUTO_INCREMENT, 
    usuario_id BIGINT NOT NULL COMMENT 'Operador al que se le da la pestaña (nexora_usuarios.id); los administradores ven todas', 
    pestana VARCHAR(40) NOT NULL COMMENT 'Id de la pestaña del catálogo (src/compartido/pestanas.json): correos, extraccion, captura, envios, config.*, imap', 
    creado DATETIME NOT NULL COMMENT 'Cuándo se asignó (UTC)' DEFAULT CURRENT_TIMESTAMP, 
    PRIMARY KEY (id), 
    CONSTRAINT nexora_fk_usuario_pestanas_usuario FOREIGN KEY(usuario_id) REFERENCES nexora_usuarios (id) ON DELETE CASCADE, 
    CONSTRAINT nexora_uq_usuario_pestanas UNIQUE (usuario_id, pestana)
)ENGINE=InnoDB CHARSET=utf8mb4 COMMENT='Nexora: pestañas que ve cada operador (permisos por pestaña)' COLLATE utf8mb4_unicode_ci;

CREATE INDEX nexora_ix_usuario_pestanas_usuario ON nexora_usuario_pestanas (usuario_id);

INSERT INTO nexora_usuario_pestanas (usuario_id, pestana) SELECT id, 'correos' FROM nexora_usuarios WHERE rol = 'operador';

INSERT INTO nexora_usuario_pestanas (usuario_id, pestana) SELECT id, 'extraccion' FROM nexora_usuarios WHERE rol = 'operador';

INSERT INTO nexora_usuario_pestanas (usuario_id, pestana) SELECT id, 'captura' FROM nexora_usuarios WHERE rol = 'operador';

INSERT INTO nexora_usuario_pestanas (usuario_id, pestana) SELECT id, 'envios' FROM nexora_usuarios WHERE rol = 'operador';

UPDATE nexora_alembic_version SET version_num='0005_usuario_pestanas' WHERE nexora_alembic_version.version_num = '0004_prefijo_tablas';
