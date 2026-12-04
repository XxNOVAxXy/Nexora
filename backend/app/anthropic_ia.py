"""Proveedor de IA «Claude (Anthropic)» por HTTP directo (httpx, sin el SDK de Anthropic).

Lo que usa este módulo se confirmó en la documentación oficial (platform.claude.com/docs, consultada el 2026-12-03):

- URL base ``https://api.anthropic.com``; cabeceras ``x-api-key``, ``anthropic-version`` y ``content-type: application/json``.
- ``anthropic-version``: la más reciente es ``2026-10-21`` (api/versioning). En esa versión ``temperature``, ``top_p`` y
  ``top_k`` ya no existen: mandarlos da 400 en todos los modelos (api/migration-2026-10-21). Por eso, por omisión, NO se
  manda ``temperature``.
- ``GET /v1/models``: paginación con ``limit`` (1 a 1000), ``after_id``/``before_id``, y ``has_more``/``first_id``/
  ``last_id``; cada modelo trae ``lifecycle`` (active, deprecated o retired) y ``capabilities`` con
  ``image_input.supported``, ``pdf_input.supported`` y ``structured_outputs.supported`` (api/models/list).
- ``POST /v1/messages``: bloques ``{"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
  "data": ...}}`` y ``{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": ...}}`` antes del
  texto (build-with-claude/pdf-support y vision); salida JSON con ``output_config.format = {"type": "json_schema",
  "schema": ...}``, sin cabecera beta, y el JSON llega en el bloque ``text`` (build-with-claude/structured-outputs).
- Errores: cuerpo ``{"type": "error", "error": {"type", "message"}, "request_id"}``; 400 invalid_request_error,
  401 authentication_error, 403 permission_error, 404 not_found_error, 413 request_too_large, 429 rate_limit_error,
  500 api_error, 504 timeout_error y 529 overloaded_error; ``x-should-retry`` y ``retry-after`` (api/errors).

Variables de entorno (todas opcionales):

- ``ANTHROPIC_BASE_URL``: otro servidor (un proxy o el servidor simulado de las pruebas). Por omisión, la URL oficial.
- ``ANTHROPIC_VERSION``: la cabecera ``anthropic-version``. Por omisión ``2026-10-21``.
- ``ANTHROPIC_TEMPERATURA``: vacía (por omisión) = no se manda ``temperature``. Un número la manda; solo lo aceptan la
  versión ``2023-06-01`` y los modelos que admiten otros valores (la API responde 400 si no).
- ``ANTHROPIC_MAX_TOKENS`` (16000) y ``ANTHROPIC_TIMEOUT_SEGUNDOS`` (120, de 5 a 600) por intento.

Nunca se escriben en el log la API key, el documento, el prompt ni la respuesta: solo el modelo, el código, el estado
HTTP y el ``request_id``.
"""

from __future__ import annotations

import base64
import logging
import os
from typing import Any

import httpx

from .cuerpo_html import es_cuerpo, partes_para_ia
from .gemini import (
    CODIGO_LLAVE_INVALIDA,
    GeminiRequestError,
    StatementExtraction,
    _extraction_prompt,
    _sin_clave,
    _uso_local,
)

logger = logging.getLogger("nexora.anthropic")

PROVEEDOR = "anthropic"
NOMBRE = "Claude"
URL_OFICIAL = "https://api.anthropic.com"
VERSION_PREDETERMINADA = "2026-10-21"
MAX_TOKENS_PREDETERMINADO = 16000
TIMEOUT_PREDETERMINADO = 120
PRUEBA_TIMEOUT_SEGUNDOS = 20
PAGINA_MODELOS = 1000
MAX_PAGINAS = 20
MIMES_IMAGEN = {"image/png", "image/jpeg", "image/webp", "image/gif"}
# Esquema mínimo de la prueba: así la prueba usa los mismos parámetros que la extracción (salida JSON y, si está
# configurada, temperature) y un modelo o versión que los rechace falla al elegirlo, no con el primer documento.
ESQUEMA_PRUEBA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}


def base_url() -> str:
    return (os.getenv("ANTHROPIC_BASE_URL", "").strip() or URL_OFICIAL).rstrip("/")


def es_url_oficial() -> bool:
    """Solo una llamada a la API real cuenta para quitar la etiqueta «Sin verificar con una llave real»."""
    return base_url() == URL_OFICIAL


def version_api() -> str:
    return os.getenv("ANTHROPIC_VERSION", "").strip() or VERSION_PREDETERMINADA


