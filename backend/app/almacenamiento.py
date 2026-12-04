"""Interruptor de almacenamiento ``NEXORA_ALMACEN=json|db`` (por defecto json) y salud de la base de datos.

- ``json``: ``DocumentosJson``, ``EventosJson`` y ``EnviosJson`` (archivos en backend/data), como siempre.
- ``db``: ``DocumentosDb``, ``EventosDb`` y ``EnviosDb`` sobre ``DATABASE_URL``. Exige ``NEXORA_LLAVE_CIFRADO``;
  si falta (o la URL), el backend no arranca y dice qué falta.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from .repos import DocumentosJson, EnviosJson, EventosJson

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from .extracciones import AlmacenExtracciones

logger = logging.getLogger("nexora.almacenamiento")

MODOS = ("json", "db")


class ConfiguracionAlmacenInvalida(RuntimeError):
    """La configuración del almacenamiento no permite arrancar (mensaje para la persona que lo instala)."""


@dataclass
class Repositorios:
    modo: str
    documentos: Any
    eventos: Any
    envios: Any
    motor: "Engine | None" = None
    # La cuenta de correo (una sola, por IMAP): json o el renglón imap activo de cuentas_correo.
    cuenta_correo: Any = None
    # Login: usuarios y sesiones (json o tablas usuarios y sesiones).
    usuarios: Any = None
    sesiones: Any = None
    # Dueño de cada cuenta de correo (json o cuentas_correo.usuario_id).
    propietarios: Any = None
    # Pestañas que ve cada operador (json o tabla usuario_pestanas).
    pestanas: Any = None
    # Conectores (json o tabla conectores, Alembic 0008).
    conectores: Any = None
    # Estructura del cuerpo por tipo de documento y sus versiones (json o tablas cuerpos y cuerpo_versiones, Alembic 0009).
    cuerpos: Any = None
    # Catálogo de tipos de siniestro y sus plantillas (json o tablas tipos_siniestro y tipo_siniestro_versiones, Alembic 0010).
    siniestros: Any = None
    # Extracciones (json en backend/data/extracciones o columna datos de nexora_documentos en modo db).
    extracciones: Any = None
    # Registro de llamadas a la IA (json o tabla ia_llamadas, Alembic 0012).
    ia_llamadas: Any = None
    # Modelos de IA descartados: 404 o retirados (json o tabla ia_modelos_descartados, Alembic 0013).
    ia_descartados: Any = None
    # Proveedores de IA, un renglón cada uno y uno solo activo (tabla ia_proveedores, Alembic 0014). En modo json, None:
    # la configuración sigue en gemini_settings.json.
    ia_proveedores: Any = None
    # Correos que cada usuario ya abrió en Nexora, para contar los pendientes (json o tabla correos_vistos, Alembic 0015).
    correos_vistos: Any = None


def crear_repositorios(modo: str, *, almacen: "AlmacenExtracciones", documentos_path: Path, eventos_path: Path, database_url: str = "",
                       llave_cifrado: str = "", credencial_de: Callable[[str], str | None] = lambda _email: None,
                       imap_path: Path | None = None, acceso_path: Path | None = None, conectores_path: Path | None = None) -> Repositorios:
    modo = (modo or "json").strip().lower()
    if modo not in MODOS:
        raise ConfiguracionAlmacenInvalida(f"NEXORA_ALMACEN debe ser 'json' o 'db' (se recibio '{modo}').")
    if modo == "json":
        from .cuenta_correo import CuentaCorreoJson
        from .seguridad import Cifrador

        # La llave se pide hasta que se guarda o se usa la cuenta de correo (sin ella, el modo json no la necesita).
        from .repos.usuarios import PestanasJson, PropietariosJson, SesionesJson, UsuariosJson

        imap = CuentaCorreoJson(imap_path or documentos_path.parent / "imap" / "cuentas.json", lambda: Cifrador(llave_cifrado))
        from .repos.conectores import ConectoresJson
        from .repos.cuerpos import CuerposJson
        from .repos.ia import DescartadosIaJson, LlamadasIaJson
        from .repos.siniestros import SiniestrosJson
        from .repos.vistos import VistosJson

        acceso = acceso_path or documentos_path.parent / "acceso"
        return Repositorios("json", DocumentosJson(documentos_path), EventosJson(eventos_path), EnviosJson(almacen), cuenta_correo=imap,
                            usuarios=UsuariosJson(acceso / "usuarios.json"), sesiones=SesionesJson(acceso / "sesiones.json"),
                            propietarios=PropietariosJson(acceso / "propietarios.json"), pestanas=PestanasJson(acceso / "pestanas.json"),
                            conectores=ConectoresJson(conectores_path or documentos_path.parent / "conectores.json"),
                            cuerpos=CuerposJson((conectores_path or documentos_path.parent / "conectores.json").with_name("cuerpos.json")),
                            siniestros=SiniestrosJson((conectores_path or documentos_path.parent / "conectores.json").with_name("siniestros.json")),
                            extracciones=almacen,
                            ia_llamadas=LlamadasIaJson(documentos_path.parent / "ia_llamadas.json"),
                            ia_descartados=DescartadosIaJson(documentos_path.parent / "ia_descartados.json"),
                            correos_vistos=VistosJson(documentos_path.parent / "correos_vistos.json"))

    from .db import UrlBaseDatosInvalida, crear_motor, fabrica_sesiones
    from .repos.db import CuentasDb, DocumentosDb, EnviosDb, EventosDb, PestanasDb, PropietariosDb, SesionesDb, UsuariosDb
    from .repos.extracciones_db import AlmacenExtraccionesDb
    from .seguridad import Cifrador, LlaveCifradoInvalida

    try:
        cifrador = Cifrador(llave_cifrado)
        motor = crear_motor(database_url)
    except (LlaveCifradoInvalida, UrlBaseDatosInvalida) as error:
        raise ConfiguracionAlmacenInvalida(f"NEXORA_ALMACEN=db: {error}") from error
    sesiones = fabrica_sesiones(motor)
    cuentas = CuentasDb(sesiones, cifrador, credencial_de)
    logger.info("Almacenamiento en base de datos (%s)", motor.dialect.name)
    from .cuenta_correo import CuentaCorreoDb
    from .repos.conectores import ConectoresDb
    from .repos.cuerpos import CuerposDb
    from .repos.ia import DescartadosIaDb, LlamadasIaDb, ProveedoresIaDb
    from .repos.siniestros import SiniestrosDb
    from .repos.vistos import VistosDb

    envios_db = EnviosDb(sesiones, cuentas)
    extracciones_db = AlmacenExtraccionesDb(sesiones, cuentas, envios=envios_db, importar_desde=almacen.raiz)
    # conectores.json (de cuando los conectores iban en archivo) se importa a la tabla la primera vez.
    return Repositorios("db", DocumentosDb(sesiones, cuentas), EventosDb(sesiones, cuentas), envios_db, motor,
                        cuenta_correo=CuentaCorreoDb(sesiones, cifrador), usuarios=UsuariosDb(sesiones), sesiones=SesionesDb(sesiones),
                        propietarios=PropietariosDb(sesiones, cuentas), pestanas=PestanasDb(sesiones),
                        conectores=ConectoresDb(sesiones, conectores_path or documentos_path.parent / "conectores.json"), cuerpos=CuerposDb(sesiones),
                        siniestros=SiniestrosDb(sesiones), extracciones=extracciones_db, ia_llamadas=LlamadasIaDb(sesiones),
                        ia_descartados=DescartadosIaDb(sesiones), ia_proveedores=ProveedoresIaDb(sesiones),
                        correos_vistos=VistosDb(sesiones))


def _sin_secretos(mensaje: str, url: str) -> str:
    """Quita la contraseña de DATABASE_URL de un mensaje de error, por si el controlador la repite."""
    try:
        from sqlalchemy.engine import make_url

        contrasena = make_url(url).password
    except Exception:
        contrasena = None
    if contrasena:
        mensaje = mensaje.replace(str(contrasena), "***")
    return mensaje[:300]


def salud_db(motor: "Engine | None", database_url: str = "") -> dict[str, Any]:
    """Si la base conecta y cuántos registros hay por tabla. Sin motor (modo json) usa DATABASE_URL si existe."""
    from sqlalchemy import func, inspect, select, text

    from .db import NOMBRES_TABLAS, TABLA_VERSIONES, Base, a_iso, a_utc, crear_motor

    propio = motor is None
    if propio:
        if not database_url:
            return {"conectado": False, "configurada": False, "mensaje": "DATABASE_URL no esta configurada."}
        try:
            motor = crear_motor(database_url)
        except Exception as error:
            return {"conectado": False, "configurada": True, "mensaje": _sin_secretos(str(error), database_url)}
    assert motor is not None
    try:
        with motor.connect() as conexion:
            existentes = set(inspect(conexion).get_table_names())
            tablas: dict[str, int | None] = {}
            for nombre in NOMBRES_TABLAS:
                tablas[nombre] = conexion.execute(select(func.count()).select_from(Base.metadata.tables[nombre])).scalar_one() if nombre in existentes else None
            revision = conexion.execute(text(f"SELECT version_num FROM {TABLA_VERSIONES}")).scalar() if TABLA_VERSIONES in existentes else None
            hora = conexion.execute(select(func.current_timestamp())).scalar()
        faltan = [nombre for nombre, cantidad in tablas.items() if cantidad is None]
        return {
            "conectado": True,
            "configurada": True,
            "motor": motor.dialect.name,
            "tablas": tablas,
            "faltan_tablas": faltan,
            "revision_alembic": revision,
            # Con la conexión en UTC, debe coincidir con la hora UTC actual.
            "hora_base_utc": a_iso(a_utc(hora)),
            "mensaje": "Conectado." if not faltan else f"Conectado, pero faltan tablas: {', '.join(faltan)}.",
        }
    except Exception as error:
        logger.warning("La base de datos no responde: %s", error.__class__.__name__)
        detalle = getattr(error, "orig", None) or error
        return {"conectado": False, "configurada": True, "motor": motor.dialect.name,
                "mensaje": _sin_secretos(f"{detalle.__class__.__name__}: {detalle}", str(motor.url.render_as_string(hide_password=False)) if not database_url else database_url)}
    finally:
        if propio:
            motor.dispose()
