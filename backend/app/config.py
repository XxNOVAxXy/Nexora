from dataclasses import dataclass
from pathlib import Path
import os

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[2]
# Las pruebas (backend/tests/conftest.py) ponen NEXORA_SIN_DOTENV=1: nunca leen el .env real.
if os.getenv("NEXORA_SIN_DOTENV", "").strip() != "1":
    load_dotenv(PROJECT_ROOT / ".env")

# Carpetas base de los datos. Por defecto backend/data y storage/ dentro del proyecto; se pueden mover (producción) y
# las pruebas las apuntan a un directorio temporal para no tocar nunca los datos reales.
DATOS_DIR = Path(os.getenv("NEXORA_DATOS_DIR", "").strip() or PROJECT_ROOT / "backend" / "data")
STORAGE_DIR = Path(os.getenv("NEXORA_STORAGE_DIR", "").strip() or PROJECT_ROOT / "storage")


@dataclass(frozen=True)
class Settings:
    google_client_id: str = os.getenv("GOOGLE_CLIENT_ID", "")
    google_client_secret: str = os.getenv("GOOGLE_CLIENT_SECRET", "")
    google_redirect_uri: str = os.getenv(
        "GOOGLE_REDIRECT_URI",
        "http://localhost:8000/api/auth/callback/google",
    )
    # URL pública del frontend (a donde vuelve el OAuth de Gmail). Puede ser una lista separada por comas: la primera es
    # la principal y todas se aceptan en CORS. Detrás de Apache: https://nexora.empresa.com
    frontend_url: str = ""  # se calcula en __post_init__: la primera de FRONTEND_URL
    frontend_urls: str = os.getenv("FRONTEND_URL", "")
    # "desarrollo" (por defecto) o "produccion". En producción CORS solo acepta FRONTEND_URL (nada de localhost:5173).
    entorno: str = os.getenv("NEXORA_ENTORNO", "desarrollo").strip().lower() or "desarrollo"
    host: str = os.getenv("HOST", "127.0.0.1")
    port: int = int(os.getenv("PORT", "8000"))
    token_path: Path = DATOS_DIR / "gmail_token.json"
    gemini_settings_path: Path = DATOS_DIR / "gemini_settings.json"
    extracciones_path: Path = DATOS_DIR / "extracciones"
    savedata_settings_path: Path = DATOS_DIR / "savedata_settings.json"
    configuracion_path: Path = DATOS_DIR / "configuracion"
    clasificaciones_path: Path = DATOS_DIR / "clasificaciones"
    automatico_path: Path = DATOS_DIR / "automatico"
    # Intervalo del ciclo automático guardado desde la pantalla (NEXORA_INTERVALO_MINUTOS es solo el valor inicial).
    programacion_path: Path = DATOS_DIR / "programacion.json"
    # Comparación manual vs IA más reciente de cada documento (la vista de flujo la muestra).
    comparaciones_path: Path = DATOS_DIR / "comparaciones"
    plantilla_campos_path: Path = DATOS_DIR / "plantilla_campos"
    tipos_documento_path: Path = DATOS_DIR / "tipos_documento"
    # Repositorios en JSON (después, la base de datos): documentos recibidos y eventos del proceso.
    documentos_path: Path = DATOS_DIR / "documentos"
    eventos_path: Path = DATOS_DIR / "eventos"
    # Cuentas IMAP en modo json (en modo db van en cuentas_correo). Contraseñas cifradas con NEXORA_LLAVE_CIFRADO.
    imap_cuentas_path: Path = DATOS_DIR / "imap" / "cuentas.json"
    # Login: configuración (interruptor y horas de inactividad) y, en modo json, usuarios y sesiones.
    acceso_path: Path = DATOS_DIR / "acceso"
    # Archivos originales: storage/originales/<cuenta>/<aaaa>/<mm>/<sha256>.<ext> (fuera de git).
    originales_path: Path = STORAGE_DIR / "originales"
    # Opcional: valor INICIAL de los minutos entre revisiones (por defecto 20); después manda el de la pantalla.
    intervalo_minutos: str = os.getenv("NEXORA_INTERVALO_MINUTOS", "")
    # URL del servicio SaveData; el frontend nunca la llama directamente.
    savedata_url: str = os.getenv("SAVEDATA_URL", "")
    # Almacenamiento de documentos, eventos y envíos: "json" (por defecto) o "db" (DATABASE_URL).
    almacen: str = os.getenv("NEXORA_ALMACEN", "json").strip().lower() or "json"
    # mysql+pymysql://usuario:contrasena@localhost:3306/nexora?charset=utf8mb4 (o postgresql+psycopg://...).
    database_url: str = os.getenv("DATABASE_URL", "").strip()
    # Llave Fernet para cuentas_correo.credencial_cifrada; obligatoria con NEXORA_ALMACEN=db.
    llave_cifrado: str = os.getenv("NEXORA_LLAVE_CIFRADO", "").strip()
    # Prefijo de TODAS las tablas de Nexora (y de la tabla de versiones de Alembic), para distinguirlas en una base
    # compartida. Vacío o sin definir = "nexora_". Cambiarlo en una base ya instalada exige renombrar las tablas.
    prefijo_tablas: str = os.getenv("NEXORA_PREFIJO_TABLAS", "").strip() or "nexora_"

    def __post_init__(self) -> None:
        if not self.frontend_url:
            object.__setattr__(self, "frontend_url", url_principal(self.frontend_urls))