def temperatura() -> float | None:
    valor = os.getenv("ANTHROPIC_TEMPERATURA", "").strip()
    if not valor:
        return None
    try:
        return max(0.0, min(float(valor), 1.0))
    except ValueError:
        logger.warning("ANTHROPIC_TEMPERATURA no es un número (%r); no se manda temperature.", valor)
        return None


def _entero_env(nombre: str, predeterminado: int, minimo: int, maximo: int) -> int:
    valor = os.getenv(nombre, "").strip()
    try:
        numero = int(valor) if valor else predeterminado
    except ValueError:
        logger.warning("%s no es un entero (%r); se usa %d.", nombre, valor, predeterminado)
        numero = predeterminado
    return max(minimo, min(numero, maximo))


def max_tokens() -> int:
    return _entero_env("ANTHROPIC_MAX_TOKENS", MAX_TOKENS_PREDETERMINADO, 16, 128000)


def timeout_segundos() -> int:
    return _entero_env("ANTHROPIC_TIMEOUT_SEGUNDOS", TIMEOUT_PREDETERMINADO, 5, 600)


def _cabeceras(api_key: str) -> dict[str, str]:
    return {"x-api-key": api_key, "anthropic-version": version_api(), "content-type": "application/json"}


def _opcionales() -> dict[str, Any]:
    temp = temperatura()
    return {} if temp is None else {"temperature": temp}


# --- Esquema JSON (salida estructurada) ---------------------------------------------------------------------------

def esquema_json(modelo: Any) -> dict[str, Any]:
    """Esquema de Pydantic → el que acepta ``output_config.format``: todo objeto con ``additionalProperties: false`` y
    sin ``title`` (solo es descriptivo). ``$defs``/``$ref``, ``default`` y ``required`` sí están soportados."""
    return _ajustar(modelo.model_json_schema())


def _ajustar(nodo: Any) -> Any:
    if isinstance(nodo, list):
        return [_ajustar(valor) for valor in nodo]
    if not isinstance(nodo, dict):
        return nodo
    salida = {clave: _ajustar(valor) for clave, valor in nodo.items() if not (clave == "title" and isinstance(valor, str))}
    if salida.get("type") == "object" or "properties" in salida:
        salida["additionalProperties"] = False
    return salida


# --- Peticiones ---------------------------------------------------------------------------------------------------

def _contenido(data: bytes, mime_type: str, prompt: str, solo_texto: bool) -> list[dict[str, Any]]:
    """Bloques del mensaje: el documento (PDF como ``document``, imagen como ``image``, cuerpo del correo como texto y
    sus imágenes) y al final el prompt."""
    if es_cuerpo(data):
        texto, imagenes = partes_para_ia(data)
        bloques: list[dict[str, Any]] = [{"type": "text", "text": texto}]
        if not solo_texto:
            bloques += [_imagen(imagen, mime) for imagen, mime in imagenes if mime in MIMES_IMAGEN]
    elif mime_type == "application/pdf":
        bloques = [{"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": base64.b64encode(data).decode("ascii")}}]
    elif mime_type in MIMES_IMAGEN:
        bloques = [_imagen(data, mime_type)]
    else:
        raise GeminiRequestError(f"Tipo MIME no soportado para Claude: {mime_type}.", code="unsupported_mime", status_code=415)
    return [*bloques, {"type": "text", "text": prompt}]


def _imagen(data: bytes, mime_type: str) -> dict[str, Any]:
    return {"type": "image", "source": {"type": "base64", "media_type": mime_type, "data": base64.b64encode(data).decode("ascii")}}


def _post_mensajes(api_key: str, cuerpo: dict[str, Any], modelo: str, segundos: float) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=segundos) as cliente:
            respuesta = cliente.post(f"{base_url()}/v1/messages", headers=_cabeceras(api_key), json=cuerpo)
    except httpx.TimeoutException as error:
        raise _error_red(error, modelo) from error
    except httpx.HTTPError as error:
        raise _error_red(error, modelo) from error
    if respuesta.status_code != 200:
        raise _error_http(respuesta, modelo)
    try:
        datos = respuesta.json()
    except ValueError as error:
        raise GeminiRequestError("Claude devolvió una respuesta que no es JSON.", code="invalid_response") from error
    if not isinstance(datos, dict):
        raise GeminiRequestError("Claude devolvió una respuesta inesperada.", code="invalid_response")
    return datos


