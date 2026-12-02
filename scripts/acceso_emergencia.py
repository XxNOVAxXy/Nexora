"""Recuperar el acceso a Nexora si nadie puede entrar (se corre en el servidor, no desde la pantalla).

- ``apagar``: apaga el login (Nexora vuelve a no pedir nada). Queda en la bitácora a nombre de ``sistema``.
- ``encender``: vuelve a encender el login después de ``apagar`` (la pantalla ya no tiene el interruptor).
- ``restablecer <correo>``: pide una contraseña nueva (sin mostrarla), desbloquea al usuario, lo reactiva y cierra sus
  sesiones. Para un usuario de antes de P-0 que aún no tiene correo, sirve su nombre de usuario.
- ``superadmin <correo> [--nombre "..."]``: crea el SuperAdmin (el primer administrador) si todavía no hay ninguno. Si ya
  existe un usuario con ese correo, lo vuelve administrador y SuperAdmin. Si ya hay SuperAdmin, no hace nada: para
  recuperar su acceso usa ``restablecer``.

Usa el mismo almacenamiento que el backend (``NEXORA_ALMACEN`` del .env). Uso, desde la carpeta del proyecto::

    python scripts/acceso_emergencia.py apagar
    python scripts/acceso_emergencia.py encender
    python scripts/acceso_emergencia.py restablecer admin@empresa.com
    python scripts/acceso_emergencia.py superadmin admin@empresa.com --nombre "Ana López"
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from backend.app.acceso import ConfigAcceso, ServicioAcceso, correo_obligatorio, iso, validar_contrasena  # noqa: E402
from backend.app.almacenamiento import crear_repositorios  # noqa: E402
from backend.app.config import settings  # noqa: E402
from backend.app.extracciones import AlmacenExtracciones  # noqa: E402
from backend.app.seguridad import hash_contrasena  # noqa: E402

POR = "sistema (script de emergencia)"


def _buscar(repos, clave: str) -> dict | None:
    clave = clave.strip().lower()
    if "@" in clave:
        return repos.usuarios.por_correo(clave)
    usuario = repos.usuarios.por_usuario(clave)
    return None if usuario is None or usuario.get("eliminado_en") else usuario


def _pedir_contrasena(leer_contrasena, *iguales: str | None) -> str | None:
    nueva = leer_contrasena("Contraseña nueva: ")
    if nueva != leer_contrasena("Repite la contraseña: "):
        print("Las contraseñas no coinciden.", file=sys.stderr)
        return None
    try:
        validar_contrasena(nueva, *iguales)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return None
    return nueva


def main(argumentos: list[str] | None = None, *, leer_contrasena=getpass.getpass, repositorios=None, config: ConfigAcceso | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="accion", required=True)
    sub.add_parser("apagar", help="Apaga el login.")
    sub.add_parser("encender", help="Vuelve a encender el login (después de apagar).")
    restablecer = sub.add_parser("restablecer", help="Pone una contraseña nueva a un usuario y lo desbloquea.")
    restablecer.add_argument("usuario", help="Correo del usuario (o su nombre de usuario si aún no tiene correo).")
    superadmin = sub.add_parser("superadmin", help="Crea el SuperAdmin si todavía no hay ninguno.")
    superadmin.add_argument("correo")
    superadmin.add_argument("--nombre", default="Administrador")
    args = parser.parse_args(argumentos)

    repos = repositorios or crear_repositorios(settings.almacen, almacen=AlmacenExtracciones(settings.extracciones_path), documentos_path=settings.documentos_path,
                                               eventos_path=settings.eventos_path, database_url=settings.database_url, llave_cifrado=settings.llave_cifrado,
                                               imap_path=settings.imap_cuentas_path, acceso_path=settings.acceso_path)
    config = config or ConfigAcceso(settings.acceso_path / "config.json")
    if args.accion == "apagar":
        config.guardar({"habilitado": False}, por=POR)
        repos.eventos.registrar(None, etapa="login", codigo="login_deshabilitado", mensaje="Login apagado con el script de emergencia.", origen="manual")
        print("Login apagado. Nexora ya no pide correo y contraseña.")
        return 0
    if args.accion == "encender":
        config.guardar({"habilitado": True}, por=POR)
        repos.eventos.registrar(None, etapa="login", codigo="login_habilitado", mensaje="Login encendido con el script de emergencia.", origen="manual")
        print("Login encendido. Nexora vuelve a pedir correo y contraseña.")
        return 0
    if args.accion == "superadmin":
        return _superadmin(repos, config, args.correo, args.nombre, leer_contrasena)
    usuario = _buscar(repos, args.usuario)
    if usuario is None:
        print("No existe ese usuario.", file=sys.stderr)
        return 1
    nueva = _pedir_contrasena(leer_contrasena, usuario["usuario"], usuario.get("correo"))
    if nueva is None:
        return 1
    repos.usuarios.actualizar(usuario["id"], {"hash_contrasena": hash_contrasena(nueva), "intentos_fallidos": 0, "bloqueado_hasta": None, "activo": True})
    repos.sesiones.borrar_de_usuario(usuario["id"])
    repos.eventos.registrar(None, etapa="login", codigo="contrasena_restablecida", mensaje=f"Contraseña de {usuario['usuario']} restablecida con el script de emergencia.",
                            origen="manual")
    print(f"Contraseña de {usuario.get('correo') or usuario['usuario']} restablecida; el usuario quedó activo y desbloqueado.")
    return 0


def _superadmin(repos, config: ConfigAcceso, correo_texto: str, nombre: str, leer_contrasena) -> int:
    try:
        correo = correo_obligatorio(correo_texto)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    servicio = ServicioAcceso(repos.usuarios, repos.sesiones, config, repos.eventos.registrar)
    actual = servicio.superadmin()
    if actual is not None:
        print(f"Ya existe el SuperAdmin ({actual.get('correo') or actual['usuario']}). Para recuperar su acceso: "
              f"python scripts/acceso_emergencia.py restablecer {actual.get('correo') or actual['usuario']}", file=sys.stderr)
        return 1
    existente = repos.usuarios.por_correo(correo)
    nueva = _pedir_contrasena(leer_contrasena, correo, (existente or {}).get("usuario"))
    if nueva is None:
        return 1
    ahora = iso(servicio.reloj())
    datos = {"rol": "admin", "activo": True, "superadmin": True, "hash_contrasena": hash_contrasena(nueva), "intentos_fallidos": 0, "bloqueado_hasta": None,
             "actualizado": ahora}
    if existente is not None:
        repos.usuarios.actualizar(existente["id"], datos)
        repos.sesiones.borrar_de_usuario(existente["id"])
        afectado = existente["usuario"]
    else:
        afectado = servicio._usuario_desde_correo(correo)
        repos.usuarios.crear({**datos, "usuario": afectado, "nombre": " ".join(nombre.split()) or "Administrador", "correo": correo, "creado": ahora})
    repos.eventos.registrar(None, etapa="login", codigo="superadmin_creado", mensaje=f"SuperAdmin {afectado} ({correo}) creado con el script de emergencia.",
                            origen="manual")
    extra = "" if config.leer()["habilitado"] else " El login está apagado por emergencia: enciéndelo con «acceso_emergencia.py encender»."
    print(f"SuperAdmin {correo} listo: ya puede entrar a Nexora con su correo y contraseña.{extra}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
