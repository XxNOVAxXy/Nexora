"""Proveedor de IA «OpenAI» por HTTP directo (httpx, sin el SDK de OpenAI).

Lo que usa este módulo se confirmó en la documentación oficial (developers.openai.com, antes platform.openai.com;
consultada el 2026-12-17):

- ``POST /v1/responses`` con ``Authorization: Bearer <key>`` (api/reference/resources/responses/methods/create). El
  mensaje va en ``input``: ``[{"role": "user", "content": [...]}]`` con partes ``input_text`` (``text``), ``input_image``
  (``image_url`` con una URL ``data:<mime>;base64,...``) e ``input_file`` (``filename`` y ``file_data`` con
  ``data:application/pdf;base64,...``) (guides/images-vision y guides/pdf-files).
- PDF: la API extrae el texto y una imagen de cada página y manda ambos a los modelos que aceptan imágenes; por eso un
  PDF escaneado se lee por visión. Hasta 50 MB por archivo y 50 MB por petición (guides/pdf-files). Imágenes: PNG,
  JPEG, WEBP y GIF no animado (guides/images-vision).
- ``store: false``: la respuesta no se guarda en OpenAI (por omisión ``true``: al menos 30 días).
- Salida JSON: ``text.format = {"type": "json_schema", "name", "schema", "strict": true}``; ``name`` solo a-z, A-Z,
  0-9, ``_`` y ``-`` (hasta 64). En modo strict todas las propiedades van en ``required`` y cada objeto lleva
  ``additionalProperties: false``; ``allOf``, ``not`` e ``if/then/else`` no se admiten; ``$defs``/``$ref`` sí
  (guides/structured-outputs). ``title`` y ``default`` no están documentados: se quitan. Un ``"type": ["string",
  "null"]`` también deja pasar ``""``: aquí ningún campo es nullable y un ``""`` (o ``null``) siempre cuenta como vacío.
- Respuesta: ``output`` con elementos ``type: "message"`` cuyo ``content`` trae ``output_text`` (``text``) o ``refusal``
  (``refusal``). ``status: "incomplete"`` con ``incomplete_details.reason`` (``max_output_tokens``, ``content_filter``,
  ``max_messages``, ``reasoning_deadline_exceeded``, ``steered``). ``max_output_tokens`` cuenta también los tokens de
  razonamiento. ``usage``: ``input_tokens``, ``output_tokens`` y ``output_tokens_details.reasoning_tokens``
  (guides/reasoning).
- ``GET /v1/models``: ``{"object": "list", "data": [{id, object, created, owned_by, shutdown_date}]}``, sin capacidades
  ni paginación (api/reference/resources/models/methods/list). Los aptos se eligen por nombre (``es_apto``).
- Errores (guides/error-codes): 401 llave inválida (o revocada, de otra organización, IP no autorizada); 403 país o región
  no soportados (la llave puede estar bien); 404 ``model_not_found``; 429 por velocidad (``slow_down``…, se reintenta) o
  por saldo/gasto (``insufficient_quota``, ``credit_balance_exhausted``, ``*_spend_limit_exceeded``,
  ``organization_usage_limit_exceeded``: reintentar no sirve); 500; 503 ``server_is_overloaded``. Se lee ``error.code``,
  ``error.type`` y ``error.message`` sin suponer que vienen. Cabecera ``x-request-id`` (api/reference/overview).
- ``temperature``: la documentación no dice si los modelos de razonamiento la aceptan; no se manda.

Variables de entorno (todas opcionales):

- ``OPENAI_BASE_URL``: otro servidor (un proxy o el servidor simulado de las pruebas). Por omisión, la URL oficial.
- ``OPENAI_MAX_TOKENS`` (32768, de 16 a 128000; incluye el razonamiento) y ``OPENAI_TIMEOUT_SEGUNDOS`` (120, de 5 a
  600) por intento.
- ``OPENAI_RAZONAMIENTO``: vacía (por omisión) = no se manda ``reasoning``. Un nivel (``low``, ``medium``…) lo manda; ojo:
  ``none`` da 400 en algunos modelos.

No hay modelo fijo en el código: se elige en Configuración de IA («Buscar modelos» y «Probar»).

Nunca se escriben en el log la API key, el documento, el prompt ni la respuesta: solo el modelo, el código, el estado
HTTP y el ``x-request-id``.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
from typing import Any

import httpx

from .cuerpo_html import es_cuerpo, partes_para_ia
from .gemini import (
    CODIGO_LLAVE_INVALIDA,
    GeminiRequestError,
    StatementExtraction,
    _extraction_prompt,
    _sin_clave,
    _strip_json_fences,
    _uso_local,
)

logger = logging.getLogger("nexora.openai")

PROVEEDOR = "openai"
NOMBRE = "OpenAI"
URL_OFICIAL = "https://api.openai.com"
MAX_TOKENS_PREDETERMINADO = 32768
TIMEOUT_PREDETERMINADO = 120
PRUEBA_TIMEOUT_SEGUNDOS = 20
# La prueba no lleva documento, pero los modelos de razonamiento gastan tokens antes de contestar.
PRUEBA_MAX_TOKENS = 2048
MAX_PDF_BYTES = 50 * 1024 * 1024
MIMES_IMAGEN = {"image/png", "image/jpeg", "image/webp", "image/gif"}
NIVELES_RAZONAMIENTO = {"none", "minimal", "low", "medium", "high", "xhigh", "max"}
# 429 por saldo o límite de gasto: reintentar no sirve (guides/error-codes).
CODIGOS_SIN_SALDO = {"insufficient_quota", "credit_balance_exhausted", "organization_spend_limit_exceeded", "project_spend_limit_exceeded",
                     "api_key_spend_limit_exceeded", "organization_usage_limit_exceeded"}
# /v1/models no dice qué modelo acepta imagen y PDF: solo los GPT de texto; fuera audio, voz, imagen, búsqueda, etc.
PREFIJOS_APTOS = ("gpt-",)
EXCLUIDOS = ("audio", "realtime", "tts", "transcribe", "image", "embedding", "search", "moderation", "instruct", "codex", "dall-e", "whisper")
ESQUEMA_PRUEBA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}


def base_url() -> str:
    return (os.getenv("OPENAI_BASE_URL", "").strip() or URL_OFICIAL).rstrip("/")


def es_url_oficial() -> bool:
    """Solo una llamada a la API real cuenta para quitar la etiqueta «Sin verificar con una llave real»."""
    return base_url() == URL_OFICIAL


def _entero_env(nombre: str, predeterminado: int, minimo: int, maximo: int) -> int:
    valor = os.getenv(nombre, "").strip()
    try:
        numero = int(valor) if valor else predeterminado
    except ValueError:
        logger.warning("%s no es un entero (%r); se usa %d.", nombre, valor, predeterminado)
        numero = predeterminado
    return max(minimo, min(numero, maximo))


def max_tokens() -> int:
    return _entero_env("OPENAI_MAX_TOKENS", MAX_TOKENS_PREDETERMINADO, 16, 128000)


def timeout_segundos() -> int:
    return _entero_env("OPENAI_TIMEOUT_SEGUNDOS", TIMEOUT_PREDETERMINADO, 5, 600)


def razonamiento() -> str | None:
    valor = os.getenv("OPENAI_RAZONAMIENTO", "").strip().lower()
    if not valor:
        return None
    if valor not in NIVELES_RAZONAMIENTO:
        logger.warning("OPENAI_RAZONAMIENTO no es un nivel conocido (%r); no se manda reasoning.", valor)
        return None
    return valor


def _cabeceras(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}", "content-type": "application/json"}


def _opcionales() -> dict[str, Any]:
    nivel = razonamiento()
    return {} if nivel is None else {"reasoning": {"effort": nivel}}


# --- Esquema JSON (modo strict) -----------------------------------------------------------------------------------

def esquema_json(modelo: Any) -> dict[str, Any]:
    """Esquema de Pydantic → el del modo strict: cada objeto con ``additionalProperties: false`` y TODAS sus
    propiedades en ``required``; sin ``title`` ni ``default``. Los modelos de Nexora no tienen campos nullable: todo
    campo de texto tiene ``""`` por omisión, así que un campo «opcional» llega como ``""`` (vacío)."""
    return _estricto(modelo.model_json_schema())


def _estricto(nodo: Any) -> Any:
    if isinstance(nodo, list):
        return [_estricto(valor) for valor in nodo]
    if not isinstance(nodo, dict):
        return nodo
    salida = {clave: _estricto(valor) for clave, valor in nodo.items()
              if clave not in {"default", "properties", "$defs"} and not (clave == "title" and isinstance(valor, str))}
    # Los nombres de campos y definiciones se conservan aunque se llamen «title» o «default».
    for mapa in ("properties", "$defs"):
        if isinstance(nodo.get(mapa), dict):
            salida[mapa] = {nombre: _estricto(valor) for nombre, valor in nodo[mapa].items()}
    if salida.get("type") == "object" or "properties" in salida:
        salida["additionalProperties"] = False
        salida["required"] = list((salida.get("properties") or {}).keys())
    return salida


def nombre_esquema(modelo: Any) -> str:
    nombre = re.sub(r"[^A-Za-z0-9_-]", "_", str(getattr(modelo, "__name__", "") or "respuesta"))
    return nombre[:64] or "respuesta"


def normalizar_vacios(texto: str) -> str:
    """JSON de la respuesta → vacíos de verdad: ``null`` se quita (el campo toma su valor por omisión, ``""``, ``[]``…)
    y un texto de puros espacios queda ``""``. Un ``""`` nunca es un dato extraído: más adelante, un «encontrado» sin
    valor cuenta como no encontrado. Si no es JSON se devuelve tal cual (el análisis de siempre da el error)."""
    try:
        datos = json.loads(_strip_json_fences(texto))
    except ValueError:
        return texto
    return json.dumps(_vaciar(datos), ensure_ascii=False)


def _vaciar(nodo: Any) -> Any:
    if isinstance(nodo, dict):
        return {clave: _vaciar(valor) for clave, valor in nodo.items() if valor is not None}
    if isinstance(nodo, list):
        return [_vaciar(valor) for valor in nodo if valor is not None]
    if isinstance(nodo, str) and not nodo.strip():
        return ""
    return nodo


# --- Peticiones ---------------------------------------------------------------------------------------------------

def _data_url(data: bytes, mime_type: str) -> str:
    return f"data:{mime_type};base64,{base64.b64encode(data).decode('ascii')}"


def _nombre_archivo(filename: str) -> str:
    nombre = re.sub(r"[\r\n\"\\/]", "_", (filename or "").strip())[-120:] or "documento.pdf"
    return nombre if nombre.lower().endswith(".pdf") else f"{nombre}.pdf"


def _contenido(data: bytes, mime_type: str, filename: str, prompt: str, solo_texto: bool) -> list[dict[str, Any]]:
    """Partes del mensaje: el documento (PDF como ``input_file``, imagen como ``input_image``, cuerpo del correo como
    texto y sus imágenes) y al final el prompt."""
    if es_cuerpo(data):
        texto, imagenes = partes_para_ia(data)
        partes: list[dict[str, Any]] = [{"type": "input_text", "text": texto}]
        if not solo_texto:
            partes += [_imagen(imagen, mime) for imagen, mime in imagenes if mime in MIMES_IMAGEN]
    elif mime_type == "application/pdf":
        if len(data) > MAX_PDF_BYTES:
            raise GeminiRequestError("El documento es demasiado grande para OpenAI (más de 50 MB).", code="documento_grande", status_code=413)
        partes = [{"type": "input_file", "filename": _nombre_archivo(filename), "file_data": _data_url(data, "application/pdf")}]
    elif mime_type in MIMES_IMAGEN:
        partes = [_imagen(data, mime_type)]
    else:
        raise GeminiRequestError(f"Tipo MIME no soportado para OpenAI: {mime_type}.", code="unsupported_mime", status_code=415)
    return [*partes, {"type": "input_text", "text": prompt}]


def _imagen(data: bytes, mime_type: str) -> dict[str, Any]:
    return {"type": "input_image", "image_url": _data_url(data, mime_type)}


def _formato(schema: Any) -> dict[str, Any]:
    return {"format": {"type": "json_schema", "name": nombre_esquema(schema), "schema": esquema_json(schema), "strict": True}}


def _post_respuestas(api_key: str, cuerpo: dict[str, Any], modelo: str, segundos: float) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=segundos) as cliente:
            respuesta = cliente.post(f"{base_url()}/v1/responses", headers=_cabeceras(api_key), json=cuerpo)
    except httpx.HTTPError as error:
        raise _error_red(error, modelo) from error
    if respuesta.status_code != 200:
        raise _error_http(respuesta, modelo)
    try:
        datos = respuesta.json()
    except ValueError as error:
        raise GeminiRequestError("OpenAI devolvió una respuesta que no es JSON.", code="invalid_response") from error
    if not isinstance(datos, dict):
        raise GeminiRequestError("OpenAI devolvió una respuesta inesperada.", code="invalid_response")
    return datos


def llamar(api_key: str, model: str, data: bytes, mime_type: str, filename: str, prompt: str | None = None, schema: Any = StatementExtraction,
           espera_ms: int | None = None, solo_texto: bool = False) -> str:
    """Misma forma que ``gemini._call_gemini_sdk``: manda el documento y el prompt, y devuelve el texto (JSON)."""
    segundos = float(timeout_segundos()) if espera_ms is None else max(1.0, min(espera_ms / 1000, float(timeout_segundos())))
    texto_prompt = prompt if prompt is not None else _extraction_prompt(filename)
    cuerpo: dict[str, Any] = {
        "model": model,
        "max_output_tokens": max_tokens(),
        "store": False,
        "input": [{"role": "user", "content": _contenido(data, mime_type, filename, texto_prompt, solo_texto)}],
        **_opcionales(),
    }
    if schema is not None:
        cuerpo["text"] = _formato(schema)
    datos = _post_respuestas(api_key, cuerpo, model, segundos)
    _registrar_uso(model, datos)
    _verificar_finalizacion(datos)
    texto = _texto(datos)
    if not texto.strip():
        raise GeminiRequestError("OpenAI devolvió una respuesta vacía.", code="invalid_response")
    return normalizar_vacios(texto) if schema is not None else texto


def probar(api_key: str, model: str) -> None:
    """Llamada mínima (sin documento) con los mismos parámetros que la extracción. Falla con GeminiRequestError."""
    cuerpo = {"model": model, "max_output_tokens": PRUEBA_MAX_TOKENS, "store": False,
              "input": [{"role": "user", "content": [{"type": "input_text", "text": "Responde solo con {\"ok\": true}."}]}],
              "text": {"format": {"type": "json_schema", "name": "prueba", "schema": ESQUEMA_PRUEBA, "strict": True}}, **_opcionales()}
    datos = _post_respuestas(api_key, cuerpo, model, PRUEBA_TIMEOUT_SEGUNDOS)
    _registrar_uso(model, datos)
    _verificar_finalizacion(datos)


def listar_modelos(api_key: str, aptos: bool = True) -> list[dict[str, Any]]:
    """``GET /v1/models``. ``aptos``: solo los que sirven para leer documentos (``es_apto``); sin ``aptos``, todos los
    que devuelve la API. [{id, nombre}]."""
    try:
        with httpx.Client(timeout=PRUEBA_TIMEOUT_SEGUNDOS) as cliente:
            respuesta = cliente.get(f"{base_url()}/v1/models", headers=_cabeceras(api_key))
        if respuesta.status_code != 200:
            raise _error_http(respuesta, "lista de modelos")
        datos = respuesta.json()
    except GeminiRequestError:
        raise
    except httpx.HTTPError as error:
        raise _error_red(error, "lista de modelos") from error
    except ValueError as error:
        raise GeminiRequestError("La lista de modelos de OpenAI no es JSON.", code="invalid_response") from error
    lista = datos.get("data") if isinstance(datos, dict) else None
    return [{"id": str(modelo["id"]), "nombre": str(modelo["id"])} for modelo in lista or []
            if isinstance(modelo, dict) and modelo.get("id") and (not aptos or es_apto(modelo))]


def es_apto(modelo: dict[str, Any]) -> bool:
    """Un GPT de texto (acepta imagen y, con ella, PDF) sin fecha de retiro. Es una regla por nombre: la API no publica
    capacidades por modelo; lo que confirma un modelo es «Probar»."""
    ident = str(modelo.get("id") or "").lower()
    if modelo.get("shutdown_date"):
        return False
    return ident.startswith(PREFIJOS_APTOS) and not any(palabra in ident for palabra in EXCLUIDOS)


# --- Respuesta ----------------------------------------------------------------------------------------------------

def _texto(datos: dict[str, Any]) -> str:
    partes: list[str] = []
    for elemento in datos.get("output") or []:
        if not isinstance(elemento, dict) or elemento.get("type") != "message":
            continue
        for parte in elemento.get("content") or []:
            if not isinstance(parte, dict):
                continue
            if parte.get("type") == "refusal":
                raise GeminiRequestError("OpenAI se negó a procesar el documento (refusal); la extracción no se usó.",
                                         code="respuesta_incompleta", status_code=502)
            if parte.get("type") == "output_text":
                partes.append(str(parte.get("text") or ""))
    if not partes and isinstance(datos.get("output_text"), str):
        partes.append(datos["output_text"])
    return "".join(partes)


def _registrar_uso(model: str, datos: dict[str, Any]) -> None:
    uso = datos.get("usage") if isinstance(datos.get("usage"), dict) else {}
    detalles = uso.get("output_tokens_details") if isinstance(uso.get("output_tokens_details"), dict) else {}
    tokens = {"entrada": uso.get("input_tokens"), "salida": uso.get("output_tokens"), "razonamiento": detalles.get("reasoning_tokens")}
    _uso_local.tokens = {clave: valor for clave, valor in tokens.items() if isinstance(valor, int) and not isinstance(valor, bool)} or None
    logger.info("OpenAI response model=%s status=%s output_tokens=%s limit=%d", model, datos.get("status"), uso.get("output_tokens"), max_tokens())


def _verificar_finalizacion(datos: dict[str, Any]) -> None:
    estado = datos.get("status")
    if estado in {None, "completed"}:
        return
    if estado == "incomplete":
        detalles = datos.get("incomplete_details") if isinstance(datos.get("incomplete_details"), dict) else {}
        razon = detalles.get("reason")
        if razon == "max_output_tokens":
            raise GeminiRequestError(
                "El documento es demasiado largo: la respuesta de OpenAI se cortó por el límite de salida "
                f"({max_tokens()} tokens con el razonamiento, OPENAI_MAX_TOKENS) y no se usó. Ninguna extracción parcial se trata como completa.",
                code="respuesta_truncada", status_code=422)
        if razon == "content_filter":
            raise GeminiRequestError("OpenAI cortó la respuesta por su filtro de contenido; la extracción no se usó.",
                                     code="respuesta_incompleta", status_code=502)
        raise GeminiRequestError(f"OpenAI terminó la respuesta antes de completarla (motivo: {razon or 'desconocido'}); la extracción no se usó.",
                                 code="respuesta_incompleta", status_code=502)
    if estado == "failed":
        raise GeminiRequestError("OpenAI no pudo completar la respuesta (status: failed).", code="unavailable", status_code=503, retryable=True)
    raise GeminiRequestError(f"OpenAI devolvió la respuesta sin terminar (status: {estado}); la extracción no se usó.",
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
    codigo_api = str(error.get("code") or "")
    mensaje_api = _sin_llave(str(error.get("message") or ""))
    traducido = _clasificar(estado, tipo, codigo_api, mensaje_api, modelo)
    traducido.estado_http = estado
    # Solo códigos: nunca la key, el documento ni el texto del error (podría repetir parte de la petición).
    logger.warning("OpenAI error modelo=%s codigo=%s http=%s tipo=%s code=%s request_id=%s", modelo, traducido.code, estado, tipo or "-",
                   codigo_api or "-", respuesta.headers.get("x-request-id") or "-")
    return traducido


def _clasificar(estado: int, tipo: str, codigo_api: str, mensaje: str, modelo: str) -> GeminiRequestError:
    detalle = f" Detalle de OpenAI: {mensaje}" if mensaje else ""
    if estado == 401:
        return GeminiRequestError("Llave inválida: la API key de OpenAI no es válida, fue revocada o no tiene permisos. Revísala en Configuración de IA.",
                                  code=CODIGO_LLAVE_INVALIDA, status_code=502)
    if estado == 403:
        # La llave puede estar bien: OpenAI no atiende desde el país o región del servidor. No se marca como inválida.
        return GeminiRequestError("OpenAI no atiende solicitudes desde el país o región de este servidor (403). La API key no se marcó como inválida."
                                  f"{detalle}", code="region_no_soportada", status_code=502)
    if estado == 404:
        return GeminiRequestError(f"El modelo de OpenAI no está disponible: {modelo}.", code="model_unavailable", status_code=502)
    if estado == 429 and (codigo_api in CODIGOS_SIN_SALDO or tipo == "insufficient_quota"):
        return GeminiRequestError(f"OpenAI rechazó la solicitud por saldo o límite de gasto de la cuenta (429, {codigo_api or tipo}). "
                                  "Reintentar no sirve: revisa la facturación en la consola de OpenAI.", code="facturacion", status_code=502)
    if estado == 429:
        return GeminiRequestError("OpenAI rechazó la solicitud por límite de velocidad (429).", code="quota", status_code=429, retryable=True)
    if estado == 400 and codigo_api in {"context_length_exceeded", "string_above_max_length"}:
        return GeminiRequestError(f"El documento es demasiado grande para OpenAI ({codigo_api}).", code="documento_grande", status_code=413)
    if estado == 400:
        return GeminiRequestError(f"OpenAI rechazó un parámetro de la llamada con el modelo {modelo}.{detalle}", code="parametros_no_soportados", status_code=502)
    if estado == 413:
        return GeminiRequestError("El documento es demasiado grande para OpenAI (413).", code="documento_grande", status_code=413)
    if estado in {500, 502, 503, 504}:
        motivo = "saturado" if estado == 503 or codigo_api == "server_is_overloaded" else "no disponible"
        return GeminiRequestError(f"OpenAI está {motivo} por ahora ({estado}) con el modelo {modelo}.", code="unavailable", status_code=503, retryable=True)
    return GeminiRequestError(f"No se pudo completar la solicitud a OpenAI ({estado}).{detalle}", code="request", retryable=False)


def _error_red(error: Exception, modelo: str) -> GeminiRequestError:
    if isinstance(error, httpx.TimeoutException):
        traducido = GeminiRequestError("OpenAI agotó el tiempo de espera.", code="timeout", status_code=504, retryable=True)
    else:
        traducido = GeminiRequestError("No se pudo conectar con OpenAI: revisa la conexión a internet del servidor.", code="sin_red", status_code=503, retryable=True)
    logger.warning("OpenAI error modelo=%s codigo=%s tipo=%s", modelo, traducido.code, type(error).__name__)
    return traducido
