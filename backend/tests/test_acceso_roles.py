"""Login (Fase L2): roles admin y operador en cada endpoint, usuarios, Mi perfil y cuentas de correo por usuario."""

from __future__ import annotations

import re
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.app import main
from backend.app.acceso import MAX_INTENTOS
from backend.app.acceso_http import PERMISOS
from backend.app.pestanas import PREDETERMINADAS

CONTRASENA = "clave-de-prueba-123"
GMAIL = "cuenta@example.com"
IMAP = "polizas@empresa.com"


def entrar(cliente: TestClient, usuario: str, contrasena: str = CONTRASENA) -> TestClient:
    respuesta = cliente.post("/api/acceso/login", json={"correo": f"{usuario}@empresa.test", "contrasena": contrasena})
    assert respuesta.status_code == 200, respuesta.text
    return cliente


@pytest.fixture
def ids() -> dict[str, str]:
    """Login encendido con un admin y una operadora (ana)."""
    sistema = TestClient(main.app)
    admin = sistema.post("/api/usuarios", json={"usuario": "admin", "correo": "admin@empresa.test", "nombre": "Admin", "rol": "admin", "contrasena": CONTRASENA}).json()["usuario"]
    ana = sistema.post("/api/usuarios", json={"usuario": "ana", "correo": "ana@empresa.test", "nombre": "Ana", "rol": "operador", "contrasena": CONTRASENA}).json()["usuario"]
    assert sistema.put("/api/acceso/config", json={"habilitado": True}).status_code == 200
    return {"admin": admin["id"], "ana": ana["id"]}


@pytest.fixture
def admin(ids: dict[str, str]) -> TestClient:
    return entrar(TestClient(main.app), "admin")


@pytest.fixture
def ana(ids: dict[str, str]) -> TestClient:
    return entrar(TestClient(main.app), "ana")


@pytest.fixture
def cuentas():
    """La cuenta de correo configurada (cuenta@example.com) y una histórica (polizas@empresa.com), sin red."""
    with patch.object(main.correo, "profile", return_value={"email": GMAIL}), patch.object(main, "_anteriores", return_value=[IMAP]):
        yield


def _ruta_concreta(plantilla: str) -> str:
    return re.sub(r"\{[^}]+\}", "x1", plantilla)


# --- Cada endpoint revisa el rol -------------------------------------------------------------------

def test_cada_endpoint_fuera_de_sus_pestanas_rechaza_al_operador(ana: TestClient) -> None:
    # Ana tiene las pestañas predeterminadas (Correos, Extracción, Captura manual y Envíos).
    for (metodo, ruta), nivel in sorted(PERMISOS.items()):
        if not (nivel == "admin" or (isinstance(nivel, tuple) and not set(nivel) & set(PREDETERMINADAS))):
            continue
        respuesta = ana.request(metodo, _ruta_concreta(ruta), json={})
        assert respuesta.status_code == 403, (metodo, ruta, respuesta.status_code)
        assert respuesta.json()["detail"]["code"] == "sin_permiso"


def test_sin_sesion_todo_lo_que_no_es_publico_es_401(ids: dict[str, str]) -> None:
    anonimo = TestClient(main.app)
    for (metodo, ruta), nivel in sorted(PERMISOS.items()):
        if nivel == "publico":
            continue
        assert anonimo.request(metodo, _ruta_concreta(ruta), json={}).status_code == 401, (metodo, ruta)


def test_operador_lee_la_configuracion_pero_no_la_cambia(ana: TestClient, admin: TestClient) -> None:
    assert ana.get("/api/acceso/pestanas").status_code == 200
    assert ana.put("/api/conectores/conector-savedata/por-defecto", json={"por_defecto": True}).status_code == 403
    assert ana.get("/api/savedata/config").status_code in {403, 404}
    assert ana.get("/api/acceso/config").status_code == 403
    assert ana.get("/api/usuarios").status_code == 403
    assert ana.get("/api/correo/configuracion").status_code == 403
    assert ana.put("/api/correo/configuracion", json={}).status_code == 403
    assert admin.get("/api/usuarios").status_code == 200
    assert admin.put("/api/conectores/conector-savedata/por-defecto", json={"por_defecto": True}).status_code == 200


# --- Usuarios ----------------------------------------------------------------------------------------

