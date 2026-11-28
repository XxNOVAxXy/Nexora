# Backend de Nexora como servicio en Windows

El backend debe arrancar solo al prender el servidor y reiniciarse si se cae. Hay dos opciones; **NSSM es la recomendada**
porque reinicia el proceso si falla y guarda el log en archivos.

En los ejemplos el proyecto está en `C:\nexora`. Cámbialo si usas otra carpeta.

Antes de instalar el servicio, comprueba a mano que arranca:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File C:\nexora\docs\despliegue\servicio\iniciar-backend.ps1
# En otra ventana:
Invoke-RestMethod http://127.0.0.1:8000/api/health      # -> status: ok
```

Detén la prueba con Ctrl+C.

## Opción A: NSSM (recomendada)

1. Descarga NSSM (https://nssm.cc) y copia `nssm.exe` (versión win64) a `C:\nssm\`.
2. En una consola **como administrador**:

```powershell
C:\nssm\nssm.exe install NexoraBackend "C:\nexora\.venv\Scripts\python.exe" "-m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1 --workers 1"
C:\nssm\nssm.exe set NexoraBackend AppDirectory C:\nexora
C:\nssm\nssm.exe set NexoraBackend DisplayName "Nexora API"
C:\nssm\nssm.exe set NexoraBackend Start SERVICE_AUTO_START
New-Item -ItemType Directory -Force C:\nexora\logs | Out-Null
C:\nssm\nssm.exe set NexoraBackend AppStdout C:\nexora\logs\backend.log
C:\nssm\nssm.exe set NexoraBackend AppStderr C:\nexora\logs\backend.log
C:\nssm\nssm.exe set NexoraBackend AppRotateFiles 1
C:\nssm\nssm.exe set NexoraBackend AppRotateBytes 10485760
C:\nssm\nssm.exe start NexoraBackend
```

`AppDirectory` es importante: el backend lee el `.env` y sus carpetas de datos desde la raíz del proyecto.

Comandos útiles:

```powershell
C:\nssm\nssm.exe restart NexoraBackend     # después de actualizar
C:\nssm\nssm.exe stop NexoraBackend
C:\nssm\nssm.exe status NexoraBackend
Get-Content C:\nexora\logs\backend.log -Tail 50 -Wait
```

Cuenta del servicio: por defecto corre como `LocalSystem`. Si prefieres una cuenta sin privilegios
(`nssm set NexoraBackend ObjectName .\nexora <contraseña>`), dale permiso de escritura sobre `C:\nexora\backend\data`,
`C:\nexora\storage` y `C:\nexora\logs`. Si usas OCR, `tesseract.exe` debe estar en el PATH de esa cuenta o en
`TESSERACT_CMD` del `.env`.

## Opción B: tarea programada (sin instalar nada)

Sirve si no se puede instalar NSSM. No reinicia tan fino como un servicio, pero se configura para reintentar.

```powershell
$accion = New-ScheduledTaskAction -Execute 'powershell.exe' `
  -Argument '-NoProfile -ExecutionPolicy Bypass -File C:\nexora\docs\despliegue\servicio\iniciar-backend.ps1' `
  -WorkingDirectory 'C:\nexora'
$disparador = New-ScheduledTaskTrigger -AtStartup
$ajustes = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
  -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable
Register-ScheduledTask -TaskName 'Nexora Backend' -Action $accion -Trigger $disparador -Settings $ajustes `
  -User 'SYSTEM' -RunLevel Highest
Start-ScheduledTask -TaskName 'Nexora Backend'
```

`-ExecutionTimeLimit 0` evita que Windows mate la tarea a las 72 horas (el límite por defecto).

Para reiniciar después de actualizar:

```powershell
Stop-ScheduledTask -TaskName 'Nexora Backend'; Start-ScheduledTask -TaskName 'Nexora Backend'
```

## Qué no hacer

- **No uses `--reload`** en producción: vigila archivos, consume CPU y reinicia el proceso a media extracción.
- **No pongas `--host 0.0.0.0`**: el backend solo debe aceptar conexiones de Apache en el mismo equipo. Si el firewall
  tiene abierto el puerto 8000, ciérralo.
- **No subas `--workers`**: la extracción automática y el lector IMAP corren dentro del proceso y se duplicarían.
