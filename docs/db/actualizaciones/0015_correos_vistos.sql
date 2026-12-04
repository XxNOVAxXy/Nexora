-- ====================================================================================================================
-- Nexora: actualización 0015_correos_vistos
-- Fecha de la migración: 2026-12-04
-- Aplica sobre: una base con Nexora en la versión 0014_ia_proveedores
-- Deja la base en la versión: 0015_correos_vistos
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   correos_vistos: qué correos ya abrió cada usuario en Nexora, para contar los pendientes
--
--   Por qué: la insignia de Correos y el punto rojo de cada correo contaban los «no leídos» del buzón (IMAP). Ahora cuentan
--   los correos PENDIENTES de revisar en Nexora: los que el usuario no ha abierto o que siguen «Sin extraer». «Abierto» es un
--   estado propio de Nexora, por usuario: no cambia las marcas de leído del buzón.
--
--   Crea <prefijo>correos_vistos: un renglón por (usuario, cuenta, correo) con la fecha en que lo abrió. message_id = *
--   es un corte («Marcar todos como vistos»: lo recibido hasta esa fecha cuenta como visto); con usuario_id = -1, el corte
--   inicial de la cuenta, que Nexora pone la primera vez: los correos que ya existían empiezan como vistos. downgrade borra
--   la tabla (la insignia vuelve a contar todo como no visto hasta el siguiente corte).
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0015_correos_vistos.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0015_correos_vistos
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0014_ia_proveedores -> 0015_correos_vistos

CREATE TABLE nexora_correos_vistos (
    id BIGINT NOT NULL COMMENT 'Identificador del renglón' AUTO_INCREMENT, 
    usuario_id BIGINT NOT NULL COMMENT 'Usuario (id de usuarios); 0 = sin sesión (sistema); -1 = corte inicial de la cuenta', 
    cuenta VARCHAR(64) NOT NULL COMMENT 'Cuenta de correo (huella del correo de la cuenta, como cuentaId)', 
    message_id VARCHAR(255) NOT NULL COMMENT 'Message-ID del correo (o el id de Nexora si no trae); * = corte', 
    huella CHAR(64) NOT NULL COMMENT 'SHA-256 de message_id (para el índice único)', 
    visto DATETIME NOT NULL COMMENT 'Cuándo lo abrió (o fecha del corte) (UTC)' DEFAULT CURRENT_TIMESTAMP, 
    PRIMARY KEY (id), 
    CONSTRAINT nexora_uq_correos_vistos UNIQUE (usuario_id, cuenta, huella)
)ENGINE=InnoDB CHARSET=utf8mb4 COMMENT='Nexora: correos que cada usuario ya abrió en Nexora (no cambia el leído del buzón) y su corte «todos vistos»' COLLATE utf8mb4_unicode_ci;

UPDATE nexora_alembic_version SET version_num='0015_correos_vistos' WHERE nexora_alembic_version.version_num = '0014_ia_proveedores';
