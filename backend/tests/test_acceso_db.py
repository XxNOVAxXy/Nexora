"""Login en modo db (SQLite en memoria): usuarios, sesiones, eventos a nombre del usuario y la migración 0003."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet

from backend.app import contexto_usuario
from backend.app.acceso import ConfigAcceso, CredencialesInvalidas, LoginRequest, ServicioAcceso, UsuarioNuevoRequest, hash_token
from backend.app.db import Evento, Sesion, Usuario, crear_motor, fabrica_sesiones
from backend.app.repos.db import USUARIO_SISTEMA, CuentasDb, EventosDb, PropietariosDb, SesionesDb, UsuariosDb
from backend.app.repos.usuarios import UsuarioDuplicado
from backend.app.seguridad import Cifrador

RAIZ = Path(__file__).resolve().parents[2]
CONTRASENA = "clave-de-prueba-123"


def configuracion_alembic(conexion: sa.Connection) -> Config:
    config = Config(str(RAIZ / "backend" / "alembic.ini"))
    config.attributes["connection"] = conexion
    return config


class AccesoEnBase(unittest.TestCase):
    def setUp(self) -> None:
        self.motor = crear_motor("sqlite://")
        with self.motor.begin() as conexion:
            command.upgrade(configuracion_alembic(conexion), "head")
        self.sesiones_db = fabrica_sesiones(self.motor)
        self.cuentas = CuentasDb(self.sesiones_db, Cifrador(Fernet.generate_key().decode()))
        self.eventos = EventosDb(self.sesiones_db, self.cuentas)
        self.temporal = TemporaryDirectory()
        self.servicio = ServicioAcceso(UsuariosDb(self.sesiones_db), SesionesDb(self.sesiones_db), ConfigAcceso(Path(self.temporal.name) / "config.json"),
                                       registrar_evento=self.eventos.registrar)

    def tearDown(self) -> None:
        self.motor.dispose()
        self.temporal.cleanup()

    def crear(self, usuario: str = "admin", rol: str = "admin") -> dict:
        return self.servicio.crear_usuario(UsuarioNuevoRequest(usuario=usuario, correo=f"{usuario}@empresa.test", nombre=usuario.title(), rol=rol, contrasena=CONTRASENA), contexto_usuario.SISTEMA)

    def test_crear_y_entrar_guarda_hash_argon2_y_sesion_con_sha256(self) -> None:
        usuario = self.crear()
        token, entrado, estado = self.servicio.iniciar_sesion(LoginRequest(correo="ADMIN@empresa.test", contrasena=CONTRASENA), ip="127.0.0.1", agente="pytest")
        self.assertEqual((entrado["id"], estado), (usuario["id"], "activa"))
        with self.sesiones_db.begin() as sesion:
            fila = sesion.scalars(sa.select(Usuario).where(Usuario.usuario == "admin")).one()
            self.assertTrue(fila.hash_contrasena.startswith("$argon2"))
            self.assertIsNotNone(fila.ultimo_acceso)
            guardada = sesion.scalars(sa.select(Sesion)).one()
            self.assertEqual(guardada.token_hash, hash_token(token))
            self.assertNotEqual(guardada.token_hash, token)
        validada = self.servicio.validar(token)
        assert validada is not None
        self.assertEqual(validada[0]["usuario"], "admin")
        self.servicio.cerrar_sesion(token)
        self.assertIsNone(self.servicio.validar(token))

    def test_duplicado_y_sistema_no_se_listan_ni_entran(self) -> None:
        self.crear()
        with self.assertRaises(Exception):
            self.crear("Admin")
        with self.assertRaises(UsuarioDuplicado):
            UsuariosDb(self.sesiones_db).crear({"usuario": "admin", "nombre": "x", "hash_contrasena": "x"})
        # El proceso crea el usuario "sistema" al registrar una cuenta: no se lista ni puede entrar.
        self.cuentas.id_de("cuenta@example.com")
        self.assertEqual([u["usuario"] for u in self.servicio.usuarios.listar()], ["admin"])
        with self.assertRaises(CredencialesInvalidas):
            self.servicio.iniciar_sesion(LoginRequest(usuario=USUARIO_SISTEMA, contrasena=CONTRASENA))

    def test_eventos_del_login_sin_cuenta_y_a_nombre_del_usuario(self) -> None:
        usuario = self.crear()
        token = contexto_usuario.fijar({**usuario, "sistema": False})
        try:
            self.eventos.registrar("cuenta@example.com", etapa="lectura", codigo="ok", mensaje="leído")
        finally:
            contexto_usuario.restaurar(token)
        self.eventos.registrar("cuenta@example.com", etapa="lectura", codigo="ok", mensaje="automático")
        self.servicio.iniciar_sesion(LoginRequest(correo="admin@empresa.test", contrasena=CONTRASENA))
        with self.sesiones_db.begin() as sesion:
            filas = {fila.mensaje: (fila.cuenta_id, fila.usuario_id, fila.etapa) for fila in sesion.scalars(sa.select(Evento))}
            id_sistema = sesion.scalars(sa.select(Usuario.id).where(Usuario.usuario == USUARIO_SISTEMA)).one()
        self.assertEqual(filas["leído"][1], int(usuario["id"]))
        self.assertEqual(filas["automático"][1], id_sistema)
        self.assertEqual(filas["Inicio de sesión."][0], None)
        self.assertEqual(filas["Inicio de sesión."][2], "login")
        login = self.eventos.listar(None, etapa="login")
        self.assertEqual([e["codigo"] for e in login], ["login_ok", "usuario_creado"])
        self.assertEqual(self.eventos.listar("cuenta@example.com")[0]["usuario"], USUARIO_SISTEMA)

    def test_bloqueo_en_la_base(self) -> None:
        self.crear()
        for _ in range(4):
            with self.assertRaises(CredencialesInvalidas):
                self.servicio.iniciar_sesion(LoginRequest(correo="admin@empresa.test", contrasena="mal-mal-mal"))
        with self.assertRaises(Exception) as contexto:
            self.servicio.iniciar_sesion(LoginRequest(correo="admin@empresa.test", contrasena="mal-mal-mal"))
        self.assertEqual(getattr(contexto.exception, "codigo", None), "bloqueado")
        with self.sesiones_db.begin() as sesion:
            fila = sesion.scalars(sa.select(Usuario).where(Usuario.usuario == "admin")).one()
            self.assertIsNotNone(fila.bloqueado_hasta)
            self.assertEqual(fila.intentos_fallidos, 0)

    def test_borrar_inactivas(self) -> None:
        self.crear()
        token, _usuario, _estado = self.servicio.iniciar_sesion(LoginRequest(correo="admin@empresa.test", contrasena=CONTRASENA))
        self.assertEqual(self.servicio.sesiones.borrar_inactivas("2000-01-01T00:00:00+00:00"), 0)
        self.assertEqual(self.servicio.sesiones.borrar_inactivas("2999-01-01T00:00:00+00:00"), 1)
        self.assertIsNone(self.servicio.validar(token))

    def test_cada_cuenta_pertenece_a_un_usuario(self) -> None:
        usuario = self.crear("ana", "operador")
        propietarios = PropietariosDb(self.sesiones_db, self.cuentas)
        self.cuentas.id_de("cuenta@example.com")
        self.assertIsNone(propietarios.propietario("cuenta@example.com"))  # del usuario sistema = sin asignar
        propietarios.asignar("Cuenta@Example.com", usuario["id"])
        self.assertEqual(propietarios.propietario("cuenta@example.com"), usuario["id"])
        # Una cuenta que aún no estaba en la base se registra al asignarla.
        propietarios.asignar("nueva@example.com", usuario["id"])
        self.assertEqual(propietarios.todos(), {"cuenta@example.com": usuario["id"], "nueva@example.com": usuario["id"]})
        propietarios.asignar("cuenta@example.com", None)
        self.assertIsNone(propietarios.propietario("cuenta@example.com"))
        with self.sesiones_db.begin() as sesion:
            dueno = sesion.execute(sa.text("SELECT u.usuario FROM nexora_cuentas_correo c JOIN nexora_usuarios u ON u.id = c.usuario_id WHERE c.correo = 'cuenta@example.com'")).scalar()
        self.assertEqual(dueno, USUARIO_SISTEMA)

    def test_doble_factor_en_la_base(self) -> None:
        import pyotp

        llave = Fernet.generate_key().decode()
        self.servicio.cifrador = lambda: Cifrador(llave)
        self.crear("ana", "operador")
        token, usuario, _estado = self.servicio.iniciar_sesion(LoginRequest(correo="ana@empresa.test", contrasena=CONTRASENA))
        actor = {**usuario, "sistema": False, "sesion_estado": "activa", "token_hash": hash_token(token)}
        datos = self.servicio.iniciar_doble_factor(actor)
        _publico, codigos = self.servicio.activar_doble_factor(actor, pyotp.TOTP(datos["secreto"]).now())
        with self.sesiones_db.begin() as sesion:
            fila = sesion.scalars(sa.select(Usuario).where(Usuario.usuario == "ana")).one()
            self.assertTrue(fila.totp_activo)
            self.assertNotIn(datos["secreto"], fila.totp_secreto)
            self.assertEqual(Cifrador(llave).descifrar(fila.totp_secreto), datos["secreto"])
            self.assertEqual(len(fila.codigos_respaldo), len(codigos))
            self.assertIsNotNone(fila.totp_ultimo_paso)
        _token, _usuario, estado = self.servicio.iniciar_sesion(LoginRequest(correo="ana@empresa.test", contrasena=CONTRASENA))
        self.assertEqual(estado, "falta_codigo")


    def test_script_de_emergencia_en_modo_db_usa_las_tablas_con_prefijo(self) -> None:
        import importlib.util
        from types import SimpleNamespace

        ruta = RAIZ / "scripts" / "acceso_emergencia.py"
        especificacion = importlib.util.spec_from_file_location("acceso_emergencia", ruta)
        assert especificacion and especificacion.loader
        script = importlib.util.module_from_spec(especificacion)
        especificacion.loader.exec_module(script)
        usuario = self.crear("ana", "operador")
        self.servicio.iniciar_sesion(LoginRequest(correo="ana@empresa.test", contrasena=CONTRASENA))
        repos = SimpleNamespace(usuarios=self.servicio.usuarios, sesiones=self.servicio.sesiones, eventos=self.eventos)
        respuestas = iter(["otra-clave-789", "otra-clave-789"])
        self.assertEqual(script.main(["restablecer", "ana"], leer_contrasena=lambda _p: next(respuestas), repositorios=repos, config=self.servicio.config), 0)
        with self.motor.connect() as conexion:
            self.assertEqual(conexion.execute(sa.text("SELECT COUNT(*) FROM nexora_sesiones WHERE usuario_id = :id"), {"id": usuario["id"]}).scalar(), 0)
            self.assertEqual(conexion.execute(sa.text("SELECT codigo FROM nexora_eventos ORDER BY id DESC LIMIT 1")).scalar(), "contrasena_restablecida")
        self.servicio.iniciar_sesion(LoginRequest(correo="ana@empresa.test", contrasena="otra-clave-789"))


class Migracion0003(unittest.TestCase):
    """Base en la 0002 con el usuario sistema y una cuenta; upgrade head agrega lo del login sin tocar nada (y la 0004 pone el prefijo)."""

    def setUp(self) -> None:
        self.motor = crear_motor("sqlite://")
        with self.motor.begin() as conexion:
            command.upgrade(configuracion_alembic(conexion), "0002_recepcion_origen_detalle")
            conexion.execute(sa.text("INSERT INTO usuarios (id, usuario, nombre, hash_contrasena, rol, activo) VALUES (1, 'sistema', 'S', 'x', 'operador', 0)"))
            conexion.execute(sa.text("INSERT INTO cuentas_correo (id, usuario_id, proveedor, correo, credencial_cifrada) VALUES (1, 1, 'gmail', 'a@example.com', 'c')"))

    def tearDown(self) -> None:
        self.motor.dispose()

    def test_agrega_columnas_y_tabla_sin_tocar_lo_existente(self) -> None:
        with self.motor.begin() as conexion:
            command.upgrade(configuracion_alembic(conexion), "head")
        with self.motor.connect() as conexion:
            columnas = [c["name"] for c in sa.inspect(conexion).get_columns("nexora_usuarios")]
            self.assertEqual(columnas[-8:], ["intentos_fallidos", "bloqueado_hasta", "totp_secreto", "totp_activo", "totp_ultimo_paso", "codigos_respaldo",
                                             "superadmin", "eliminado_en"])  # las dos últimas: 0007
            self.assertIn("nexora_sesiones", sa.inspect(conexion).get_table_names())
            fila = conexion.execute(sa.text("SELECT usuario, activo, intentos_fallidos, totp_activo FROM nexora_usuarios WHERE id = 1")).one()
            self.assertEqual(tuple(fila), ("sistema", 0, 0, 0))
            self.assertEqual(conexion.execute(sa.text("SELECT COUNT(*) FROM nexora_cuentas_correo")).scalar(), 1)

    def test_downgrade_a_la_0002_quita_solo_lo_del_login(self) -> None:
        with self.motor.begin() as conexion:
            command.upgrade(configuracion_alembic(conexion), "head")
        with self.motor.begin() as conexion:
            command.downgrade(configuracion_alembic(conexion), "0002_recepcion_origen_detalle")
        with self.motor.connect() as conexion:
            self.assertNotIn("sesiones", sa.inspect(conexion).get_table_names())
            self.assertNotIn("totp_secreto", [c["name"] for c in sa.inspect(conexion).get_columns("usuarios")])
            self.assertEqual(conexion.execute(sa.text("SELECT COUNT(*) FROM usuarios")).scalar(), 1)
