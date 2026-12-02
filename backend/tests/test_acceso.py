"""Login (Fase L1): interruptor, inicio y cierre de sesión, cookie, bloqueo, inactividad y bitácora.

Todo en archivos temporales (conftest) o SQLite en memoria; nunca la base ni el .env reales.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import contexto_usuario, main
from backend.app.acceso import MAX_INTENTOS, MENSAJE_BLOQUEO, MENSAJE_CREDENCIALES, ConfigAcceso, ServicioAcceso
from backend.app.acceso_http import CABECERA_SESION, COOKIE, PERMISOS, rutas_planas
from backend.app.repos.eventos import EventosJson

CONTRASENA = "clave-de-prueba-123"


class Reloj:
    def __init__(self) -> None:
        self.ahora = datetime(2026, 11, 25, 12, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.ahora

    def avanzar(self, **delta: float) -> None:
        self.ahora += timedelta(**delta)


@pytest.fixture
def reloj(_acceso_temporal: ServicioAcceso) -> Reloj:
    reloj = Reloj()
    _acceso_temporal.reloj = reloj
    return reloj


@pytest.fixture
def cliente() -> TestClient:
    return TestClient(main.app)


def crear_admin(cliente: TestClient, usuario: str = "admin", contrasena: str = CONTRASENA) -> dict:
    respuesta = cliente.post("/api/usuarios", json={"usuario": usuario, "correo": f"{usuario}@empresa.test", "nombre": "Administración", "rol": "admin", "contrasena": contrasena})
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()["usuario"]


def encender(cliente: TestClient) -> None:
    respuesta = cliente.put("/api/acceso/config", json={"habilitado": True})
    assert respuesta.status_code == 200, respuesta.text


def entrar(cliente: TestClient, usuario: str = "admin", contrasena: str = CONTRASENA):
    return cliente.post("/api/acceso/login", json={"correo": f"{usuario}@empresa.test", "contrasena": contrasena})


def eventos_acceso() -> list[dict]:
    return main.recepcion.eventos.listar(None, etapa="login", limite=500)


# --- Apagado (por defecto) ---------------------------------------------------------------------------

def test_apagado_por_defecto_no_pide_nada_y_todo_es_de_sistema(cliente: TestClient) -> None:
    estado = cliente.get("/api/acceso/estado").json()
    assert estado["habilitado"] is False and estado["autenticado"] is True
    assert estado["usuario"]["usuario"] == "sistema" and estado["usuario"]["sistema"] is True
    # Un endpoint cualquiera responde sin cookie (como hoy).
    assert cliente.get("/api/savedata/config").status_code == 200
    # Con el login apagado no se puede iniciar sesión.
    assert entrar(cliente).status_code == 409


def test_los_eventos_quedan_a_nombre_de_sistema_sin_login(tmp_path: Path) -> None:
    eventos = EventosJson(tmp_path)
    evento = eventos.registrar("a@example.com", etapa="lectura", codigo="ok", mensaje="x")
    assert evento["usuario"] == "sistema"


def test_para_encender_hace_falta_un_admin(cliente: TestClient) -> None:
    respuesta = cliente.put("/api/acceso/config", json={"habilitado": True})
    assert respuesta.status_code == 409
    assert respuesta.json()["detail"]["code"] == "falta_admin"
    assert cliente.get("/api/acceso/config").json()["habilitado"] is False
    # Un operador no basta.
    assert cliente.post("/api/usuarios", json={"usuario": "ana", "correo": "ana@empresa.test", "nombre": "Ana", "rol": "operador", "contrasena": CONTRASENA}).status_code == 200
    assert cliente.put("/api/acceso/config", json={"habilitado": True}).status_code == 409
    crear_admin(cliente)
    encender(cliente)
    assert [e["codigo"] for e in eventos_acceso()][0] == "login_habilitado"


def test_contrasena_corta_o_igual_al_usuario_se_rechaza(cliente: TestClient) -> None:
    assert cliente.post("/api/usuarios", json={"usuario": "admin", "correo": "admin@empresa.test", "nombre": "A", "rol": "admin", "contrasena": "corta"}).status_code == 422
    assert cliente.post("/api/usuarios", json={"usuario": "administrador", "correo": "administrador@empresa.test", "nombre": "A", "rol": "admin", "contrasena": "administrador"}).status_code == 422
    assert cliente.post("/api/usuarios", json={"usuario": "sistema", "correo": "sistema@empresa.test", "nombre": "A", "rol": "admin", "contrasena": CONTRASENA}).status_code == 422
    crear_admin(cliente)
    assert cliente.post("/api/usuarios", json={"usuario": "ADMIN", "correo": "ADMIN@empresa.test", "nombre": "Otro", "rol": "admin", "contrasena": CONTRASENA}).status_code == 409


# --- Encendido -------------------------------------------------------------------------------------

def test_encendido_sin_sesion_responde_401_salvo_salud_y_login(cliente: TestClient) -> None:
    crear_admin(cliente)
    encender(cliente)
    respuesta = cliente.get("/api/savedata/config")
    assert respuesta.status_code == 401
    assert respuesta.headers[CABECERA_SESION] == "requerida"
    assert respuesta.json()["detail"]["code"] == "sesion_requerida"
    assert cliente.put("/api/acceso/config", json={"habilitado": False}).status_code == 401
    assert cliente.post("/api/usuarios", json={"usuario": "intruso", "correo": "intruso@empresa.test", "nombre": "X", "rol": "admin", "contrasena": CONTRASENA}).status_code == 401
    # Rutas que no existen tampoco revelan nada sin sesión.
    assert cliente.get("/api/no-existe").status_code == 401
    assert cliente.get("/api/health").status_code == 200
    assert cliente.get("/api/salud/db").status_code == 200
    assert cliente.get("/api/acceso/estado").json() == {"habilitado": True, "autenticado": False, "estado_sesion": None, "usuario": None, "exigir_doble_factor": False, "pestanas": []}


def test_login_pone_cookie_httponly_samesite_lax_y_logout_la_quita(cliente: TestClient, reloj: Reloj) -> None:
    crear_admin(cliente)
    encender(cliente)
    respuesta = entrar(cliente)
    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["autenticado"] is True and respuesta.json()["usuario"]["usuario"] == "admin"
    assert "hash_contrasena" not in json.dumps(respuesta.json())
    cookie = respuesta.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=") and "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie
    assert cliente.get("/api/savedata/config").status_code == 200
    assert cliente.get("/api/acceso/estado").json()["usuario"]["usuario"] == "admin"
    # El token no se guarda tal cual: solo su sha256.
    token = cliente.cookies.get(COOKIE)
    assert token not in (main.servicio_acceso.sesiones.ruta.read_text(encoding="utf-8"))
    salida = cliente.post("/api/acceso/logout")
    assert salida.status_code == 200
    assert f'{COOKIE}=""' in salida.headers["set-cookie"] or "Max-Age=0" in salida.headers["set-cookie"]
    cliente.cookies.clear()
    cliente.cookies.set(COOKIE, token)  # la cookie vieja ya no sirve
    assert cliente.get("/api/savedata/config").status_code == 401
    assert [e["codigo"] for e in eventos_acceso()][:2] == ["logout", "login_ok"]


def test_cookie_secure_en_https_o_si_se_fuerza(cliente: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    crear_admin(cliente)
    encender(cliente)
    seguro = TestClient(main.app, base_url="https://testserver")
    assert "Secure" in entrar(seguro).headers["set-cookie"]
    assert "Secure" not in entrar(cliente).headers["set-cookie"]
    monkeypatch.setenv("NEXORA_COOKIE_SEGURA", "1")
    assert "Secure" in entrar(cliente).headers["set-cookie"]


def test_mensaje_generico_y_bloqueo_tras_5_intentos(cliente: TestClient, reloj: Reloj) -> None:
    crear_admin(cliente)
    encender(cliente)
    for intento in range(1, MAX_INTENTOS):
        respuesta = entrar(cliente, contrasena="equivocada-1")
        assert respuesta.status_code == 401
        assert respuesta.json()["detail"]["message"] == MENSAJE_CREDENCIALES
    respuesta = entrar(cliente, contrasena="equivocada-1")
    assert respuesta.status_code == 429
    assert respuesta.json()["detail"]["message"] == MENSAJE_BLOQUEO
    # Bloqueado: ni con la contraseña correcta.
    assert entrar(cliente).status_code == 429
    reloj.avanzar(minutes=14)
    assert entrar(cliente).status_code == 429
    reloj.avanzar(minutes=2)
    assert entrar(cliente).status_code == 200
    codigos = [e["codigo"] for e in eventos_acceso()]
    assert codigos.count("login_fallido") == MAX_INTENTOS - 1
    assert "login_bloqueado" in codigos and codigos[0] == "login_ok"
    # Nunca se guarda la contraseña (ni la correcta ni la equivocada).
    texto = (main.recepcion.eventos.raiz / "_acceso.jsonl").read_text(encoding="utf-8")
    assert CONTRASENA not in texto and "equivocada-1" not in texto


def test_un_acierto_reinicia_los_intentos(cliente: TestClient, reloj: Reloj) -> None:
    crear_admin(cliente)
    encender(cliente)
    for _ in range(MAX_INTENTOS - 1):
        entrar(cliente, contrasena="mal-mal-mal")
    assert entrar(cliente).status_code == 200
    for _ in range(MAX_INTENTOS - 1):
        assert entrar(cliente, contrasena="mal-mal-mal").status_code == 401


def test_usuario_inexistente_recibe_el_mismo_trato(cliente: TestClient, reloj: Reloj) -> None:
    crear_admin(cliente)
    encender(cliente)
    for _ in range(MAX_INTENTOS - 1):
        respuesta = entrar(cliente, usuario="nadie", contrasena="x-x-x-x-x")
        assert (respuesta.status_code, respuesta.json()["detail"]["message"]) == (401, MENSAJE_CREDENCIALES)
    assert entrar(cliente, usuario="nadie", contrasena="x-x-x-x-x").status_code == 429
    assert entrar(cliente, usuario="sistema", contrasena="x-x-x-x-x").status_code == 401
    # El usuario real no se ve afectado.
    assert entrar(cliente).status_code == 200


def test_usuario_desactivado_no_entra(cliente: TestClient) -> None:
    usuario = crear_admin(cliente)
    crear_admin(cliente, "otro")
    encender(cliente)
    main.servicio_acceso.usuarios.actualizar(usuario["id"], {"activo": False})
    respuesta = entrar(cliente)
    assert (respuesta.status_code, respuesta.json()["detail"]["message"]) == (401, MENSAJE_CREDENCIALES)


def test_la_sesion_vence_por_inactividad(cliente: TestClient, reloj: Reloj) -> None:
    crear_admin(cliente)
    encender(cliente)
    assert entrar(cliente).status_code == 200
    # Usarla la mantiene viva (15 min por defecto entre una acción y otra).
    for _ in range(3):
        reloj.avanzar(minutes=14)
        assert cliente.get("/api/savedata/config").status_code == 200
    reloj.avanzar(minutes=15, seconds=1)
    respuesta = cliente.get("/api/savedata/config")
    assert respuesta.status_code == 401 and respuesta.headers[CABECERA_SESION] == "vencida"
    # Configurable: con 30 minutos aguanta más.
    assert entrar(cliente).status_code == 200
    assert cliente.put("/api/acceso/config", json={"minutos_inactividad": 30}).status_code == 200
    reloj.avanzar(minutes=29)
    assert cliente.get("/api/savedata/config").status_code == 200
    reloj.avanzar(minutes=31)
    assert cliente.get("/api/savedata/config").status_code == 401
    assert entrar(cliente).status_code == 200
    for valor in (4, 241):
        assert cliente.put("/api/acceso/config", json={"minutos_inactividad": valor}).status_code == 422
    for valor in (0, 73):
        assert cliente.put("/api/acceso/config", json={"horas_maximas": valor}).status_code == 422


def test_el_login_no_se_apaga_desde_la_pantalla(cliente: TestClient) -> None:
    """El login está siempre encendido: ni un operador ni un administrador lo apagan por la API (solo el script)."""
    crear_admin(cliente)
    assert cliente.post("/api/usuarios", json={"usuario": "ana", "correo": "ana@empresa.test", "nombre": "Ana", "rol": "operador", "contrasena": CONTRASENA}).status_code == 200
    encender(cliente)
    assert entrar(cliente, "ana").status_code == 200
    assert cliente.put("/api/acceso/config", json={"habilitado": False}).status_code == 403
    assert cliente.post("/api/acceso/logout").status_code == 200
    assert entrar(cliente).status_code == 200
    respuesta = cliente.put("/api/acceso/config", json={"habilitado": False})
    assert respuesta.status_code == 409 and respuesta.json()["detail"]["code"] == "login_obligatorio"
    assert "acceso_emergencia.py" in respuesta.json()["detail"]["message"]
    assert cliente.get("/api/acceso/config").json()["habilitado"] is True
    assert not any(e["codigo"] == "login_deshabilitado" for e in eventos_acceso())


def test_login_encendido_por_omision_y_sin_el_interruptor_de_antes(tmp_path: Path) -> None:
    from backend.app.acceso import ConfigAcceso

    assert ConfigAcceso(tmp_path / "nuevo.json").leer()["habilitado"] is True
    # Un «habilitado: false» guardado cuando la pantalla tenía el interruptor ya no apaga el login.
    viejo = tmp_path / "viejo.json"
    viejo.write_text(json.dumps({"schema": 1, "habilitado": False, "minutos_inactividad": 20}), encoding="utf-8")
    assert ConfigAcceso(viejo).leer()["habilitado"] is True
    assert ConfigAcceso(viejo).leer()["minutos_inactividad"] == 20


def test_la_bitacora_muestra_los_eventos_del_login_al_admin(cliente: TestClient) -> None:
    crear_admin(cliente)
    encender(cliente)
    entrar(cliente)
    eventos = cliente.get("/api/eventos", params={"etapa": "login"}).json()["eventos"]
    assert {"login_habilitado", "login_ok"} <= {e["codigo"] for e in eventos}


def test_el_ciclo_automatico_no_depende_de_la_sesion(cliente: TestClient) -> None:
    """Un hilo que no viene de una petición (el ciclo automático) siempre es "sistema", con el login encendido."""
    crear_admin(cliente)
    encender(cliente)
    visto: list[str] = []
    hilo = threading.Thread(target=lambda: visto.append(contexto_usuario.usuario_actual()["usuario"]))
    hilo.start()
    hilo.join()
    assert visto == ["sistema"]
    assert main.servicio_acceso.config.leer()["habilitado"] is True
    # El extractor automático no pasa por el middleware: su estado se lee sin sesión.
    assert main.automatico.estado("cuenta@example.com")["activo"] in {True, False}


def test_config_danada_se_trata_como_encendida(tmp_path: Path) -> None:
    ruta = tmp_path / "config.json"
    ruta.write_text("{no es json", encoding="utf-8")
    assert ConfigAcceso(ruta).leer()["habilitado"] is True


def test_todas_las_rutas_tienen_permiso_declarado() -> None:
    rutas = {(metodo, ruta.path) for ruta in rutas_planas(main.app.routes) if getattr(ruta, "path", "").startswith("/api") for metodo in getattr(ruta, "methods", set()) - {"HEAD"}}
    faltan = sorted(rutas - set(PERMISOS))
    assert faltan == [], f"Declara el permiso de estas rutas en acceso_http.PERMISOS: {faltan}"
    sobran = sorted(set(PERMISOS) - rutas)
    assert sobran == [], f"Permisos de rutas que ya no existen: {sobran}"


def test_script_de_emergencia_apaga_y_restablece(cliente: TestClient, _acceso_temporal: ServicioAcceso) -> None:
    import importlib.util
    from types import SimpleNamespace

    ruta = Path(__file__).resolve().parents[2] / "scripts" / "acceso_emergencia.py"
    especificacion = importlib.util.spec_from_file_location("acceso_emergencia", ruta)
    assert especificacion and especificacion.loader
    script = importlib.util.module_from_spec(especificacion)
    especificacion.loader.exec_module(script)
    repos = SimpleNamespace(usuarios=_acceso_temporal.usuarios, sesiones=_acceso_temporal.sesiones, eventos=main.recepcion.eventos)
    crear_admin(cliente)
    encender(cliente)
    for _ in range(MAX_INTENTOS):
        entrar(cliente, contrasena="mal-mal-mal")
    assert entrar(cliente).status_code == 429
    respuestas = iter(["nueva-clave-456", "nueva-clave-456"])
    assert script.main(["restablecer", "admin"], leer_contrasena=lambda _p: next(respuestas), repositorios=repos, config=_acceso_temporal.config) == 0
    assert entrar(cliente, contrasena="nueva-clave-456").status_code == 200
    assert script.main(["apagar"], repositorios=repos, config=_acceso_temporal.config) == 0
    assert _acceso_temporal.config.leer()["habilitado"] is False
    assert {"contrasena_restablecida", "login_deshabilitado"} <= {e["codigo"] for e in eventos_acceso()}
    # Sin interruptor en la pantalla, el mismo script lo vuelve a encender.
    assert script.main(["encender"], repositorios=repos, config=_acceso_temporal.config) == 0
    assert _acceso_temporal.config.leer()["habilitado"] is True
    assert "login_habilitado" in {e["codigo"] for e in eventos_acceso()}
