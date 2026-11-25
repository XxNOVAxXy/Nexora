"""Capa HTTP del login: middleware que exige sesión (y rol), tabla de permisos por endpoint y rutas /api/acceso.

Cada endpoint de la API tiene su nivel en ``PERMISOS`` (método, ruta) → nivel; una ruta que no esté en la tabla se
trata como ``admin`` (cerrado por defecto) y ``test_acceso`` falla si aparece una sin declarar:

- ``publico``: salud y el propio login. Nunca piden sesión.
- ``parcial``: con una sesión a medias (falta el código de doble factor o activarlo).
- ``sesion``: cualquier usuario con sesión completa (admin u operador).
- ``admin``: solo administradores.

Con el login apagado nadie inicia sesión: cada petición es del usuario ``sistema`` (con permisos de administrador).
Un 401 por falta de sesión lleva ``X-Nexora-Sesion: requerida`` para no confundirlo con "Gmail sin conectar" (que
también es 401).
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Awaitable, Callable, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from starlette.routing import Match
from starlette.types import ASGIApp, Receive, Scope, Send

from . import contexto_usuario
from .acceso import ConfigAccesoRequest, ErrorAcceso, LoginRequest, ServicioAcceso, UsuarioNuevoRequest, usuario_publico

logger = logging.getLogger("nexora.acceso")

COOKIE = "nexora_sesion"
CABECERA_SESION = "X-Nexora-Sesion"

Nivel = Literal["publico", "parcial", "sesion", "admin"]

PERMISOS: dict[tuple[str, str], Nivel] = {
    # --- Públicos ---
    ("GET", "/api/health"): "publico",
    ("GET", "/api/salud/db"): "publico",
    ("GET", "/api/acceso/estado"): "publico",
    ("POST", "/api/acceso/login"): "publico",
    ("POST", "/api/acceso/logout"): "publico",
    # --- Acceso (el servicio revisa además que sea administrador) ---
    ("GET", "/api/acceso/config"): "sesion",
    ("PUT", "/api/acceso/config"): "sesion",
    ("POST", "/api/usuarios"): "sesion",
    # --- Operación ---
    ("GET", "/api/auth/gmail/start"): "sesion",
    ("GET", "/api/auth/callback/google"): "sesion",
    ("GET", "/api/gmail/status"): "sesion",
    ("POST", "/api/gmail/disconnect"): "sesion",
    ("GET", "/api/gemini/status"): "sesion",
    ("POST", "/api/gemini/config"): "sesion",
    ("DELETE", "/api/gemini/config"): "sesion",
    ("POST", "/api/gemini/extract"): "sesion",
    ("POST", "/api/gemini/campos"): "sesion",
    ("GET", "/api/gmail/messages"): "sesion",
    ("GET", "/api/gmail/messages/{message_id}"): "sesion",
    ("GET", "/api/gmail/messages/{message_id}/attachments/{attachment_id}"): "sesion",
    ("GET", "/api/extracciones"): "sesion",
    ("GET", "/api/extracciones/{message_id}/{part_id}"): "sesion",
    ("PUT", "/api/extracciones/{message_id}/{part_id}"): "sesion",
    ("GET", "/api/imap/cuentas"): "sesion",
    ("POST", "/api/imap/probar"): "sesion",
    ("POST", "/api/imap/cuentas"): "sesion",
    ("DELETE", "/api/imap/cuentas/{cuenta_id}"): "sesion",
    ("GET", "/api/imap/cuentas/{cuenta_id}/automatico"): "sesion",
    ("PUT", "/api/imap/cuentas/{cuenta_id}/automatico"): "sesion",
    ("POST", "/api/imap/cuentas/{cuenta_id}/revisar"): "sesion",
    ("GET", "/api/bandeja"): "sesion",
    ("POST", "/api/documentos/{message_id}/{part_id}/reintentar"): "sesion",
    ("POST", "/api/bandeja/{message_id}/{part_id}/reprocesar"): "sesion",
    ("POST", "/api/bandeja/{message_id}/{part_id}/descartar"): "sesion",
    ("GET", "/api/documentos/{message_id}/{part_id}/eventos"): "sesion",
    ("GET", "/api/eventos"): "sesion",
    ("GET", "/api/documentos/{message_id}/{part_id}/original"): "sesion",
    ("GET", "/api/savedata/config"): "sesion",
    ("PUT", "/api/savedata/config"): "sesion",
    ("POST", "/api/extracciones/{message_id}/{part_id}/eliminar"): "sesion",
    ("GET", "/api/envios"): "sesion",
    ("POST", "/api/extracciones/{message_id}/{part_id}/enviar/vista-previa"): "sesion",
    ("POST", "/api/extracciones/{message_id}/{part_id}/enviar"): "sesion",
    ("GET", "/api/configuracion/remitentes"): "sesion",
    ("PUT", "/api/configuracion/remitentes"): "sesion",
    ("GET", "/api/clasificaciones"): "sesion",
    ("PUT", "/api/clasificaciones/{message_id}"): "sesion",
    ("DELETE", "/api/clasificaciones/{message_id}"): "sesion",
    ("POST", "/api/clasificaciones/migrar"): "sesion",
    ("GET", "/api/automatico/estado"): "sesion",
    ("PUT", "/api/automatico"): "sesion",
    ("PUT", "/api/automatico/envio"): "sesion",
    ("POST", "/api/automatico/revisar"): "sesion",
    ("POST", "/api/automatico/avisos/leidos"): "sesion",
    ("GET", "/api/configuracion/campos"): "sesion",
    ("PUT", "/api/configuracion/campos"): "sesion",
    ("POST", "/api/configuracion/campos/sugerir"): "sesion",
    ("GET", "/api/tipos"): "sesion",
    ("POST", "/api/tipos"): "sesion",
    ("PUT", "/api/tipos/{tipo_id}"): "sesion",
    ("POST", "/api/tipos/{tipo_id}/versiones"): "sesion",
    ("PUT", "/api/tipos/{tipo_id}/estructuras/{estructura_id}/version-activa"): "sesion",
    ("POST", "/api/extracciones/{message_id}/{part_id}/comparar"): "sesion",
    ("POST", "/api/extracciones/{message_id}/{part_id}/reprocesar-version"): "sesion",
    ("POST", "/api/tipos/{tipo_id}/estructuras"): "sesion",
    ("PUT", "/api/tipos/{tipo_id}/estructuras/{estructura_id}"): "sesion",
    ("POST", "/api/tipos/{tipo_id}/restaurar-plantilla"): "sesion",
    ("POST", "/api/tipos/{tipo_id}/sugerencias/{accion}"): "sesion",
    ("GET", "/api/tipos/documentos"): "sesion",
    ("POST", "/api/tipos/sugerir"): "sesion",
    ("POST", "/api/tipos/configurar-documento"): "sesion",
}

# Estados de sesión a medias y qué rutas ``parcial`` puede usar cada uno.
ESTADOS_PARCIALES = {"falta_codigo", "falta_configurar"}


def rutas_planas(rutas: list[Any]) -> list[Any]:
    """Las rutas de la app, con las de los routers incluidos (FastAPI los envuelve sin ``path``; sin prefijo)."""
    planas: list[Any] = []
    for ruta in rutas:
        interno = getattr(ruta, "original_router", None)
        if interno is not None and not hasattr(ruta, "path"):
            planas.extend(rutas_planas(list(interno.routes)))
        else:
            planas.append(ruta)
    return planas


def nivel_de(metodo: str, ruta: str) -> Nivel:
    return PERMISOS.get((metodo.upper(), ruta), "admin")


def cookie_segura(request: Request) -> bool:
    forzada = os.getenv("NEXORA_COOKIE_SEGURA", "").strip().lower()
    if forzada in {"1", "true", "si", "sí"}:
        return True
    if forzada in {"0", "false", "no"}:
        return False
    return request.url.scheme == "https"


def _respuesta(send: Send, estado: int, codigo: str, mensaje: str, cabeceras: dict[str, str] | None = None) -> Awaitable[None]:
    cuerpo = json.dumps({"detail": {"code": codigo, "message": mensaje}}, ensure_ascii=False).encode("utf-8")
    lista = [(b"content-type", b"application/json"), (b"content-length", str(len(cuerpo)).encode())]
    lista += [(clave.lower().encode(), valor.encode()) for clave, valor in (cabeceras or {}).items()]

    async def enviar() -> None:
        await send({"type": "http.response.start", "status": estado, "headers": lista})
        await send({"type": "http.response.body", "body": cuerpo})
    return enviar()


def actor_de(usuario: dict[str, Any], sesion: dict[str, Any] | None) -> dict[str, Any]:
    """Lo que se guarda en el contexto de la petición (sin hash ni secretos)."""
    return {**usuario_publico(usuario), "sistema": False, "sesion_estado": (sesion or {}).get("estado"), "token_hash": (sesion or {}).get("token_hash")}


class MiddlewareAcceso:
    """ASGI puro (no ``BaseHTTPMiddleware``) para que el usuario de la petición llegue a los endpoints síncronos."""

    def __init__(self, app: ASGIApp, servicio: Callable[[], ServicioAcceso], rutas: Callable[[], list[Any]]) -> None:
        self.app = app
        self.servicio = servicio
        self.rutas = rutas

    def _plantilla(self, scope: Scope) -> str | None:
        for ruta in rutas_planas(self.rutas()):
            coincide, _ = ruta.matches(scope)
            if coincide == Match.FULL:
                return getattr(ruta, "path", None)
        return None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not str(scope.get("path", "")).startswith("/api") or scope.get("method") == "OPTIONS":
            await self.app(scope, receive, send)
            return
        servicio = self.servicio()
        config = servicio.config.leer()
        if not config["habilitado"]:
            token = contexto_usuario.fijar(None)  # sistema
            try:
                await self.app(scope, receive, send)
            finally:
                contexto_usuario.restaurar(token)
            return
        plantilla = self._plantilla(scope)
        nivel: Nivel = "sesion" if plantilla is None else nivel_de(scope["method"], plantilla)
        cookie = Request(scope).cookies.get(COOKIE)
        from starlette.concurrency import run_in_threadpool

        validada = await run_in_threadpool(servicio.validar, cookie) if cookie else None
        actor = actor_de(*validada) if validada else None
        if nivel != "publico":
            if actor is None:
                await _respuesta(send, 401, "sesion_requerida", "Inicia sesión para continuar.", {CABECERA_SESION: "requerida"})
                return
            if actor["sesion_estado"] in ESTADOS_PARCIALES and nivel != "parcial":
                await _respuesta(send, 401, actor["sesion_estado"], "Completa el doble factor para continuar.", {CABECERA_SESION: actor["sesion_estado"]})
                return
            if nivel == "admin" and actor.get("rol") != "admin":
                await _respuesta(send, 403, "sin_permiso", "Tu usuario no tiene permiso para esta acción.")
                return
        # Con el login encendido nunca se actúa como "sistema": sin sesión, el contexto es "anónimo" (sin permisos).
        token = contexto_usuario.fijar(actor or ANONIMO)
        try:
            await self.app(scope, receive, send)
        finally:
            contexto_usuario.restaurar(token)


# Petición pública con el login encendido y sin sesión: no es "sistema" (no tiene permisos de nada).
ANONIMO: dict[str, Any] = {"id": None, "usuario": "anonimo", "nombre": "Sin sesión", "correo": None, "rol": "ninguno", "sistema": False, "sesion_estado": None, "token_hash": None}


def _error(error: ErrorAcceso) -> HTTPException:
    return HTTPException(status_code=error.estado_http, detail={"code": error.codigo, "message": str(error)})


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def crear_rutas(servicio: Callable[[], ServicioAcceso]) -> APIRouter:
    rutas = APIRouter()

    def estado_para(usuario: dict[str, Any], estado_sesion: str) -> dict[str, Any]:
        config = servicio().config.leer()
        return {"habilitado": config["habilitado"], "autenticado": estado_sesion == "activa", "estado_sesion": estado_sesion,
                "usuario": usuario_publico(usuario) | {"sistema": False}, "exigir_doble_factor": config["exigir_doble_factor"]}

    @rutas.get("/api/acceso/estado")
    def estado_acceso() -> dict[str, Any]:
        """Si el login está encendido y quién es el usuario de esta sesión (o ``sistema`` si está apagado)."""
        config = servicio().config.leer()
        actor = contexto_usuario.usuario_actual()
        if not config["habilitado"]:
            return {"habilitado": False, "autenticado": True, "estado_sesion": "activa", "usuario": {k: actor.get(k) for k in ("id", "usuario", "nombre", "correo", "rol")} | {"sistema": True, "doble_factor": False},
                    "exigir_doble_factor": config["exigir_doble_factor"]}
        if actor.get("usuario") == "anonimo" or actor.get("id") is None:
            return {"habilitado": True, "autenticado": False, "estado_sesion": None, "usuario": None, "exigir_doble_factor": config["exigir_doble_factor"]}
        usuario = servicio().usuarios.obtener(str(actor["id"]))
        if usuario is None:
            return {"habilitado": True, "autenticado": False, "estado_sesion": None, "usuario": None, "exigir_doble_factor": config["exigir_doble_factor"]}
        return estado_para(usuario, str(actor.get("sesion_estado") or "activa"))

    @rutas.post("/api/acceso/login")
    def iniciar_sesion(payload: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
        if not servicio().config.leer()["habilitado"]:
            raise HTTPException(status_code=409, detail={"code": "login_apagado", "message": "El login está apagado: Nexora no pide usuario y contraseña."})
        try:
            token, usuario, estado = servicio().iniciar_sesion(payload, ip=_ip(request), agente=request.headers.get("user-agent"))
        except ErrorAcceso as error:
            raise _error(error) from error
        response.set_cookie(COOKIE, token, httponly=True, samesite="lax", secure=cookie_segura(request), path="/")
        return estado_para(usuario, estado)

    @rutas.post("/api/acceso/logout")
    def cerrar_sesion(request: Request, response: Response) -> dict[str, bool]:
        servicio().cerrar_sesion(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="lax", secure=cookie_segura(request))
        return {"ok": True}

    @rutas.get("/api/acceso/config")
    def leer_config() -> dict[str, Any]:
        if not contexto_usuario.es_admin():
            raise HTTPException(status_code=403, detail={"code": "solo_admin", "message": "Solo un administrador puede ver el acceso."})
        return servicio().leer_config()

    @rutas.put("/api/acceso/config")
    def guardar_config(payload: ConfigAccesoRequest) -> dict[str, Any]:
        try:
            return servicio().guardar_config(payload, contexto_usuario.usuario_actual())
        except ErrorAcceso as error:
            raise _error(error) from error

    @rutas.post("/api/usuarios")
    def crear_usuario(payload: UsuarioNuevoRequest) -> dict[str, Any]:
        if not contexto_usuario.es_admin():
            raise HTTPException(status_code=403, detail={"code": "solo_admin", "message": "Solo un administrador puede crear usuarios."})
        try:
            return {"usuario": servicio().crear_usuario(payload, contexto_usuario.usuario_actual())}
        except ValueError as error:
            raise HTTPException(status_code=422, detail={"code": "datos_invalidos", "message": str(error)}) from error
        except ErrorAcceso as error:
            raise _error(error) from error

    return rutas
