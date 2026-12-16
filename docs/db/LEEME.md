# Base de datos de Nexora (MySQL)

Todas las tablas de Nexora llevan el prefijo `nexora_` para distinguirse de las del cliente (su base tiene unas 400 tablas propias):
`nexora_usuarios`, `nexora_cuentas_correo`, `nexora_documentos`, `nexora_envios`, `nexora_eventos`, `nexora_sesiones`, `nexora_usuario_pestanas`, `nexora_conectores`, `nexora_cuerpos`, `nexora_cuerpo_versiones`, `nexora_tipos_siniestro`, `nexora_tipo_siniestro_versiones` y la tabla de versiones `nexora_alembic_version`.
El prefijo sale de una sola variable, `NEXORA_PREFIJO_TABLAS` (`.env`; por defecto `nexora_`). También llevan el prefijo los índices, las restricciones únicas y las llaves foráneas (`nexora_ix_…`, `nexora_uq_…`, `nexora_fk_…`): en MySQL el nombre de una llave foránea es único en toda la base, así que no puede chocar con las del cliente.

## Qué hay en esta carpeta

| Archivo | Para qué |
|---|---|
| `instalacion_completa.sql` | Crea **toda** la estructura desde cero (utf8mb4, comentarios en español en cada tabla y columna) y deja la tabla de versiones marcada con la última migración. |
| `actualizaciones/0001_baseline.sql` … `0016_cuerpos_por_siniestro.sql` | Un script por migración, para actualizar una base que ya tiene Nexora **sin Python**. Cada uno dice en su encabezado qué cambia, la fecha y desde qué versión aplica. Se generan con `python scripts/generar_sql_bd.py` (`alembic upgrade --sql`): no se editan a mano. |

> **Recordatorio — cada cambio de estructura son TRES cosas, en el mismo commit:**
> 1. una migración nueva en `backend/migraciones/versions/` (y el modelo en `backend/app/db/modelos.py`);
> 2. su script: `python scripts/generar_sql_bd.py` (crea `actualizaciones/NNNN_<nombre>.sql`);
> 3. `instalacion_completa.sql` actualizado a mano: tablas/columnas con su comentario, y el `INSERT` y el encabezado con la versión nueva.
>
> `backend/tests/test_db_esquema.py` falla si los modelos y `instalacion_completa.sql` no coinciden, si falta un comentario, si la instalación no queda marcada con la última migración o si algún script de `actualizaciones/` no está al día.

## A. Instalar desde cero (DBA del cliente, sin Python)

Se corre **dentro de la base del cliente**: no crea ni cambia la base, ni toca ninguna de sus tablas.

1. Revisa que no exista nada de Nexora (debe salir vacío):
   ```sql
   SHOW TABLES LIKE 'nexora\_%';
   ```
2. Instala:
   ```powershell
   mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < docs\db\instalacion_completa.sql
   ```
   Si ya existiera alguna tabla `nexora_*`, el script se detiene en ese punto (no sobrescribe nada).
3. Da permisos al usuario de la aplicación solo sobre las tablas de Nexora (ejemplo):
   ```sql
   GRANT SELECT, INSERT, UPDATE, DELETE ON <base>.nexora_usuarios TO 'nexora_app'@'localhost';
   -- … lo mismo para nexora_cuentas_correo, nexora_documentos, nexora_envios, nexora_eventos, nexora_sesiones,
   --   nexora_usuario_pestanas, nexora_conectores, nexora_cuerpos, nexora_cuerpo_versiones, nexora_tipos_siniestro
   --   y nexora_tipo_siniestro_versiones
   GRANT SELECT ON <base>.nexora_alembic_version TO 'nexora_app'@'localhost';
   ```
4. Verifica la versión (sección C).

Collation: `utf8mb4_unicode_ci`, que existe en MySQL 5.6.23+, 5.7, 8.x y en MariaDB.

MySQL 5.6.23+ no tiene tipo ni funciones JSON: las columnas JSON (datos, recepción, detalle, etc.) se guardan como
`LONGTEXT` y Nexora las serializa en Python. En MySQL 5.7.8+ se sigue usando JSON nativo.

