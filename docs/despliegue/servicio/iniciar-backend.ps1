# Arranca el backend de Nexora en modo producción (Windows). Lo usan NSSM o la tarea programada
# (ver instalar-servicio-windows.md). No usar --reload: eso es solo para desarrollo.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File C:\nexora\docs\despliegue\servicio\iniciar-backend.ps1
#
# Escucha solo en 127.0.0.1:8000; Apache es la única entrada desde la red. Un solo worker: la extracción automática y
# el lector IMAP son hilos del proceso y se duplicarían con varios.

$ErrorActionPreference = 'Stop'
# Raíz del proyecto (donde están .env, .venv y backend/): tres carpetas arriba de este script (docs\despliegue\servicio).
$raiz = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
Set-Location $raiz

$python = Join-Path $raiz '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) {
    throw "No existe $python. Crea el entorno: python -m venv .venv; .\.venv\Scripts\pip install -r backend\requirements.txt"
}

& $python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1 --workers 1
exit $LASTEXITCODE