def test_admin_crea_edita_cambia_rol_y_desactiva(admin: TestClient, ids: dict[str, str]) -> None:
    nuevo = admin.post("/api/usuarios", json={"usuario": "luis", "nombre": "Luis", "correo": " LUIS@Empresa.TEST ", "rol": "operador", "contrasena": CONTRASENA})
    assert nuevo.status_code == 200
    luis = nuevo.json()["usuario"]
    assert luis["correo"] == "luis@empresa.test" and "hash_contrasena" not in luis
    sesion_luis = entrar(TestClient(main.app), "luis")
    assert sesion_luis.get("/api/perfil").json()["usuario"]["rol"] == "operador"
    editado = admin.put(f"/api/usuarios/{luis['id']}", json={"nombre": "Luis Pérez", "rol": "admin"}).json()["usuario"]
    assert (editado["nombre"], editado["rol"]) == ("Luis Pérez", "admin")
    # El cambio de rol vale desde la siguiente petición.
    assert sesion_luis.get("/api/usuarios").status_code == 200
    assert admin.put(f"/api/usuarios/{luis['id']}", json={"activo": False}).json()["usuario"]["activo"] is False
    # Desactivado: su sesión se cierra y ya no entra.
    assert sesion_luis.get("/api/perfil").status_code == 401
    assert TestClient(main.app).post("/api/acceso/login", json={"correo": "luis@empresa.test", "contrasena": CONTRASENA}).status_code == 401
    listado = {u["usuario"]: u for u in admin.get("/api/usuarios").json()["usuarios"]}
    assert set(listado) == {"admin", "ana", "luis"} and listado["luis"]["activo"] is False
    codigos = {e["codigo"] for e in main.recepcion.eventos.listar(None, etapa="login", limite=500)}
    assert {"usuario_creado", "usuario_editado", "usuario_desactivado"} <= codigos


def test_al_superadmin_no_se_le_cambia_el_rol_ni_se_da_de_baja_ni_se_elimina(admin: TestClient, ids: dict[str, str]) -> None:
    # El primer administrador es el SuperAdmin (ni él mismo puede quitarse el rol, darse de baja ni eliminarse).
    assert next(u for u in admin.get("/api/usuarios").json()["usuarios"] if u["id"] == ids["admin"])["superadmin"] is True
    for cambio in ({"rol": "operador"}, {"activo": False}):
        respuesta = admin.put(f"/api/usuarios/{ids['admin']}", json=cambio)
        assert respuesta.status_code == 409 and respuesta.json()["detail"]["code"] == "superadmin_protegido"
    respuesta = admin.delete(f"/api/usuarios/{ids['admin']}")
    assert respuesta.status_code == 409 and respuesta.json()["detail"]["code"] == "superadmin_protegido"
    # Sí puede cambiar sus propios datos.
    assert admin.put(f"/api/usuarios/{ids['admin']}", json={"nombre": "Dirección"}).json()["usuario"]["nombre"] == "Dirección"
    otro = admin.post("/api/usuarios", json={"usuario": "otro", "correo": "otro@empresa.test", "nombre": "Otro", "rol": "admin", "contrasena": CONTRASENA}).json()["usuario"]
    assert otro["superadmin"] is False
    # A otro administrador sí se le puede quitar el rol: queda como operador con las pestañas predeterminadas.
    degradado = admin.put(f"/api/usuarios/{otro['id']}", json={"rol": "operador"})
    assert degradado.status_code == 200
    assert degradado.json()["usuario"]["pestanas"] == ["correos", "extraccion", "captura", "envios"]


def test_restablecer_contrasena_desbloquea_y_cierra_sesiones(admin: TestClient, ana: TestClient, ids: dict[str, str]) -> None:
    for _ in range(MAX_INTENTOS):
        TestClient(main.app).post("/api/acceso/login", json={"correo": "ana@empresa.test", "contrasena": "mal-mal-mal"})
    assert ana.get("/api/perfil").status_code == 401  # el bloqueo cierra sus sesiones
    assert admin.post(f"/api/usuarios/{ids['ana']}/contrasena", json={"contrasena": "corta"}).status_code == 422
    assert admin.post(f"/api/usuarios/{ids['ana']}/contrasena", json={"contrasena": "nueva-clave-789"}).status_code == 200
    assert TestClient(main.app).post("/api/acceso/login", json={"correo": "ana@empresa.test", "contrasena": CONTRASENA}).status_code == 401
    entrar(TestClient(main.app), "ana", "nueva-clave-789")
    assert admin.put("/api/usuarios/999", json={"nombre": "x"}).status_code == 404