Índices: en MySQL 5.6 sin `innodb_large_prefix` (lo de fábrica) una columna de un índice no puede pasar de 767 bytes,
que en utf8mb4 es `VARCHAR(191)`. Ninguna columna de un índice de Nexora lo pasa (`correo` de las cuentas y
`message_id` son `VARCHAR(191)` desde la 0006), así que no hace falta `Barracuda`, `innodb_large_prefix` ni
`ROW_FORMAT=DYNAMIC`.

## B. Actualizar una base que ya tiene Nexora

Primero **respalda** (`mysqldump -u <usuario> -p --single-transaction <base> nexora_usuarios … > respaldo.sql`, o la base completa) y mira la versión instalada (sección C).

### B1. Sin Python (DBA): scripts de `actualizaciones/`

Corre **en orden** los scripts posteriores a la versión instalada, uno por uno. Ejemplo, de la `0003_login` a la `0004_prefijo_tablas`:

```powershell
mysql -u <usuario_dba> -p --default-character-set=utf8mb4 <base> < docs\db\actualizaciones\0004_prefijo_tablas.sql
```

Después de cada uno, la tabla de versiones debe decir la versión del script. Si un script falla, no sigas con el siguiente.

En MySQL 5.6, el script `0002` crea las columnas pero **no** mueve `datos["recepcion"]` a `documentos.recepcion`
(5.6 no tiene funciones JSON). Para mover esos datos, aplica la 0002 con Alembic online (sección B2).

### B2. Con Python (desde la carpeta del proyecto)

```powershell
.\.venv\Scripts\alembic -c backend\alembic.ini current        # versión instalada
.\.venv\Scripts\alembic -c backend\alembic.ini upgrade head    # aplica las pendientes
.\.venv\Scripts\alembic -c backend\alembic.ini check           # compara los modelos con la base
```

Para ver el SQL sin conectarse ni aplicar nada: `alembic -c backend\alembic.ini upgrade 0003_login:0004_prefijo_tablas --sql -x url=mysql+pymysql://`.

### Bases anteriores a la 0004 (la tabla de versiones aún se llama `alembic_version`)

Hasta la 0003, la tabla de versiones se llamaba `alembic_version` (sin prefijo). Alembic la lee **antes** de correr cualquier migración, así que la 0004 no puede renombrarla: se hace una vez a mano. Revisa primero que sea la de Nexora (debe decir `0003_login`; si dice otra cosa, es de otro sistema y no se toca):

```sql
SELECT version_num FROM alembic_version;                  -- 0003_login
RENAME TABLE alembic_version TO nexora_alembic_version;
```

Si se te olvida, `alembic upgrade head` se detiene sin tocar nada y te dice este mismo paso. Una `alembic_version` de otro sistema en la misma base nunca se mira ni se cambia.

La 0004 no copia ni borra datos (compatible con MySQL 5.6.23+ y MariaDB 10.5+; no usa `RENAME INDEX`):

1. `RENAME TABLE` de las 6 tablas en una sola instrucción (se renombran todas o ninguna);
2. se quitan todas las llaves foráneas (`DROP FOREIGN KEY`) para poder tocar sus índices;
3. los índices `ix_` y las restricciones únicas `uq_` (en MySQL son índices) se quitan y se vuelven a crear con el nombre `nexora_…` (`DROP INDEX` + `ADD INDEX` / `ADD UNIQUE INDEX`);
4. cada llave foránea se vuelve a crear igual con el nombre `nexora_fk_…` (MySQL no permite renombrarlas). Si MySQL le había creado un índice implícito con el nombre de la llave, también se quita y se crea con el nombre nuevo.

Si ya existiera una tabla con el nombre nuevo, se detiene antes de tocar nada. Los pasos 2 a 4 **no son atómicos** (MySQL no deshace cambios de estructura): si algo falla a la mitad, restaura el respaldo en vez de volver a correrla.

Para regresar: `alembic -c backend\alembic.ini downgrade 0003_login` regresa los nombres originales (la tabla de versiones sigue llamándose `nexora_alembic_version`; si vuelves a una versión de Nexora anterior a la 0004, renómbrala también a `alembic_version`).

## C. Verificar la versión instalada

```sql
SELECT version_num FROM nexora_alembic_version;           -- hoy: 0016_cuerpos_por_siniestro
SHOW TABLES LIKE 'nexora\_%';                             -- las 16 tablas + nexora_alembic_version
```