def llamar(api_key: str, model: str, data: bytes, mime_type: str, filename: str, prompt: str | None = None, schema: Any = StatementExtraction,
           espera_ms: int | None = None, solo_texto: bool = False) -> str:
    """Misma forma que ``gemini._call_gemini_sdk``: manda el documento y el prompt, y devuelve el texto (JSON)."""
    segundos = float(timeout_segundos()) if espera_ms is None else max(1.0, min(espera_ms / 1000, float(timeout_segundos())))
    cuerpo: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens(),
        "messages": [{"role": "user", "content": _contenido(data, mime_type, prompt if prompt is not None else _extraction_prompt(filename), solo_texto)}],
        **_opcionales(),
    }
    if schema is not None:
        cuerpo["output_config"] = {"format": {"type": "json_schema", "schema": esquema_json(schema)}}
    datos = _post_mensajes(api_key, cuerpo, model, segundos)
    _registrar_uso(model, datos)
    _verificar_finalizacion(datos)
    texto = "".join(bloque.get("text", "") for bloque in datos.get("content") or [] if isinstance(bloque, dict) and bloque.get("type") == "text")
    if not texto.strip():
        raise GeminiRequestError("Claude devolvió una respuesta vacía.", code="invalid_response")
    return texto


def probar(api_key: str, model: str) -> None:
    """Llamada mínima (sin documento) con los mismos parámetros que la extracción. Falla con GeminiRequestError."""
    cuerpo = {"model": model, "max_tokens": 64, "messages": [{"role": "user", "content": "Responde solo con {\"ok\": true}."}],
              "output_config": {"format": {"type": "json_schema", "schema": ESQUEMA_PRUEBA}}, **_opcionales()}
    datos = _post_mensajes(api_key, cuerpo, model, PRUEBA_TIMEOUT_SEGUNDOS)
    _registrar_uso(model, datos)


def listar_modelos(api_key: str, aptos: bool = True) -> list[dict[str, Any]]:
    """``GET /v1/models`` con paginación. ``aptos``: solo los activos que admiten imagen y PDF (los que sirven para
    leer documentos); sin ``aptos``, todos los que devuelve la API (activos y deprecados). [{id, nombre}]."""
    salida: list[dict[str, Any]] = []
    despues: str | None = None
    try:
        with httpx.Client(timeout=PRUEBA_TIMEOUT_SEGUNDOS) as cliente:
            for _pagina in range(MAX_PAGINAS):
                parametros: dict[str, Any] = {"limit": PAGINA_MODELOS, **({"after_id": despues} if despues else {})}
                respuesta = cliente.get(f"{base_url()}/v1/models", headers=_cabeceras(api_key), params=parametros)
                if respuesta.status_code != 200:
                    raise _error_http(respuesta, "lista de modelos")
                datos = respuesta.json()
                for modelo in datos.get("data") or []:
                    if isinstance(modelo, dict) and modelo.get("id") and (not aptos or es_apto(modelo)):
                        salida.append({"id": str(modelo["id"]), "nombre": str(modelo.get("display_name") or modelo["id"])})
                despues = datos.get("last_id")
                if not datos.get("has_more") or not despues:
                    break
    except GeminiRequestError:
        raise
    except httpx.HTTPError as error:
        raise _error_red(error, "lista de modelos") from error
    except ValueError as error:
        raise GeminiRequestError("La lista de modelos de Claude no es JSON.", code="invalid_response") from error
    return salida


def es_apto(modelo: dict[str, Any]) -> bool:
    """Activo y con imagen y PDF. Sin ``capabilities`` (null) no se puede confirmar: queda fuera."""
    capacidades = modelo.get("capabilities")
    if (modelo.get("lifecycle") or "active") != "active" or not isinstance(capacidades, dict):
        return False
    return all(isinstance(capacidades.get(nombre), dict) and capacidades[nombre].get("supported") is True for nombre in ("image_input", "pdf_input"))


# --- Respuesta ----------------------------------------------------------------------------------------------------

def _registrar_uso(model: str, datos: dict[str, Any]) -> None:
    uso = datos.get("usage") if isinstance(datos.get("usage"), dict) else {}
    tokens = {"entrada": uso.get("input_tokens"), "salida": uso.get("output_tokens")}
    _uso_local.tokens = {clave: valor for clave, valor in tokens.items() if isinstance(valor, int)} or None
    logger.info("Claude response model=%s stop_reason=%s output_tokens=%s limit=%d", model, datos.get("stop_reason"), uso.get("output_tokens"), max_tokens())


def _verificar_finalizacion(datos: dict[str, Any]) -> None:
    razon = datos.get("stop_reason")
    if razon in {None, "end_turn", "stop_sequence"}:
        return
    if razon == "max_tokens":
        raise GeminiRequestError(
            "El documento es demasiado largo: la respuesta de Claude se cortó por el límite de salida "
            f"({max_tokens()} tokens, ANTHROPIC_MAX_TOKENS) y no se usó. Ninguna extracción parcial se trata como completa.",
            code="respuesta_truncada", status_code=422)
    if razon == "refusal":
        raise GeminiRequestError("Claude se negó a procesar el documento (stop_reason: refusal); la extracción no se usó.",
                                 code="respuesta_incompleta", status_code=502)
    raise GeminiRequestError(f"Claude terminó la respuesta antes de completarla (motivo: {razon}); la extracción no se usó.",
                             code="respuesta_incompleta", status_code=502)