# --- Mi perfil -----------------------------------------------------------------------------------

def test_mi_perfil_cambia_nombre_correo_y_contrasena(ana: TestClient) -> None:
    assert ana.put("/api/perfil", json={"nombre": " Ana  López ", "correo": " ANA@Empresa.test "}).json()["usuario"]["nombre"] == "Ana López"
    assert ana.put("/api/perfil", json={"nombre": "Ana", "correo": "no-es-correo"}).status_code == 422
    otra_sesion = entrar(TestClient(main.app), "ana")
    malo = ana.post("/api/perfil/contrasena", json={"actual": "equivocada", "nueva": "nueva-clave-789"})
    assert malo.status_code == 422 and malo.json()["detail"]["code"] == "contrasena_actual"
    assert ana.post("/api/perfil/contrasena", json={"actual": CONTRASENA, "nueva": CONTRASENA}).status_code == 422
    assert ana.post("/api/perfil/contrasena", json={"actual": CONTRASENA, "nueva": "nueva-clave-789"}).status_code == 200
    # La sesión actual sigue; las otras se cierran.
    assert ana.get("/api/perfil").status_code == 200
    assert otra_sesion.get("/api/perfil").status_code == 401
    entrar(TestClient(main.app), "ana", "nueva-clave-789")


def test_sin_login_no_hay_perfil() -> None:
    assert TestClient(main.app).get("/api/perfil").status_code == 409


# --- Cuentas de correo por usuario -----------------------------------------------------------------

def test_cada_cuenta_es_de_un_usuario_y_el_operador_solo_ve_las_suyas(admin: TestClient, ana: TestClient, ids: dict[str, str], cuentas: None) -> None:
    main.recepcion.eventos.registrar(GMAIL, etapa="lectura", codigo="ok", mensaje="de gmail")
    main.recepcion.eventos.registrar(IMAP, etapa="lectura", codigo="ok", mensaje="de imap")
    listado = admin.get("/api/usuarios/cuentas").json()["cuentas"]
    assert listado == [{"correo": GMAIL, "proveedor": "imap", "usuario_id": None}, {"correo": IMAP, "proveedor": "historico", "usuario_id": None}]
    # Sin cuentas asignadas, el operador no ve nada; el admin ve todo.
    assert ana.get("/api/eventos").status_code == 403
    assert ana.get("/api/correo/estado").json() == {"connected": False, "configurada": True, "provider": "imap", "email": None, "sinAcceso": True}
    assert ana.get("/api/extracciones").status_code == 403
    assert {e["mensaje"] for e in admin.get("/api/eventos").json()["eventos"]} >= {"de gmail", "de imap"}
    # Se le asigna la histórica.
    asignada = admin.put("/api/usuarios/cuentas", json={"correo": IMAP, "usuario_id": ids["ana"]})
    assert asignada.status_code == 200
    assert {c["correo"]: c["usuario_id"] for c in asignada.json()["cuentas"]}[IMAP] == ids["ana"]
    mensajes = {e["mensaje"] for e in ana.get("/api/eventos").json()["eventos"]}
    assert "de imap" in mensajes and "de gmail" not in mensajes
    assert all(e["etapa"] != "login" for e in ana.get("/api/eventos").json()["eventos"])
    # Un documento de la cuenta configurada (que no es suya): 403.
    assert ana.get("/api/documentos/msg1/1/eventos").status_code == 403
    assert ana.get("/api/correo/mensajes/msg1").status_code == 403
    # Ahora también la configurada.
    admin.put("/api/usuarios/cuentas", json={"correo": GMAIL, "usuario_id": ids["ana"]})
    assert ana.get("/api/correo/estado").json()["connected"] is True
    assert {e["mensaje"] for e in ana.get("/api/eventos").json()["eventos"]} >= {"de gmail", "de imap"}
    # Quitar la asignación.
    admin.put("/api/usuarios/cuentas", json={"correo": GMAIL, "usuario_id": None})
    assert ana.get("/api/correo/estado").json()["connected"] is False
    assert admin.put("/api/usuarios/cuentas", json={"correo": "otra@x.com", "usuario_id": ids["ana"]}).status_code == 404
    assert admin.put("/api/usuarios/cuentas", json={"correo": IMAP, "usuario_id": "999"}).status_code == 404
    assert any(e["codigo"] == "cuenta_asignada" for e in main.recepcion.eventos.listar(None, etapa="login", limite=500))