O con Nexora encendido: `http://localhost:8000/api/salud/db` muestra `revision_alembic`, los registros por tabla y si falta alguna.

| Versión | Qué agregó |
|---|---|
| `0001_baseline` | Las 5 tablas iniciales (usuarios, cuentas_correo, documentos, envios, eventos). |
| `0002_recepcion_origen_detalle` | `documentos.recepcion`, `eventos.origen`, `eventos.detalle`. |
| `0003_login` | Bloqueo y doble factor en `usuarios`; la tabla `sesiones`. |
| `0004_prefijo_tablas` | El prefijo `nexora_` en todas las tablas (y en la de versiones). |
| `0005_usuario_pestanas` | La tabla `nexora_usuario_pestanas` (qué pestañas ve cada operador). A cada operador que ya existía le da Correos, Extracción, Captura manual y Envíos, lo que veía por su rol. |
| `0006_indices_mysql56` | `nexora_cuentas_correo.correo` y `nexora_documentos.message_id` pasan de `VARCHAR(255)` a `VARCHAR(191)` para que sus índices únicos quepan en MySQL 5.6 (767 bytes en utf8mb4). Antes revisa que ningún valor pase de 191 caracteres y, si alguno pasa, se detiene sin cambiar nada. Conserva el comentario de cada columna. |
| `0007_usuarios_correo` | Login con correo (único), SuperAdmin y borrado lógico de usuarios. |
| `0008_conectores` | La tabla `nexora_conectores` (Configuración → Conectores) con el conector «SaveData» de siempre (POST, JSON dentro de `data`, URL de `SAVEDATA_URL`). Los headers sensibles van cifrados con `NEXORA_LLAVE_CIFRADO`. Si existía `backend/data/conectores.json`, Nexora lo importa a la tabla la primera vez que arranca con `NEXORA_ALMACEN=db` y lo renombra a `conectores.json.importado`. |
| `0009_cuerpos` | Las tablas `nexora_cuerpos` (por cada tipo de documento: su conector, la etiqueta raíz para XML y la versión activa) y `nexora_cuerpo_versiones` (cada versión de la estructura del cuerpo: propiedades, objetos, listas y de dónde sale cada valor). |
| `0010_tipos_siniestro` | Las tablas `nexora_tipos_siniestro` (catálogo de tipos de siniestro del «Aviso de siniestro»: nombre, palabras clave, activo y la versión activa de su plantilla) y `nexora_tipo_siniestro_versiones` (cada versión de la plantilla: los campos que se llenan). El catálogo inicial («Colisión» y «Sin clasificar») lo crea Nexora por cuenta la primera vez; si ya existía la estructura v1 del primer aviso, queda vinculada a «Colisión». Respaldo antes: `mysqldump -u <usuario_dba> -p --single-transaction --default-character-set=utf8mb4 <base> nexora_usuarios nexora_cuentas_correo nexora_documentos nexora_envios nexora_eventos nexora_sesiones nexora_usuario_pestanas nexora_conectores nexora_cuerpos nexora_cuerpo_versiones nexora_alembic_version > respaldo_antes_0010.sql` (o la base completa). |
| `0011_conector_por_defecto` | La columna `por_defecto` en `nexora_conectores` (el check «Por defecto» de Conectores: a ese conector se envía cuando el tipo de documento no elige uno; solo uno puede serlo). Marca SaveData como «Por defecto» si está activo, y borra de `nexora_usuario_pestanas` la pestaña `config.savedata` (Configuración → SaveData ya no existe). Al arrancar, Nexora escribe `SAVEDATA_URL` en la URL del conector SaveData y pasa la sucursal predeterminada (`backend/data/savedata_settings.json`) como valor fijo «Sucursal» a la estructura del cuerpo de los tipos que mandan a SaveData; el archivo queda como `savedata_settings.json.migrado`. Respaldo antes: `mysqldump -u <usuario_dba> -p --single-transaction --default-character-set=utf8mb4 <base> nexora_conectores nexora_usuario_pestanas nexora_alembic_version > respaldo_antes_0011.sql` (o la base completa). |
| `0012_ia_llamadas` | La tabla `nexora_ia_llamadas`: un renglón por cada intento de llamada a la IA (también «Probar conexión» y la consulta de modelos) con proveedor, modelo, operación, intento, milisegundos, resultado, código de error, estado HTTP y tokens (`detalle`, JSON como LONGTEXT). Nunca guarda contenido de documentos, prompts, respuestas ni la API key. Sirve para medir la confiabilidad de cada modelo (Configuración de IA). Solo crea una tabla nueva: respaldo antes opcional (`mysqldump -u <usuario_dba> -p --single-transaction --default-character-set=utf8mb4 <base> nexora_alembic_version > respaldo_antes_0012.sql`). |
| `0013_ia_modelos_descartados` | La tabla `nexora_ia_modelos_descartados`: los modelos de IA que respondieron 404 («no longer available to new users») o que ya no están en la lista del proveedor (retirados). Ya no se intentan en cada documento, tampoco después de reiniciar el backend. Se borran al guardar otra API key o cambiar de proveedor; una prueba de conexión correcta con un modelo lo quita. Solo crea una tabla nueva: respaldo antes opcional (`mysqldump -u <usuario_dba> -p --single-transaction --default-character-set=utf8mb4 <base> nexora_alembic_version > respaldo_antes_0013.sql`). |
| `0014_ia_proveedores` | La tabla `nexora_ia_proveedores`: un renglón por proveedor de IA (por ahora `gemini`), uno solo activo, con la API key **cifrada** (Fernet, `NEXORA_LLAVE_CIFRADO`; nunca en texto plano), el modelo, los respaldos (JSON) y el estado de la llave (`sin_probar`, `ok` o `llave_invalida` cuando el proveedor responde 401/403: la pantalla muestra un aviso hasta corregirla). Lo que no está en la base lo pasa Nexora la primera vez que arranca en modo `db`: `backend/data/gemini_settings.json` queda como el renglón `gemini` activo y el archivo se renombra a `gemini_settings.json.migrado`. Usa la misma `NEXORA_LLAVE_CIFRADO` de siempre: con otra llave la key no se puede leer. Solo crea una tabla nueva: respaldo antes opcional (`mysqldump -u <usuario_dba> -p --single-transaction --default-character-set=utf8mb4 <base> nexora_alembic_version > respaldo_antes_0014.sql`). |
| `0015_correos_vistos` | La tabla `nexora_correos_vistos`: qué correos ya abrió cada usuario **en Nexora** (no cambia las marcas de leído del buzón IMAP/Gmail), para que la insignia de Correos y el punto rojo cuenten los correos **pendientes** (no abiertos o «Sin extraer»). Un renglón por usuario, cuenta y correo (Message-ID; el índice único usa su SHA-256 en `huella`). `message_id = '*'` es un corte: lo recibido hasta esa fecha cuenta como visto («Marcar todos como vistos»); con `usuario_id = -1`, el corte inicial de la cuenta, que Nexora pone la primera vez que alguien abre Correos: los correos que ya existían empiezan como vistos. Solo crea una tabla nueva: respaldo antes opcional. |
| `0016_cuerpos_por_siniestro` | El «Aviso de siniestro» tiene conector y estructura del cuerpo **por tipo de siniestro** (Colisión → `/V3/Conector/Autos`, Daños → `/V3/Conector/Danos`, GMM → `/V3/Conector/GMM`…). En `nexora_cuerpos`: columna nueva `siniestro VARCHAR(40) NOT NULL DEFAULT ''` (la clave del tipo de siniestro, `sin-gmm`…; vacía = la estructura del tipo de documento, como hasta ahora: los renglones existentes quedan así) y la única `nexora_uq_cuerpos_tipo` (cuenta, tipo_id) se cambia por `nexora_uq_cuerpos_tipo_siniestro` (cuenta, tipo_id, siniestro), sin `RENAME INDEX`. **Datos:** con `alembic upgrade head` copia la estructura compartida actual del Aviso de siniestro (su conector, su etiqueta raíz y su versión activa) a cada tipo de siniestro como su v1 («Copia de la estructura compartida… (migración 0016)»); la compartida no cambia y queda de respaldo para los tipos sin estructura propia. Para encontrar el tipo «Aviso de siniestro» lee (solo lectura) `backend/data/tipos_documento/`: córrela **en el servidor de Nexora, con su `.env`** (la misma `NEXORA_DATOS`). El script SQL (`0016_cuerpos_por_siniestro.sql`, sin Python) hace solo el cambio de estructura, **no la copia**: con él cada tipo de siniestro usa la compartida hasta que se le guarde una propia (el envío no cambia). Respaldo antes: `mysqldump -u <usuario_dba> -p --single-transaction --default-character-set=utf8mb4 <base> nexora_cuerpos nexora_cuerpo_versiones nexora_alembic_version > respaldo_antes_0016.sql` (o la base completa) y una copia de `backend/data/tipos_documento/`. Para regresar: `alembic -c backend\alembic.ini downgrade 0015_correos_vistos` (borra solo las estructuras por tipo de siniestro). |

