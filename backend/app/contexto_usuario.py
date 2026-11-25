"""Quién hace la petición actual (lo pone el middleware de acceso; lo leen los repositorios y los endpoints).

Sin login (apagado), en el ciclo automático o en cualquier hilo que no venga de una petición, es el usuario
``sistema``: tiene los permisos de un administrador y las acciones quedan a su nombre.
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Any

USUARIO_SISTEMA = "sistema"
SISTEMA: dict[str, Any] = {"id": None, "usuario": USUARIO_SISTEMA, "nombre": "Sistema", "correo": None, "rol": "admin", "sistema": True}

_actual: ContextVar[dict[str, Any] | None] = ContextVar("nexora_usuario_actual", default=None)


def usuario_actual() -> dict[str, Any]:
    return _actual.get() or SISTEMA


def es_admin(usuario: dict[str, Any] | None = None) -> bool:
    return (usuario or usuario_actual()).get("rol") == "admin"


def fijar(usuario: dict[str, Any] | None) -> Token[dict[str, Any] | None]:
    return _actual.set(usuario)


def restaurar(token: Token[dict[str, Any] | None]) -> None:
    _actual.reset(token)
