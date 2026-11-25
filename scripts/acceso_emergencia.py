"""Recuperar el acceso a Nexora si nadie puede entrar (se corre en el servidor, no desde la pantalla).

- ``apagar``: apaga el login (Nexora vuelve a no pedir nada). Queda en la bitácora a nombre de ``sistema``.
- ``restablecer <usuario>``: pide una contraseña nueva (sin mostrarla), desbloquea al usuario y cierra sus sesiones.

Usa el mismo almacenamiento que el backend (``NEXORA_ALMACEN`` del .env). Uso, desde la carpeta del proyecto::

    python scripts/acceso_emergencia.py apagar
    python scripts/acceso_emergencia.py restablecer admin
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from backend.app.acceso import ConfigAcceso, validar_contrasena  # noqa: E402
from backend.app.almacenamiento import crear_repositorios  # noqa: E402
from backend.app.config import settings  # noqa: E402
from backend.app.extracciones import AlmacenExtracciones  # noqa: E402
from backend.app.seguridad import hash_contrasena  # noqa: E402


def main(argumentos: list[str] | None = None, *, leer_contrasena=getpass.getpass, repositorios=None, config: ConfigAcceso | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="accion", required=True)
    sub.add_parser("apagar", help="Apaga el login.")
    restablecer = sub.add_parser("restablecer", help="Pone una contraseña nueva a un usuario y lo desbloquea.")
    restablecer.add_argument("usuario")
    args = parser.parse_args(argumentos)

    repos = repositorios or crear_repositorios(settings.almacen, almacen=AlmacenExtracciones(settings.extracciones_path), documentos_path=settings.documentos_path,
                                               eventos_path=settings.eventos_path, database_url=settings.database_url, llave_cifrado=settings.llave_cifrado,
                                               imap_path=settings.imap_cuentas_path, acceso_path=settings.acceso_path)
    config = config or ConfigAcceso(settings.acceso_path / "config.json")
    if args.accion == "apagar":
        config.guardar({"habilitado": False}, por="sistema (script de emergencia)")
        repos.eventos.registrar(None, etapa="login", codigo="login_deshabilitado", mensaje="Login apagado con el script de emergencia.", origen="manual")
        print("Login apagado. Nexora ya no pide usuario y contraseña.")
        return 0
    usuario = repos.usuarios.por_usuario(args.usuario)
    if usuario is None:
        print("No existe ese usuario.", file=sys.stderr)
        return 1
    nueva = leer_contrasena("Contraseña nueva: ")
    if nueva != leer_contrasena("Repite la contraseña: "):
        print("Las contraseñas no coinciden.", file=sys.stderr)
        return 1
    try:
        validar_contrasena(nueva, usuario["usuario"])
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    repos.usuarios.actualizar(usuario["id"], {"hash_contrasena": hash_contrasena(nueva), "intentos_fallidos": 0, "bloqueado_hasta": None, "activo": True})
    repos.sesiones.borrar_de_usuario(usuario["id"])
    repos.eventos.registrar(None, etapa="login", codigo="contrasena_restablecida", mensaje=f"Contraseña de {usuario['usuario']} restablecida con el script de emergencia.",
                            origen="manual")
    print(f"Contraseña de {usuario['usuario']} restablecida; el usuario quedó activo y desbloqueado.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