# --- Errores ------------------------------------------------------------------------------------------------------

def _sin_llave(texto: str) -> str:
    return _sin_clave(texto)[:240]


def _error_http(respuesta: httpx.Response, modelo: str) -> GeminiRequestError:
    estado = respuesta.status_code
    try:
        cuerpo = respuesta.json()
    except ValueError:
        cuerpo = {}
    error = cuerpo.get("error") if isinstance(cuerpo, dict) and isinstance(cuerpo.get("error"), dict) else {}
    tipo = str(error.get("type") or "")
    mensaje_api = _sin_llave(str(error.get("message") or ""))
    detalles = error.get("details") if isinstance(error.get("details"), dict) else {}
    codigo_api = str(detalles.get("error_code") or "")
    reintentar = respuesta.headers.get("x-should-retry", "").strip().lower() != "false"
    traducido = _clasificar(estado, tipo, mensaje_api, codigo_api, modelo, reintentar)
    traducido.estado_http = estado
    # Solo códigos: nunca la key, el documento ni el texto del error (podría repetir parte de la petición).
    logger.warning("Claude error modelo=%s codigo=%s http=%s tipo=%s request_id=%s", modelo, traducido.code, estado, tipo or "-",
                   respuesta.headers.get("request-id") or (cuerpo.get("request_id") if isinstance(cuerpo, dict) else None) or "-")
    return traducido


def _clasificar(estado: int, tipo: str, mensaje: str, codigo_api: str, modelo: str, reintentar: bool) -> GeminiRequestError:
    detalle = f" Detalle de Anthropic: {mensaje}" if mensaje else ""
    if estado in {401, 403}:
        return GeminiRequestError("Llave inválida: la API key de Anthropic no es válida o no tiene permisos. Revísala en Configuración de IA.",
                                  code=CODIGO_LLAVE_INVALIDA, status_code=502)
    if estado == 404:
        return GeminiRequestError(f"El modelo de Claude no está disponible: {modelo}.", code="model_unavailable", status_code=502)
    if estado == 400 and "anthropic-version" in mensaje.lower():
        return GeminiRequestError(f"Anthropic no aceptó la versión de la API «{version_api()}» (cabecera anthropic-version). "
                                  f"Revisa ANTHROPIC_VERSION en el servidor.{detalle}", code="version_api", status_code=502)
    if estado == 400 and not codigo_api:
        return GeminiRequestError(f"Claude rechazó un parámetro de la llamada con el modelo {modelo}.{detalle}",
                                  code="parametros_no_soportados", status_code=502)
    if estado == 400:
        return GeminiRequestError(f"Anthropic rechazó la solicitud ({codigo_api}).{detalle}", code="solicitud_rechazada", status_code=502)
    if estado == 402:
        return GeminiRequestError(f"Anthropic rechazó la solicitud por facturación (402).{detalle}", code="facturacion", status_code=502)
    if estado == 413:
        return GeminiRequestError("El documento es demasiado grande para Claude (413).", code="documento_grande", status_code=413)
    if estado == 429:
        return GeminiRequestError("Claude rechazó la solicitud por límite de velocidad o de gasto (429).", code="quota", status_code=429, retryable=reintentar)
    if estado in {500, 502, 503, 504, 529} or tipo in {"overloaded_error", "api_error", "timeout_error"}:
        motivo = "saturado" if estado == 529 or tipo == "overloaded_error" else "no disponible"
        return GeminiRequestError(f"Claude está {motivo} por ahora ({estado}) con el modelo {modelo}.", code="unavailable", status_code=503, retryable=reintentar)
    return GeminiRequestError(f"No se pudo completar la solicitud a Claude ({estado}).{detalle}", code="request", retryable=False)


def _error_red(error: Exception, modelo: str) -> GeminiRequestError:
    if isinstance(error, httpx.TimeoutException):
        traducido = GeminiRequestError("Claude agotó el tiempo de espera.", code="timeout", status_code=504, retryable=True)
    else:
        traducido = GeminiRequestError("No se pudo conectar con Anthropic: revisa la conexión a internet del servidor.", code="sin_red", status_code=503, retryable=True)
    logger.warning("Claude error modelo=%s codigo=%s tipo=%s", modelo, traducido.code, type(error).__name__)
    return traducido
