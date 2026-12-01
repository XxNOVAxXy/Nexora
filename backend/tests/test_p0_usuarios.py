"""P-0 Usuarios: login con correo, SuperAdmin, baja (estatus Inactivo) y eliminación lógica.

HTTP sobre el almacén JSON temporal (conftest) y, para la base, SQLite en memoria. Nada real.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from backend.app import main
from backend.app.acceso import ServicioAcceso
from backend.app.db import Base, TABLA_VERSIONES, crear_motor, fabrica_sesiones, tabla
from backend.app.repos.db import UsuariosDb
from backend.app.repos.usuarios import UsuarioDuplicado

RAIZ = Path(__file__).resolve().parents[2]
CONTRASENA = "clave-de-prueba-123"


def entrar(correo: str, contrasena: str = CONTRASENA) -> TestClient:
    cliente = TestClient(main.app)
    respuesta = cliente.post("/api/acceso/login", json={"correo": correo, "contrasena": contrasena})
    assert respuesta.status_code == 200, respuesta.text
    return cliente


def login(correo: str, contrasena: str = CONTRASENA, campo: str = "correo") -> int:
    return TestClient(main.app).post("/api/acceso/login", json={campo: correo, "contrasena": contrasena}).status_code


def alta(cliente: TestClient, correo: str, rol: str = "operador", **extra) -> dict:
    respuesta = cliente.post("/api/usuarios", json={"correo": correo, "nombre": extra.pop("nombre", "Persona"), "rol": rol, "contrasena": CONTRASENA, **extra})
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.json()["usuario"]


@pytest.fixture
def super_admin() -> TestClient:
    """Login encendido: el primer administrador (SuperAdmin), creado como al habilitar el login."""
    sistema = TestClient(main.app)
    primero = alta(sistema, "dueno@empresa.test", "admin", nombre="Dueño")
    assert primero["superadmin"] is True and primero["usuario"] == "dueno"
    assert sistema.put("/api/acceso/config", json={"habilitado": True}).status_code == 200
    return entrar("dueno@empresa.test")


def eventos(codigo: str) -> list[dict]:
    return [e for e in main.recepcion.eventos.listar(None, etapa="login", limite=500) if e["codigo"] == codigo]


# --- Alta: correo obligatorio, único y validado ------------------------------------------------------

def test_alta_con_correo_normalizado_y_usuario_armado_del_correo(super_admin: TestClient) -> None:
    ana = alta(super_admin, "  Ana.Lopez@Empresa.TEST ", nombre=" Ana   López ")
    assert (ana["correo"], ana["usuario"], ana["nombre"], ana["rol"], ana["activo"]) == ("ana.lopez@empresa.test", "ana.lopez", "Ana López", "operador", True)
    # Otro con la misma parte antes de la @: nombre de usuario distinto.
    assert alta(super_admin, "ana.lopez@otra.test")["usuario"] == "ana.lopez2"
    assert entrar("ANA.LOPEZ@empresa.test ").get("/api/perfil").json()["usuario"]["correo"] == "ana.lopez@empresa.test"


@pytest.mark.parametrize("correo", ["", "   ", "sin-arroba", "a@b", "a@.test", "dos@@empresa.test", "x" * 190 + "@empresa.test"])
def test_correo_invalido_o_faltante(super_admin: TestClient, correo: str) -> None:
    respuesta = super_admin.post("/api/usuarios", json={"correo": correo, "nombre": "X", "rol": "operador", "contrasena": CONTRASENA})
    assert respuesta.status_code == 422
    assert all("input" not in error for error in respuesta.json()["detail"]), "los 422 de usuarios no repiten lo enviado (lleva la contraseña)"


def test_correo_repetido_sin_distinguir_mayusculas_ni_espacios(super_admin: TestClient) -> None:
    alta(super_admin, "luis@empresa.test")
    respuesta = super_admin.post("/api/usuarios", json={"correo": " LUIS@Empresa.Test", "nombre": "Otro", "rol": "operador", "contrasena": CONTRASENA})
    assert respuesta.status_code == 409
    assert respuesta.json()["detail"] == {"code": "correo_duplicado", "message": "Ya existe un usuario con ese correo."}
    # Al editar, tampoco se puede tomar el correo de otro.
    otro = alta(super_admin, "otro@empresa.test")
    respuesta = super_admin.put(f"/api/usuarios/{otro['id']}", json={"correo": "Luis@empresa.test"})
    assert respuesta.status_code == 409 and respuesta.json()["detail"]["code"] == "correo_duplicado"
    # Y no se puede dejar sin correo.
    assert super_admin.put(f"/api/usuarios/{otro['id']}", json={"correo": ""}).status_code == 422


def test_contrasena_minimo_8_y_distinta_del_correo(super_admin: TestClient) -> None:
    for contrasena in ("corta", "pepe@empresa.test"):
        respuesta = super_admin.post("/api/usuarios", json={"correo": "pepe@empresa.test", "nombre": "Pepe", "rol": "operador", "contrasena": contrasena})
        assert respuesta.status_code == 422


def test_alta_con_estatus_inactivo_no_puede_entrar(super_admin: TestClient) -> None:
    inactivo = alta(super_admin, "baja@empresa.test", activo=False)
    assert inactivo["activo"] is False
    assert login("baja@empresa.test") == 401


# --- Login con correo --------------------------------------------------------------------------------

def test_login_con_correo_y_mensaje_generico(super_admin: TestClient) -> None:
    alta(super_admin, "eva@empresa.test")
    assert login(" EVA@empresa.test ") == 200
    # Con correo, ya no se entra con el nombre de usuario.
    assert login("eva", campo="usuario") == 401
    respuesta = TestClient(main.app).post("/api/acceso/login", json={"correo": "eva@empresa.test", "contrasena": "equivocada"})
    assert respuesta.json()["detail"]["message"] == "Correo o contraseña incorrectos."
    assert TestClient(main.app).post("/api/acceso/login", json={"correo": "nadie@empresa.test", "contrasena": CONTRASENA}).json()["detail"]["message"] == "Correo o contraseña incorrectos."


def test_usuario_antiguo_sin_correo_entra_con_su_usuario_hasta_que_se_le_capture(super_admin: TestClient, _acceso_temporal: ServicioAcceso) -> None:
    # Así quedan los usuarios de antes de P-0 sin correo (la migración 0007 no inventa correos).
    viejo = _acceso_temporal.usuarios.crear({"usuario": "pedro", "nombre": "Pedro", "correo": None, "rol": "operador", "activo": True,
                                             "hash_contrasena": _acceso_temporal.usuarios.por_correo("dueno@empresa.test")["hash_contrasena"]})
    assert login("pedro", campo="usuario") == 200
    assert login("pedro") == 200  # el formulario nuevo manda "correo"; sin @ se busca por usuario
    listado = {u["usuario"]: u for u in super_admin.get("/api/usuarios").json()["usuarios"]}
    assert listado["pedro"]["correo"] is None
    assert super_admin.put(f"/api/usuarios/{viejo['id']}", json={"correo": "Pedro@Empresa.test"}).status_code == 200
    assert login("pedro", campo="usuario") == 401
    assert login("pedro@empresa.test") == 200


# --- SuperAdmin ------------------------------------------------------------------------------------

def test_solo_el_superadmin_crea_edita_o_elimina_administradores(super_admin: TestClient) -> None:
    jefa = alta(super_admin, "jefa@empresa.test", "admin")
    assert jefa["superadmin"] is False
    operador = alta(super_admin, "op@empresa.test")
    jefa_sesion = entrar("jefa@empresa.test")
    # Un administrador que no es el SuperAdmin administra operadores...
    assert jefa_sesion.put(f"/api/usuarios/{operador['id']}", json={"nombre": "Operador Uno"}).status_code == 200
    assert jefa_sesion.post("/api/usuarios", json={"correo": "op2@empresa.test", "nombre": "Op", "rol": "operador", "contrasena": CONTRASENA}).status_code == 200
    # ... pero no administradores (ni crearlos, ni editarlos, ni eliminarlos, ni volver admin a un operador).
    superadmin_id = next(u["id"] for u in super_admin.get("/api/usuarios").json()["usuarios"] if u["superadmin"])
    otra_jefa = alta(super_admin, "jefa2@empresa.test", "admin")
    prohibidas = [
        jefa_sesion.post("/api/usuarios", json={"correo": "otroadmin@empresa.test", "nombre": "X", "rol": "admin", "contrasena": CONTRASENA}),
        jefa_sesion.put(f"/api/usuarios/{otra_jefa['id']}", json={"nombre": "Otra"}),
        jefa_sesion.put(f"/api/usuarios/{operador['id']}", json={"rol": "admin"}),
        jefa_sesion.delete(f"/api/usuarios/{otra_jefa['id']}"),
        jefa_sesion.put(f"/api/usuarios/{superadmin_id}", json={"nombre": "X"}),
        jefa_sesion.post(f"/api/usuarios/{otra_jefa['id']}/contrasena", json={"contrasena": "otra-clave-999"}),
    ]
    for respuesta in prohibidas:
        assert respuesta.status_code == 403, respuesta.text
        assert respuesta.json()["detail"] == {"code": "solo_superadmin", "message": "Solo el SuperAdmin puede crear, editar o eliminar administradores."}
    # El SuperAdmin sí.
    assert super_admin.put(f"/api/usuarios/{jefa['id']}", json={"nombre": "Jefa"}).status_code == 200
    assert super_admin.put(f"/api/usuarios/{jefa['id']}", json={"activo": False}).status_code == 200


def test_el_superadmin_esta_protegido_y_se_marca_en_el_tablero(super_admin: TestClient) -> None:
    usuarios = super_admin.get("/api/usuarios").json()["usuarios"]
    assert [(u["correo"], u["rol"], u["superadmin"]) for u in usuarios] == [("dueno@empresa.test", "admin", True)]
    propio = usuarios[0]["id"]
    for cambio, mensaje in (({"rol": "operador"}, "Al SuperAdmin no se le puede cambiar el rol."), ({"activo": False}, "Al SuperAdmin no se le puede dar de baja.")):
        respuesta = super_admin.put(f"/api/usuarios/{propio}", json=cambio)
        assert respuesta.status_code == 409 and respuesta.json()["detail"]["message"] == mensaje
    respuesta = super_admin.delete(f"/api/usuarios/{propio}")
    assert respuesta.status_code == 409 and respuesta.json()["detail"]["message"] == "El SuperAdmin no se puede eliminar."
    estado = super_admin.get("/api/acceso/estado").json()
    assert estado["usuario"]["superadmin"] is True


def test_con_el_login_apagado_sistema_puede_lo_del_superadmin() -> None:
    sistema = TestClient(main.app)
    alta(sistema, "uno@empresa.test", "admin")
    segundo = alta(sistema, "dos@empresa.test", "admin")
    assert segundo["superadmin"] is False
    assert sistema.get("/api/acceso/estado").json()["usuario"]["superadmin"] is True


# --- Baja (estatus Inactivo) y reactivación --------------------------------------------------------

def test_baja_cierra_sesiones_y_reactivar_deja_entrar(super_admin: TestClient) -> None:
    luis = alta(super_admin, "luis@empresa.test")
    sesion = entrar("luis@empresa.test")
    assert super_admin.put(f"/api/usuarios/{luis['id']}", json={"activo": False}).json()["usuario"]["activo"] is False
    assert sesion.get("/api/perfil").status_code == 401
    assert login("luis@empresa.test") == 401
    assert super_admin.put(f"/api/usuarios/{luis['id']}", json={"activo": True}).json()["usuario"]["activo"] is True
    assert login("luis@empresa.test") == 200
    assert eventos("usuario_desactivado") and eventos("usuario_reactivado")


def test_editar_con_contrasena_vacia_no_la_cambia_y_con_contrasena_si(super_admin: TestClient) -> None:
    luis = alta(super_admin, "luis@empresa.test")
    sesion = entrar("luis@empresa.test")
    assert super_admin.put(f"/api/usuarios/{luis['id']}", json={"nombre": "Luis P", "contrasena": ""}).status_code == 200
    assert sesion.get("/api/perfil").status_code == 200 and login("luis@empresa.test") == 200
    assert super_admin.put(f"/api/usuarios/{luis['id']}", json={"contrasena": "corta"}).status_code == 422
    assert super_admin.put(f"/api/usuarios/{luis['id']}", json={"contrasena": "nueva-clave-456"}).status_code == 200
    assert sesion.get("/api/perfil").status_code == 401  # contraseña nueva: se cierran sus sesiones
    assert login("luis@empresa.test") == 401 and login("luis@empresa.test", "nueva-clave-456") == 200


# --- Eliminar (borrado lógico) ----------------------------------------------------------------------

def test_eliminar_quita_del_tablero_cierra_sesiones_libera_el_correo_y_conserva_la_bitacora(super_admin: TestClient, _acceso_temporal: ServicioAcceso) -> None:
    luis = alta(super_admin, "luis@empresa.test", nombre="Luis")
    sesion = entrar("luis@empresa.test")
    main.repositorios.propietarios.asignar("buzon@empresa.test", luis["id"])
    # Activo no se puede eliminar: primero se desactiva.
    activo = super_admin.delete(f"/api/usuarios/{luis['id']}")
    assert activo.status_code == 409 and activo.json()["detail"] == {"code": "usuario_activo", "message": "Solo se puede eliminar un usuario inactivo: desactívalo primero."}
    assert sesion.get("/api/perfil").status_code == 200
    assert super_admin.put(f"/api/usuarios/{luis['id']}", json={"activo": False}).status_code == 200
    respuesta = super_admin.delete(f"/api/usuarios/{luis['id']}")
    assert respuesta.status_code == 200
    assert sesion.get("/api/perfil").status_code == 401
    assert login("luis@empresa.test") == 401
    assert "luis@empresa.test" not in {u["correo"] for u in super_admin.get("/api/usuarios").json()["usuarios"]}
    assert super_admin.put(f"/api/usuarios/{luis['id']}", json={"nombre": "x"}).status_code == 404
    assert super_admin.delete(f"/api/usuarios/{luis['id']}").status_code == 404
    # El renglón se queda (la bitácora sigue diciendo quién fue) y sus cuentas quedan sin asignar.
    guardado = _acceso_temporal.usuarios.obtener(luis["id"])
    assert guardado["eliminado_en"] and guardado["nombre"] == "Luis" and guardado["correo"] is None and guardado["activo"] is False
    assert main.repositorios.propietarios.propietario("buzon@empresa.test") is None
    eliminado = eventos("usuario_eliminado")
    assert eliminado and eliminado[0]["detalle"]["afectado"] == "luis" and eliminado[0]["detalle"]["correo"] == "luis@empresa.test"
    # El correo se puede volver a usar.
    nuevo = alta(super_admin, "luis@empresa.test", nombre="Luis Nuevo")
    assert nuevo["id"] != luis["id"] and nuevo["usuario"] == "luis2"
    assert login("luis@empresa.test") == 200


def test_nadie_se_elimina_a_si_mismo(super_admin: TestClient) -> None:
    alta(super_admin, "jefa@empresa.test", "admin")
    jefa = entrar("jefa@empresa.test")
    yo = jefa.get("/api/perfil").json()["usuario"]["id"]
    assert jefa.delete(f"/api/usuarios/{yo}").json()["detail"]["code"] == "propio_usuario"


def test_operador_no_administra_usuarios(super_admin: TestClient) -> None:
    luis = alta(super_admin, "luis@empresa.test")
    alta(super_admin, "eva@empresa.test")
    eva = entrar("eva@empresa.test")
    assert eva.delete(f"/api/usuarios/{luis['id']}").status_code == 403
    assert eva.post("/api/usuarios", json={"correo": "z@empresa.test", "nombre": "Z", "rol": "operador", "contrasena": CONTRASENA}).status_code == 403


# --- Tablero paginado ------------------------------------------------------------------------------

def test_tablero_paginado_con_total_y_busqueda_en_correo_y_nombre(super_admin: TestClient) -> None:
    for numero in range(1, 13):
        alta(super_admin, f"persona{numero:02d}@empresa.test", nombre=f"Persona {numero:02d}")
    alta(super_admin, "zeta@otra.test", nombre="Ana 50% Zeta")
    primera = super_admin.get("/api/usuarios").json()
    assert (primera["total"], primera["pagina"], primera["por_pagina"], len(primera["usuarios"])) == (14, 1, 10, 10)
    assert primera["usuarios"][0]["superadmin"] is True  # ordenados por alta: el SuperAdmin primero
    segunda = super_admin.get("/api/usuarios", params={"pagina": 2}).json()
    assert [u["correo"] for u in segunda["usuarios"]] == ["persona10@empresa.test", "persona11@empresa.test", "persona12@empresa.test", "zeta@otra.test"]
    assert super_admin.get("/api/usuarios", params={"pagina": 3}).json()["usuarios"] == []
    por_correo = super_admin.get("/api/usuarios", params={"buscar": "OTRA.test"}).json()
    assert (por_correo["total"], [u["correo"] for u in por_correo["usuarios"]]) == (1, ["zeta@otra.test"])
    por_nombre = super_admin.get("/api/usuarios", params={"buscar": "persona 1", "por_pagina": 2}).json()
    assert (por_nombre["total"], len(por_nombre["usuarios"])) == (3, 2)  # 10, 11 y 12
    assert super_admin.get("/api/usuarios", params={"buscar": "50%"}).json()["total"] == 1  # % se toma literal
    assert super_admin.get("/api/usuarios", params={"por_pagina": 0}).status_code == 422
    # La lista para asignar cuentas trae a todos, sin paginar.
    assert len(super_admin.get("/api/usuarios/cuentas").json()["usuarios"]) == 14


def test_paginado_en_la_base_con_like() -> None:
    motor = crear_motor("sqlite://")
    Base.metadata.create_all(motor)
    usuarios = UsuariosDb(fabrica_sesiones(motor))
    for numero, nombre in enumerate(["Ana López", "Beto 100%", "Carla_X", "ana banana"], start=1):
        usuarios.crear({"usuario": f"u{numero}", "nombre": nombre, "correo": f"u{numero}@empresa.test", "hash_contrasena": "x"})
    usuarios.crear({"usuario": "borrado", "nombre": "Ana Borrada", "correo": None, "hash_contrasena": "x", "eliminado_en": "2026-11-30T10:00:00+00:00"})
    filas, total = usuarios.buscar("ANA", 0, 10)
    assert (total, [f["nombre"] for f in filas]) == (2, ["Ana López", "ana banana"])
    assert usuarios.buscar("", 1, 2)[1] == 4 and [f["usuario"] for f in usuarios.buscar("", 1, 2)[0]] == ["u2", "u3"]
    assert usuarios.buscar("%", 0, 10)[1] == 1 and usuarios.buscar("_", 0, 10)[1] == 1  # comodines literales
    assert usuarios.buscar("u3@", 0, 10)[1] == 1
    motor.dispose()


# --- Bitácora --------------------------------------------------------------------------------------

def test_bitacora_de_usuarios_dice_quien_y_nunca_guarda_contrasenas(super_admin: TestClient, _acceso_temporal: ServicioAcceso) -> None:
    claves = [CONTRASENA, "clave-editada-456", "clave-perfil-789"]
    luis = alta(super_admin, "luis@empresa.test", nombre="Luis")
    super_admin.put(f"/api/usuarios/{luis['id']}", json={"nombre": "Luis P", "contrasena": claves[1]})
    super_admin.put(f"/api/usuarios/{luis['id']}", json={"activo": False})
    super_admin.put(f"/api/usuarios/{luis['id']}", json={"activo": True})
    super_admin.post("/api/perfil/contrasena", json={"actual": CONTRASENA, "nueva": claves[2]})
    hashes = [u["hash_contrasena"] for u in _acceso_temporal.usuarios.listar()]
    super_admin.put(f"/api/usuarios/{luis['id']}", json={"activo": False})
    super_admin.delete(f"/api/usuarios/{luis['id']}")
    registrados = main.recepcion.eventos.listar(None, etapa="login", limite=500)
    for codigo in ("usuario_creado", "usuario_editado", "usuario_desactivado", "usuario_reactivado", "usuario_eliminado", "contrasena_restablecida"):
        hechos = [e for e in registrados if e["codigo"] == codigo and (e.get("detalle") or {}).get("afectado") == "luis"]
        assert hechos and all(e["detalle"]["usuario"] == "dueno" for e in hechos), codigo
    # Ni en claro ni su hash, en ningún evento ni en los archivos de la bitácora.
    texto = repr(registrados) + "".join(p.read_text(encoding="utf-8") for p in main.recepcion.eventos.raiz.rglob("*") if p.is_file())
    for secreto in [*claves, *hashes]:
        assert secreto not in texto
    assert "contrasena" not in {clave for e in registrados for clave in (e.get("detalle") or {})}


def test_comentario_de_pestana_igual_en_modelo_0005_e_instalacion() -> None:
    # Una base nueva (instalacion_completa.sql) y una migrada (0005) deben quedar iguales al modelo (alembic check limpio).
    esperado = "Id de la pestaña del catálogo (src/compartido/pestanas.json): correos, extraccion, captura, envios, config.*, imap"
    assert Base.metadata.tables[tabla("usuario_pestanas")].columns["pestana"].comment == esperado
    for ruta in (RAIZ / "backend" / "migraciones" / "versions" / "20261127_0005_usuario_pestanas.py", RAIZ / "docs" / "db" / "instalacion_completa.sql",
                 RAIZ / "docs" / "db" / "actualizaciones" / "0005_usuario_pestanas.sql"):
        assert esperado in ruta.read_text(encoding="utf-8"), ruta.name


# --- Mi perfil -------------------------------------------------------------------------------------

def test_mi_perfil_exige_correo_unico(super_admin: TestClient) -> None:
    alta(super_admin, "eva@empresa.test")
    assert super_admin.put("/api/perfil", json={"nombre": "Dueño", "correo": ""}).status_code == 422
    respuesta = super_admin.put("/api/perfil", json={"nombre": "Dueño", "correo": "EVA@empresa.test"})
    assert respuesta.status_code == 409 and respuesta.json()["detail"]["code"] == "correo_duplicado"


# --- Script de emergencia --------------------------------------------------------------------------

def _script():
    ruta = RAIZ / "scripts" / "acceso_emergencia.py"
    especificacion = importlib.util.spec_from_file_location("acceso_emergencia", ruta)
    assert especificacion and especificacion.loader
    modulo = importlib.util.module_from_spec(especificacion)
    especificacion.loader.exec_module(modulo)
    return modulo


def test_script_crea_el_superadmin_y_restablece_por_correo(_acceso_temporal: ServicioAcceso) -> None:
    script = _script()
    repos = SimpleNamespace(usuarios=_acceso_temporal.usuarios, sesiones=_acceso_temporal.sesiones, eventos=main.recepcion.eventos)
    claves = iter(["clave-super-123", "clave-super-123"])
    assert script.main(["superadmin", "Root@Empresa.test", "--nombre", "Raíz"], leer_contrasena=lambda _p: next(claves), repositorios=repos,
                       config=_acceso_temporal.config) == 0
    creado = _acceso_temporal.usuarios.por_correo("root@empresa.test")
    assert (creado["rol"], creado["superadmin"], creado["activo"], creado["nombre"]) == ("admin", True, True, "Raíz")
    # Ya hay SuperAdmin: no crea otro.
    assert script.main(["superadmin", "otro@empresa.test"], leer_contrasena=lambda _p: "x", repositorios=repos, config=_acceso_temporal.config) == 1
    claves = iter(["nueva-clave-456", "nueva-clave-456"])
    assert script.main(["restablecer", "ROOT@empresa.test"], leer_contrasena=lambda _p: next(claves), repositorios=repos, config=_acceso_temporal.config) == 0
    TestClient(main.app).put("/api/acceso/config", json={"habilitado": True})
    assert login("root@empresa.test", "nueva-clave-456") == 200


# --- Base de datos (SQLite en memoria) -------------------------------------------------------------

def _config_alembic(conexion: sa.Connection) -> Config:
    config = Config(str(RAIZ / "backend" / "alembic.ini"))
    config.attributes["connection"] = conexion
    return config


def test_repositorio_db_correo_unico_y_eliminados() -> None:
    motor = crear_motor("sqlite://")
    Base.metadata.create_all(motor)
    usuarios = UsuariosDb(fabrica_sesiones(motor))
    ana = usuarios.crear({"usuario": "ana", "nombre": "Ana", "correo": " Ana@Empresa.test ", "hash_contrasena": "x"})
    assert ana["correo"] == "ana@empresa.test" and ana["superadmin"] is False and ana["eliminado_en"] is None
    assert usuarios.por_correo("ANA@empresa.test")["id"] == ana["id"]
    with pytest.raises(UsuarioDuplicado) as error:
        usuarios.crear({"usuario": "ana2", "nombre": "Ana", "correo": "ana@empresa.test", "hash_contrasena": "x"})
    assert error.value.campo == "correo"
    usuarios.actualizar(ana["id"], {"eliminado_en": "2026-11-30T10:00:00+00:00", "correo": None, "activo": False})
    assert usuarios.por_correo("ana@empresa.test") is None
    assert usuarios.obtener(ana["id"])["eliminado_en"] == "2026-11-30T10:00:00+00:00"
    # Varios sin correo (NULL) sí caben en el índice único; el correo liberado se vuelve a usar.
    usuarios.crear({"usuario": "pedro", "nombre": "Pedro", "correo": None, "hash_contrasena": "x"})
    assert usuarios.crear({"usuario": "ana2", "nombre": "Ana", "correo": "ana@empresa.test", "hash_contrasena": "x"})["correo"] == "ana@empresa.test"
    motor.dispose()


def test_migracion_0007_normaliza_resuelve_repetidos_y_marca_superadmin() -> None:
    motor = crear_motor("sqlite://")
    usuarios = tabla("usuarios")
    with motor.begin() as conexion:
        command.upgrade(_config_alembic(conexion), "0006_indices_mysql56")
        for fila in ((1, "sistema", None, "operador", False), (2, "op", " Op@Empresa.test ", "operador", True), (3, "jefe", "JEFE@empresa.test", "admin", True),
                     (4, "otro", "op@empresa.test", "admin", True), (5, "vacio", "  ", "operador", True)):
            conexion.execute(sa.text(f"INSERT INTO {usuarios} (id, usuario, nombre, correo, rol, activo, hash_contrasena) VALUES (:id, :u, 'N', :c, :r, :a, 'x')"),
                             dict(zip(("id", "u", "c", "r", "a"), fila)))
        command.upgrade(_config_alembic(conexion), "0007_usuarios_correo")
    with motor.connect() as conexion:
        assert conexion.execute(sa.text(f"SELECT version_num FROM {TABLA_VERSIONES}")).scalar() == "0007_usuarios_correo"
        filas = {f.usuario: (f.correo, bool(f.superadmin), f.eliminado_en) for f in conexion.execute(sa.text(f"SELECT usuario, correo, superadmin, eliminado_en FROM {usuarios}"))}
    assert filas == {"sistema": (None, False, None), "op": ("op@empresa.test", False, None), "jefe": ("jefe@empresa.test", True, None),
                     "otro": (None, False, None), "vacio": (None, False, None)}
    with motor.begin() as conexion, pytest.raises(sa.exc.IntegrityError):
        conexion.execute(sa.text(f"UPDATE {usuarios} SET correo = 'op@empresa.test' WHERE usuario = 'jefe'"))
    with motor.begin() as conexion:
        command.downgrade(_config_alembic(conexion), "0006_indices_mysql56")
        columnas = {c["name"] for c in sa.inspect(conexion).get_columns(usuarios)}
    assert not {"superadmin", "eliminado_en"} & columnas
    motor.dispose()


def test_sql_mysql_de_la_0007_sirve_en_5_6() -> None:
    import io

    salida = io.StringIO()
    config = Config(str(RAIZ / "backend" / "alembic.ini"), output_buffer=salida)
    config.attributes["url"] = "mysql+pymysql://"
    command.upgrade(config, "0006_indices_mysql56:0007_usuarios_correo", sql=True)
    sql = salida.getvalue()
    assert "MODIFY `correo` VARCHAR(191) NULL" in sql
    assert "CREATE UNIQUE INDEX nexora_ix_usuarios_correo ON nexora_usuarios (correo)" in sql
    assert "JOIN `nexora_usuarios` AS primero ON primero.correo = repetido.correo AND primero.id < repetido.id" in sql
    assert "SET @nexora_superadmin" in sql
    assert "JSON_" not in sql and "RENAME INDEX" not in sql