## D. Cambiar el prefijo (cuando haya nombre final del producto)

1. `NEXORA_PREFIJO_TABLAS=<nuevo>_` en el `.env` (solo minúsculas, números y `_`).
2. `python scripts/generar_sql_bd.py`: vuelve a escribir los scripts y cambia el prefijo de `instalacion_completa.sql`.
3. Mientras ninguna base tenga Nexora instalado, con eso basta. En una base que **ya** lo tiene hay que renombrar
   tablas, índices, únicas y llaves foráneas: eso es una migración nueva (como la 0004: `RENAME TABLE`, quitar/volver
   a crear índices y únicas con `DROP`/`ADD`, y quitar/volver a crear cada llave) con su script, no un paso a mano.

## Desarrollo: configuración local

```powershell
.\.venv\Scripts\python -m pip install -r backend\requirements-dev.txt
```

Variables en `.env` (ver `.env.example`):

```
NEXORA_ALMACEN=json          # json (por defecto) | db
DATABASE_URL=mysql+pymysql://nexora_app:<contraseña>@localhost:3306/nexora?charset=utf8mb4
NEXORA_PREFIJO_TABLAS=nexora_
NEXORA_LLAVE_CIFRADO=<llave Fernet>
```

Genera la llave **una sola vez** y guárdala fuera del repo. Si se pierde, las credenciales cifradas ya no se pueden leer:

```powershell
.\.venv\Scripts\python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### Importar lo que hay en JSON

```powershell
.\.venv\Scripts\python scripts\importar_json_a_db.py --simular   # muestra qué haría y lo deshace
.\.venv\Scripts\python scripts\importar_json_a_db.py             # importa (una sola transacción)
.\.venv\Scripts\python scripts\importar_json_a_db.py             # otra vez: no duplica
```

Si faltan las tablas con prefijo (no se aplicó la 0004), el importador lo dice y no escribe nada.

### Encender el modo db

Pon `NEXORA_ALMACEN=db` en el `.env`, reinicia el backend y abre `http://localhost:8000/api/salud/db`. Para volver a JSON, pon `NEXORA_ALMACEN=json`: los archivos de `backend/data` siguen ahí.

## Qué va en cada tabla

| Tabla | Qué se guarda |
|---|---|
| `nexora_usuarios` | El usuario `sistema` (inactivo, contraseña aleatoria: nunca inicia sesión; dueño de las cuentas sin asignar) y los usuarios del login (contraseña con argon2; bloqueo tras 5 intentos; doble factor opcional). |
| `nexora_sesiones` | Una por sesión abierta: sha256 del token de la cookie, usuario, estado y última actividad (vence por inactividad). |
| `nexora_cuentas_correo` | Una por correo. `credencial_cifrada` lleva el token de Gmail o la contraseña IMAP, cifrados con Fernet. |
| `nexora_documentos` | Un renglón por adjunto (cuenta + message_id + part_id). La recepción va en `recepcion`; `datos` queda para la extracción. |
| `nexora_envios` | Un renglón por intento de envío a SaveData (`intento` = 1, 2, 3…). |
| `nexora_eventos` | Bitácora por etapa: `resultado` (ok, aviso o error), `origen` y `detalle`. |
| `nexora_alembic_version` | La versión instalada de la estructura. |

Las fechas se guardan en UTC: la conexión fija `time_zone = '+00:00'`. La interfaz las muestra en hora de México.
