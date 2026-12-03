"""Fase 2: permisos por pestaña y usuario.

- Catálogo único (src/compartido/pestanas.json) y tabla PERMISOS coherentes: cada endpoint declara sus pestañas.
- 403 por endpoint: un operador con una sola pestaña solo entra a los endpoints de esa pestaña.
- El admin entra a todo y no se le asignan pestañas; Usuarios y Configuración > Acceso no se asignan a operadores.
- Migración: 0005 (base de datos) y la primera lectura en modo json dan a los operadores que ya existen las pestañas
  que hoy ven por su rol.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from backend.app import main
from backend.app import pestanas as catalogo
from backend.app.acceso import ConfigAcceso, ServicioAcceso
from backend.app.acceso_http import PERMISOS, permitido
from backend.app.db import Base, TABLA_VERSIONES, crear_motor, fabrica_sesiones, tabla
from backend.app.repos.db import PestanasDb, UsuariosDb
from backend.app.repos.usuarios import PestanasJson, SesionesJson, UsuariosJson

RAIZ = Path(__file__).resolve().parents[2]
CONTRASENA = "clave-de-prueba-123"


def _ruta_concreta(plantilla: str) -> str:
    return re.sub(r"\{[^}]+\}", "x1", plantilla)


# --- Catálogo y tabla de permisos ------------------------------------------------------------------

def test_catalogo_compartido() -> None:
    assert catalogo.IDS == ("correos", "extraccion", "captura", "envios", "correo.cuenta", "config.savedata", "config.tipos-documento",
                            "config.automatizacion", "config.ia", "config.acceso", "usuarios", "conectores")
    # Correos → Correo (la cuenta de correo) solo la ven los administradores.
    assert catalogo.SOLO_ADMIN == {"usuarios", "config.acceso", "config.ia", "correo.cuenta", "conectores"}
    assert catalogo.PREDETERMINADAS == ("correos", "extraccion", "captura", "envios")
    for pestana in catalogo.CATALOGO:
        assert pestana["etiqueta"] and pestana["grupo"] in {"Operación", "Correos", "Configuración", "Sistema"} and pestana["ruta"].startswith("/")


def test_cada_endpoint_declara_pestanas_del_catalogo_y_cada_pestana_se_usa() -> None:
    usadas: set[str] = set()
    for (metodo, ruta), permiso in PERMISOS.items():
        if isinstance(permiso, tuple):
            assert permiso, (metodo, ruta)
            assert set(permiso) <= set(catalogo.IDS), (metodo, ruta, permiso)
            usadas |= set(permiso)
        else:
            # "admin": solo administradores sin pestaña propia (catálogo de tipos de siniestro).
            assert permiso in {"publico", "parcial", "sesion", "admin"}, (metodo, ruta, permiso)
    assert usadas == set(catalogo.IDS)


def test_permitido() -> None:
    assert permitido(("correos",), "admin", [])
    assert permitido("sesion", "operador", [])
    assert permitido(("correos", "envios"), "operador", ["envios"])
    assert not permitido(("correos",), "operador", ["envios"])
    assert not permitido("admin", "operador", list(catalogo.IDS))


def test_normalizar_rechaza_desconocidas_y_solo_admin() -> None:
    assert catalogo.normalizar(["envios", "correos", "envios"]) == ["correos", "envios"]
    for invalidas in (["no-existe"], ["usuarios"], ["config.acceso", "correos"]):
        with pytest.raises(catalogo.PestanaInvalida):
            catalogo.normalizar(invalidas)


# --- HTTP ------------------------------------------------------------------------------------------

def _entrar(usuario: str) -> TestClient:
    cliente = TestClient(main.app)
    assert cliente.post("/api/acceso/login", json={"correo": f"{usuario}@empresa.test", "contrasena": CONTRASENA}).status_code == 200
    return cliente


@pytest.fixture
def ids() -> dict[str, str]:
    sistema = TestClient(main.app)
    admin = sistema.post("/api/usuarios", json={"usuario": "admin", "correo": "admin@empresa.test", "nombre": "Admin", "rol": "admin", "contrasena": CONTRASENA}).json()["usuario"]
    ana = sistema.post("/api/usuarios", json={"usuario": "ana", "correo": "ana@empresa.test", "nombre": "Ana", "rol": "operador", "contrasena": CONTRASENA}).json()["usuario"]
    assert sistema.put("/api/acceso/config", json={"habilitado": True}).status_code == 200
    return {"admin": admin["id"], "ana": ana["id"]}


@pytest.fixture
def admin(ids: dict[str, str]) -> TestClient:
    return _entrar("admin")


def test_un_operador_nuevo_recibe_las_predeterminadas_y_el_estado_las_dice(admin: TestClient, ids: dict[str, str]) -> None:
    ana = _entrar("ana")
    assert ana.get("/api/acceso/estado").json()["pestanas"] == list(catalogo.PREDETERMINADAS)
    assert admin.get("/api/acceso/estado").json()["pestanas"] == list(catalogo.IDS)
    usuarios = {u["usuario"]: u for u in admin.get("/api/usuarios").json()["usuarios"]}
    assert usuarios["ana"]["pestanas"] == list(catalogo.PREDETERMINADAS)
    assert usuarios["admin"]["pestanas"] == list(catalogo.IDS)
    # Con pestañas indicadas al crearlo.
    luis = admin.post("/api/usuarios", json={"usuario": "luis", "correo": "luis@empresa.test", "nombre": "Luis", "rol": "operador", "contrasena": CONTRASENA, "pestanas": ["envios", "config.savedata"]})
    assert luis.status_code == 200 and luis.json()["usuario"]["pestanas"] == ["envios", "config.savedata"]


@pytest.mark.parametrize("pestana", catalogo.ASIGNABLES)
def test_403_por_endpoint_segun_la_pestana(admin: TestClient, ids: dict[str, str], pestana: str) -> None:
    assert admin.put(f"/api/usuarios/{ids['ana']}", json={"pestanas": [pestana]}).status_code == 200
    ana = _entrar("ana")
    for (metodo, ruta), permiso in sorted(PERMISOS.items()):
        if not isinstance(permiso, tuple):
            continue
        respuesta = ana.request(metodo, _ruta_concreta(ruta), json={})
        sin_permiso = respuesta.status_code == 403 and (respuesta.json().get("detail") or {}).get("code") == "sin_permiso"
        assert sin_permiso is (pestana not in permiso), (pestana, metodo, ruta, respuesta.status_code)


def test_el_admin_entra_a_todo(admin: TestClient) -> None:
    for (metodo, ruta), permiso in sorted(PERMISOS.items()):
        if not isinstance(permiso, tuple):
            continue
        respuesta = admin.request(metodo, _ruta_concreta(ruta), json={})
        assert not (respuesta.status_code == 403 and (respuesta.json().get("detail") or {}).get("code") == "sin_permiso"), (metodo, ruta)


def test_sin_pestanas_solo_lo_comun(admin: TestClient, ids: dict[str, str]) -> None:
    assert admin.put(f"/api/usuarios/{ids['ana']}", json={"pestanas": []}).json()["usuario"]["pestanas"] == []
    ana = _entrar("ana")
    assert ana.get("/api/acceso/estado").json()["pestanas"] == []
    assert ana.get("/api/perfil").status_code == 200
    assert ana.get("/api/envios").status_code == 403


def test_usuarios_y_acceso_no_se_asignan_a_operadores(admin: TestClient, ids: dict[str, str]) -> None:
    for pestanas in (["usuarios"], ["config.acceso"], ["correos", "no-existe"]):
        respuesta = admin.put(f"/api/usuarios/{ids['ana']}", json={"pestanas": pestanas})
        assert respuesta.status_code == 422 and respuesta.json()["detail"]["code"] == "pestana_invalida", pestanas
    assert admin.post("/api/usuarios", json={"usuario": "luis", "correo": "luis@empresa.test", "nombre": "Luis", "rol": "operador", "contrasena": CONTRASENA,
                                             "pestanas": ["usuarios"]}).status_code == 422


def test_al_admin_no_se_le_asignan_pestanas_ni_se_quita_usuarios(admin: TestClient, ids: dict[str, str]) -> None:
    respuesta = admin.put(f"/api/usuarios/{ids['admin']}", json={"pestanas": ["correos"]})
    assert respuesta.status_code == 422 and respuesta.json()["detail"]["code"] == "pestana_invalida"
    otro = admin.post("/api/usuarios", json={"usuario": "otro", "correo": "otro@empresa.test", "nombre": "Otro", "rol": "admin", "contrasena": CONTRASENA}).json()["usuario"]
    respuesta = admin.put(f"/api/usuarios/{ids['admin']}", json={"rol": "operador"})
    assert respuesta.status_code == 409 and respuesta.json()["detail"]["code"] == "superadmin_protegido"  # el primer admin es el SuperAdmin
    assert admin.get("/api/usuarios").status_code == 200
    assert otro["pestanas"] == list(catalogo.IDS)


def test_el_cambio_de_pestanas_vale_desde_la_siguiente_peticion_y_queda_en_la_bitacora(admin: TestClient, ids: dict[str, str]) -> None:
    ana = _entrar("ana")
    assert ana.get("/api/envios").status_code != 403
    assert admin.put(f"/api/usuarios/{ids['ana']}", json={"pestanas": ["correos"]}).status_code == 200
    assert ana.get("/api/envios").status_code == 403
    eventos = main.recepcion.eventos.listar(None, etapa="login", limite=100)
    assert any(e["codigo"] == "usuario_pestanas" and "correos" in e["mensaje"] for e in eventos)


def test_catalogo_por_http(admin: TestClient) -> None:
    assert [p["id"] for p in admin.get("/api/acceso/pestanas").json()["pestanas"]] == list(catalogo.IDS)


# --- Migración en modo json ------------------------------------------------------------------------

def test_modo_json_los_operadores_que_ya_existian_conservan_su_acceso(tmp_path: Path) -> None:
    usuarios = UsuariosJson(tmp_path / "usuarios.json")
    viejo = usuarios.crear({"usuario": "ana", "nombre": "Ana", "rol": "operador", "activo": True, "hash_contrasena": "x"})
    jefe = usuarios.crear({"usuario": "jefe", "nombre": "Jefe", "rol": "admin", "activo": True, "hash_contrasena": "x"})
    repo = PestanasJson(tmp_path / "pestanas.json")
    assert not repo.inicializado()
    servicio = ServicioAcceso(usuarios, SesionesJson(tmp_path / "sesiones.json"), ConfigAcceso(tmp_path / "config.json"), registrar_evento=lambda *a, **k: None,
                              pestanas=repo)
    assert servicio.pestanas_de(viejo) == list(catalogo.PREDETERMINADAS)
    assert servicio.pestanas_de(jefe) == list(catalogo.IDS)
    guardado = json.loads((tmp_path / "pestanas.json").read_text(encoding="utf-8"))
    assert guardado["usuarios"] == {str(viejo["id"]): list(catalogo.PREDETERMINADAS)}


# --- Base de datos: repositorio y migración 0005 ----------------------------------------------------

def test_repositorio_en_base_de_datos() -> None:
    motor = crear_motor("sqlite://")
    try:
        Base.metadata.create_all(motor)
        sesiones = fabrica_sesiones(motor)
        usuario = UsuariosDb(sesiones).crear({"usuario": "ana", "nombre": "Ana", "rol": "operador", "activo": True, "hash_contrasena": "x"})
        repo = PestanasDb(sesiones)
        assert repo.de(usuario["id"]) == []
        repo.fijar(usuario["id"], ["correos", "envios", "correos"])
        assert repo.de(usuario["id"]) == ["correos", "envios"]
        repo.fijar(usuario["id"], ["imap"])
        assert repo.todas() == {str(usuario["id"]): ["imap"]}
    finally:
        motor.dispose()


def _config(conexion: sa.Connection) -> Config:
    config = Config(str(RAIZ / "backend" / "alembic.ini"), output_buffer=io.StringIO())
    config.attributes["connection"] = conexion
    return config


def test_migracion_0005_da_a_los_operadores_lo_que_hoy_ven() -> None:
    motor = crear_motor("sqlite://")
    try:
        with motor.begin() as conexion:
            command.upgrade(_config(conexion), "0004_prefijo_tablas")
            for usuario, rol in (("sistema", "admin"), ("jefa", "admin"), ("ana", "operador"), ("beto", "operador")):
                conexion.execute(sa.text(f"INSERT INTO {tabla('usuarios')} (usuario, nombre, hash_contrasena, rol) VALUES (:u, :u, 'x', :r)"), {"u": usuario, "r": rol})
            command.upgrade(_config(conexion), "0005_usuario_pestanas")
        with motor.connect() as conexion:
            filas = conexion.execute(sa.text(f"SELECT u.usuario, p.pestana FROM {tabla('usuario_pestanas')} p JOIN {tabla('usuarios')} u ON u.id = p.usuario_id "
                                             "ORDER BY u.usuario, p.id")).all()
            assert [tuple(f) for f in filas] == [(u, p) for u in ("ana", "beto") for p in ("correos", "extraccion", "captura", "envios")]
            assert conexion.execute(sa.text(f"SELECT version_num FROM {TABLA_VERSIONES}")).scalar() == "0005_usuario_pestanas"
        with motor.begin() as conexion:
            command.downgrade(_config(conexion), "0004_prefijo_tablas")
            assert tabla("usuario_pestanas") not in sa.inspect(conexion).get_table_names()
    finally:
        motor.dispose()
