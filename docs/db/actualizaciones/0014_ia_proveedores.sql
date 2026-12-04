-- ====================================================================================================================
-- Nexora: actualización 0014_ia_proveedores
-- Fecha de la migración: 2026-12-03
-- Aplica sobre: una base con Nexora en la versión 0013_ia_modelos_descartados
-- Deja la base en la versión: 0014_ia_proveedores
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   ia_proveedores: un renglón por proveedor de IA (uno solo activo), con su llave cifrada, modelo, respaldos y estado
--
--   Por qué: la configuración de la IA vivía en backend/data/gemini_settings.json, uno por servidor y solo para Gemini. En
--   la base queda junto a lo demás, lista para más de un proveedor, y guarda el estado de la llave: si el proveedor responde
--   401/403 queda «llave_invalida» y la pantalla muestra un aviso hasta que se corrija.
--
--   Crea <prefijo>ia_proveedores: proveedor (único), activo (solo uno en 1, lo cuida Nexora), habilitado, api_key_cifrada
--   (Fernet con NEXORA_LLAVE_CIFRADO, nunca en texto plano), modelo, respaldos (JSON), estado, estado_mensaje,
--   estado_fecha y opciones (JSON). Lo que no está en la base lo pasa Nexora la primera vez que arranca: el contenido de
--   backend/data/gemini_settings.json (la key ya cifrada, el modelo, los respaldos y las opciones) queda como el renglón
--   «gemini» activo y el archivo se renombra a gemini_settings.json.migrado (respaldo). downgrade borra la tabla (Nexora
--   vuelve a usar el archivo .migrado si se renombra a mano).
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0014_ia_proveedores.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0014_ia_proveedores
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0013_ia_modelos_descartados -> 0014_ia_proveedores

CREATE TABLE nexora_ia_proveedores (
    id BIGINT NOT NULL COMMENT 'Identificador del renglón' AUTO_INCREMENT, 
    proveedor VARCHAR(20) NOT NULL COMMENT 'Proveedor de IA: gemini', 
    activo BOOL NOT NULL COMMENT 'El proveedor que usa la extracción (solo uno en 1)' DEFAULT false, 
    habilitado BOOL NOT NULL COMMENT 'Si la IA está encendida (0 tras «Desconectar»)' DEFAULT false, 
    api_key_cifrada TEXT COMMENT 'API key cifrada con Fernet (NEXORA_LLAVE_CIFRADO); nunca en texto plano', 
    modelo VARCHAR(100) COMMENT 'Modelo principal (gemini-flash-lite-latest…)', 
    respaldos LONGTEXT COMMENT 'JSON (texto): hasta 2 modelos de respaldo, en orden; NULL = los del servidor (GEMINI_FALLBACK_MODELS)', 
    estado VARCHAR(30) NOT NULL COMMENT 'sin_probar, ok o llave_invalida (el proveedor respondió 401/403: aviso en pantalla)' DEFAULT 'sin_probar', 
    estado_mensaje VARCHAR(300) COMMENT 'Motivo del estado, sin la API key', 
    estado_fecha DATETIME COMMENT 'Cuándo cambió el estado (UTC)', 
    opciones LONGTEXT COMMENT 'JSON (texto): otras opciones (comparar automáticamente, pruebas de cada modelo con la huella de la key)', 
    creado DATETIME NOT NULL COMMENT 'Cuándo se creó (UTC)' DEFAULT CURRENT_TIMESTAMP, 
    actualizado DATETIME NOT NULL COMMENT 'Último cambio (UTC)' DEFAULT CURRENT_TIMESTAMP, 
    PRIMARY KEY (id), 
    CONSTRAINT nexora_uq_ia_proveedores UNIQUE (proveedor)
)ENGINE=InnoDB CHARSET=utf8mb4 COMMENT='Nexora: proveedores de IA (uno solo activo), con su llave cifrada, modelo, respaldos y estado' COLLATE utf8mb4_unicode_ci;

UPDATE nexora_alembic_version SET version_num='0014_ia_proveedores' WHERE nexora_alembic_version.version_num = '0013_ia_modelos_descartados';
