"""Login (Fase L3): doble factor TOTP opcional por usuario, códigos de respaldo y "exigir a todos"."""

from __future__ import annotations

import base64
import io
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pyotp
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend.app import main
from backend.app.acceso import CODIGOS_RESPALDO, MAX_INTENTOS, ServicioAcceso
from backend.app.acceso_http import CABECERA_SESION
from backend.app.seguridad import Cifrador

from backend.tests.lector_qr import leer_png

CONTRASENA = "clave-de-prueba-123"


class Reloj:
    def __init__(self) -> None:
        self.ahora = datetime(2026, 11, 25, 12, 0, 5, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.ahora


@pytest.fixture
def reloj(_acceso_temporal: ServicioAcceso) -> Reloj:
    reloj = Reloj()
    llave = Fernet.generate_key().decode()
    _acceso_temporal.reloj = reloj
    _acceso_temporal.cifrador = lambda: Cifrador(llave)
    sistema = TestClient(main.app)
    for usuario, rol in (("admin", "admin"), ("ana", "operador")):
        assert sistema.post("/api/usuarios", json={"usuario": usuario, "correo": f"{usuario}@empresa.test", "nombre": usuario.title(), "rol": rol, "contrasena": CONTRASENA}).status_code == 200
    assert sistema.put("/api/acceso/config", json={"habilitado": True}).status_code == 200
    return reloj


def login(usuario: str = "ana", contrasena: str = CONTRASENA) -> tuple[TestClient, dict]:
    cliente = TestClient(main.app)
    respuesta = cliente.post("/api/acceso/login", json={"correo": f"{usuario}@empresa.test", "contrasena": contrasena})
    assert respuesta.status_code == 200, respuesta.text
    return cliente, respuesta.json()


def activar(cliente: TestClient, reloj: Reloj) -> tuple[str, list[str]]:
    datos = cliente.post("/api/perfil/doble-factor/iniciar").json()
    respuesta = cliente.post("/api/perfil/doble-factor/activar", json={"codigo": pyotp.TOTP(datos["secreto"]).at(reloj.ahora)})
    assert respuesta.status_code == 200, respuesta.text
    return datos["secreto"], respuesta.json()["codigos_respaldo"]


def test_activar_con_qr_y_el_secreto_se_guarda_cifrado(reloj: Reloj) -> None:
    ana, _ = login()
    datos = ana.post("/api/perfil/doble-factor/iniciar").json()
    assert datos["qr"].startswith("data:image/png;base64,") and datos["uri"].startswith("otpauth://totp/Servicios:ana@empresa.test?")  # la app autenticadora muestra el correo
    guardado = (main.servicio_acceso.usuarios.ruta).read_text(encoding="utf-8")
    assert datos["secreto"] not in guardado  # cifrado con NEXORA_LLAVE_CIFRADO
    assert ana.post("/api/perfil/doble-factor/activar", json={"codigo": "000000"}).status_code == 422
    assert ana.get("/api/perfil").json()["usuario"]["doble_factor"] is False
    respuesta = ana.post("/api/perfil/doble-factor/activar", json={"codigo": pyotp.TOTP(datos["secreto"]).at(reloj.ahora)})
    assert respuesta.status_code == 200
    codigos = respuesta.json()["codigos_respaldo"]
    assert len(codigos) == CODIGOS_RESPALDO and len(set(codigos)) == CODIGOS_RESPALDO
    assert all(codigo not in main.servicio_acceso.usuarios.ruta.read_text(encoding="utf-8") for codigo in codigos)
    assert respuesta.json()["usuario"]["doble_factor"] is True
    assert ana.post("/api/perfil/doble-factor/iniciar").status_code == 409


def test_con_doble_factor_la_contrasena_sola_no_basta(reloj: Reloj) -> None:
    ana, _ = login()
    secreto, _codigos = activar(ana, reloj)
    reloj.ahora += timedelta(seconds=30)
    nueva, estado = login()
    assert (estado["autenticado"], estado["estado_sesion"]) == (False, "falta_codigo")
    bloqueada = nueva.get("/api/savedata/config")
    assert bloqueada.status_code == 401 and bloqueada.headers[CABECERA_SESION] == "falta_codigo"
    # No se puede "saltar" el código activando un doble factor nuevo con la sesión a medias.
    assert nueva.post("/api/perfil/doble-factor/iniciar").status_code == 401
    assert nueva.post("/api/perfil/doble-factor/activar", json={"codigo": "123456"}).status_code == 401
    assert nueva.get("/api/acceso/estado").json()["estado_sesion"] == "falta_codigo"
    assert nueva.post("/api/acceso/login/codigo", json={"codigo": "111111"}).status_code == 401
    codigo = pyotp.TOTP(secreto).at(reloj.ahora)
    respuesta = nueva.post("/api/acceso/login/codigo", json={"codigo": codigo})
    assert respuesta.status_code == 200 and respuesta.json()["autenticado"] is True
    assert nueva.get("/api/savedata/config").status_code == 200
    # El mismo código no sirve dos veces.
    otra, _ = login()
    assert otra.post("/api/acceso/login/codigo", json={"codigo": codigo}).status_code == 401
    reloj.ahora += timedelta(seconds=30)
    assert otra.post("/api/acceso/login/codigo", json={"codigo": pyotp.TOTP(secreto).at(reloj.ahora)}).status_code == 200
    eventos = main.recepcion.eventos.listar(None, etapa="login", limite=500)
    assert any(e["codigo"] == "login_ok" and (e["detalle"] or {}).get("doble_factor") == "app" for e in eventos)
    assert secreto not in json.dumps(eventos)


def test_codigos_de_respaldo_de_un_solo_uso(reloj: Reloj) -> None:
    ana, _ = login()
    _secreto, codigos = activar(ana, reloj)
    primera, _ = login()
    assert primera.post("/api/acceso/login/codigo", json={"codigo": codigos[0].upper().replace("-", " ")}).status_code == 200
    segunda, _ = login()
    assert segunda.post("/api/acceso/login/codigo", json={"codigo": codigos[0]}).status_code == 401
    assert segunda.post("/api/acceso/login/codigo", json={"codigo": codigos[1]}).status_code == 200
    # Regenerarlos invalida los anteriores (pide la contraseña).
    assert segunda.post("/api/perfil/doble-factor/codigos", json={"contrasena": "mala-mala"}).status_code == 422
    nuevos = segunda.post("/api/perfil/doble-factor/codigos", json={"contrasena": CONTRASENA}).json()["codigos_respaldo"]
    tercera, _ = login()
    assert tercera.post("/api/acceso/login/codigo", json={"codigo": codigos[2]}).status_code == 401
    assert tercera.post("/api/acceso/login/codigo", json={"codigo": nuevos[0]}).status_code == 200
    assert any(e["codigo"] == "codigo_respaldo_usado" for e in main.recepcion.eventos.listar(None, etapa="login", limite=500))


def test_cinco_codigos_malos_bloquean(reloj: Reloj) -> None:
    ana, _ = login()
    activar(ana, reloj)
    pendiente, _ = login()
    for _ in range(MAX_INTENTOS - 1):
        assert pendiente.post("/api/acceso/login/codigo", json={"codigo": "000000"}).status_code == 401
    assert pendiente.post("/api/acceso/login/codigo", json={"codigo": "000000"}).status_code == 429
    assert TestClient(main.app).post("/api/acceso/login", json={"correo": "ana@empresa.test", "contrasena": CONTRASENA}).status_code == 429
    assert ana.get("/api/perfil").status_code == 401  # el bloqueo cierra todas sus sesiones


def test_exigir_doble_factor_a_todos(reloj: Reloj) -> None:
    admin, _ = login("admin")
    ana, _ = login()
    assert admin.put("/api/acceso/config", json={"exigir_doble_factor": True}).status_code == 200
    # Quien ya estaba dentro sin doble factor tiene que activarlo ya.
    respuesta = ana.get("/api/savedata/config")
    assert respuesta.status_code == 401 and respuesta.headers[CABECERA_SESION] == "falta_configurar"
    assert ana.get("/api/acceso/estado").json()["estado_sesion"] == "falta_configurar"
    activar(ana, reloj)
    assert ana.get("/api/savedata/config").status_code == 200
    # Al entrar sin doble factor (admin): primero lo activa.
    nuevo_admin, estado = login("admin")
    assert estado["estado_sesion"] == "falta_configurar"
    activar(nuevo_admin, reloj)
    assert nuevo_admin.get("/api/acceso/config").json()["exigir_doble_factor"] is True
    # Exigido, nadie lo puede quitar por su cuenta.
    assert nuevo_admin.post("/api/perfil/doble-factor/quitar", json={"contrasena": CONTRASENA}).status_code == 409
    assert nuevo_admin.put("/api/acceso/config", json={"exigir_doble_factor": False}).status_code == 200
    assert nuevo_admin.post("/api/perfil/doble-factor/quitar", json={"contrasena": "mala-mala"}).status_code == 422
    assert nuevo_admin.post("/api/perfil/doble-factor/quitar", json={"contrasena": CONTRASENA}).json()["usuario"]["doble_factor"] is False


def test_el_admin_quita_el_doble_factor_de_otro(reloj: Reloj) -> None:
    ana, _ = login()
    activar(ana, reloj)
    admin, _ = login("admin")
    ids = {u["usuario"]: u["id"] for u in admin.get("/api/usuarios").json()["usuarios"]}
    assert ana.delete(f"/api/usuarios/{ids['admin']}/doble-factor").status_code == 403
    assert admin.delete(f"/api/usuarios/{ids['ana']}/doble-factor").json()["usuario"]["doble_factor"] is False
    assert ana.get("/api/perfil").status_code == 401
    _cliente, estado = login()
    assert estado["autenticado"] is True


def test_sin_llave_de_cifrado_no_se_activa(reloj: Reloj, _acceso_temporal: ServicioAcceso) -> None:
    _acceso_temporal.cifrador = lambda: Cifrador("")
    ana, _ = login()
    respuesta = ana.post("/api/perfil/doble-factor/iniciar")
    assert respuesta.status_code == 503 and "NEXORA_LLAVE_CIFRADO" in respuesta.json()["detail"]["message"]




def test_marca_unica_compartida_con_el_frontend() -> None:
    """El issuer del TOTP sale del mismo ``marca.json`` que lee el frontend (un solo lugar para el nombre)."""
    from backend.app import acceso, marca

    assert marca.NOMBRE_PRODUCTO == json.loads(marca.RUTA_MARCA.read_text(encoding="utf-8"))["nombre_producto"] == "Servicios"
    assert acceso.EMISOR_TOTP == "Servicios"


def test_el_qr_se_lee_y_su_codigo_activa_el_doble_factor(reloj: Reloj) -> None:
    """Lo que escanea Google Authenticator: se decodifica el PNG, la URI es la esperada y su secreto da códigos válidos."""
    ana, _ = login()
    datos = ana.post("/api/perfil/doble-factor/iniciar").json()
    leido = leer_png(base64.b64decode(datos["qr"].removeprefix("data:image/png;base64,")))
    secreto = datos["secreto"]
    # Sin algorithm, digits ni period (valores por omisión) y con la @ tal cual: QR menos denso.
    esperado = f"otpauth://totp/Servicios:ana@empresa.test?secret={secreto}&issuer=Servicios"
    assert leido.texto == datos["uri"] == esperado
    # Imagen: > 320 px, margen blanco de 4 módulos, ≥ 10 px enteros por módulo, solo negro y blanco puros.
    assert leido.ancho_px > 320 and leido.margen_modulos >= 4 and leido.modulo_px >= 10
    from PIL import Image
    imagen = Image.open(io.BytesIO(base64.b64decode(datos["qr"].removeprefix("data:image/png;base64,")))).convert("RGB")
    assert imagen.size[0] % leido.modulo_px == 0
    assert {color for _cantidad, color in imagen.getcolors()} == {(0, 0, 0), (255, 255, 255)}
    # Secreto base32 válido de 160 bits (lo que espera la app) y la clave manual es la misma que va en el QR.
    assert re.fullmatch(r"[A-Z2-7]{32}", secreto) and len(base64.b32decode(secreto)) == 20
    parametros = parse_qs(urlsplit(leido.texto).query)
    assert parametros["secret"] == [secreto]
    totp = pyotp.parse_uri(leido.texto)
    assert totp.issuer == "Servicios" and totp.name == "ana@empresa.test" and totp.digits == 6 and totp.interval == 30
    respuesta = ana.post("/api/perfil/doble-factor/activar", json={"codigo": totp.at(reloj.ahora)})
    assert respuesta.status_code == 200, respuesta.text


def test_uri_con_espacios_usa_por_ciento_20(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.app import acceso

    monkeypatch.setattr(acceso, "EMISOR_TOTP", "Mis Servicios")
    uri = acceso.uri_totp("JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", "ana perez")
    assert uri.startswith("otpauth://totp/Mis%20Servicios:ana%20perez?") and "issuer=Mis%20Servicios" in uri and "+" not in uri
    assert leer_png(base64.b64decode(acceso.qr_png(uri).split(",", 1)[1])).texto == uri


def test_cuentas_activadas_con_el_nombre_anterior_siguen_entrando(reloj: Reloj, monkeypatch: pytest.MonkeyPatch) -> None:
    """La etiqueta del QR no se guarda: quien lo activó cuando se llamaba «Nexora» sigue entrando con su código."""
    from backend.app import acceso

    ana, _ = login()
    monkeypatch.setattr(acceso, "EMISOR_TOTP", "Nexora")
    secreto, _codigos = activar(ana, reloj)
    monkeypatch.undo()
    reloj.ahora += timedelta(seconds=30)
    cliente, estado = login()
    assert estado["estado_sesion"] == "falta_codigo"
    assert cliente.post("/api/acceso/login/codigo", json={"codigo": pyotp.TOTP(secreto).at(reloj.ahora)}).status_code == 200
