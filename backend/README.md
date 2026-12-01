# Nexora API

Backend local de Nexora con FastAPI. Lee el correo de una sola cuenta por IMAP (también Gmail, con una contraseña de aplicación).

## Ejecutar

Esto es para desarrollo. Para un servidor (Apache, servicio sin `--reload`, HTTPS) sigue `docs/despliegue/INSTALACION.md`.

Desde la raíz del proyecto:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend/requirements.txt
python -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

La cuenta de correo se configura en Nexora, en **Correos → Correo** (solo administradores): correo, servidor, seguridad
(SSL/TLS 993 o STARTTLS 143), puerto y contraseña. Al guardar se prueba la conexión; la contraseña se guarda cifrada
con `NEXORA_LLAVE_CIFRADO` y nunca se envía al navegador. Para Gmail: `imap.gmail.com`, SSL/TLS, 993 y una
contraseña de aplicación.
