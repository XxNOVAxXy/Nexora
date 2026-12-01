-- ====================================================================================================================
-- Nexora: actualización 0008_conectores
-- Fecha de la migración: 2026-12-01
-- Aplica sobre: una base con Nexora en la versión 0007_usuarios_correo
-- Deja la base en la versión: 0008_conectores
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   conectores: a dónde se mandan los datos de los documentos (Configuración → Conectores)
--
--   Por qué: el destino de los datos ya no es solo SaveData. Cada conector es un servicio HTTP configurable: URL, método
--   (POST, GET o PUT), headers, formato del cuerpo (JSON o XML) y si el cuerpo va como texto dentro de un campo
--   ({"data": "<json como string>"}), que es como funciona SaveData.
--
--   Crea la tabla <prefijo>conectores (ya con el prefijo, igual que sus restricciones únicas) y el conector «SaveData» con
--   la configuración de siempre: POST, JSON dentro de "data", validar el "code" de la respuesta y la URL de SAVEDATA_URL
--   (se lee del .env en cada envío, así que no hay que copiarla). Los headers sensibles se guardan cifrados con
--   NEXORA_LLAVE_CIFRADO dentro de la columna headers. Si Nexora tenía conectores en backend/data/conectores.json, los
--   pasa a esta tabla la primera vez que arranca con NEXORA_ALMACEN=db (y renombra el archivo a conectores.json.importado).
--   No cambia ni borra nada de lo existente. downgrade borra la tabla.
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0008_conectores.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0008_conectores
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0007_usuarios_correo -> 0008_conectores

CREATE TABLE nexora_conectores (
    id BIGINT NOT NULL COMMENT 'Identificador del renglón' AUTO_INCREMENT, 
    clave VARCHAR(40) NOT NULL COMMENT 'Id del conector en la API y en los tipos de documento (conector-savedata, conector-…)', 
    nombre VARCHAR(80) NOT NULL COMMENT 'Nombre que se muestra (único, sin distinguir mayúsculas)', 
    url VARCHAR(2000) COMMENT 'URL del servicio; NULL con usa_savedata_url = toma SAVEDATA_URL del backend', 
    usa_savedata_url BOOL NOT NULL COMMENT 'Solo SaveData: sin URL propia usa SAVEDATA_URL (se lee en cada envío)' DEFAULT false, 
    metodo VARCHAR(6) NOT NULL COMMENT 'Método HTTP: POST, GET o PUT' DEFAULT 'POST', 
    headers LONGTEXT COMMENT 'JSON (texto): headers [{clave, sensible, valor | valor_cifrado}]; los sensibles cifrados con NEXORA_LLAVE_CIFRADO', 
    formato VARCHAR(4) NOT NULL COMMENT 'Formato del cuerpo: json o xml' DEFAULT 'json', 
    envolver BOOL NOT NULL COMMENT 'Enviar el cuerpo serializado como texto dentro de un campo (así funciona SaveData)' DEFAULT false, 
    campo_envoltura VARCHAR(60) NOT NULL COMMENT 'Nombre del campo que lleva el cuerpo como texto' DEFAULT 'data', 
    validar_code BOOL NOT NULL COMMENT 'La respuesta JSON trae code: 200 éxito, 404 el registro ya no existe' DEFAULT false, 
    activo BOOL NOT NULL COMMENT 'Si se le envía (1) o está desactivado (0)' DEFAULT true, 
    predeterminado BOOL NOT NULL COMMENT 'El conector SaveData que crea la migración (configuración de siempre)' DEFAULT false, 
    creado DATETIME NOT NULL COMMENT 'Fecha de alta (UTC)' DEFAULT CURRENT_TIMESTAMP, 
    actualizado DATETIME NOT NULL COMMENT 'Último cambio del renglón (UTC)' DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP, 
    PRIMARY KEY (id), 
    CONSTRAINT nexora_uq_conectores_clave UNIQUE (clave), 
    CONSTRAINT nexora_uq_conectores_nombre UNIQUE (nombre)
)ENGINE=InnoDB CHARSET=utf8mb4 COMMENT='Nexora: conectores, servicios que reciben los datos de los documentos (SaveData y otros)' COLLATE utf8mb4_unicode_ci;

INSERT INTO nexora_conectores (clave, nombre, url, usa_savedata_url, metodo, headers, formato, envolver, campo_envoltura, validar_code, activo, predeterminado) VALUES ('conector-savedata', 'SaveData', NULL, TRUE, 'POST', '[]', 'json', TRUE, 'data', TRUE, TRUE, TRUE);

UPDATE nexora_alembic_version SET version_num='0008_conectores' WHERE nexora_alembic_version.version_num = '0007_usuarios_correo';
