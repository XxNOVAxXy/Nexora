-- ====================================================================================================================
-- Nexora: actualización 0009_cuerpos
-- Fecha de la migración: 2026-12-01
-- Aplica sobre: una base con Nexora en la versión 0008_conectores
-- Deja la base en la versión: 0009_cuerpos
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   cuerpos: estructura del cuerpo que se envía por cada tipo de documento, con versiones
--
--   Por qué: el mapeo manual ya no es una lista fija de campos. Por cada tipo de documento (EC, A, G, F, RF…) se elige su
--   conector y se arma la estructura del cuerpo (JSON o XML) que espera ese servicio: propiedades, objetos anidados y
--   listas, y de dónde sale cada valor (un campo extraído del documento, un valor fijo o un dato del sistema). Cada vez que
--   se guarda una estructura distinta se crea una versión nueva (v1, v2…), igual que las estructuras de campos.
--
--   Crea dos tablas (ya con el prefijo, igual que sus índices, restricciones y llaves):
--     - <prefijo>cuerpos: una por cuenta y tipo de documento: su conector (llave a <prefijo>conectores), la etiqueta raíz
--       para XML y la versión activa.
--     - <prefijo>cuerpo_versiones: cada versión de la estructura (JSON; LONGTEXT en MySQL 5.6). Se borran en cascada con
--       su renglón de cuerpos.
--   No cambia ni borra nada de lo existente. downgrade borra las dos tablas.
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0009_cuerpos.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0009_cuerpos
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0008_conectores -> 0009_cuerpos

CREATE TABLE nexora_cuerpos (
    id BIGINT NOT NULL COMMENT 'Identificador del renglón' AUTO_INCREMENT, 
    cuenta VARCHAR(191) NOT NULL COMMENT 'Correo de la cuenta dueña de los tipos de documento', 
    tipo_id VARCHAR(40) NOT NULL COMMENT 'Id del tipo de documento (tipo-ec, tipo-…)', 
    conector_id BIGINT COMMENT 'Conector al que se envían los documentos de este tipo (nexora_conectores.id); NULL = sin elegir', 
    raiz_xml VARCHAR(60) NOT NULL COMMENT 'Etiqueta raíz cuando el conector manda XML' DEFAULT 'Documento', 
    version_activa INTEGER COMMENT 'Número de la versión de la estructura que se usa al enviar (v1, v2…)', 
    creado DATETIME NOT NULL COMMENT 'Fecha de alta (UTC)' DEFAULT CURRENT_TIMESTAMP, 
    actualizado DATETIME NOT NULL COMMENT 'Último cambio del renglón (UTC)' DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP, 
    PRIMARY KEY (id), 
    CONSTRAINT nexora_fk_cuerpos_conector FOREIGN KEY(conector_id) REFERENCES nexora_conectores (id), 
    CONSTRAINT nexora_uq_cuerpos_tipo UNIQUE (cuenta, tipo_id)
)ENGINE=InnoDB CHARSET=utf8mb4 COMMENT='Nexora: estructura del cuerpo que se envía por cada tipo de documento (conector y versión activa)' COLLATE utf8mb4_unicode_ci;

CREATE INDEX nexora_ix_cuerpos_conector ON nexora_cuerpos (conector_id);

CREATE TABLE nexora_cuerpo_versiones (
    id BIGINT NOT NULL COMMENT 'Identificador del renglón' AUTO_INCREMENT, 
    cuerpo_id BIGINT NOT NULL COMMENT 'Estructura a la que pertenece (nexora_cuerpos.id)', 
    numero INTEGER NOT NULL COMMENT 'Número de versión: 1, 2, 3…', 
    estructura LONGTEXT NOT NULL COMMENT 'JSON (texto): árbol de propiedades y el origen de cada valor (campo, fijo o dato del sistema)', 
    nota VARCHAR(300) COMMENT 'Qué cambió en esta versión', 
    creado DATETIME NOT NULL COMMENT 'Cuándo se guardó (UTC)' DEFAULT CURRENT_TIMESTAMP, 
    PRIMARY KEY (id), 
    CONSTRAINT nexora_fk_cuerpo_versiones_cuerpo FOREIGN KEY(cuerpo_id) REFERENCES nexora_cuerpos (id) ON DELETE CASCADE, 
    CONSTRAINT nexora_uq_cuerpo_versiones UNIQUE (cuerpo_id, numero)
)ENGINE=InnoDB CHARSET=utf8mb4 COMMENT='Nexora: versiones de la estructura del cuerpo (propiedades, objetos, listas y de dónde sale cada valor)' COLLATE utf8mb4_unicode_ci;

UPDATE nexora_alembic_version SET version_num='0009_cuerpos' WHERE nexora_alembic_version.version_num = '0008_conectores';
