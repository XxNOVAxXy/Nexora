"""Despliegue detrás de Apache (Fase 4): cabeceras X-Forwarded-*, cookie Secure, CORS por entorno y archivos de ejemplo.

Todo en archivos temporales (conftest); nunca la base ni el .env reales.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from backend.app import main
from backend.app.config import Settings, advertencias_produccion, origenes_cors

RAIZ = Path(__file__).resolve().parents[2]
DESPLIEGUE = RAIZ / "docs" / "despliegue"
CONTRASENA = "clave-de-prueba-123"


def _login(cliente: TestClient, cabeceras: dict[str, str] | None = None):
    return cliente.post("/api/acceso/login", json={"correo": "admin@empresa.test", "contrasena": CONTRASENA}, headers=cabeceras or {})


@pytest.fixture
def con_login() -> None:
    cliente = TestClient(main.app)
    respuesta = cliente.post("/api/usuarios", json={"usuario": "admin", "correo": "admin@empresa.test", "nombre": "Administración", "rol": "admin", "contrasena": CONTRASENA})
    assert respuesta.status_code == 200, respuesta.text
    assert cliente.put("/api/acceso/config", json={"habilitado": True}).status_code == 200


# --- Detrás del proxy ---------------------------------------------------------------------------------

def test_con_x_forwarded_proto_https_la_cookie_sale_secure(con_login: None) -> None:
    # Así corre en producción: uvicorn --proxy-headers --forwarded-allow-ips=127.0.0.1 (el TestClient se presenta
    # como "testclient", que aquí hace de Apache en el mismo equipo).
    detras_de_apache = TestClient(ProxyHeadersMiddleware(main.app, trusted_hosts="testclient"))
    respuesta = _login(detras_de_apache, {"X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.7"})
    assert respuesta.status_code == 200, respuesta.text
    cookie = respuesta.headers["set-cookie"]
    assert "Secure" in cookie and "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    # Sin la cabecera (petición directa por http) no se marca Secure.
    assert "Secure" not in _login(detras_de_apache).headers["set-cookie"]


def test_x_forwarded_proto_de_un_equipo_no_confiable_se_ignora(con_login: None) -> None:
    # Si alguien llega al puerto 8000 sin pasar por Apache, no puede hacerse pasar por https.
    directo = TestClient(ProxyHeadersMiddleware(main.app, trusted_hosts="127.0.0.1"))
    assert "Secure" not in _login(directo, {"X-Forwarded-Proto": "https"}).headers["set-cookie"]


def test_la_ip_del_usuario_viene_de_x_forwarded_for(con_login: None) -> None:
    detras_de_apache = TestClient(ProxyHeadersMiddleware(main.app, trusted_hosts="testclient"))
    assert _login(detras_de_apache, {"X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.7"}).status_code == 200
    eventos = main.recepcion.eventos.listar(None, etapa="login", limite=10)
    assert any("203.0.113.7" in str(evento) for evento in eventos)


# --- CORS por entorno ---------------------------------------------------------------------------------

def test_cors_en_produccion_no_incluye_vite() -> None:
    origenes = origenes_cors("produccion", "https://nexora.empresa.com")
    assert origenes == ["https://nexora.empresa.com"]
    assert not any("5173" in origen for origen in origenes)


def test_cors_acepta_varias_urls_separadas_por_coma() -> None:
    assert origenes_cors("produccion", " https://nexora.empresa.com/ , https://nexora.interna.local") == [
        "https://nexora.empresa.com", "https://nexora.interna.local"]


def test_cors_en_desarrollo_conserva_vite() -> None:
    assert origenes_cors("desarrollo", "") == ["http://localhost:5173", "http://127.0.0.1:5173"]
    assert origenes_cors("desarrollo", "http://equipo:5173")[0] == "http://equipo:5173"


def test_la_app_usa_los_origenes_del_entorno() -> None:
    cors = next(m for m in main.app.user_middleware if m.cls is CORSMiddleware)
    assert cors.kwargs["allow_origins"] == origenes_cors(main.settings.entorno, main.settings.frontend_urls)
    assert cors.kwargs["allow_credentials"] is True


def test_frontend_url_principal_es_la_primera_de_la_lista() -> None:
    assert Settings(frontend_urls="https://nexora.empresa.com/,https://otra.local").frontend_url == "https://nexora.empresa.com"
    assert Settings(frontend_urls="").frontend_url == "http://localhost:5173"


def test_avisos_de_produccion() -> None:
    mal = Settings(entorno="produccion", frontend_urls="", google_redirect_uri="http://localhost:8000/api/auth/callback/google")
    avisos = advertencias_produccion(mal)
    assert any("FRONTEND_URL" in aviso for aviso in avisos) and any("GOOGLE_REDIRECT_URI" in aviso for aviso in avisos)
    bien = Settings(entorno="produccion", frontend_urls="https://nexora.empresa.com",
                    google_redirect_uri="https://nexora.empresa.com/api/auth/callback/google")
    assert advertencias_produccion(bien) == []
    assert advertencias_produccion(Settings(entorno="desarrollo")) == []


# --- Archivos de ejemplo de docs/despliegue --------------------------------------------------------------

def test_virtualhost_de_apache() -> None:
    conf = (DESPLIEGUE / "apache" / "nexora.conf").read_text(encoding="utf-8")
    activo = "\n".join(linea for linea in conf.splitlines() if not linea.strip().startswith("#"))
    # Proxy de /api al backend local, con su ProxyPassReverse.
    assert re.search(r"^\s*ProxyPass\s+/api/\s+http://127\.0\.0\.1:8000/api/", activo, re.M)
    assert re.search(r"^\s*ProxyPassReverse\s+/api/\s+http://127\.0\.0\.1:8000/api/", activo, re.M)
    assert re.search(r'RequestHeader set X-Forwarded-Proto "https"', activo)
    # Fallback de React a index.html que no se come /api ni los archivos que existen.
    assert re.search(r"RewriteCond %\{REQUEST_URI\} !\^/api", activo)
    assert "!-f" in activo and "!-d" in activo
    assert re.search(r"^\s*RewriteRule \^ /index\.html", activo, re.M)
    assert "DocumentRoot" in activo
    # http -> https y tipos del worker de pdf.js.
    assert "<VirtualHost *:80>" in activo and "<VirtualHost *:443>" in activo
    assert "AddType text/javascript .mjs" in activo and "AddType application/wasm .wasm" in activo
    for modulo in ("proxy_module", "proxy_http_module", "rewrite_module", "headers_module", "ssl_module"):
        assert modulo in conf


@pytest.mark.parametrize("archivo", ["servicio/nexora-backend.service", "servicio/iniciar-backend.ps1", "servicio/instalar-servicio-windows.md"])
def test_servicio_sin_reload_y_solo_local(archivo: str) -> None:
    texto = (DESPLIEGUE / archivo).read_text(encoding="utf-8")
    comandos = [linea for linea in texto.splitlines() if "uvicorn backend.app.main:app" in linea]
    assert comandos
    for comando in comandos:
        assert "--reload" not in comando
        assert "--host 127.0.0.1" in comando and "--proxy-headers" in comando and "--forwarded-allow-ips=127.0.0.1" in comando


def test_env_de_produccion_sin_valores_reales() -> None:
    texto = (DESPLIEGUE / "env.produccion.ejemplo").read_text(encoding="utf-8")
    valores = dict(linea.split("=", 1) for linea in texto.splitlines() if linea and not linea.startswith("#") and "=" in linea)
    assert valores["NEXORA_ENTORNO"] == "produccion" and valores["NEXORA_COOKIE_SEGURA"] == "1"
    assert valores["FRONTEND_URL"].startswith("https://") and valores["GOOGLE_REDIRECT_URI"].startswith("https://")
    assert "VITE_API_URL" not in valores
    for clave in ("GOOGLE_CLIENT_SECRET", "GOOGLE_GEMINI_API_KEY", "NEXORA_LLAVE_CIFRADO"):
        assert valores[clave] == "CAMBIAR"


def test_el_frontend_no_asume_localhost() -> None:
    sospechosos = re.compile(r"localhost:(5173|8000|8787)|127\.0\.0\.1:(5173|8000|8787)")
    hallados = [str(p.relative_to(RAIZ)) for p in (RAIZ / "src").rglob("*.ts*")
                if ".test." not in p.name and sospechosos.search(p.read_text(encoding="utf-8"))]
    assert hallados == []