def url_principal(frontend_urls: str) -> str:
    """La primera URL de FRONTEND_URL (sin barra final); sin definir, el Vite de desarrollo."""
    primera = next((url.strip() for url in frontend_urls.split(",") if url.strip()), "")
    return (primera or "http://localhost:5173").rstrip("/")


ORIGENES_DESARROLLO = ("http://localhost:5173", "http://127.0.0.1:5173")


def es_produccion(entorno: str) -> bool:
    return entorno in {"produccion", "producción", "production", "prod"}


def origenes_cors(entorno: str, frontend_urls: str) -> list[str]:
    """Orígenes que CORS acepta: los de FRONTEND_URL y, solo en desarrollo, el servidor de Vite.

    Detrás de Apache el frontend y la API comparten origen, así que CORS ni siquiera interviene; esto solo evita que
    un sitio ajeno o un Vite olvidado en el servidor puedan llamar a la API con la cookie del usuario.
    """
    origenes = [url.strip().rstrip("/") for url in frontend_urls.split(",") if url.strip()]
    if not es_produccion(entorno):
        origenes = origenes or [ORIGENES_DESARROLLO[0]]
        origenes += [origen for origen in ORIGENES_DESARROLLO if origen not in origenes]
    return list(dict.fromkeys(origenes))


def advertencias_produccion(config: "Settings") -> list[str]:
    """Configuración que en producción casi seguro está mal (se avisa en el log al arrancar; no impide arrancar)."""
    if not es_produccion(config.entorno):
        return []
    avisos = []
    locales = ("localhost", "127.0.0.1")
    if not config.frontend_urls.strip() or any(local in config.frontend_urls for local in locales):
        avisos.append("FRONTEND_URL apunta a localhost o no está definida: pon la URL pública (https://...).")
    if any(local in config.google_redirect_uri for local in locales):
        avisos.append("GOOGLE_REDIRECT_URI apunta a localhost: usa https://<dominio>/api/auth/callback/google y regístrala en Google Cloud.")
    if os.getenv("NEXORA_COOKIE_SEGURA", "").strip().lower() in {"0", "false", "no"}:
        avisos.append("NEXORA_COOKIE_SEGURA=0 en producción: la cookie de sesión viajaría también por http.")
    return avisos


settings = Settings()
