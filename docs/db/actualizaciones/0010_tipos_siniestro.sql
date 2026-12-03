-- ====================================================================================================================
-- Nexora: actualización 0010_tipos_siniestro
-- Fecha de la migración: 2026-12-02
-- Aplica sobre: una base con Nexora en la versión 0009_cuerpos
-- Deja la base en la versión: 0010_tipos_siniestro
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   tipos_siniestro: catálogo de tipos de siniestro del «Aviso de siniestro», cada uno con su plantilla versionada
--
--   Por qué: la estructura de un aviso de siniestro es POR TIPO DE SINIESTRO (Colisión, Robo…), no por aseguradora. Cada
--   tipo del catálogo tiene su nombre, sus palabras clave para detectarlo en el asunto o el cuerpo del correo, si está
--   activo y la plantilla (los campos) que se llena; la plantilla se versiona (v1, v2…) como las demás estructuras.
--
--   Crea dos tablas (ya con el prefijo, igual que sus índices, restricciones y llaves):
--     - <prefijo>tipos_siniestro: uno por cuenta y tipo de siniestro: clave, nombre, palabras clave (JSON; LONGTEXT en
--       MySQL 5.6), activo, «sistema» (Sin clasificar), orden y la versión activa de su plantilla.
--     - <prefijo>tipo_siniestro_versiones: cada versión de la plantilla (campos en JSON). Se borran en cascada con su tipo.
--   No cambia ni borra nada de lo existente. El catálogo inicial («Colisión» y «Sin clasificar») lo crea Nexora la primera
--   vez que lo lee por cuenta; si el tipo «Aviso de siniestro» ya tenía la estructura v1 del primer correo, la vincula a
--   «Colisión». downgrade borra las dos tablas.
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0010_tipos_siniestro.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0010_tipos_siniestro
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0009_cuerpos -> 0010_tipos_siniestro

CREATE TABLE nexora_tipos_siniestro (
    id BIGINT NOT NULL COMMENT 'Identificador del renglón' AUTO_INCREMENT, 
    cuenta VARCHAR(191) NOT NULL COMMENT 'Correo de la cuenta dueña del catálogo', 
    clave VARCHAR(40) NOT NULL COMMENT 'Id público del tipo de siniestro (sin-colision, sin-…)', 
    nombre VARCHAR(80) NOT NULL COMMENT 'Nombre del tipo de siniestro (Colisión, Robo…)', 
    palabras_clave LONGTEXT NOT NULL COMMENT 'JSON (texto): palabras que lo detectan en el asunto o el cuerpo del correo', 
    activo BOOL NOT NULL COMMENT 'Si se usa para detectar (1) o está desactivado (0)' DEFAULT true, 
    sistema BOOL NOT NULL COMMENT '1 = «Sin clasificar»: el que recibe los avisos sin tipo; no se desactiva' DEFAULT false, 
    orden INTEGER NOT NULL COMMENT 'Orden en pantalla' DEFAULT 0, 
    version_activa INTEGER COMMENT 'Versión de la plantilla que se llena (v1, v2…); NULL = sin plantilla todavía', 
    creado DATETIME NOT NULL COMMENT 'Fecha de alta (UTC)' DEFAULT CURRENT_TIMESTAMP, 
    actualizado DATETIME NOT NULL COMMENT 'Último cambio del renglón (UTC)' DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP, 
    PRIMARY KEY (id), 
    CONSTRAINT nexora_uq_tipos_siniestro_clave UNIQUE (cuenta, clave), 
    CONSTRAINT nexora_uq_tipos_siniestro_nombre UNIQUE (cuenta, nombre)
)ENGINE=InnoDB CHARSET=utf8mb4 COMMENT='Nexora: catálogo de tipos de siniestro del Aviso de siniestro (palabras clave y plantilla vinculada)' COLLATE utf8mb4_unicode_ci;

CREATE TABLE nexora_tipo_siniestro_versiones (
    id BIGINT NOT NULL COMMENT 'Identificador del renglón' AUTO_INCREMENT, 
    tipo_siniestro_id BIGINT NOT NULL COMMENT 'Tipo de siniestro al que pertenece (nexora_tipos_siniestro.id)', 
    numero INTEGER NOT NULL COMMENT 'Número de versión: 1, 2, 3…', 
    campos LONGTEXT NOT NULL COMMENT 'JSON (texto): campos de la plantilla [{id, nombre, alcance, origen}]', 
    origen VARCHAR(20) NOT NULL COMMENT 'Quién la creó: ia (primer correo), manual o migrado' DEFAULT 'manual', 
    nota VARCHAR(300) COMMENT 'Qué cambió en esta versión', 
    creado DATETIME NOT NULL COMMENT 'Cuándo se guardó (UTC)' DEFAULT CURRENT_TIMESTAMP, 
    PRIMARY KEY (id), 
    CONSTRAINT nexora_fk_tipo_siniestro_versiones FOREIGN KEY(tipo_siniestro_id) REFERENCES nexora_tipos_siniestro (id) ON DELETE CASCADE, 
    CONSTRAINT nexora_uq_tipo_siniestro_versiones UNIQUE (tipo_siniestro_id, numero)
)ENGINE=InnoDB CHARSET=utf8mb4 COMMENT='Nexora: versiones de la plantilla de cada tipo de siniestro (los campos que se llenan)' COLLATE utf8mb4_unicode_ci;

UPDATE nexora_alembic_version SET version_num='0010_tipos_siniestro' WHERE nexora_alembic_version.version_num = '0009_cuerpos';
