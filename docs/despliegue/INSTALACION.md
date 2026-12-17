# Instalación de Nexora en un servidor con Apache

Cómo queda montado:

```
Navegador ──https──> Apache (:443)
                      ├─ /            -> dist/ (frontend de React; las rutas desconocidas caen en index.html)
                      └─ /api/...     -> proxy a http://127.0.0.1:8000/api/... (backend FastAPI/uvicorn, servicio)
                                          ├─ base de datos MySQL (tablas nexora_*)
                                          └─ backend/data/ y storage/ (configuración, originales)
```

El frontend y la API comparten dominio, así que la cookie de sesión viaja sola y CORS no interviene. El backend
**nunca** queda expuesto a la red: solo escucha en `127.0.0.1`.

Archivos de esta carpeta:

| Archivo | Para qué |
|---|---|
| `apache/nexora.conf` | VirtualHost de ejemplo (http → https, fallback de React, proxy de `/api`, caché, cabeceras). |
| `servicio/nexora-backend.service` | Servicio systemd (Linux). |
| `servicio/instalar-servicio-windows.md` y `servicio/iniciar-backend.ps1` | Servicio en Windows (NSSM o tarea programada). |
| `env.produccion.ejemplo` | `.env` de producción con valores ficticios. |

Los ejemplos usan `C:\nexora` (Windows) o `/opt/nexora` (Linux) como carpeta del proyecto y `nexora.empresa.com` como
dominio. Cámbialos por los reales.

---

## 1. Requisitos

