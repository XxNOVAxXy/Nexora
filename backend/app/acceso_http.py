"""Capa HTTP del login: middleware que exige sesión (y rol), tabla de permisos por endpoint y rutas /api/acceso.

Cada endpoint de la API tiene su nivel en ``PERMISOS`` (método, ruta) → nivel; una ruta que no esté en la tabla se
trata como ``admin`` (cerrado por defecto) y ``test_acceso`` falla si aparece una sin declarar:

- ``publico``: salud y el propio login. Nunca piden sesión.
- ``parcial``: con una sesión a medias (falta el código de doble factor o activarlo).
- ``sesion``: cualquier usuario con sesión completa (admin u operador): perfil, estado del acceso y lo que se ve en
  todas las pantallas (estado de la cuenta de correo en el menú, la campana de avisos).
- una tupla de pestañas (Fase 2, catálogo en ``src/compartido/pestanas.json``): el usuario entra si tiene al menos
  una; sin ninguna, 403. Los administradores entran siempre. Usuarios, Conectores, Correos > Correo y Configuración > Acceso son ``solo_admin``:
  no se asignan a operadores, así que esos endpoints quedan solo para administradores.
- ``admin``: solo administradores (lo que no esté declarado).

Con el login apagado nadie inicia sesión: cada petición es del usuario ``sistema`` (con permisos de administrador).
Un 401 por falta de sesión lleva ``X-Nexora-Sesion: requerida`` para no confundirlo con "sin cuenta de correo" (que
también es 401).
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Awaitable, Callable, Literal, Union

from fastapi import APIRouter, HTTPException, Query, Request, Response
from starlette.routing import Match
from starlette.types import ASGIApp, Receive, Scope, Send

from . import contexto_usuario
from . import pestanas as catalogo_pestanas
from .marca import NOMBRE_PRODUCTO
from pydantic import BaseModel, ConfigDict, Field

from .acceso import (MAX_POR_PAGINA, POR_PAGINA, CambioContrasenaRequest, CodigoRequest, ConfigAccesoRequest, ContrasenaRequest, ErrorAcceso, LoginRequest, PerfilRequest, ServicioAcceso,
                     UsuarioEdicionRequest, UsuarioNuevoRequest, usuario_publico)
from .repos.usuarios import RepoPropietarios

logger = logging.getLogger("nexora.acceso")

COOKIE = "nexora_sesion"
CABECERA_SESION = "X-Nexora-Sesion"
# Consultas automáticas del frontend (estado del ciclo, contadores, recarga silenciosa de la bandeja): con "1" se
# validan pero no cuentan como actividad del usuario.
CABECERA_AUTOMATICA = "X-Nexora-Automatica"
# Segundos que le quedan a la sesión (inactividad o tope absoluto, lo que llegue antes), en cada respuesta con sesión.
CABECERA_VENCE = "X-Nexora-Vence-En"

Nivel = Literal["publico", "parcial", "sesion", "admin"]
Permiso = Union[Nivel, tuple[str, ...]]

# Pestañas (ids del catálogo). Las lecturas de configuración van ligadas a las pestañas operativas que las usan.
CORREOS, EXTRACCION, CAPTURA, ENVIOS = ("correos",), ("extraccion",), ("captura",), ("envios",)
TIPOS, AUTOMATIZACION = ("config.tipos-documento",), ("config.automatizacion",)
ACCESO, USUARIOS, IA = ("config.acceso",), ("usuarios",), ("config.ia",)
# Conectores (barra lateral, debajo de Usuarios): solo administradores.
CONECTORES = ("conectores",)
# Correos > Correo: la cuenta de correo (servidor, contraseña). Solo administradores.
CUENTA_CORREO = ("correo.cuenta",)

PERMISOS: dict[tuple[str, str], Permiso] = {
    # --- Públicos: salud y el propio login ---
    ("GET", "/api/health"): "publico",
    ("GET", "/api/salud/db"): "publico",
    ("GET", "/api/acceso/estado"): "publico",
    ("POST", "/api/acceso/login"): "publico",
    ("POST", "/api/acceso/logout"): "publico",
    # "Seguir conectado" y la actividad local del usuario (teclado, clics, scroll): renueva la sesión.
    ("POST", "/api/acceso/seguir"): "sesion",
    # Catálogo de pestañas (la pantalla Usuarios y el menú).
    ("GET", "/api/acceso/pestanas"): "sesion",
    # --- Doble factor con la sesión a medias (falta el código o activarlo); el servicio revisa el estado ---
    ("POST", "/api/acceso/login/codigo"): "parcial",
    ("POST", "/api/perfil/doble-factor/iniciar"): "parcial",
    ("POST", "/api/perfil/doble-factor/activar"): "parcial",
    ("POST", "/api/perfil/doble-factor/codigos"): "sesion",
    ("POST", "/api/perfil/doble-factor/quitar"): "sesion",
    # --- Usuarios y Configuración > Acceso: pestañas solo_admin ---
    ("DELETE", "/api/usuarios/{usuario_id}/doble-factor"): USUARIOS,
    ("GET", "/api/acceso/config"): ACCESO,
    ("PUT", "/api/acceso/config"): ACCESO,
    ("GET", "/api/usuarios"): USUARIOS,
    ("POST", "/api/usuarios"): USUARIOS,
    ("PUT", "/api/usuarios/{usuario_id}"): USUARIOS,
    ("DELETE", "/api/usuarios/{usuario_id}"): USUARIOS,
    ("POST", "/api/usuarios/{usuario_id}/contrasena"): USUARIOS,
    ("GET", "/api/usuarios/cuentas"): USUARIOS,
    ("PUT", "/api/usuarios/cuentas"): USUARIOS,
    # --- Mi perfil: cada quien el suyo ---
    ("GET", "/api/perfil"): "sesion",
    ("PUT", "/api/perfil"): "sesion",
    ("POST", "/api/perfil/contrasena"): "sesion",
    # --- Correos > Correo (solo admin): la cuenta de correo; se prueba la conexión al guardar ---
    ("GET", "/api/correo/configuracion"): CUENTA_CORREO,
    ("PUT", "/api/correo/configuracion"): CUENTA_CORREO,
    ("POST", "/api/correo/probar"): CUENTA_CORREO,
    # --- Configuración de IA (solo admin): clave, modelo, prueba de conexión. La extracción lee el estado ---
    ("GET", "/api/gemini/status"): EXTRACCION + IA,
    ("POST", "/api/gemini/config"): IA,
    ("DELETE", "/api/gemini/config"): IA,
    ("POST", "/api/gemini/probar"): IA,
    ("GET", "/api/gemini/modelos"): IA,
    ("GET", "/api/gemini/llamadas"): IA,
    ("POST", "/api/gemini/modelos/buscar"): IA,
    ("PUT", "/api/gemini/comparar-auto"): IA,
    ("GET", "/api/configuracion/remitentes"): CORREOS + CUENTA_CORREO,
    ("PUT", "/api/configuracion/remitentes"): CUENTA_CORREO,
    # --- Conectores (pestaña propia, solo admin). Los headers sensibles nunca se devuelven ---
    # Tipos de documento elige el conector de cada tipo: también lista los conectores.
    ("GET", "/api/conectores"): CONECTORES + TIPOS,
    ("POST", "/api/conectores"): CONECTORES,
    ("PUT", "/api/conectores/{conector_id}"): CONECTORES,
    ("PUT", "/api/conectores/{conector_id}/activo"): CONECTORES,
    ("PUT", "/api/conectores/{conector_id}/por-defecto"): CONECTORES,
    ("DELETE", "/api/conectores/{conector_id}"): CONECTORES,
    ("POST", "/api/conectores/probar"): CONECTORES,
    # «Cargar imagen»: la IA propone la estructura del cuerpo a partir de una captura (no guarda nada).
    ("POST", "/api/conectores/estructura-desde-imagen"): CONECTORES,
    # --- Configuración > Tipos de documento (y campos que se capturan) ---
    ("GET", "/api/configuracion/campos"): EXTRACCION + TIPOS,
    ("PUT", "/api/configuracion/campos"): TIPOS,
    ("POST", "/api/configuracion/campos/sugerir"): TIPOS,
    ("GET", "/api/tipos"): EXTRACCION + CAPTURA + TIPOS,
    ("POST", "/api/tipos"): TIPOS,
    ("PUT", "/api/tipos/{tipo_id}"): TIPOS,
    ("POST", "/api/tipos/{tipo_id}/versiones"): TIPOS,
    ("PUT", "/api/tipos/{tipo_id}/estructuras/{estructura_id}/version-activa"): TIPOS,
    ("POST", "/api/tipos/{tipo_id}/estructuras"): TIPOS,
    ("PUT", "/api/tipos/{tipo_id}/estructuras/{estructura_id}"): TIPOS,
    ("POST", "/api/tipos/{tipo_id}/restaurar-plantilla"): TIPOS,
    ("POST", "/api/tipos/{tipo_id}/sugerencias/{accion}"): TIPOS,
    ("GET", "/api/tipos/documentos"): TIPOS,
    ("POST", "/api/tipos/sugerir"): TIPOS,
    ("POST", "/api/tipos/configurar-documento"): TIPOS,
    # Mapeo manual = estructura del cuerpo de cada tipo (conector, árbol de propiedades y versiones).
    # Catálogo de tipos de siniestro del Aviso de siniestro (nombre, palabras clave, activo y plantilla): solo administradores.
    # Elegir el tipo de siniestro al capturar un aviso: solo lectura de las plantillas.
    ("GET", "/api/siniestros/plantillas"): EXTRACCION + CAPTURA,
    ("GET", "/api/siniestros"): "admin",
    ("POST", "/api/siniestros"): "admin",
    ("PUT", "/api/siniestros/{clave}"): "admin",
    ("POST", "/api/siniestros/{clave}/versiones"): "admin",
    ("PUT", "/api/siniestros/{clave}/version-activa"): "admin",
    ("GET", "/api/tipos/{tipo_id}/cuerpo"): TIPOS,
    ("PUT", "/api/tipos/{tipo_id}/cuerpo"): TIPOS,
    ("GET", "/api/tipos/{tipo_id}/cuerpo/versiones/{numero}"): TIPOS,
    ("PUT", "/api/tipos/{tipo_id}/cuerpo/version-activa"): TIPOS,
    ("POST", "/api/tipos/{tipo_id}/cuerpo/vista-previa"): TIPOS,
    # --- Configuración > Automatización ---
    ("PUT", "/api/automatico"): AUTOMATIZACION,
    ("PUT", "/api/automatico/envio"): AUTOMATIZACION,
    ("PUT", "/api/automatico/intervalo"): AUTOMATIZACION,
    ("POST", "/api/automatico/revisar"): CORREOS + AUTOMATIZACION,
    # --- Lo que se ve en todas las pantallas: la cuenta de correo (menú) y la campana de avisos ---
    ("GET", "/api/correo/estado"): "sesion",
    ("GET", "/api/automatico/estado"): "sesion",
    ("POST", "/api/automatico/avisos/leidos"): "sesion",
    # --- Correos ---
    ("GET", "/api/correo/carpetas"): CORREOS,
    ("POST", "/api/correo/sincronizar"): CORREOS,
    ("GET", "/api/correo/mensajes"): CORREOS,
    ("GET", "/api/correo/mensajes/{message_id}"): CORREOS + EXTRACCION,
    ("GET", "/api/correo/mensajes/{message_id}/adjuntos/{attachment_id}"): CORREOS + EXTRACCION + CAPTURA,
    ("GET", "/api/clasificaciones"): CORREOS,
    # Correos vistos (por usuario) para la insignia y los puntos rojos de pendientes.
    ("GET", "/api/correos/vistos"): CORREOS,
    ("POST", "/api/correos/vistos"): CORREOS,
    ("POST", "/api/correos/vistos/todos"): CORREOS,
    ("PUT", "/api/clasificaciones/{message_id}"): CORREOS,
    ("DELETE", "/api/clasificaciones/{message_id}"): CORREOS,
    ("POST", "/api/clasificaciones/migrar"): CORREOS,
    # --- Extracción (la captura manual abre y guarda las mismas extracciones) ---
    ("POST", "/api/gemini/extract"): EXTRACCION,
    ("POST", "/api/gemini/campos"): EXTRACCION,
    ("GET", "/api/extracciones"): CORREOS + EXTRACCION + CAPTURA,
    # Vista de flujo del documento: se abre desde la revisión (Extracción), desde Envíos y desde Correos.
    ("GET", "/api/documentos/{message_id}/{part_id}/flujo"): CORREOS + EXTRACCION + ENVIOS,
    ("GET", "/api/extracciones/{message_id}/{part_id}"): EXTRACCION + CAPTURA,
    ("PUT", "/api/extracciones/{message_id}/{part_id}"): EXTRACCION + CAPTURA,
    ("POST", "/api/extracciones/{message_id}/{part_id}/comparar"): EXTRACCION + CAPTURA,
    ("POST", "/api/extracciones/{message_id}/{part_id}/reprocesar-version"): EXTRACCION + CAPTURA,
    ("POST", "/api/extracciones/{message_id}/{part_id}/eliminar"): EXTRACCION + CAPTURA,
    ("POST", "/api/extracciones/{message_id}/{part_id}/enviar/vista-previa"): EXTRACCION + CAPTURA,
    ("POST", "/api/extracciones/{message_id}/{part_id}/enviar"): EXTRACCION + CAPTURA,
    ("GET", "/api/extracciones/{message_id}/{part_id}/reenvio/{intento_id}"): EXTRACCION + CAPTURA,
    ("POST", "/api/extracciones/{message_id}/{part_id}/reenviar"): EXTRACCION + CAPTURA,
    # --- Captura manual (bandeja) ---
    ("GET", "/api/bandeja"): CAPTURA,
    ("POST", "/api/documentos/{message_id}/{part_id}/reintentar"): CAPTURA,
    ("POST", "/api/bandeja/{message_id}/{part_id}/reprocesar"): CAPTURA,
    ("POST", "/api/bandeja/{message_id}/{part_id}/descartar"): CAPTURA,
    ("GET", "/api/documentos/{message_id}/{part_id}/eventos"): CAPTURA + ENVIOS,
    ("GET", "/api/documentos/{message_id}/{part_id}/original"): EXTRACCION + CAPTURA + ENVIOS,
    ("GET", "/api/eventos"): CAPTURA + ENVIOS,
    # --- Envíos ---
    ("GET", "/api/envios"): ENVIOS,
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


def nivel_de(metodo: str, ruta: str) -> Permiso:
    return PERMISOS.get((metodo.upper(), ruta), "admin")


def permitido(permiso: Permiso, rol: str | None, pestanas: list[str] | tuple[str, ...]) -> bool:
    """Si un usuario con sesión completa puede usar un endpoint (sin contar ``publico``/``parcial``)."""
    if rol == "admin":
        return True
    if permiso == "sesion":
        return True
    if isinstance(permiso, tuple):
        return bool(set(permiso) & set(pestanas))
    return False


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
        nivel: Permiso = "sesion" if plantilla is None else nivel_de(scope["method"], plantilla)
        cookie = Request(scope).cookies.get(COOKIE)
        from starlette.concurrency import run_in_threadpool

        renovar = _cabecera(scope, CABECERA_AUTOMATICA) != "1"
        validada, motivo = await run_in_threadpool(lambda: servicio.comprobar(cookie, renovar=renovar)) if cookie else (None, None)
        actor = actor_de(*validada) if validada else None
        if nivel != "publico":
            if actor is None:
                if motivo == "vencida":
                    await _respuesta(send, 401, "sesion_vencida", "Tu sesión se cerró por inactividad. Inicia sesión de nuevo.", {CABECERA_SESION: "vencida"})
                else:
                    await _respuesta(send, 401, "sesion_requerida", "Inicia sesión para continuar.", {CABECERA_SESION: "requerida"})
                return
            if actor["sesion_estado"] in ESTADOS_PARCIALES and nivel != "parcial":
                await _respuesta(send, 401, actor["sesion_estado"], "Completa el doble factor para continuar.", {CABECERA_SESION: actor["sesion_estado"]})
                return
            if nivel != "parcial" and actor.get("rol") != "admin" and nivel != "sesion":
                pestanas = await run_in_threadpool(servicio.pestanas_de, validada[0]) if isinstance(nivel, tuple) else []
                if not permitido(nivel, actor.get("rol"), pestanas):
                    await _respuesta(send, 403, "sin_permiso", "Tu usuario no tiene permiso para esta pestaña o acción.")
                    return
        # Con el login encendido nunca se actúa como "sistema": sin sesión, el contexto es "anónimo" (sin permisos).
        token = contexto_usuario.fijar(actor or ANONIMO)
        enviar = send
        if validada:
            vence_en = str(validada[1].get("vence_en", ""))

            async def enviar(mensaje: Any) -> None:
                if mensaje.get("type") == "http.response.start":
                    mensaje = {**mensaje, "headers": [*mensaje.get("headers", []), (CABECERA_VENCE.lower().encode(), vence_en.encode())]}
                await send(mensaje)
        try:
            await self.app(scope, receive, enviar)
        finally:
            contexto_usuario.restaurar(token)


def _cabecera(scope: Scope, nombre: str) -> str | None:
    buscada = nombre.lower().encode()
    for clave, valor in scope.get("headers", []):
        if clave == buscada:
            return valor.decode("latin-1").strip()
    return None


# Petición pública con el login encendido y sin sesión: no es "sistema" (no tiene permisos de nada).
ANONIMO: dict[str, Any] = {"id": None, "usuario": "anonimo", "nombre": "Sin sesión", "correo": None, "rol": "ninguno", "sistema": False, "sesion_estado": None, "token_hash": None}


def _error(error: ErrorAcceso) -> HTTPException:
    return HTTPException(status_code=error.estado_http, detail={"code": error.codigo, "message": str(error)})


def _ip(request: Request) -> str | None:
    return request.client.host if request.client else None


class AsignarCuentaRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    correo: str = Field(min_length=3, max_length=254)
    # Sin usuario: la cuenta queda sin asignar (solo la ven los administradores).
    usuario_id: str | None = Field(default=None, max_length=40)


def crear_rutas(servicio: Callable[[], ServicioAcceso], propietarios: Callable[[], RepoPropietarios], cuentas: Callable[[], list[dict[str, Any]]]) -> APIRouter:
    rutas = APIRouter()

    def estado_para(usuario: dict[str, Any], estado_sesion: str) -> dict[str, Any]:
        config = servicio().config.leer()
        return {"habilitado": config["habilitado"], "autenticado": estado_sesion == "activa", "estado_sesion": estado_sesion,
                "usuario": usuario_publico(usuario) | {"sistema": False, "superadmin": servicio().es_superadmin({"id": usuario.get("id")})},
                "exigir_doble_factor": config["exigir_doble_factor"],
                "pestanas": servicio().pestanas_de(usuario) if estado_sesion == "activa" else []}

    @rutas.get("/api/acceso/estado")
    def estado_acceso() -> dict[str, Any]:
        """Si el login está encendido y quién es el usuario de esta sesión (o ``sistema`` si está apagado)."""
        config = servicio().config.leer()
        actor = contexto_usuario.usuario_actual()
        if not config["habilitado"]:
            # Con el login apagado, "sistema" puede todo (también lo del SuperAdmin).
            return {"habilitado": False, "autenticado": True, "estado_sesion": "activa",
                    "usuario": {k: actor.get(k) for k in ("id", "usuario", "nombre", "correo", "rol")} | {"sistema": True, "doble_factor": False, "superadmin": True},
                    "exigir_doble_factor": config["exigir_doble_factor"], "pestanas": list(catalogo_pestanas.IDS)}
        if actor.get("usuario") == "anonimo" or actor.get("id") is None:
            return {"habilitado": True, "autenticado": False, "estado_sesion": None, "usuario": None, "exigir_doble_factor": config["exigir_doble_factor"], "pestanas": []}
        usuario = servicio().usuarios.obtener(str(actor["id"]))
        if usuario is None:
            return {"habilitado": True, "autenticado": False, "estado_sesion": None, "usuario": None, "exigir_doble_factor": config["exigir_doble_factor"], "pestanas": []}
        return estado_para(usuario, str(actor.get("sesion_estado") or "activa"))

    @rutas.post("/api/acceso/login")
    def iniciar_sesion(payload: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
        if not servicio().config.leer()["habilitado"]:
            raise HTTPException(status_code=409, detail={"code": "login_apagado", "message": f"El login está apagado: {NOMBRE_PRODUCTO} no pide usuario y contraseña."})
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

    @rutas.get("/api/acceso/pestanas")
    def catalogo() -> dict[str, Any]:
        """El catálogo de pestañas (el mismo archivo que importa el frontend)."""
        return {"pestanas": catalogo_pestanas.CATALOGO}

    @rutas.post("/api/acceso/seguir")
    def seguir_conectado() -> dict[str, Any]:
        """La renovación la hace el middleware (no es una consulta automática); aquí solo se informa cuánto queda."""
        actor = contexto_usuario.usuario_actual()
        token_hash = actor.get("token_hash")
        sesion = servicio().sesiones.obtener(token_hash) if token_hash else None
        if sesion is None:
            return {"vence_en": None}
        vence_en = (servicio().vencimiento(sesion) - servicio().reloj()).total_seconds()
        return {"vence_en": max(0, int(vence_en))}

    @rutas.get("/api/acceso/config")
    def leer_config() -> dict[str, Any]:
        return servicio().leer_config()

    @rutas.put("/api/acceso/config")
    def guardar_config(payload: ConfigAccesoRequest) -> dict[str, Any]:
        try:
            return servicio().guardar_config(payload, contexto_usuario.usuario_actual())
        except ErrorAcceso as error:
            raise _error(error) from error

    @rutas.post("/api/usuarios")
    def crear_usuario(payload: UsuarioNuevoRequest) -> dict[str, Any]:
        try:
            return {"usuario": servicio().crear_usuario(payload, contexto_usuario.usuario_actual())}
        except ValueError as error:
            raise HTTPException(status_code=422, detail={"code": "datos_invalidos", "message": str(error)}) from error
        except ErrorAcceso as error:
            raise _error(error) from error

    @rutas.get("/api/usuarios")
    def listar_usuarios(pagina: int = Query(1, ge=1, le=100000), por_pagina: int = Query(POR_PAGINA, ge=1, le=MAX_POR_PAGINA),
                        buscar: str = Query("", max_length=150)) -> dict[str, Any]:
        """Tablero paginado: ``{usuarios, total, pagina, por_pagina}``; ``buscar`` filtra por correo o nombre (LIKE)."""
        return servicio().listar_usuarios(pagina, por_pagina, buscar)

    # Antes de /api/usuarios/{usuario_id}: si no, "cuentas" se tomaría como un id.
    @rutas.get("/api/usuarios/cuentas")
    def listar_cuentas() -> dict[str, Any]:
        """La cuenta de correo y a qué usuario pertenece (sin asignar: solo admins)."""
        duenos = propietarios().todos()
        # "usuarios": todos los que se pueden elegir como dueño (el tablero viene paginado y no sirve para la lista).
        return {"cuentas": [{**cuenta, "usuario_id": duenos.get(str(cuenta["correo"]).lower())} for cuenta in cuentas()],
                "usuarios": servicio().opciones_usuarios()}

    @rutas.put("/api/usuarios/cuentas")
    def asignar_cuenta(payload: AsignarCuentaRequest) -> dict[str, Any]:
        correo = payload.correo.strip().lower()
        if correo not in {str(cuenta["correo"]).lower() for cuenta in cuentas()}:
            raise HTTPException(status_code=404, detail={"code": "no_existe", "message": "Esa cuenta de correo no está conectada."})
        destino = None
        if payload.usuario_id:
            destino = servicio().usuarios.obtener(payload.usuario_id)
            if destino is None or destino.get("eliminado_en"):
                raise HTTPException(status_code=404, detail={"code": "no_existe", "message": "No existe ese usuario."})
        propietarios().asignar(correo, payload.usuario_id)
        servicio().evento("cuenta_asignada", f"Cuenta {correo} asignada a {destino['usuario'] if destino else 'nadie (solo administradores)'}.",
                          usuario=contexto_usuario.usuario_actual().get("usuario"), cuenta=correo)
        return listar_cuentas()

    @rutas.put("/api/usuarios/{usuario_id}")
    def editar_usuario(usuario_id: str, payload: UsuarioEdicionRequest) -> dict[str, Any]:
        try:
            return {"usuario": servicio().editar_usuario(usuario_id, payload, contexto_usuario.usuario_actual())}
        except ValueError as error:
            raise HTTPException(status_code=422, detail={"code": "datos_invalidos", "message": str(error)}) from error
        except ErrorAcceso as error:
            raise _error(error) from error

    @rutas.delete("/api/usuarios/{usuario_id}")
    def eliminar_usuario(usuario_id: str) -> dict[str, Any]:
        """Borrado lógico (ver ``ServicioAcceso.eliminar_usuario``). Sus cuentas de correo quedan sin asignar (las ven
        los administradores) para que nadie las pierda de vista."""
        actor = contexto_usuario.usuario_actual()
        try:
            eliminado = servicio().eliminar_usuario(usuario_id, actor)
        except ErrorAcceso as error:
            raise _error(error) from error
        for correo, dueno in propietarios().todos().items():
            if str(dueno) == str(usuario_id):
                propietarios().asignar(correo, None)
                servicio().evento("cuenta_asignada", f"Cuenta {correo} sin asignar: su usuario se eliminó.", usuario=actor.get("usuario"), cuenta=correo)
        return {"usuario": eliminado}

    @rutas.post("/api/usuarios/{usuario_id}/contrasena")
    def restablecer_contrasena(usuario_id: str, payload: ContrasenaRequest) -> dict[str, Any]:
        try:
            return {"usuario": servicio().restablecer_contrasena(usuario_id, payload, contexto_usuario.usuario_actual())}
        except ValueError as error:
            raise HTTPException(status_code=422, detail={"code": "datos_invalidos", "message": str(error)}) from error
        except ErrorAcceso as error:
            raise _error(error) from error

    @rutas.get("/api/perfil")
    def ver_perfil() -> dict[str, Any]:
        try:
            return {"usuario": servicio().perfil(contexto_usuario.usuario_actual())}
        except ErrorAcceso as error:
            raise _error(error) from error

    @rutas.put("/api/perfil")
    def editar_perfil(payload: PerfilRequest) -> dict[str, Any]:
        try:
            return {"usuario": servicio().editar_perfil(payload, contexto_usuario.usuario_actual())}
        except ErrorAcceso as error:
            raise _error(error) from error

    @rutas.post("/api/perfil/contrasena")
    def cambiar_contrasena(payload: CambioContrasenaRequest) -> dict[str, Any]:
        try:
            return {"usuario": servicio().cambiar_contrasena(payload, contexto_usuario.usuario_actual())}
        except ValueError as error:
            raise HTTPException(status_code=422, detail={"code": "datos_invalidos", "message": str(error)}) from error
        except ErrorAcceso as error:
            raise _error(error) from error

    @rutas.post("/api/acceso/login/codigo")
    def verificar_codigo(payload: CodigoRequest) -> dict[str, Any]:
        """Segundo paso del login (sesión a medias): código de 6 dígitos o un código de respaldo."""
        try:
            usuario, estado = servicio().verificar_codigo(contexto_usuario.usuario_actual(), payload.codigo)
        except ErrorAcceso as error:
            raise _error(error) from error
        return estado_para(usuario, estado)

    @rutas.post("/api/perfil/doble-factor/iniciar")
    def iniciar_doble_factor() -> dict[str, Any]:
        try:
            return servicio().iniciar_doble_factor(contexto_usuario.usuario_actual())
        except ErrorAcceso as error:
            raise _error(error) from error

    @rutas.post("/api/perfil/doble-factor/activar")
    def activar_doble_factor(payload: CodigoRequest) -> dict[str, Any]:
        try:
            usuario, codigos = servicio().activar_doble_factor(contexto_usuario.usuario_actual(), payload.codigo)
        except ErrorAcceso as error:
            raise _error(error) from error
        return {"usuario": usuario, "codigos_respaldo": codigos}

    @rutas.post("/api/perfil/doble-factor/codigos")
    def regenerar_codigos(payload: ContrasenaRequest) -> dict[str, Any]:
        try:
            return {"codigos_respaldo": servicio().regenerar_codigos(contexto_usuario.usuario_actual(), payload.contrasena)}
        except ErrorAcceso as error:
            raise _error(error) from error

    @rutas.post("/api/perfil/doble-factor/quitar")
    def quitar_doble_factor(payload: ContrasenaRequest) -> dict[str, Any]:
        try:
            return {"usuario": servicio().quitar_doble_factor(contexto_usuario.usuario_actual(), payload.contrasena)}
        except ErrorAcceso as error:
            raise _error(error) from error

    @rutas.delete("/api/usuarios/{usuario_id}/doble-factor")
    def quitar_doble_factor_de(usuario_id: str) -> dict[str, Any]:
        try:
            return {"usuario": servicio().quitar_doble_factor_de(usuario_id, contexto_usuario.usuario_actual())}
        except ErrorAcceso as error:
            raise _error(error) from error

    return rutas
