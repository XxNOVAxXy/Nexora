-- ====================================================================================================================
-- Nexora: actualización 0011_conector_por_defecto
-- Fecha de la migración: 2026-12-03
-- Aplica sobre: una base con Nexora en la versión 0010_tipos_siniestro
-- Deja la base en la versión: 0011_conector_por_defecto
-- Prefijo de tablas: nexora_   (tabla de versiones: nexora_alembic_version)
--
-- Qué cambia:
--   conector_por_defecto: el conector «Por defecto» (Conectores) y adiós a Configuración → SaveData
--
--   Por qué: el envío usa el conector marcado «Por defecto» (solo uno puede serlo); si no hay ninguno, el único conector
--   activo. La sección Configuración → SaveData (sucursal predeterminada y URL) desaparece: todo sale del conector.
--
--   Agrega a <prefijo>conectores la columna por_defecto (BOOL, 0 por omisión) y marca como «Por defecto» al conector
--   SaveData si está activo (así el envío sigue igual que antes: con varios conectores activos y el tipo sin conector
--   elegido, se usaba SaveData). Borra de <prefijo>usuario_pestanas la pestaña config.savedata, que ya no existe.
--   Lo que no está en la base lo pasa Nexora la primera vez que arranca: la sucursal predeterminada (que estaba en
--   backend/data/savedata_settings.json) queda como valor fijo «Sucursal» en la estructura del cuerpo de los tipos que
--   mandan a SaveData, y SAVEDATA_URL del .env queda escrita en la URL del conector SaveData; el archivo se renombra a
--   savedata_settings.json.migrado (respaldo). downgrade borra la columna (la pestaña borrada no regresa).
--
-- Cómo correrlo (dentro de la base del cliente; respalda antes):
--     mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < 0011_conector_por_defecto.sql
-- Verificar después:  SELECT version_num FROM nexora_alembic_version;   -- debe decir 0011_conector_por_defecto
-- Generado con: python scripts/generar_sql_bd.py (alembic upgrade --sql). No editar a mano.
-- ====================================================================================================================

SET NAMES utf8mb4;

-- Running upgrade 0010_tipos_siniestro -> 0011_conector_por_defecto

ALTER TABLE nexora_conectores ADD COLUMN por_defecto BOOL NOT NULL COMMENT 'El conector al que se envía cuando el tipo de documento no elige uno (solo uno en 1)' DEFAULT false;

UPDATE nexora_conectores SET por_defecto = TRUE WHERE clave = 'conector-savedata' AND activo = TRUE;

DELETE FROM nexora_usuario_pestanas WHERE pestana = 'config.savedata';

UPDATE nexora_alembic_version SET version_num='0011_conector_por_defecto' WHERE nexora_alembic_version.version_num = '0010_tipos_siniestro';