- **Apache 2.4** con `mod_proxy`, `mod_proxy_http`, `mod_rewrite`, `mod_headers` y `mod_ssl`.
  En Windows, Apache Lounge (https://www.apachelounge.com) es la distribución habitual.
- **Python 3.12 o superior** (se desarrolló con 3.14) con `venv`.
- **Node.js 20 o superior** solo para compilar el frontend (puede hacerse en otro equipo y copiar `dist/`).
- **MySQL 5.6.23+, 5.7 u 8.x, o MariaDB 10.5+** (la base del cliente; Nexora solo crea sus tablas `nexora_*`). Funciona con la configuración de fábrica de MySQL 5.6 (sin `innodb_large_prefix` ni `Barracuda`): ningún índice pasa de 767 bytes.
- Un **certificado TLS** para el dominio (de la CA de la empresa o Let's Encrypt).
- Opcional: Tesseract OCR (PDFs escaneados en modo manual).

## 2. Copiar el proyecto e instalar dependencias

```powershell
# Windows (PowerShell), en C:\nexora
git clone <repositorio> C:\nexora      # o copia la carpeta sin node_modules, .venv, backend\data ni storage
cd C:\nexora
python -m venv .venv
.\.venv\Scripts\pip install -r backend\requirements.txt
```

```bash
# Linux
sudo useradd --system --home /opt/nexora --shell /usr/sbin/nologin nexora
sudo git clone <repositorio> /opt/nexora && cd /opt/nexora
sudo python3 -m venv .venv && sudo .venv/bin/pip install -r backend/requirements.txt
sudo mkdir -p backend/data storage && sudo chown -R nexora:nexora backend/data storage
```

## 3. `.env` de producción

Copia `docs/despliegue/env.produccion.ejemplo` a `.env` en la raíz del proyecto y cambia **todos** los valores.
Lo indispensable para que funcione detrás de Apache:

| Variable | Valor | Por qué |
|---|---|---|
| `NEXORA_ENTORNO` | `produccion` | CORS deja de aceptar `localhost:5173`; el log avisa al arrancar si algo apunta a localhost. |
| `FRONTEND_URL` | `https://nexora.empresa.com` | URL pública de Nexora (CORS). |
| `NEXORA_COOKIE_SEGURA` | `1` | La cookie de sesión solo viaja por https. |
| `HOST` / `PORT` | `127.0.0.1` / `8000` | Deben coincidir con el `ProxyPass` de Apache y con el comando del servicio. |
| `VITE_API_URL` | **no la definas** | El frontend usa `/api` del mismo dominio. |

Protege el archivo: solo la cuenta del servicio y los administradores deben poder leerlo
(Linux: `sudo chown nexora:nexora .env && sudo chmod 600 .env`).

La **`NEXORA_LLAVE_CIFRADO`** se genera una sola vez y se respalda aparte (en un gestor de contraseñas, por
ejemplo). Si se pierde, las contraseñas IMAP, los tokens y los secretos de doble factor guardados ya no se pueden leer.

## 4. Base de datos

**Respalda la base antes de tocarla.** Luego, una de las dos:

- **El DBA, sin Python:** `docs/db/instalacion_completa.sql` (instalación nueva) o los scripts de
  `docs/db/actualizaciones/` (base que ya tiene Nexora). Está detallado en `docs/db/LEEME.md`.
- **Con Python, desde la carpeta del proyecto** (usa la `DATABASE_URL` del `.env`):

  ```powershell
  .\.venv\Scripts\alembic -c backend\alembic.ini current        # versión instalada
  .\.venv\Scripts\alembic -c backend\alembic.ini upgrade head   # aplica lo pendiente
  .\.venv\Scripts\alembic -c backend\alembic.ini current        # debe decir la última (0016_cuerpos_por_siniestro)
  ```

Si antes usabas `NEXORA_ALMACEN=json` y quieres llevar los datos a la base: `scripts/importar_json_a_db.py`.

## 5. Compilar el frontend

```powershell
npm ci
npm run build          # crea dist/
```

Revisa que el build no apunte a localhost (no debe salir nada):

```powershell
Select-String -Path dist\assets\*.js -Pattern 'localhost:8000','127.0.0.1:8000' -List
```

Si compilas en otro equipo, copia solo la carpeta `dist/` a la del servidor.

## 6. Backend como servicio

- **Windows:** sigue `servicio/instalar-servicio-windows.md` (NSSM recomendado).
- **Linux:** `servicio/nexora-backend.service` (los pasos están en el encabezado del archivo).

El comando siempre es, sin `--reload` y con un solo worker:

```
python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1 --workers 1
```

Comprueba: `curl http://127.0.0.1:8000/api/health` → `{"status":"ok","service":"nexora-api"}`.

## 7. Apache

1. Activa los módulos:
   - Linux (Debian/Ubuntu): `sudo a2enmod proxy proxy_http rewrite headers ssl`
   - Windows: en `conf\httpd.conf` quita el `#` de las líneas `LoadModule` de `proxy_module`, `proxy_http_module`,
     `rewrite_module`, `headers_module` y `ssl_module`, y de `Include conf/extra/httpd-ssl.conf` si usas ese archivo.
2. Copia `apache/nexora.conf`:
   - Linux: a `/etc/apache2/sites-available/nexora.conf` y `sudo a2ensite nexora`.
   - Windows: a `conf\extra\nexora.conf` y agrega `Include conf/extra/nexora.conf` al final de `httpd.conf`.
     Asegúrate de que `httpd.conf` tenga `Listen 80` y `Listen 443`.
3. Ajusta en el archivo: `ServerName`, `DocumentRoot` y `<Directory>` (la ruta a `dist/`, en Windows con diagonales
   normales: `"C:/nexora/dist"`), las rutas del certificado y las de los logs.
4. Valida y reinicia:
   - Linux: `sudo apachectl configtest && sudo systemctl reload apache2`
   - Windows: `httpd -t` y luego `httpd -k restart` (o reinicia el servicio `Apache2.4`).

## 8. HTTPS y cookies

- El VirtualHost del puerto 80 redirige todo a https.
- Apache manda `X-Forwarded-Proto: https` al backend; uvicorn lo acepta porque viene de `127.0.0.1`
  (`--forwarded-allow-ips`). Con eso, y con `NEXORA_COOKIE_SEGURA=1`, la cookie de sesión sale `Secure`, `HttpOnly`
  y `SameSite=Lax`.
- Comprobación: entra a `https://nexora.empresa.com`, inicia sesión y en las herramientas del navegador
  (Aplicación → Cookies) la cookie de Nexora debe tener marcados **Secure** y **HttpOnly**.
- Abre directamente una ruta interna (por ejemplo `https://nexora.empresa.com/settings`) y recarga: debe cargar la app,
  no un 404 de Apache.
- `https://nexora.empresa.com/api/health` debe responder `{"status":"ok",...}`.

## 9. Primer arranque

### 9.1 Crear el primer administrador (SuperAdmin)

El login de Nexora está **siempre encendido** (ya no hay interruptor en Configuración). En una instalación nueva no
hay usuarios, así que nadie puede entrar hasta crear el primer administrador, el **SuperAdmin**, desde la consola
del servidor. Córrelo en la carpeta del proyecto, con el mismo `.env` que usa el backend:

```powershell
# Windows (PowerShell), en C:\nexora
.\.venv\Scripts\python.exe scripts\acceso_emergencia.py superadmin admin@empresa.com --nombre "Ana López"
```

```bash
# Linux, en /opt/nexora
sudo -u nexora .venv/bin/python scripts/acceso_emergencia.py superadmin admin@empresa.com --nombre "Ana López"
```

- Pide la contraseña dos veces, sin mostrarla (mismas reglas que en Usuarios).
- Crea el usuario como administrador y SuperAdmin. Si ese correo ya existía, lo vuelve administrador y SuperAdmin.
- Si ya hay un SuperAdmin no hace nada: para recuperar su acceso usa `restablecer <correo>`.
- Queda en la bitácora a nombre de `sistema (script de emergencia)`.

### 9.2 Después

1. Entra a Nexora con ese correo y contraseña.
2. Configura la cuenta de correo en **Correos → Correo** (IMAP; para Gmail: `imap.gmail.com`, SSL/TLS, puerto 993 y una
   contraseña de aplicación). «Comprobar conexión» la prueba sin guardar.
3. En **Usuarios**, agrega a los demás (se entra con el correo).
4. En **Configuración → Configuración de IA**, guarda la API key y pulsa «Consultar modelos»: muestra qué modelos
   existen para esa key y marca los que no (esos ya no se intentan en cada documento). La espera máxima por intento
   es `GEMINI_TIMEOUT_SEGUNDOS` (30 s por omisión). El proveedor (Google Gemini, Claude u OpenAI) se elige ahí mismo;
   la key de Claude u OpenAI se guarda cifrada con `NEXORA_LLAVE_CIFRADO` y nunca va en el `.env`. Para OpenAI se
   sugiere `gpt-6-luna` con respaldo `gpt-6.2-sol`; un 403 de OpenAI significa que no atiende desde el país o región
   del servidor (la key no se marca como inválida).
5. Revisa el log del backend: no debe haber avisos `Configuración de producción: ...`.

### 9.3 Si alguien queda fuera

- `scripts\acceso_emergencia.py restablecer <correo>`: contraseña nueva, desbloquea y reactiva al usuario.
- Último recurso: `scripts\acceso_emergencia.py apagar` (Nexora deja de pedir sesión) y, cuando se resuelva,
  `scripts\acceso_emergencia.py encender`.

## 10. Actualizar a una versión nueva

1. **Respaldo** (sección 11): base, `backend/data/`, `storage/` y `.env`.
2. Trae el código nuevo (`git pull` o copia de la carpeta, sin pisar `.env`, `backend/data/` ni `storage/`).
3. Dependencias: `.\.venv\Scripts\pip install -r backend\requirements.txt`.
4. Base de datos: si la versión trae migraciones nuevas, aplícalas (sección 4: `alembic upgrade head` o los scripts
   nuevos de `docs/db/actualizaciones/`). Algunas migraciones también pasan datos y solo lo hacen con
   `alembic upgrade head` en el servidor de Nexora (lo dice la tabla de versiones de `docs/db/LEEME.md`; por ejemplo la
   0016 copia la estructura del Aviso de siniestro a cada tipo de siniestro).
5. Frontend: `npm ci` y `npm run build`.
6. Reinicia el backend (`nssm restart NexoraBackend` o `sudo systemctl restart nexora-backend`).
   Apache no necesita reiniciarse salvo que cambie `nexora.conf`.
7. Recarga el navegador (index.html no se guarda en caché, así que la versión nueva se ve al recargar).

## 11. Respaldos

Qué respaldar y con qué frecuencia sugerida:

| Qué | Cómo | Frecuencia |
|---|---|---|
| Tablas de Nexora en la base | `mysqldump -u <usuario> -p --single-transaction <base> $(tablas nexora_*) > nexora_AAAAMMDD.sql` (o el respaldo general de la base del cliente) | Diario |
| `backend/data/` | Copia de la carpeta (configuración, tipos de documento, extracciones en JSON, comparaciones con IA, la cuenta de correo cifrada en `imap/`) | Diario |
| `storage/` | Copia de la carpeta (archivos originales de los correos) | Diario o incremental |
| `.env` (sobre todo `NEXORA_LLAVE_CIFRADO`) | Copia en un lugar seguro, fuera del servidor | Cada vez que cambie |

**Importante: no todo vive en la base.** Estos archivos de `backend/data/` no están en ninguna tabla y deben
respaldarse **junto con la base** (el mismo día), o al restaurar se pierden:

- `comparaciones/`: la comparación manual contra IA de cada documento (lo que muestra el paso 4 del flujo del documento).
- `programacion.json`: el intervalo del ciclo automático elegido en Configuración › Automatización
  (sin él, se vuelve al valor inicial de `NEXORA_INTERVALO_MINUTOS`).
- `gemini_settings.json`: la configuración de IA (API key, modelo y el interruptor «Comparar automáticamente con IA»).
- `tipos_documento/`: los tipos, su mapeo manual y la opción «Si hay diferencias con la IA» de cada tipo.

Para listar las tablas de Nexora en el `mysqldump`:

```sql
SELECT GROUP_CONCAT(table_name SEPARATOR ' ') FROM information_schema.tables
WHERE table_schema = '<base>' AND table_name LIKE 'nexora\_%';
```

**Restaurar:** detén el backend, restaura las tablas (`mysql ... < nexora_AAAAMMDD.sql`), copia de vuelta
`backend/data/` y `storage/`, pon el `.env` con la misma `NEXORA_LLAVE_CIFRADO` y arranca el backend.

## 12. Problemas comunes

| Síntoma | Causa probable |
|---|---|
| 503 en `/api/...` | El backend no está corriendo (revisa el servicio y su log) o el `ProxyPass` no apunta a `127.0.0.1:8000`. |
| 404 al recargar una ruta como `/settings` | Falta el fallback (`mod_rewrite` sin activar o las reglas `RewriteCond`/`RewriteRule` fuera del VirtualHost). |
| El login entra pero al recargar pide sesión otra vez | La cookie no se guarda: se entra por http, o el navegador abre otro dominio que el de `FRONTEND_URL`. |
| La app llama a `localhost:8000` | El build se hizo con un frontend viejo o con `VITE_API_URL` absoluta; recompila con esta versión. |
| Correo: «Usuario o contraseña incorrectos» con Gmail | Usa una contraseña de aplicación (requiere la verificación en 2 pasos) y revisa que IMAP esté habilitado. |
| Los PDFs no se ven (worker de pdf.js) | Apache sirve `.mjs` o `.wasm` con un tipo incorrecto: revisa las líneas `AddType` de `nexora.conf`. |
| Una extracción larga termina en 502/504 | Sube `ProxyTimeout` en `nexora.conf`. |
