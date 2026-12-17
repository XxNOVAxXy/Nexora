from __future__ import annotations

import contextlib
import contextvars
import copy
import hashlib
import json
import logging
import os
import re
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .cuerpo_html import MIME_CUERPO, es_cuerpo, partes_para_ia
from .tiempos import etapa
from .config import settings
from .contabilidad import (
    CAMPOS_MONTO_RESUMEN,
    CAMPOS_MONTO_TRANSACCION,
    detectar_formato,
    es_fila_de_saldo,
    normalizar_monto,
    validar_contabilidad,
)


logger = logging.getLogger("nexora.gemini")


class GeminiUnavailableError(RuntimeError):
    """Gemini is not configured or cannot be used by this installation."""


class GeminiRequestError(RuntimeError):
    def __init__(self, message: str, *, code: str = "request", status_code: int = 502, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.retryable = retryable
        # Estado HTTP que respondió el proveedor (401, 404, 503…), si lo hubo: va al registro de llamadas.
        self.estado_http: int | None = None


# 401/403 del proveedor: la API key no sirve. Queda como estado del proveedor (aviso persistente en pantalla) y un evento.
CODIGO_LLAVE_INVALIDA = "llave_invalida"
MENSAJE_LLAVE_ESCRITA_INVALIDA = "La llave que escribiste no es válida; la llave guardada no se tocó."


def _llave_escrita_invalida(error: GeminiRequestError, key: str, guardada: str) -> GeminiRequestError:
    """Con una llave escrita en el campo (distinta de la guardada), «llave inválida» habla de ESA llave: la guardada no
    se marca ni cambia. Con la guardada (o sin llave escrita) el error queda igual."""
    if error.code != CODIGO_LLAVE_INVALIDA or key == guardada:
        return error
    mensaje = MENSAJE_LLAVE_ESCRITA_INVALIDA if guardada else "La llave que escribiste no es válida."
    nuevo = GeminiRequestError(mensaje, code=error.code, status_code=error.status_code, retryable=error.retryable)
    nuevo.estado_http = error.estado_http
    return nuevo
# Errores transitorios que se reintentan con espera creciente: 503 (y 500/502/504), 429 y tiempo agotado.
CODIGOS_CON_ESPERA = {"unavailable", "quota", "timeout"}
# Esperas (segundos) antes de cada reintento con el mismo modelo; ``IA_ESPERAS_REINTENTO`` las cambia (p. ej. "1,3,8").
ESPERAS_REINTENTO_PREDETERMINADAS = (1.0, 3.0, 8.0)


def esperas_reintento() -> tuple[float, ...]:
    valor = os.getenv("IA_ESPERAS_REINTENTO", "").strip()
    if not valor:
        return ESPERAS_REINTENTO_PREDETERMINADAS
    try:
        esperas = tuple(max(0.0, min(float(parte), 60.0)) for parte in valor.split(",") if parte.strip())
    except ValueError:
        logger.warning("IA_ESPERAS_REINTENTO no es una lista de segundos (%r); se usan %s.", valor, ESPERAS_REINTENTO_PREDETERMINADAS)
        return ESPERAS_REINTENTO_PREDETERMINADAS
    return esperas[:5]


def _dormir(segundos: float) -> None:
    """Espera entre reintentos (las pruebas la reemplazan para no esperar de verdad)."""
    time.sleep(segundos)


# Cambia esta versión cada vez que cambie el prompt o el esquema: invalida los resultados en caché.
PROMPT_VERSION = "2026-11-20.1"
PROVEEDOR = "gemini"
# Proveedores de IA: un renglón (o archivo) por proveedor, uno solo activo. Gemini usa google-genai; Claude y OpenAI,
# HTTP directo (``anthropic_ia`` y ``openai_ia``).
PROVEEDOR_ANTHROPIC = "anthropic"
PROVEEDOR_OPENAI = "openai"
PROVEEDORES = (PROVEEDOR, PROVEEDOR_ANTHROPIC, PROVEEDOR_OPENAI)
NOMBRES_PROVEEDOR = {PROVEEDOR: "Gemini", PROVEEDOR_ANTHROPIC: "Claude", PROVEEDOR_OPENAI: "OpenAI"}
CACHE_MAX_ITEMS = 16
# Máximo de los modelos Flash actuales. Los tokens de razonamiento también cuentan contra este límite.
MAX_OUTPUT_TOKENS_PREDETERMINADO = 65536
# Códigos de error que indican que la respuesta no está completa: nunca se reintentan ni se guardan en caché.
CODIGOS_RESPUESTA_INCOMPLETA = {"invalid_response", "respuesta_truncada", "respuesta_incompleta"}
# Campos adicionales sugeridos por la IA (botón "+ Campo"): como máximo estos, priorizando los que tienen valor en más filas.
MAX_SUGERENCIAS_CAMPOS = 8
# Al configurar un tipo nuevo con un documento se muestran más propuestas.
MAX_SUGERENCIAS_GENERICAS = 30
MAX_NOMBRE_CAMPO = 60
MAX_VALOR_CAMPO = 500
# Columnas manuales que el usuario pide buscar en el documento (al extraer o con "Llenar con IA").
MAX_CAMPOS_SOLICITADOS = 30
# Nombres que ya son columnas estándar del movimiento o datos del resumen: nunca se sugieren como campo adicional.
NOMBRES_ESTANDAR = {
    "fecha", "fecha de operacion", "fecha operacion", "fecha de movimiento", "concepto", "descripcion", "concepto descripcion",
    "referencia", "ref", "cargo", "cargos", "retiro", "retiros", "abono", "abonos", "deposito", "depositos", "saldo",
    "saldo final", "saldo inicial", "saldo anterior", "banco", "titular", "cuenta", "numero de cuenta", "periodo", "moneda",
    "total cargos", "total abonos", "total de cargos", "total de abonos",
}


def max_output_tokens() -> int:
    """Límite de salida de Gemini, configurable con GEMINI_MAX_OUTPUT_TOKENS (entero positivo)."""
    valor = os.getenv("GEMINI_MAX_OUTPUT_TOKENS", "").strip()
    if not valor:
        return MAX_OUTPUT_TOKENS_PREDETERMINADO
    try:
        tokens = int(valor)
    except ValueError:
        logger.warning("GEMINI_MAX_OUTPUT_TOKENS no es un entero (%r); se usa %d.", valor, MAX_OUTPUT_TOKENS_PREDETERMINADO)
        return MAX_OUTPUT_TOKENS_PREDETERMINADO
    if tokens <= 0:
        logger.warning("GEMINI_MAX_OUTPUT_TOKENS debe ser positivo (%d); se usa %d.", tokens, MAX_OUTPUT_TOKENS_PREDETERMINADO)
        return MAX_OUTPUT_TOKENS_PREDETERMINADO
    return tokens


class ResumenExtraido(BaseModel):
    """Encabezado del estado de cuenta tal como lo devuelve Gemini (también es su esquema de salida)."""

    model_config = ConfigDict(extra="ignore")

    banco: str = ""
    titular: str = ""
    cuenta: str = ""
    periodo: str = ""
    moneda: str = ""
    saldo_inicial: str = ""
    total_cargos: str = ""
    total_abonos: str = ""
    saldo_final: str = ""


class ValorAdicional(BaseModel):
    """Valor de una columna adicional (no estándar) impresa en un movimiento."""

    model_config = ConfigDict(extra="ignore")

    campo: str = ""
    valor: str = ""


class CampoAdicional(BaseModel):
    """Dato impreso una sola vez en el documento que no está en el resumen (p. ej. "Número de crédito")."""

    model_config = ConfigDict(extra="ignore")

    nombre: str = ""
    valor_documento: str = ""


class CampoSolicitadoExtraido(BaseModel):
    """Respuesta de Gemini para una columna manual que se le pidió buscar en el documento."""

    model_config = ConfigDict(extra="ignore")

    nombre: str = ""
    encontrado: bool = False
    valor_documento: str = ""


class ValorPorIndice(BaseModel):
    model_config = ConfigDict(extra="ignore")

    indice: int = -1
    valor: str = ""


class CampoLlenado(BaseModel):
    """Esquema de "Llenar con IA": el valor de una sola columna para las filas actuales, sin re-extraer."""

    model_config = ConfigDict(extra="ignore")

    encontrado: bool = False
    valor_documento: str = ""
    valores: list[ValorPorIndice] = Field(default_factory=list)


class TransaccionExtraida(BaseModel):
    """Movimiento tal como lo devuelve Gemini: los montos llegan como texto impreso en el documento."""

    model_config = ConfigDict(extra="ignore")

    fecha: str = ""
    concepto: str = ""
    referencia: str = ""
    cargo: str = ""
    abono: str = ""
    saldo: str = ""
    adicionales: list[ValorAdicional] = Field(default_factory=list)


class DatoGenerico(BaseModel):
    """Dato impreso una sola vez en un documento que no es estado de cuenta (póliza, endoso…)."""

    model_config = ConfigDict(extra="ignore")

    nombre: str = ""
    valor: str = ""


class FilaGenerica(BaseModel):
    """Una fila de la sección repetible (un inciso, un asegurado, una cobertura…)."""

    model_config = ConfigDict(extra="ignore")

    valores: list[ValorAdicional] = Field(default_factory=list)


class DocumentoGenerico(BaseModel):
    model_config = ConfigDict(extra="ignore")

    aseguradora: str = ""
    datos: list[DatoGenerico] = Field(default_factory=list)
    filas: list[FilaGenerica] = Field(default_factory=list)
    campos_solicitados: list[CampoSolicitadoExtraido] = Field(default_factory=list)
    notas: list[str] = Field(default_factory=list)


class ClasificacionDocumento(BaseModel):
    model_config = ConfigDict(extra="ignore")

    codigo: str = ""
    confianza: float = 0.0
    aseguradora: str = ""
    motivo: str = ""


class StatementExtraction(BaseModel):
    model_config = ConfigDict(extra="ignore")

    resumen: ResumenExtraido = Field(default_factory=ResumenExtraido)
    transacciones: list[TransaccionExtraida] = Field(default_factory=list)
    campos_adicionales: list[CampoAdicional] = Field(default_factory=list)
    campos_solicitados: list[CampoSolicitadoExtraido] = Field(default_factory=list)
    notas: list[str] = Field(default_factory=list)


def _cifrador_predeterminado() -> Any:
    from .seguridad import Cifrador

    return Cifrador(settings.llave_cifrado)


# Configuración de la IA fijada para el trabajo en curso (un ciclo automático o un documento): {id del GeminiSettings: valores}.
_fijada: contextvars.ContextVar[dict[int, dict[str, Any]] | None] = contextvars.ContextVar("nexora_ia_fijada", default=None)
# Avisos a la bitácora (``main`` da la función): ``(codigo, mensaje, detalle)``. Sin ella no se registra nada.
_eventos: Any = None


def configurar_eventos(registrar: Any) -> None:
    global _eventos
    _eventos = registrar


def _evento(codigo: str, mensaje: str, detalle: dict[str, Any] | None = None) -> None:
    if _eventos is None:
        return
    try:
        _eventos(codigo, mensaje, detalle)
    except Exception as falla:  # La bitácora nunca detiene una extracción.
        logger.warning("No se pudo registrar el evento %s de la IA: %s", codigo, type(falla).__name__)


class GeminiSettings:
    """Configuración de la IA. Se guarda en un renglón por proveedor (tabla ``ia_proveedores``, Alembic 0014) cuando
    ``main`` le da ese repositorio, o en ``<datos>/gemini_settings.json`` (modo json, pruebas). La API key nunca se
    guarda en texto plano: va cifrada con Fernet (``NEXORA_LLAVE_CIFRADO``) en ``apiKeyCifrada``; ``_read`` la entrega
    descifrada solo en memoria.

    ``fijar()`` toma una foto de la configuración (proveedor, key, modelo y respaldos) para un ciclo o un documento: lo
    que se guarde mientras tanto se aplica en el siguiente."""

    def __init__(self, path: Path | None = None, cifrador: Any = None, almacen: Any = None) -> None:
        self.path = path or settings.gemini_settings_path
        # Repositorio del renglón del proveedor (``ProveedoresIaDb``); None: el archivo.
        self._almacen = almacen
        # Fábrica del Cifrador (se crea en cada uso: así las pruebas y un cambio de llave no requieren reiniciar).
        self._fabrica_cifrador = cifrador
        self._archivo_lock = threading.RLock()
        self._lock = threading.Lock()
        self._cache: dict[str, dict[str, Any]] = {}
        self._inflight: dict[str, threading.Event] = {}
        self._inflight_errors: dict[str, GeminiRequestError] = {}
        # Pruebas de modelos hechas con una key todavía sin guardar: se guardan al guardar esa key.
        self._pruebas_pendientes: dict[str, dict[str, dict[str, Any]]] = {}

    def configurar_almacen(self, almacen: Any) -> None:
        """``main`` le da el repositorio de la tabla ``ia_proveedores`` (modo db); ``None`` vuelve al archivo."""
        self._almacen = almacen

    @contextlib.contextmanager
    def fijar(self) -> Any:
        """Fija proveedor, key, modelo y respaldos para el trabajo en curso (en este hilo): todo lo que se extraiga o
        clasifique adentro usa esta foto aunque se guarde otra configuración (u otro proveedor); el cambio aplica en el
        siguiente ciclo o documento. Anidado conserva la foto de afuera."""
        actuales = _fijada.get() or {}
        if id(self) in actuales:
            yield actuales[id(self)]
            return
        foto = copy.deepcopy(self._read())
        token = _fijada.set({**actuales, id(self): foto})
        try:
            logger.info("IA fijada proveedor=%s modelo=%s", foto.get("proveedor"), foto.get("model"))
            yield foto
        finally:
            _fijada.reset(token)

    def _vigente(self) -> dict[str, Any]:
        """La configuración fijada para el trabajo en curso o, fuera de uno, la del proveedor activo."""
        fijada = (_fijada.get() or {}).get(id(self))
        if fijada is not None:
            return fijada
        return self._read()

    def proveedor_activo(self) -> str:
        """El proveedor activo (uno solo). Sin ninguno marcado, Gemini (la configuración de antes)."""
        if self._almacen is not None and hasattr(self._almacen, "activo"):
            try:
                activo = self._almacen.activo()
                if activo in PROVEEDORES:
                    return activo
                if activo is None:
                    return PROVEEDOR
            except Exception as error:
                logger.warning("Configuración de IA: no se pudo leer el proveedor activo (%s); se usa el archivo", type(error).__name__)
        for proveedor in PROVEEDORES[1:]:
            guardado = self._leer_archivo(proveedor)
            if guardado and guardado.get("activo") is True:
                return proveedor
        return PROVEEDOR

    def status(self, proveedor: str | None = None) -> dict[str, Any]:
        """Estado del proveedor activo (o del que se pida, p. ej. al elegirlo en Configuración de IA)."""
        vigente = self._vigente()
        if proveedor is not None and proveedor != vigente.get("proveedor"):
            values = guardado = self._read(proveedor)
        else:
            values = vigente
            # El estado de la llave es siempre el guardado (el aviso aparece aunque haya un ciclo en curso).
            guardado = values if (_fijada.get() or {}).get(id(self)) is None else self._read(values.get("proveedor"))
        nombre_proveedor = values.get("proveedor") or PROVEEDOR
        activo = self.proveedor_activo()
        api_key = values.get("apiKey", "")
        respaldos = values.get("respaldos")
        huella = _huella_llave(api_key) if api_key else None
        # Solo las pruebas hechas con la key guardada (estado y latencia de cada modelo; nunca la key).
        pruebas = {modelo: {clave: valor for clave, valor in prueba.items() if clave != "huella"}
                   for modelo, prueba in (values.get("pruebas") or {}).items() if huella and prueba.get("huella") == huella}
        return {
            "proveedor": nombre_proveedor,
            "activo": nombre_proveedor == activo,
            "configured": bool(api_key),
            "enabled": bool(api_key) and bool(values.get("enabled", False)),
            "model": values.get("model") or _modelo_predeterminado(nombre_proveedor),
            "maskedKey": f"....{api_key[-4:]}" if api_key else None,
            # Modelos de respaldo elegidos (hasta 2). None: configuración de antes; se usan los de GEMINI_FALLBACK_MODELS.
            "respaldos": list(respaldos) if isinstance(respaldos, list) else None,
            "pruebas": pruebas,
            # El ciclo automático compara las reglas manuales con la IA (encendido por defecto). Es de toda la IA.
            "compararAuto": self.comparar_auto(),
            # sin_probar, ok o llave_invalida (401/403: la pantalla muestra un aviso hasta corregir la key).
            "estado": (guardado.get("estado") or "sin_probar") if guardado.get("apiKey") else "sin_llave",
            "estadoMensaje": guardado.get("estadoMensaje") if guardado.get("apiKey") else None,
            "estadoFecha": guardado.get("estadoFecha") if guardado.get("apiKey") else None,
            # False mientras no haya una llamada de prueba correcta a la API real («Sin verificar con una llave real»).
            "verificado": _verificado(nombre_proveedor, guardado),
            "proveedores": [self._resumen_proveedor(clave, activo) for clave in PROVEEDORES],
        }

    def _resumen_proveedor(self, proveedor: str, activo: str) -> dict[str, Any]:
        valores = self._read(proveedor)
        return {"id": proveedor, "activo": proveedor == activo, "configurado": bool(valores.get("apiKey")),
                "verificado": _verificado(proveedor, valores)}

    def comparar_auto(self) -> bool:
        # Opción de toda la IA: se guarda con la configuración de Gemini (donde estaba antes de haber otros proveedores).
        return self._read(PROVEEDOR).get("compararAuto", True) is not False

    def guardar_comparar_auto(self, activo: bool) -> dict[str, Any]:
        """Interruptor «Comparar automáticamente con IA». Se guarda aunque todavía no haya API key."""
        values = self._read(PROVEEDOR)
        values["compararAuto"] = bool(activo)
        self._write(values, PROVEEDOR)
        return self.status()

    def save(self, api_key: str | None, model: str, respaldos: list[str] | None = None, proveedor: str | None = None) -> dict[str, Any]:
        """Guarda la key del proveedor (vacía: conserva la guardada), el modelo y, si vienen, los respaldos (hasta 2,
        distintos del modelo), y lo deja como el único proveedor activo. Las pruebas hechas con la key que se guarda
        quedan guardadas con ella."""
        proveedor = proveedor or self.proveedor_activo()
        values = self._read(proveedor)
        anterior = values.get("apiKey", "")
        estaba_invalida = values.get("estado") == CODIGO_LLAVE_INVALIDA
        key = api_key.strip() if api_key and api_key.strip() else anterior
        nuevos = {"apiKey": key, "model": model.strip(), "enabled": True}
        if respaldos is not None:
            nuevos["respaldos"] = validar_respaldos(model, respaldos)
        huella = _huella_llave(key)
        pendientes = self._pruebas_pendientes.setdefault(proveedor, {})
        pruebas = {modelo: prueba for modelo, prueba in {**(values.get("pruebas") or {}), **pendientes}.items()
                   if prueba.get("huella") == huella}
        # Se conservan las demás opciones guardadas. Con otra key, el estado de la anterior (p. ej. «llave inválida») ya
        # no aplica: vuelve a «sin probar».
        quitar = {"pruebas"} | ({"estado", "estadoMensaje", "estadoFecha"} if key != anterior else set())
        values = {clave: valor for clave, valor in values.items() if clave not in quitar}
        self._write({**values, **nuevos, **({"pruebas": pruebas} if pruebas else {})}, proveedor, activar=True)
        pendientes.clear()
        if key != anterior:
            # Otra API key: lo que no existía para la anterior se vuelve a intentar.
            rehabilitar_modelo(proveedor=proveedor)
            if estaba_invalida:
                _evento("ia_llave_reemplazada", "Se guardó otra API key de la IA: se quita el aviso de llave inválida.", {"proveedor": proveedor})
        return self.status()

    def buscar_modelos(self, api_key: str | None, proveedor: str | None = None) -> dict[str, Any]:
        """«Buscar modelos»: la lista de la API con la key escrita o, vacía, la guardada del proveedor. Gemini: solo los
        que generan contenido y no son de embeddings, audio, imagen o video. Claude: solo los activos que admiten imagen
        y PDF. Marca los descartados (404 o retirados) cuando la key es la guardada. No guarda nada ni devuelve la key."""
        proveedor = proveedor or self.proveedor_activo()
        guardada = self._read(proveedor).get("apiKey", "")
        key = (api_key or "").strip() or guardada
        if not key:
            raise GeminiUnavailableError("Escribe una API key para buscar los modelos.")
        marca = time.perf_counter()
        try:
            disponibles = _listar_modelos_ia(proveedor, key)
        except GeminiRequestError as error:
            _registrar_llamada("(lista de modelos)", "modelos", 1, marca, error, proveedor=proveedor)
            escrita = _llave_escrita_invalida(error, key, guardada)
            if escrita is not error:
                raise escrita from error
            if error.code == CODIGO_LLAVE_INVALIDA:
                # Falló la llave GUARDADA: queda el aviso permanente hasta corregirla.
                self.marcar_llave_invalida(key, str(error), operacion="modelos", proveedor=proveedor)
            raise
        _registrar_llamada("(lista de modelos)", "modelos", 1, marca, proveedor=proveedor)
        descartados = modelos_descartados(proveedor) if key == guardada else {}
        modelos = [{**item, "descartado": item["id"] in descartados, "motivo": descartados.get(item["id"])}
                   for item in sorted(disponibles, key=lambda item: item["id"]) if proveedor != PROVEEDOR or es_modelo_de_texto(item["id"])]
        return {"proveedor": proveedor, "modelos": modelos, "clave": "escrita" if (api_key or "").strip() else "guardada"}

    def modelos(self) -> dict[str, Any]:
        """Modelos que la API key guardada del proveedor activo puede usar (lista de la API) y, para el configurado y
        sus alternativas, si existen. Los que no están en la lista quedan descartados (retirados). Los que sí están NO se
        rehabilitan: Gemini lista modelos que ya responden 404 a las keys nuevas; eso solo lo dice una prueba."""
        values = self._read()
        proveedor = values.get("proveedor") or PROVEEDOR
        key = values.get("apiKey", "")
        if not key:
            raise GeminiUnavailableError("No hay una API key guardada: guarda una para consultar los modelos.")
        marca = time.perf_counter()
        try:
            disponibles = _listar_modelos_ia(proveedor, key, aptos=False)
        except GeminiRequestError as error:
            _registrar_llamada("(lista de modelos)", "modelos", 1, marca, error, proveedor=proveedor)
            raise
        _registrar_llamada("(lista de modelos)", "modelos", 1, marca, proveedor=proveedor)
        ids = {item["id"] for item in disponibles}
        configurado = values.get("model") or _modelo_predeterminado(proveedor)
        revisados = []
        for indice, modelo in enumerate(_model_candidates(configurado, values.get("respaldos"), proveedor)):
            existe = modelo in ids
            if not existe:
                descartar_modelo(modelo, f"El modelo de {_nombre(proveedor)} ya no esta en la lista de la API para esta key: {modelo}.", codigo="retirado",
                                 proveedor=proveedor)
            revisados.append({"id": modelo, "rol": "configurado" if indice == 0 else "alternativa", "existe": existe})
        descartados = modelos_descartados(proveedor)
        for revisado in revisados:
            revisado["descartado"] = revisado["id"] in descartados
        return {"disponibles": sorted(disponibles, key=lambda item: item["id"]), "modelos": revisados, "descartados": descartados,
                "timeout_segundos": timeout_ms() // 1000}

    def probar(self, api_key: str | None, model: str, proveedor: str | None = None) -> dict[str, Any]:
        """Llamada mínima al modelo (sin documento) con la key escrita o, vacía, la guardada. Guarda el estado y la latencia
        de ese modelo (con la key guardada al momento; con una key escrita, al guardarla). Nunca devuelve la key."""
        proveedor = proveedor or self.proveedor_activo()
        guardada = self._read(proveedor).get("apiKey", "")
        key = (api_key or "").strip() or guardada
        if not key:
            raise GeminiUnavailableError("No hay una API key guardada: escribe una para probar la conexion.")
        modelo = model.strip()
        clave = "escrita" if (api_key or "").strip() else "guardada"
        inicio = time.monotonic()
        marca = time.perf_counter()
        try:
            _probar_ia(proveedor, key, modelo)
            _registrar_llamada(modelo, "prueba", 1, marca, proveedor=proveedor)
        except GeminiRequestError as error:
            _registrar_llamada(modelo, "prueba", 1, marca, error, proveedor=proveedor)
            error = _llave_escrita_invalida(error, key, guardada)
            logger.info("Prueba de conexion de IA fallida proveedor=%s model=%s code=%s", proveedor, modelo, error.code)
            if error.code == "model_unavailable" and key == guardada:
                descartar_modelo(modelo, str(error), proveedor=proveedor)
            if error.code == CODIGO_LLAVE_INVALIDA and key == guardada:
                self.marcar_llave_invalida(key, str(error), operacion="prueba", proveedor=proveedor)
            resultado = {"ok": False, "proveedor": proveedor, "modelo": modelo, "latencia_ms": None, "codigo": error.code, "mensaje": str(error), "clave": clave}
            self._guardar_prueba(key, guardada, resultado, proveedor)
            return resultado
        latencia = int((time.monotonic() - inicio) * 1000)
        if key == guardada:
            rehabilitar_modelo(modelo, proveedor=proveedor)
            self.marcar_llave_correcta(key, proveedor=proveedor)
        if _llamada_real(proveedor):
            self._marcar_verificado(proveedor)
        logger.info("Prueba de conexion de IA correcta proveedor=%s model=%s latencia_ms=%d", proveedor, modelo, latencia)
        resultado = {"ok": True, "proveedor": proveedor, "modelo": modelo, "latencia_ms": latencia, "codigo": None,
                     "mensaje": f"Conexion correcta con {modelo}.", "clave": clave}
        self._guardar_prueba(key, guardada, resultado, proveedor)
        return resultado

    def _marcar_verificado(self, proveedor: str) -> None:
        """Una prueba correcta contra la API real: se quita para siempre «Sin verificar con una llave real»."""
        with self._archivo_lock:
            values = self._read(proveedor)
            if values.get("verificadoReal"):
                return
            values["verificadoReal"] = _ahora_iso()
            try:
                self._write(values, proveedor)
            except GeminiRequestError as error:
                logger.warning("No se pudo guardar la verificación del proveedor: %s", error.code)
                return
        logger.info("IA: proveedor %s verificado con una llamada real", proveedor)

    def _guardar_prueba(self, key: str, guardada: str, resultado: dict[str, Any], proveedor: str = PROVEEDOR) -> None:
        prueba = {"ok": resultado["ok"], "latencia_ms": resultado["latencia_ms"], "codigo": resultado["codigo"], "mensaje": resultado["mensaje"][:300],
                  "fecha": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "huella": _huella_llave(key)}
        if key != guardada or self._cargar(proveedor) is None:
            self._pruebas_pendientes.setdefault(proveedor, {})[resultado["modelo"]] = prueba
            return
        try:
            values = self._read(proveedor)
            values["pruebas"] = {**(values.get("pruebas") or {}), resultado["modelo"]: prueba}
            self._write(values, proveedor)
        except GeminiRequestError as error:
            logger.warning("No se pudo guardar el resultado de la prueba: %s", error.code)

    def disable(self) -> dict[str, Any]:
        values = self._read()
        values["enabled"] = False
        self._write(values)
        return self.status()

    def extract_document(self, data: bytes, mime_type: str, filename: str, forzar: bool = False, campos_solicitados: list[str] | tuple[str, ...] = (),
                         tipo: dict[str, Any] | None = None) -> dict[str, Any]:
        """Extrae el documento con Gemini.

        ``tipo`` None: estado de cuenta (prompt, esquema y caché de siempre). Con ``tipo`` ({codigo, nombre, seccion}):
        extracción genérica de los campos del tipo y de su sección repetible (incisos, asegurados…).

        El resultado se guarda en caché por (documento, modelo configurado, PROMPT_VERSION, columnas pedidas). Con
        ``forzar`` se ignora la caché y el resultado nuevo reemplaza la entrada anterior. ``campos_solicitados`` son
        los nombres de las columnas manuales que Gemini debe buscar en el documento.
        """
        campos = normalizar_campos_solicitados(campos_solicitados)
        values = self._vigente()
        proveedor = values.get("proveedor") or PROVEEDOR
        api_key = values.get("apiKey", "")
        if not api_key or not values.get("enabled", False):
            raise GeminiUnavailableError(f"{_nombre(proveedor)} no esta conectado o habilitado en FastAPI.")
        if not data:
            raise GeminiRequestError("El documento adjunto esta vacio.", code="empty_document", status_code=400)
        data, mime_type = _validate_document_input(data, mime_type, filename)
        logger.info(
            "Gemini document validated filename=%s size=%d mime_type=%s pdf_signature=%s",
            filename,
            len(data),
            mime_type,
            data.startswith(b"%PDF-"),
        )

        model = values.get("model") or _modelo_predeterminado(proveedor)
        if tipo is not None:
            seccion = _limpiar_texto(str(tipo.get("seccion") or ""), 60)
            nombre_tipo = _limpiar_texto(str(tipo.get("nombre") or "Documento"), 80)
            solo_texto = bool(tipo.get("solo_texto")) and es_cuerpo(data)
            descubrir = bool(tipo.get("descubrir")) and not campos
            significado = bool(tipo.get("por_significado")) and bool(campos)
            clave = (f"gen:{_cache_key(data, model, campos, proveedor)}:{clave_campo(nombre_tipo)}:{clave_campo(seccion)}"
                     f"{':txt' if solo_texto else ''}{':descubrir' if descubrir else ''}{':significado' if significado else ''}")

            def producir() -> dict[str, Any]:
                prompt = _prompt_generico(filename, nombre_tipo, seccion, campos, descubrir=descubrir, por_significado=significado)
                extraido, usado = _con_reintentos(model, lambda candidato: _parse_generico(_llamar_ia(proveedor)(api_key, candidato, data, mime_type, filename, prompt, DocumentoGenerico,
                                                                                                             **({"solo_texto": True} if solo_texto else {}))),
                                                  respaldos=values.get("respaldos"), proveedor=proveedor)
                return _build_result_generico(filename, extraido, usado, campos, seccion, descubrir=descubrir)
            with etapa("ia_extraccion"):
                return self._con_cache(clave, forzar, lambda: self._vigilar(api_key, producir, proveedor))
        document_hash = _cache_key(data, model, campos, proveedor)
        with etapa("ia_extraccion"):
            return self._con_cache(document_hash, forzar, lambda: self._vigilar(api_key, lambda: self._extraer_ec(data, mime_type, filename, api_key, model, campos,
                                                                                                                values.get("respaldos"), proveedor), proveedor))

    def _extraer_ec(self, data: bytes, mime_type: str, filename: str, api_key: str, model: str, campos: list[str],
                    respaldos: list[str] | None = None, proveedor: str = PROVEEDOR) -> dict[str, Any]:
        extracted, used_model = self._generate(data, mime_type, filename, api_key, model, campos, respaldos,
                                               **({} if proveedor == PROVEEDOR else {"proveedor": proveedor}))
        return _build_result(filename, extracted, used_model, campos)

    def clasificar_documento(self, data: bytes, mime_type: str, filename: str, tipos: list[dict[str, Any]]) -> dict[str, Any]:
        """Clasifica el documento entre los tipos configurados: {codigo, confianza (0 a 1), aseguradora, motivo}.

        Un código que no está en la lista se devuelve vacío. Se guarda en caché por documento y por la lista de tipos.
        """
        values = self._vigente()
        proveedor = values.get("proveedor") or PROVEEDOR
        api_key = values.get("apiKey", "")
        if not api_key or not values.get("enabled", False):
            raise GeminiUnavailableError(f"{_nombre(proveedor)} no esta conectado o habilitado en FastAPI.")
        if not data:
            raise GeminiRequestError("El documento adjunto esta vacio.", code="empty_document", status_code=400)
        data, mime_type = _validate_document_input(data, mime_type, filename)
        model = values.get("model") or _modelo_predeterminado(proveedor)
        descripcion = json.dumps(tipos, ensure_ascii=False, sort_keys=True)
        clave = f"clas:{_cache_key(data, model, (), proveedor)}:{hashlib.sha256(descripcion.encode('utf-8')).hexdigest()[:12]}"
        codigos = {str(tipo.get("codigo") or "").upper() for tipo in tipos}

        def producir() -> dict[str, Any]:
            prompt = _prompt_clasificar(filename, tipos)

            def llamar(candidato: str) -> ClasificacionDocumento:
                texto = _llamar_ia(proveedor)(api_key, candidato, data, mime_type, filename, prompt, ClasificacionDocumento)
                try:
                    return ClasificacionDocumento.model_validate_json(_strip_json_fences(texto))
                except (ValueError, TypeError) as error:
                    raise GeminiRequestError("Gemini no devolvio una clasificacion valida.", code="invalid_response") from error

            respuesta = _con_reintentos(model, llamar, operacion="clasificacion", respaldos=values.get("respaldos"), proveedor=proveedor)[0]
            codigo = respuesta.codigo.strip().upper()
            return {
                "codigo": codigo if codigo in codigos else "",
                "confianza": max(0.0, min(1.0, float(respuesta.confianza or 0))),
                "aseguradora": _limpiar_texto(respuesta.aseguradora, 120),
                "motivo": _limpiar_texto(respuesta.motivo, 300),
            }
        with etapa("ia_clasificacion"):
            return self._con_cache(clave, False, lambda: self._vigilar(api_key, producir, proveedor))

    def _con_cache(self, document_hash: str, forzar: bool, producir: Any) -> dict[str, Any]:
        """Caché compartida: una petición en curso del mismo documento se reutiliza; ``forzar`` reemplaza la entrada."""
        with self._lock:
            cached = None if forzar else self._cache.get(document_hash)
            if cached is not None:
                return copy.deepcopy(cached)
            # Una extracción en curso del mismo documento ya es un resultado nuevo: se comparte también al forzar.
            event = self._inflight.get(document_hash)
            owner = event is None
            if owner:
                event = threading.Event()
                self._inflight[document_hash] = event
                self._inflight_errors.pop(document_hash, None)

        if not owner:
            if not event.wait(timeout=120):
                raise GeminiRequestError("La extraccion anterior agoto el tiempo de espera.", code="timeout", status_code=504, retryable=True)
            with self._lock:
                cached = self._cache.get(document_hash)
                error = self._inflight_errors.pop(document_hash, None)
            if cached is not None:
                return copy.deepcopy(cached)
            if error is not None:
                raise error
            raise GeminiRequestError("Gemini no produjo un resultado reutilizable.", code="invalid_response")

        try:
            result = producir()
            with self._lock:
                # pop + asignación: la entrada reemplazada pasa a ser la más reciente.
                self._cache.pop(document_hash, None)
                self._cache[document_hash] = copy.deepcopy(result)
                while len(self._cache) > CACHE_MAX_ITEMS:
                    self._cache.pop(next(iter(self._cache)))
            return result
        except GeminiRequestError as error:
            with self._lock:
                self._inflight_errors[document_hash] = error
            raise
        finally:
            with self._lock:
                current_event = self._inflight.pop(document_hash, None)
                if current_event is not None:
                    current_event.set()

    def _generate(self, data: bytes, mime_type: str, filename: str, api_key: str, model: str, campos: list[str] | tuple[str, ...] = (),
                  respaldos: list[str] | None = None, proveedor: str = PROVEEDOR) -> tuple[StatementExtraction, str]:
        prompt = _extraction_prompt(filename, list(campos))
        return _con_reintentos(model, lambda candidato: _parse_extraction(_llamar_ia(proveedor)(api_key, candidato, data, mime_type, filename, prompt)),
                               respaldos=respaldos, proveedor=proveedor)

    def fill_field(self, data: bytes, mime_type: str, filename: str, nombre: str, filas: list[dict[str, str]]) -> dict[str, Any]:
        """"Llenar con IA": busca una sola columna para las filas actuales, sin re-extraer los movimientos.

        No usa caché: el resultado depende de las filas que el usuario tiene ahora.
        """
        campos = normalizar_campos_solicitados([nombre])
        if not campos:
            raise GeminiRequestError("El nombre del campo no es valido.", code="campo_invalido", status_code=400)
        values = self._vigente()
        proveedor = values.get("proveedor") or PROVEEDOR
        api_key = values.get("apiKey", "")
        if not api_key or not values.get("enabled", False):
            raise GeminiUnavailableError(f"{_nombre(proveedor)} no esta conectado o habilitado en FastAPI.")
        data, mime_type = _validate_document_input(data, mime_type, filename)
        model = values.get("model") or _modelo_predeterminado(proveedor)
        prompt = _prompt_llenar_campo(filename, campos[0], filas)

        def llamar(candidato: str) -> CampoLlenado:
            texto = _llamar_ia(proveedor)(api_key, candidato, data, mime_type, filename, prompt, CampoLlenado)
            try:
                return CampoLlenado.model_validate_json(_strip_json_fences(texto))
            except (ValueError, TypeError) as error:
                raise GeminiRequestError("Gemini no devolvio una respuesta valida para el campo.", code="invalid_response") from error

        respuesta = self._vigilar(api_key, lambda: _con_reintentos(model, llamar, operacion="campo", respaldos=values.get("respaldos"), proveedor=proveedor)[0],
                                  proveedor)
        return resultado_llenado(campos[0], respuesta, len(filas))

    def estructura_desde_imagen(self, data: bytes, mime_type: str) -> dict[str, Any]:
        """Conectores → «Cargar imagen»: la ESTRUCTURA de un cuerpo (JSON o XML) a partir de una captura o foto.

        Devuelve ``{"ejemplo": {...}, "modelo": "..."}``: un objeto JSON con los nombres y la anidación, y los valores de
        ejemplo vacíos. Usa el mismo modelo, reintentos y modelos de respaldo que la extracción. La imagen solo vive en
        memoria durante la llamada: no se guarda, no se cachea y no se escribe en los logs.
        """
        values = self._vigente()
        proveedor = values.get("proveedor") or PROVEEDOR
        api_key = values.get("apiKey", "")
        if not api_key or not values.get("enabled", False):
            raise GeminiUnavailableError(f"{_nombre(proveedor)} no esta conectado o habilitado en FastAPI.")
        mime_type = validar_imagen_estructura(data, mime_type)
        model = values.get("model") or _modelo_predeterminado(proveedor)
        # Sin esquema: la forma del cuerpo es libre. Se pide JSON y se valida antes de devolverlo.
        # Tope total (modelos de respaldo y reintentos incluidos) para que la pantalla nunca se quede en «Generando…».
        ejemplo, usado = self._vigilar(api_key, lambda: _con_reintentos(model, lambda candidato, restante_ms: parse_estructura(
            _llamar_ia(proveedor)(api_key, candidato, data, mime_type, "ejemplo-cuerpo", PROMPT_ESTRUCTURA, None, espera_ms=restante_ms)),
            limite_segundos=LIMITE_ESTRUCTURA_SEGUNDOS, operacion="estructura", respaldos=values.get("respaldos"), proveedor=proveedor), proveedor)
        return {"ejemplo": ejemplo, "modelo": usado}

    def _vigilar(self, api_key: str, producir: Any, proveedor: str = PROVEEDOR) -> Any:
        """Corre una llamada a la IA y anota el estado de la llave: 401/403 → «llave inválida» (aviso persistente y
        evento); una respuesta correcta lo quita."""
        try:
            resultado = producir()
        except GeminiRequestError as error:
            if error.code == CODIGO_LLAVE_INVALIDA:
                self.marcar_llave_invalida(api_key, str(error), proveedor=proveedor)
            raise
        self.marcar_llave_correcta(api_key, proveedor=proveedor)
        return resultado

    def marcar_llave_invalida(self, api_key: str, mensaje: str, operacion: str = "extraccion", proveedor: str | None = None) -> None:
        """El proveedor respondió 401/403 con ``api_key``. Si sigue siendo la key guardada, queda «llave_invalida» (la
        pantalla muestra el aviso hasta que se guarde otra key o una llamada funcione) y se registra un evento."""
        with self._archivo_lock:
            values = self._read(proveedor)
            proveedor = values.get("proveedor") or proveedor or PROVEEDOR
            if not api_key or values.get("apiKey") != api_key or values.get("estado") == CODIGO_LLAVE_INVALIDA:
                return
            values.update(estado=CODIGO_LLAVE_INVALIDA, estadoMensaje=_sin_clave(mensaje)[:300], estadoFecha=_ahora_iso())
            try:
                self._write(values, proveedor)
            except GeminiRequestError as error:
                logger.warning("No se pudo guardar el estado de la llave: %s", error.code)
        logger.warning("IA: llave invalida (401/403) proveedor=%s operacion=%s", proveedor, operacion)
        _evento("ia_llave_invalida", f"La API key de la IA ({proveedor}) fue rechazada (401/403): revísala en Configuración de IA.",
                {"proveedor": proveedor, "operacion": operacion, "llave": f"....{api_key[-4:]}"})

    def marcar_llave_correcta(self, api_key: str, proveedor: str | None = None) -> None:
        """Una llamada con la key guardada funcionó: el estado pasa a «ok» (y se quita el aviso de llave inválida)."""
        with self._archivo_lock:
            values = self._read(proveedor)
            proveedor = values.get("proveedor") or proveedor or PROVEEDOR
            anterior = values.get("estado")
            if not api_key or values.get("apiKey") != api_key or anterior == "ok":
                return
            values.update(estado="ok", estadoMensaje=None, estadoFecha=_ahora_iso())
            try:
                self._write(values, proveedor)
            except GeminiRequestError as error:
                logger.warning("No se pudo guardar el estado de la llave: %s", error.code)
                return
        if anterior == CODIGO_LLAVE_INVALIDA:
            _evento("ia_llave_valida", f"La API key de la IA ({proveedor}) vuelve a funcionar: se quita el aviso de llave inválida.", {"proveedor": proveedor})

    def _ruta(self, proveedor: str) -> Path:
        """Modo json: Gemini en ``gemini_settings.json`` (como siempre); cada otro proveedor en ``ia_<proveedor>.json``."""
        return self.path if proveedor == PROVEEDOR else self.path.with_name(f"ia_{proveedor}.json")

    def _repo(self, proveedor: str) -> Any:
        para = getattr(self._almacen, "para", None)
        return para(proveedor) if callable(para) else self._almacen

    def _leer_archivo(self, proveedor: str) -> dict[str, Any] | None:
        ruta = self._ruta(proveedor)
        if not ruta.exists():
            return None
        try:
            guardado = json.loads(ruta.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return guardado if isinstance(guardado, dict) else {}

    def _cargar(self, proveedor: str = PROVEEDOR) -> dict[str, Any] | None:
        """Lo guardado tal cual (la key cifrada): el renglón del proveedor o su archivo. None: nunca se guardó nada."""
        if self._almacen is not None:
            try:
                return self._repo(proveedor).leer()
            except Exception as error:
                # Falta la tabla (migración 0014 sin aplicar) o la base no responde: se usa el archivo.
                logger.warning("Configuración de IA: no se pudo leer la tabla ia_proveedores (%s); se usa el archivo", type(error).__name__)
        return self._leer_archivo(proveedor)

    def _guardar(self, datos: dict[str, Any], proveedor: str = PROVEEDOR, activar: bool = False) -> None:
        from .extracciones import escribir_atomico

        if self._almacen is not None:
            try:
                self._repo(proveedor).escribir(datos, activar=activar)
                return
            except Exception as error:
                logger.warning("Configuración de IA: no se pudo escribir en la tabla ia_proveedores (%s); se usa el archivo", type(error).__name__)
        if proveedor == PROVEEDOR:
            # El archivo de Gemini conserva su forma de siempre; Gemini está activo si ningún otro lo está.
            escribir_atomico(self.path, {clave: valor for clave, valor in datos.items() if clave != "activo"})
        else:
            escribir_atomico(self._ruta(proveedor), {**datos, "activo": True if activar else datos.get("activo") is True})
        if activar:
            for otro in PROVEEDORES[1:]:
                guardado = self._leer_archivo(otro) if otro != proveedor else None
                if guardado and guardado.get("activo") is True:
                    escribir_atomico(self._ruta(otro), {**guardado, "activo": False})

    def migrar_a_base(self) -> bool:
        """Modo db, al arrancar: si Gemini todavía no tiene renglón y existe ``gemini_settings.json``, su contenido (la key
        cifrada; si estaba en texto plano se cifra ahora) pasa a su renglón y el archivo se renombra a ``.migrado``. Queda
        activo si ningún otro proveedor lo está. Devuelve si migró algo."""
        if self._almacen is None or not self.path.exists():
            return False
        with self._archivo_lock:
            try:
                repo = self._repo(PROVEEDOR)
                if repo.leer() is not None:
                    return False
                guardado = json.loads(self.path.read_text(encoding="utf-8"))
            except Exception as error:
                logger.warning("Configuración de IA: no se pudo migrar %s a la base (%s)", self.path.name, type(error).__name__)
                return False
            if not isinstance(guardado, dict):
                return False
            valores = {clave: valor for clave, valor in guardado.items() if clave != "apiKey"}
            if guardado.get("apiKey"):
                from .seguridad import LlaveCifradoInvalida

                try:
                    valores["apiKeyCifrada"] = self._cifrador().cifrar(str(guardado["apiKey"]))
                except LlaveCifradoInvalida as error:
                    logger.warning("Configuración de IA: la key está en texto plano y no hay llave de cifrado (%s); no se migra", error)
                    return False
            try:
                repo.escribir(valores, activar=self._almacen.activo() is None)
            except Exception as error:
                logger.warning("Configuración de IA: no se pudo escribir en la tabla ia_proveedores (%s); se sigue con el archivo", type(error).__name__)
                return False
            destino = self.path.with_name(self.path.name + ".migrado")
            try:
                self.path.replace(destino)
            except OSError as error:
                logger.warning("Configuración de IA: migrada a la base, pero no se pudo renombrar %s (%s)", self.path.name, error)
        logger.info("Configuración de IA migrada de %s a la tabla ia_proveedores", self.path.name)
        return True

    def _read(self, proveedor: str | None = None) -> dict[str, Any]:
        """La configuración del proveedor (sin él, el activo) con la key descifrada solo en memoria y ``proveedor``."""
        with self._archivo_lock:
            proveedor = proveedor or self.proveedor_activo()
            guardado = self._cargar(proveedor)
            if guardado is None:
                if proveedor != PROVEEDOR:
                    return {"apiKey": "", "model": "", "enabled": False, "proveedor": proveedor}
                return {
                    "apiKey": os.getenv("GOOGLE_GEMINI_API_KEY", os.getenv("GEMINI_API_KEY", "")),
                    "model": os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite"),
                    "enabled": False,
                    "proveedor": proveedor,
                }
            if guardado.get("apiKey"):
                # Archivo de antes del cifrado: la key en texto plano se cifra ahora (si hay llave) y desaparece del archivo.
                self._migrar_texto_plano(guardado, proveedor)
                return {**guardado, "proveedor": proveedor}
            valores = {clave: valor for clave, valor in guardado.items() if clave != "apiKeyCifrada"}
            valores["apiKey"] = self._descifrar(guardado.get("apiKeyCifrada"))
            valores["proveedor"] = proveedor
            return valores

    def _cifrador(self) -> Any:
        return (self._fabrica_cifrador or _cifrador_predeterminado)()

    def _descifrar(self, token: Any) -> str:
        if not isinstance(token, str) or not token:
            return ""
        from .seguridad import CredencialIlegible, LlaveCifradoInvalida

        try:
            return self._cifrador().descifrar(token)
        except (CredencialIlegible, LlaveCifradoInvalida) as error:
            # Sin la llave correcta la key no sirve: la IA queda «sin configurar» hasta guardar una key nueva.
            logger.warning("La API key de la IA no se puede descifrar: %s", error)
            return ""

    def _migrar_texto_plano(self, guardado: dict[str, Any], proveedor: str = PROVEEDOR) -> bool:
        """Cifra la key que estaba en texto plano y reescribe el archivo sin ella. Sin llave de cifrado, la deja como
        está (y avisa en el log) para no dejar la IA sin key."""
        from .seguridad import LlaveCifradoInvalida

        try:
            self._write(dict(guardado), proveedor)
        except (GeminiRequestError, LlaveCifradoInvalida) as error:
            logger.warning("La API key de la IA sigue en texto plano en %s: %s", self._ruta(proveedor).name, error)
            return False
        logger.info("La API key de la IA quedó cifrada en %s (ya no está en texto plano).", self._ruta(proveedor).name)
        return True

    def migrar_llave(self) -> bool:
        """Al arrancar: si el archivo todavía tiene la key en texto plano, la cifra. Devuelve si migró algo."""
        with self._archivo_lock:
            if not self.path.exists():
                return False
            try:
                guardado = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                return False
            return isinstance(guardado, dict) and bool(guardado.get("apiKey")) and self._migrar_texto_plano(guardado)

    def _write(self, values: dict[str, Any], proveedor: str | None = None, activar: bool = False) -> None:
        """Guarda la configuración del proveedor con la key cifrada (``apiKeyCifrada``); nunca escribe ``apiKey``.
        ``activar`` lo deja como el único proveedor activo."""
        from .seguridad import LlaveCifradoInvalida

        proveedor = proveedor or values.get("proveedor") or self.proveedor_activo()
        datos = {clave: valor for clave, valor in values.items() if clave not in {"apiKey", "apiKeyCifrada", "proveedor"}}
        api_key = str(values.get("apiKey") or "")
        if api_key:
            try:
                datos["apiKeyCifrada"] = self._cifrador().cifrar(api_key)
            except LlaveCifradoInvalida as error:
                raise GeminiRequestError(f"No se puede guardar la API key sin cifrar: {error}", code="sin_llave", status_code=422) from error
        with self._archivo_lock:
            self._guardar(datos, proveedor, activar)


def _nombre(proveedor: str) -> str:
    return NOMBRES_PROVEEDOR.get(proveedor, proveedor)


def _modelo_predeterminado(proveedor: str) -> str:
    return os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite") if proveedor == PROVEEDOR else ""


def _verificado(proveedor: str, valores: dict[str, Any]) -> bool:
    """Gemini ya se usa con llaves reales. Claude y OpenAI quedan «Sin verificar con una llave real» hasta una prueba
    correcta contra la API real (no el servidor simulado)."""
    return proveedor == PROVEEDOR or bool(valores.get("verificadoReal"))


def _anthropic() -> Any:
    from . import anthropic_ia

    return anthropic_ia


def _openai() -> Any:
    from . import openai_ia

    return openai_ia


def _modulo_http(proveedor: str) -> Any:
    """El módulo de un proveedor por HTTP directo (Claude u OpenAI); None para Gemini (google-genai)."""
    if proveedor == PROVEEDOR_ANTHROPIC:
        return _anthropic()
    if proveedor == PROVEEDOR_OPENAI:
        return _openai()
    return None


def _llamada_real(proveedor: str) -> bool:
    modulo = _modulo_http(proveedor)
    return modulo is not None and modulo.es_url_oficial()


def _llamar_ia(proveedor: str) -> Any:
    """La función que manda el documento al proveedor (misma firma que ``_call_gemini_sdk``)."""
    modulo = _modulo_http(proveedor)
    return modulo.llamar if modulo is not None else _call_gemini_sdk


def _listar_modelos_ia(proveedor: str, api_key: str, aptos: bool = True) -> list[dict[str, Any]]:
    modulo = _modulo_http(proveedor)
    return modulo.listar_modelos(api_key, aptos=aptos) if modulo is not None else _listar_modelos_sdk(api_key)


def _probar_ia(proveedor: str, api_key: str, modelo: str) -> None:
    modulo = _modulo_http(proveedor)
    if modulo is not None:
        modulo.probar(api_key, modelo)
    else:
        _probar_sdk(api_key, modelo)


# --- Modelos descartados (tabla ia_modelos_descartados, Alembic 0013) ---------------------------------------------
# Un modelo que respondió 404 («no longer available to new users») o que ya no está en la lista del proveedor (retirado)
# no se vuelve a intentar en cada documento, tampoco después de reiniciar: queda guardado hasta que se guarde otra API
# key o se cambie de proveedor, o hasta que una prueba de conexión con él salga bien. La lista de modelos NO lo
# rehabilita: Gemini lista modelos que ya responden 404 a las keys nuevas.
class _DescartadosMemoria:
    """Mismo trato que los repositorios, en memoria: sin repositorio configurado (pruebas) o si la tabla falta."""

    def __init__(self) -> None:
        self._datos: dict[tuple[str, str], str] = {}
        self._lock = threading.Lock()

    def todos(self, proveedor: str) -> dict[str, str]:
        with self._lock:
            return {modelo: motivo for (dueno, modelo), motivo in self._datos.items() if dueno == proveedor}

    def descartar(self, proveedor: str, modelo: str, motivo: str, codigo: str = "model_unavailable") -> None:
        with self._lock:
            self._datos[(proveedor, modelo)] = motivo

    def rehabilitar(self, proveedor: str, modelo: str | None = None) -> None:
        with self._lock:
            for clave in [clave for clave in self._datos if clave[0] == proveedor and (modelo is None or clave[1] == modelo)]:
                del self._datos[clave]


_memoria_descartados = _DescartadosMemoria()
_descartados: Any = _memoria_descartados


def configurar_descartados(repositorio: Any) -> None:
    """``main`` le da el repositorio (``DescartadosIaJson`` o ``DescartadosIaDb``); ``None`` vuelve a la memoria."""
    global _descartados
    _descartados = repositorio or _memoria_descartados


def _en_descartados(trabajo: Any) -> Any:
    """Usa el repositorio; si falla (p. ej. falta la migración 0013), la memoria, para no detener la extracción."""
    try:
        return trabajo(_descartados)
    except Exception as error:
        if _descartados is _memoria_descartados:
            raise
        logger.warning("Modelos descartados: no se pudo usar el repositorio (%s); se usa la memoria", type(error).__name__)
        return trabajo(_memoria_descartados)
TIMEOUT_SEGUNDOS_PREDETERMINADO = 30


def timeout_ms() -> int:
    """Espera máxima por intento a Gemini: ``GEMINI_TIMEOUT_SEGUNDOS`` (30 s por omisión, de 5 a 600)."""
    valor = os.getenv("GEMINI_TIMEOUT_SEGUNDOS", "").strip()
    try:
        segundos = int(valor) if valor else TIMEOUT_SEGUNDOS_PREDETERMINADO
    except ValueError:
        logger.warning("GEMINI_TIMEOUT_SEGUNDOS no es un entero (%r); se usan %d s.", valor, TIMEOUT_SEGUNDOS_PREDETERMINADO)
        segundos = TIMEOUT_SEGUNDOS_PREDETERMINADO
    return max(5, min(segundos, 600)) * 1000


# --- Registro de llamadas (tabla ia_llamadas, Alembic 0012) -------------------------------------------------------
# Un renglón por intento: proveedor, modelo, operación, milisegundos, resultado, código de error y tokens. Nunca el
# contenido del documento, el prompt, la respuesta ni la API key. Sin repositorio configurado (pruebas) no se registra.
_registro: Any = None
_uso_local = threading.local()


def configurar_registro(repositorio: Any) -> None:
    """``main`` le da el repositorio (``LlamadasIaJson`` o ``LlamadasIaDb``); ``None`` lo apaga."""
    global _registro
    _registro = repositorio


def _registrar_llamada(modelo: str, operacion: str, intento: int, inicio: float, error: GeminiRequestError | None = None,
                       proveedor: str = PROVEEDOR) -> None:
    milisegundos = round((time.perf_counter() - inicio) * 1000)
    uso = getattr(_uso_local, "tokens", None)
    _uso_local.tokens = None
    if _registro is None:
        return
    try:
        _registro.registrar({"proveedor": proveedor, "modelo": modelo, "operacion": operacion, "intento": intento, "milisegundos": milisegundos,
                             "resultado": "ok" if error is None else "error", "codigo": None if error is None else error.code,
                             "estado_http": None if error is None else error.estado_http, "detalle": uso if error is None else None})
    except Exception as falla:  # El registro nunca detiene una extracción.
        logger.warning("No se pudo registrar la llamada a la IA: %s", type(falla).__name__)


def descartar_modelo(modelo: str, motivo: str, codigo: str = "model_unavailable", proveedor: str = PROVEEDOR) -> None:
    if modelo not in modelos_descartados(proveedor):
        logger.warning("IA: el modelo %s de %s no esta disponible (%s); ya no se intenta hasta cambiar de llave o probarlo", modelo, proveedor, codigo)
    _en_descartados(lambda almacen: almacen.descartar(proveedor, modelo, _sin_clave(motivo)[:300], codigo))


def rehabilitar_modelo(modelo: str | None = None, proveedor: str = PROVEEDOR) -> None:
    """Quita un modelo (o todos los del proveedor, sin modelo) de los descartados."""
    _en_descartados(lambda almacen: almacen.rehabilitar(proveedor, modelo))


def modelos_descartados(proveedor: str = PROVEEDOR) -> dict[str, str]:
    return dict(_en_descartados(lambda almacen: almacen.todos(proveedor)))


def _error_mas_util(errores: list[GeminiRequestError]) -> GeminiRequestError:
    """De los errores de todos los modelos probados, el que explica la falla: el primero que NO sea «modelo no
    disponible» (p. ej. el 503 del modelo configurado), no el 404 de la última alternativa retirada."""
    for error in errores:
        if error.code != "model_unavailable":
            return error
    return errores[0]


def _con_reintentos(model: str, llamar: Any, limite_segundos: float | None = None, operacion: str = "extraccion",
                    respaldos: list[str] | None = None, proveedor: str = PROVEEDOR) -> tuple[Any, str]:
    """Llama a Gemini con el modelo configurado y sus alternativas. 503, 429 y tiempo agotado se reintentan con el mismo
    modelo con espera creciente (``esperas_reintento``: 1, 3 y 8 s) antes de pasar al respaldo; 401/403 (llave inválida)
    no se reintenta. Los modelos descartados (404) se saltan; si todos lo están, falla sin llamar a la API.

    Con ``limite_segundos`` la función recibe además los milisegundos que quedan (``llamar(modelo, restante_ms)``) y
    no empieza otro intento cuando el tiempo se acabó: falla con el error más útil o con «tiempo agotado»."""
    nombre = _nombre(proveedor)
    descartados = modelos_descartados(proveedor)
    candidates = [candidato for candidato in _model_candidates(model, respaldos, proveedor) if candidato not in descartados]
    if not candidates:
        raise GeminiRequestError(f"El modelo de {nombre} no esta disponible: {model} (ni sus alternativas). Elige otro modelo en Configuracion de IA.",
                                 code="model_unavailable", status_code=502)
    fin = time.monotonic() + limite_segundos if limite_segundos else None
    errores: list[GeminiRequestError] = []

    def sin_tiempo() -> GeminiRequestError:
        return errores and _error_mas_util(errores) or GeminiRequestError(
            f"{nombre} no respondio en {round(limite_segundos or 0)} s.", code="timeout", status_code=504, retryable=True)

    esperas = esperas_reintento()
    for candidate in candidates:
        for attempt in range(len(esperas) + 1):
            if fin is not None and fin - time.monotonic() < 1:
                raise sin_tiempo()
            inicio = time.perf_counter()
            _uso_local.tokens = None
            try:
                resultado = llamar(candidate) if fin is None else llamar(candidate, int((fin - time.monotonic()) * 1000))
                logger.info("%s intento modelo=%s intento=%d ms=%d resultado=ok", nombre, candidate, attempt + 1, round((time.perf_counter() - inicio) * 1000))
                _registrar_llamada(candidate, operacion, attempt + 1, inicio, proveedor=proveedor)
                return resultado, candidate
            except GeminiRequestError as error:
                # Medición: cuánto se va en cada modelo que falla antes de pasar al siguiente.
                logger.info("%s intento modelo=%s intento=%d ms=%d resultado=%s", nombre, candidate, attempt + 1, round((time.perf_counter() - inicio) * 1000), error.code)
                _registrar_llamada(candidate, operacion, attempt + 1, inicio, error, proveedor=proveedor)
                errores.append(error)
                if error.code == "model_unavailable":
                    descartar_modelo(candidate, str(error), proveedor=proveedor)
                if error.code in CODIGOS_RESPUESTA_INCOMPLETA:
                    raise
                if not error.retryable:
                    if _is_model_error(str(error)) and candidate != candidates[-1]:
                        break
                    raise _error_mas_util(errores) if error.code == "model_unavailable" else error
                # 503, 429 y tiempo agotado: espera creciente (1, 3 y 8 s) y otra vez el mismo modelo; agotadas las
                # esperas se pasa al respaldo. Otros errores transitorios (sin red…) se reintentan una vez.
                espera = esperas[attempt] if attempt < len(esperas) and (error.code in CODIGOS_CON_ESPERA or attempt == 0) else None
                if espera is None:
                    break
                if fin is not None and fin - time.monotonic() - espera < 1:
                    raise sin_tiempo()
                logger.info("IA reintento proveedor=%s modelo=%s codigo=%s espera_s=%s", proveedor, candidate, error.code, espera)
                _dormir(espera)
    raise _error_mas_util(errores) if errores else GeminiRequestError(f"{nombre} no devolvio una respuesta valida.", code="invalid_response")


def _call_gemini_sdk(api_key: str, model: str, data: bytes, mime_type: str, filename: str, prompt: str | None = None, schema: Any = StatementExtraction,
                     espera_ms: int | None = None, solo_texto: bool = False) -> str:
    try:
        from google import genai
        from google.genai import types
    except ImportError as error:
        raise GeminiRequestError(
            "Falta la dependencia google-genai en el backend.",
            code="sdk_missing",
            status_code=503,
        ) from error

    try:
        espera = timeout_ms() if espera_ms is None else max(1000, min(espera_ms, timeout_ms()))
        client = _cliente(genai, types, api_key, espera)
        if es_cuerpo(data):
            # Cuerpo del correo: el HTML limpio va como texto y sus imágenes como imágenes (nunca el HTML crudo).
            # Con ``solo_texto`` (Aviso de siniestro) nunca se mandan las imágenes: son logos y banners, no datos.
            texto, imagenes = partes_para_ia(data)
            documento = [types.Part.from_text(text=texto), *(() if solo_texto else (types.Part.from_bytes(data=imagen, mime_type=mime) for imagen, mime in imagenes))]
        else:
            documento = [types.Part.from_bytes(data=data, mime_type=mime_type)]
        response = client.models.generate_content(
            model=model,
            contents=[
                *documento,
                prompt if prompt is not None else _extraction_prompt(filename),
            ],
            config=types.GenerateContentConfig(
                temperature=0,
                max_output_tokens=max_output_tokens(),
                response_mime_type="application/json",
                response_schema=schema,
            ),
        )
        _registrar_uso(model, response)
        # Antes de leer el texto: una respuesta cortada nunca se trata como extracción completa,
        # aunque el JSON parcial se pueda leer.
        _verificar_finalizacion(response)
        text = getattr(response, "text", None)
        if not isinstance(text, str) or not text.strip():
            raise GeminiRequestError("Gemini devolvio una respuesta vacia.", code="invalid_response")
        return text
    except GeminiRequestError:
        raise
    except Exception as error:
        raise _traducir_error_sdk(error, model) from error


def _traducir_error_sdk(error: Exception, model: str) -> GeminiRequestError:
    """Error del SDK de Gemini → GeminiRequestError con un mensaje entendible (nunca incluye la API key).

    La causa real queda en el log (tipo, estado HTTP y mensaje del SDK, sin la clave ni el documento)."""
    message = str(error) or "Error no especificado"
    traducido = _clasificar_error_sdk(error, message, model)
    traducido.estado_http = _estado_http(error)
    logger.warning("Gemini error modelo=%s codigo=%s tipo=%s http=%s detalle=%s", model, traducido.code, type(error).__name__,
                   _estado_http(error), _sin_clave(message)[:400])
    return traducido


def _ahora_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _sin_clave(texto: str) -> str:
    texto = re.sub(r"AIza[0-9A-Za-z_\-]{10,}", "AIza***", texto)
    texto = re.sub(r"sk-ant-[0-9A-Za-z_\-]{6,}", "sk-ant-***", texto)
    # OpenAI no documenta el formato de sus llaves (sk-proj-…, sk-svcacct-…, sk-…): cualquier sk- largo se tapa.
    return re.sub(r"sk-[0-9A-Za-z_\-]{16,}", "sk-***", texto)


# Parámetros de la llamada que la versión instalada de google-genai (o el modelo) no acepta.
PISTAS_PARAMETROS = ("unexpected keyword", "extra inputs are not permitted", "unknown name", "invalid json payload",
                     "response_mime_type", "response_schema", "json mode is not enabled")


def _clasificar_error_sdk(error: Exception, message: str, model: str) -> GeminiRequestError:
    lowered = message.lower()
    estado = _estado_http(error)
    if isinstance(error, TypeError) or (estado in {None, 400} and any(pista in lowered for pista in PISTAS_PARAMETROS)
                                        and "api key" not in lowered):
        return GeminiRequestError(f"La llamada a Gemini usa parametros que el modelo {model} o la version instalada de google-genai no aceptan.",
                                  code="parametros_no_soportados", status_code=502)
    if estado in {401, 403} or "401" in lowered or "403" in lowered or "api key" in lowered or "permission" in lowered:
        # 401/403: la llave no sirve (inválida, revocada o sin permisos). No se reintenta ni se prueban los respaldos.
        return GeminiRequestError("Llave inválida: la API key de Gemini no es válida o no tiene permisos. Revísala en Configuración de IA.",
                                  code=CODIGO_LLAVE_INVALIDA, status_code=502)
    if "429" in lowered or "quota" in lowered or "rate limit" in lowered:
        return GeminiRequestError("Gemini rechazo la solicitud por cuota o limite de velocidad.", code="quota", status_code=429, retryable=True)
    if "timeout" in lowered or "deadline" in lowered or "timed out" in lowered:
        return GeminiRequestError("Gemini agoto el tiempo de espera.", code="timeout", status_code=504, retryable=True)
    # Caída temporal del servicio o del modelo (500, 502, 503, 504): se reintenta con los modelos de respaldo. Va antes de
    # "modelo no disponible" porque estos mensajes también dicen "model" ("The model is overloaded").
    estado_http = _estado_http(error)
    if estado_http in {500, 502, 503, 504} or any(texto in lowered for texto in ("overloaded", "unavailable", "internal error", "bad gateway")):
        estado_http = estado_http if estado_http in {500, 502, 503, 504} else 503
        return GeminiRequestError(f"Gemini no esta disponible por ahora ({estado_http}) con el modelo {model}.", code="unavailable", status_code=estado_http, retryable=True)
    if "404" in lowered or "not found" in lowered or "model" in lowered and "not" in lowered:
        return GeminiRequestError(f"El modelo de Gemini no esta disponible: {model}.", code="model_unavailable", status_code=502, retryable=False)
    if any(texto in lowered for texto in ("connection", "getaddrinfo", "name resolution", "network", "unreachable")):
        return GeminiRequestError("No se pudo conectar con Gemini: revisa la conexion a internet del servidor.", code="sin_red", status_code=503, retryable=True)
    return GeminiRequestError(f"No se pudo completar la solicitud a Gemini: {message}", code="request", retryable=True)


PRUEBA_TIMEOUT_MS = 20000


def _cliente(genai: Any, types: Any, api_key: str, timeout: int) -> Any:
    """Cliente de google-genai. ``GEMINI_BASE_URL`` (opcional) cambia el servidor: un proxy, o el servidor simulado de
    las pruebas. Sin la variable se usa el de Google."""
    base_url = os.getenv("GEMINI_BASE_URL", "").strip()
    opciones = types.HttpOptions(timeout=timeout, **({"base_url": base_url} if base_url else {}))
    return genai.Client(api_key=api_key, http_options=opciones)


def _listar_modelos_sdk(api_key: str) -> list[dict[str, Any]]:
    """Modelos que la API key puede usar para generar contenido: [{id, nombre}] (sin el prefijo ``models/``)."""
    try:
        from google import genai
        from google.genai import types
    except ImportError as error:
        raise GeminiRequestError("Falta la dependencia google-genai en el backend.", code="sdk_missing", status_code=503) from error
    try:
        client = _cliente(genai, types, api_key, PRUEBA_TIMEOUT_MS)
        salida: list[dict[str, Any]] = []
        for modelo in client.models.list():
            acciones = [str(a) for a in (getattr(modelo, "supported_actions", None) or [])]
            if acciones and not any("generatecontent" in a.lower() for a in acciones):
                continue
            ident = str(getattr(modelo, "name", "") or "").removeprefix("models/")
            if ident:
                salida.append({"id": ident, "nombre": str(getattr(modelo, "display_name", "") or ident)})
        return salida
    except GeminiRequestError:
        raise
    except Exception as error:
        raise _traducir_error_sdk(error, "lista de modelos") from error


def _probar_sdk(api_key: str, model: str) -> None:
    """Llamada mínima al modelo (sin documento) para comprobar la API key y el modelo. Falla con GeminiRequestError."""
    try:
        from google import genai
        from google.genai import types
    except ImportError as error:
        raise GeminiRequestError("Falta la dependencia google-genai en el backend.", code="sdk_missing", status_code=503) from error
    try:
        client = _cliente(genai, types, api_key, PRUEBA_TIMEOUT_MS)
        client.models.generate_content(model=model, contents=["Responde solo: OK"], config=types.GenerateContentConfig(temperature=0, max_output_tokens=5))
    except GeminiRequestError:
        raise
    except Exception as error:
        raise _traducir_error_sdk(error, model) from error


def _estado_http(error: Exception) -> int | None:
    """Código HTTP de un error del SDK de Gemini (``APIError.code``), o el que aparezca al inicio del mensaje."""
    codigo = getattr(error, "code", None) or getattr(error, "status_code", None)
    if isinstance(codigo, int):
        return codigo
    coincidencia = re.match(r"\s*(\d{3})\b", str(error))
    return int(coincidencia.group(1)) if coincidencia else None


def _nombre_finalizacion(response: Any) -> str | None:
    """Nombre de ``finish_reason`` del primer candidato ("STOP", "MAX_TOKENS"…), o None si no viene."""
    candidatos = getattr(response, "candidates", None) or []
    if not candidatos:
        return None
    razon = getattr(candidatos[0], "finish_reason", None)
    if razon is None:
        return None
    nombre = getattr(razon, "name", None) or str(razon)
    return nombre.rsplit(".", 1)[-1].upper()


def _verificar_finalizacion(response: Any) -> None:
    razon = _nombre_finalizacion(response)
    if razon is None or razon in {"STOP", "FINISH_REASON_UNSPECIFIED"}:
        return
    if razon == "MAX_TOKENS":
        raise GeminiRequestError(
            "El estado de cuenta es demasiado largo: la respuesta de Gemini se corto por el limite de salida "
            f"({max_output_tokens()} tokens) y no se uso. Ninguna extraccion parcial se trata como completa.",
            code="respuesta_truncada",
            status_code=422,
        )
    raise GeminiRequestError(
        f"Gemini termino la respuesta antes de completarla (motivo: {razon}); la extraccion no se uso.",
        code="respuesta_incompleta",
        status_code=502,
    )


def _registrar_uso(model: str, response: Any) -> None:
    uso = getattr(response, "usage_metadata", None)
    # Solo los números de tokens pasan al registro de llamadas.
    tokens = {"entrada": getattr(uso, "prompt_token_count", None), "salida": getattr(uso, "candidates_token_count", None),
              "razonamiento": getattr(uso, "thoughts_token_count", None)}
    _uso_local.tokens = {clave: valor for clave, valor in tokens.items() if isinstance(valor, int)} or None
    logger.info(
        "Gemini response model=%s finish_reason=%s output_tokens=%s thoughts_tokens=%s limit=%d",
        model,
        _nombre_finalizacion(response),
        getattr(uso, "candidates_token_count", None),
        getattr(uso, "thoughts_token_count", None),
        max_output_tokens(),
    )


def _validate_document_input(data: bytes, mime_type: str, filename: str) -> tuple[bytes, str]:
    if not data:
        raise GeminiRequestError("El documento esta vacio.", code="empty_document", status_code=400)
    if es_cuerpo(data):
        return data, MIME_CUERPO
    has_pdf_signature = data.startswith(b"%PDF-")
    is_pdf = filename.lower().endswith(".pdf") or mime_type == "application/pdf" or has_pdf_signature
    if is_pdf and not data.startswith(b"%PDF-"):
        raise GeminiRequestError("El documento no comienza con la firma %PDF- esperada.", code="invalid_document", status_code=422)
    if is_pdf:
        return data, "application/pdf"
    if mime_type not in {"image/png", "image/jpeg", "image/webp"}:
        raise GeminiRequestError(f"Tipo MIME no soportado para Gemini: {mime_type}.", code="unsupported_mime", status_code=415)
    return data, mime_type


def _extraction_prompt(filename: str, campos: list[str] | None = None) -> str:
    return f"""Analiza el estado de cuenta bancario adjunto llamado {filename!r}.

Devuelve unicamente un objeto JSON que cumpla el esquema recibido. Extrae el resumen del estado de cuenta y TODOS los movimientos visibles. No inventes datos, no completes texto con conocimiento externo y no conviertas un valor ilegible en cero. Usa cadenas vacias para valores no visibles o no aplicables.

Resumen: `banco`, `titular`, `cuenta`, `periodo`, `moneda`, `saldo_inicial`, `total_cargos` (cargos/retiros), `total_abonos` (abonos/depositos) y `saldo_final`, tal como aparecen en el documento.

Movimientos: para cada uno conserva `fecha`, `concepto`, `referencia`, `cargo`, `abono` y `saldo`. Copia los importes EXACTAMENTE como estan impresos, con sus separadores de miles y decimales, signos, parentesis y sufijos (CR, DR, etc.); no los reformatees ni los calcules. Un movimiento lleva importe en `cargo` o en `abono`, segun la columna donde aparece; deja vacia la otra. `saldo` es el saldo despues del movimiento, si el documento lo muestra. No conviertas la fila `SALDO INICIAL` en un movimiento: usa ese valor solo como `saldo_inicial`.

Campos adicionales: si los movimientos muestran columnas distintas de las seis anteriores (por ejemplo `VSM`, `Sucursal`, `Folio`), agrega en `adicionales` de cada movimiento un elemento por columna con `campo` (el encabezado tal como esta impreso) y `valor` (el texto impreso en esa fila). Si el documento muestra una sola vez un dato que no esta en el resumen (por ejemplo `Numero de credito`), agregalo en `campos_adicionales` con `nombre` y `valor_documento` tal como estan impresos. Solo incluye campos y valores que aparecen literalmente en el documento: nunca inventes nombres ni valores, no repitas los campos del resumen ni de los movimientos, y deja las listas vacias si no hay campos adicionales.

El documento puede tener varias paginas. Cuenta cada movimiento una sola vez. Si una fila no es legible, conserva la fila y deja vacios solo los campos ilegibles. Incluye en `notas` cualquier advertencia de lectura, pagina o discrepancia evidente.{_instrucciones_campos_solicitados(campos or [])}"""


def _instrucciones_campos_solicitados(campos: list[str]) -> str:
    if not campos:
        return ""
    lista = "\n".join(f"- {json.dumps(nombre, ensure_ascii=False)}" for nombre in campos)
    return f"""

Columnas pedidas por el usuario: busca en el documento cada uno de estos datos.
{lista}
Para cada una agrega un elemento en `campos_solicitados` con `nombre` (exactamente como aparece en la lista) y `encontrado`. Si el dato aparece por movimiento, pon su valor en `adicionales` de cada movimiento con `campo` igual al nombre de la lista. Si es un dato unico del documento (por ejemplo el nombre del titular), ponlo en `valor_documento`. Si el dato no aparece en el documento, usa `encontrado` = false y deja los valores vacios. Copia los valores tal como estan impresos: nunca inventes, deduzcas ni calcules un valor."""


def _prompt_llenar_campo(filename: str, nombre: str, filas: list[dict[str, str]]) -> str:
    movimientos = "\n".join(json.dumps({"indice": indice, **fila}, ensure_ascii=False) for indice, fila in enumerate(filas))
    return f"""Analiza el estado de cuenta bancario adjunto llamado {filename!r} y busca el dato {json.dumps(nombre, ensure_ascii=False)}.

Devuelve unicamente un objeto JSON que cumpla el esquema recibido. Estos son los movimientos ya capturados, uno por linea, con su `indice`:
{movimientos or "(sin movimientos)"}

Si el dato aparece por movimiento, agrega en `valores` un elemento por cada movimiento donde aparece, con su `indice` y el `valor` tal como esta impreso. Si es un dato unico del documento (por ejemplo el nombre del titular), ponlo en `valor_documento` y deja `valores` vacio. Usa `encontrado` = true solo si el dato aparece literalmente en el documento; si no aparece, usa `encontrado` = false y deja todo vacio. Nunca inventes, deduzcas ni calcules un valor."""


def _parse_extraction(value: str) -> StatementExtraction:
    try:
        return StatementExtraction.model_validate_json(_strip_json_fences(value))
    except (ValueError, TypeError) as error:
        raise GeminiRequestError("Gemini no devolvio una extraccion bancaria estructurada valida.", code="invalid_response") from error


def _prompt_clasificar(filename: str, tipos: list[dict[str, Any]]) -> str:
    lista = "\n".join(json.dumps(tipo, ensure_ascii=False) for tipo in tipos)
    return f"""Clasifica el documento adjunto llamado {filename!r} en uno de estos tipos de documento (uno por linea, en JSON):
{lista}

Cada tipo puede traer una `descripcion` corta de lo que lo distingue: usala para decidir. Revisa todas las paginas: algunos PDF empiezan con un aviso de cobro, una carta o una hoja de asistencia y el documento principal viene despues.

Devuelve unicamente un objeto JSON que cumpla el esquema recibido:
- `codigo`: el `codigo` del tipo que corresponde, exactamente como aparece en la lista. Si no corresponde a ninguno, deja `codigo` vacio.
- `confianza`: un numero de 0 a 1 que indica que tan seguro estas de la clasificacion (1 = seguro).
- `aseguradora`: el nombre de la aseguradora, banco o empresa que emite el documento, tal como aparece impreso; vacio si no aparece.
- `motivo`: una frase corta que explique la clasificacion.
No inventes datos: usa solo lo que se ve en el documento."""


INSTRUCCION_DESCUBRIR = (
    "El tipo todavia no tiene campos configurados: con este documento se arma su estructura. En `datos` agrega CADA dato del aviso que "
    "tenga una etiqueta visible, con `nombre` = la etiqueta EXACTAMENTE como aparece en el documento (sin los dos puntos finales, sin "
    "traducirla, abreviarla ni renombrarla) y `valor` = el texto que la acompana. Si una etiqueta aparece sin valor, incluyela con "
    "`valor` vacio. Si un renglon junta varias etiquetas (por ejemplo `Poliza: X Inciso: Y`), separa cada una. No incluyas los datos "
    "del encabezado del correo (De, Para, Asunto, Fecha del mensaje), saludos, avisos legales o de privacidad, firmas, direcciones de "
    "la aseguradora ni textos sin etiqueta."
)


INSTRUCCION_SIGNIFICADO = (
    "Los campos pedidos son la PLANTILLA de este tipo de siniestro. Cada aseguradora (GNP, Qualitas, Capital, El Potosi y otras) "
    "usa etiquetas distintas para el mismo dato: busca cada campo por su SIGNIFICADO, no por la etiqueta exacta. Por ejemplo "
    "`Numero de reporte`, `No. Siniestro`, `Folio` o `Reporte` pueden ser el mismo dato; `Conductor` y `Nombre del conductor` "
    "tambien; `Ubicacion`, `Lugar del siniestro` o `Direccion del accidente` tambien. Usa cada dato del documento para UN solo "
    "campo, el que mejor le corresponda. Si ningun dato del documento corresponde a un campo, pon `encontrado` = false y deja el "
    "valor vacio: nunca lo adivines ni lo completes con otro dato parecido. No agregues a `campos_solicitados` nombres que no "
    "esten en la lista y no los renombres."
)


def _prompt_generico(filename: str, nombre_tipo: str, seccion: str, campos: list[str], *, descubrir: bool = False, por_significado: bool = False) -> str:
    pedidos = "\n".join(f"- {json.dumps(nombre, ensure_ascii=False)}" for nombre in campos) or "- (ninguno: el tipo aun no tiene campos configurados)"
    if seccion:
        filas = (f"Seccion repetible `{seccion}`: el documento puede listar varias filas de {seccion!r} (por ejemplo cada vehiculo, persona o "
                 "cobertura). Agrega en `filas` un elemento por cada fila, y en `valores` un elemento por dato de esa fila con `campo` (el "
                 "encabezado o el nombre pedido) y `valor` (el texto impreso en esa fila).")
    else:
        filas = ("Este tipo no tiene seccion repetible configurada. Aun asi, si el documento muestra una tabla con varias filas (por ejemplo "
                 "asegurados, vehiculos o coberturas), agrega cada fila en `filas` con sus `valores` (`campo` = encabezado, `valor` = texto "
                 "impreso): se usa solo para avisar al usuario que configure una seccion.")
    return f"""Analiza el documento adjunto llamado {filename!r}. Es un documento del tipo {nombre_tipo!r}.

Devuelve unicamente un objeto JSON que cumpla el esquema recibido. No inventes datos, no completes texto con conocimiento externo y copia los valores EXACTAMENTE como estan impresos. Usa cadenas vacias para valores no visibles.

`aseguradora`: el nombre de la aseguradora, banco o empresa que emite el documento, tal como aparece impreso.

Campos pedidos por el usuario:
{pedidos}
Para cada uno agrega un elemento en `campos_solicitados` con `nombre` (exactamente como aparece en la lista) y `encontrado`. Si es un dato unico del documento, pon su valor en `valor_documento`. Si el dato aparece en cada fila de la seccion repetible, ponlo en `valores` de cada fila con `campo` igual al nombre de la lista. Si no aparece, usa `encontrado` = false.

{filas}

`datos`: ademas, agrega cada dato que el documento muestra una sola vez y que no este en la lista (por ejemplo numero de poliza, vigencia, contratante, prima total), con `nombre` y `valor` tal como estan impresos. En las filas incluye tambien las columnas visibles que no esten en la lista. Nunca inventes nombres ni valores.

{INSTRUCCION_SIGNIFICADO + chr(10) + chr(10) if por_significado else ""}{INSTRUCCION_DESCUBRIR + chr(10) + chr(10) if descubrir else ""}Lee todas las paginas necesarias: algunos PDF empiezan con un aviso de cobro, una carta o una hoja de asistencia, y la caratula o la tabla vienen en paginas posteriores. No te detengas en la primera pagina si los datos pedidos no estan ahi. Cuenta cada fila una sola vez aunque la tabla continue en otra pagina. Incluye en `notas` cualquier advertencia de lectura."""


def _parse_generico(value: str) -> DocumentoGenerico:
    try:
        return DocumentoGenerico.model_validate_json(_strip_json_fences(value))
    except (ValueError, TypeError) as error:
        raise GeminiRequestError("Gemini no devolvio un JSON valido para el documento.", code="invalid_response") from error


def datos_descubiertos(extraido: DocumentoGenerico) -> list[dict[str, str]]:
    """Etiquetas del documento en su orden, con su valor (vacío si la etiqueta venía sola), sin repetidas: la estructura
    inicial de un tipo sin campos."""
    vistos: set[str] = set()
    datos: list[dict[str, str]] = []
    for dato in extraido.datos:
        nombre = _limpiar_texto(dato.nombre, MAX_NOMBRE_CAMPO).rstrip(":").strip()
        clave = clave_campo(nombre)
        if not clave or clave in vistos:
            continue
        vistos.add(clave)
        datos.append({"nombre": nombre, "valor": _limpiar_texto(dato.valor, MAX_VALOR_CAMPO)})
    return datos


def _build_result_generico(filename: str, extraido: DocumentoGenerico, model: str, campos: list[str], seccion: str, *, descubrir: bool = False) -> dict[str, Any]:
    """Resultado con la misma forma que el de un estado de cuenta: la sección repetible va en ``transacciones``
    (sin columnas fijas: solo sus campos, como columnas adicionales) y no hay validación contable."""
    transacciones: list[dict[str, Any]] = []
    adicionales_por_fila: list[tuple[str, list[ValorAdicional]]] = []
    avisos = list(extraido.notas)
    tabla_sin_seccion = None
    if not seccion:
        # El tipo no tiene sección: las filas no se capturan, pero se avisa para que el usuario la configure.
        con_valores = [fila for fila in extraido.filas if any(_limpiar_texto(item.valor, MAX_VALOR_CAMPO) for item in fila.valores)]
        if con_valores:
            nombres = list(dict.fromkeys(_limpiar_texto(item.campo, MAX_NOMBRE_CAMPO) for fila in con_valores for item in fila.valores if _limpiar_texto(item.campo, MAX_NOMBRE_CAMPO)))[:8]
            tabla_sin_seccion = {"filas": len(con_valores), "campos": nombres}
            avisos.append(f"El documento trae una tabla ({len(con_valores)} fila{'s' if len(con_valores) != 1 else ''}: {', '.join(nombres)}). "
                          "Agrega una sección al tipo en Configuración → Tipos de documento para capturarla.")
    for indice, fila in enumerate(extraido.filas if seccion else []):
        if not any(_limpiar_texto(item.valor, MAX_VALOR_CAMPO) for item in fila.valores):
            continue
        huella = _huella("", f"fila {indice + 1}", "", "", "")
        transacciones.append({"id": f"ia-{len(transacciones) + 1}", "fecha": "", "concepto": "", "referencia": "", "cargo": "", "abono": "", "saldo": "",
                              "origen": "ia", "dudosos": [], "huella": huella})
        adicionales_por_fila.append((huella, fila.valores))
    documento = [CampoAdicional(nombre=dato.nombre, valor_documento=dato.valor) for dato in extraido.datos]
    resumen: dict[str, Any] = {**ResumenExtraido().model_dump(), "dudosos": []}
    return {
        "filename": filename,
        "model": model,
        "prompt_version": PROMPT_VERSION,
        "formato_numerico": None,
        "resumen": resumen,
        "transacciones": transacciones,
        "validacion": {"cuadra": None, "aplica": False, "comprobaciones": [], "importes_invalidos": []},
        "aseguradora": _limpiar_texto(extraido.aseguradora, 120),
        "seccion": seccion or None,
        "tabla_sin_seccion": tabla_sin_seccion,
        "sugerencias_campos": _sugerencias_campos(adicionales_por_fila, documento, excluir={clave_campo(nombre) for nombre in campos}, estandar=False, limite=MAX_SUGERENCIAS_GENERICAS),
        "resultados_campos": _resultados_campos(list(campos), adicionales_por_fila, extraido.campos_solicitados),
        "warnings": _unique_text(avisos),
        **({"datos_descubiertos": datos_descubiertos(extraido)} if descubrir else {}),
    }


def _cache_key(data: bytes, model: str, campos: list[str] | tuple[str, ...] = (), proveedor: str = PROVEEDOR) -> str:
    digest = hashlib.sha256(data).hexdigest()
    # Las columnas pedidas cambian el prompt: otra combinación de columnas no reutiliza el resultado. Otro proveedor u
    # otro modelo tampoco: el resultado de uno nunca se entrega como si fuera del otro.
    pedidas = ",".join(sorted(clave_campo(nombre) for nombre in campos))
    return f"{proveedor}:{digest}:{model.strip()}:{PROMPT_VERSION}:{pedidas}"


def _huella(fecha: str, concepto: str, referencia: str, cargo: str, abono: str) -> str:
    """Identifica un movimiento entre extracciones del mismo documento (se calcula antes de cualquier edición)."""
    partes = [re.sub(r"\s+", " ", valor.strip().casefold()) for valor in (fecha, concepto, referencia, cargo, abono)]
    return hashlib.sha256("|".join(partes).encode("utf-8")).hexdigest()[:16]


def _build_result(filename: str, extraction: StatementExtraction, model: str, campos_solicitados: list[str] | tuple[str, ...] = ()) -> dict[str, Any]:
    # El formato numérico se decide con todos los importes del documento para resolver casos como "1,234".
    textos = [getattr(extraction.resumen, campo) for campo in CAMPOS_MONTO_RESUMEN]
    textos += [getattr(item, campo) for item in extraction.transacciones for campo in CAMPOS_MONTO_TRANSACCION]
    formato, conflicto = detectar_formato(textos)
    warnings = list(extraction.notas)
    if conflicto:
        warnings.append("El documento mezcla formatos numericos (1,234.56 y 1.234,56); los importes ambiguos quedan marcados como dudosos.")

    resumen: dict[str, Any] = extraction.resumen.model_dump()
    resumen_dudosos: list[str] = []
    for campo in CAMPOS_MONTO_RESUMEN:
        original = resumen[campo]
        normalizado, _, dudoso = normalizar_monto(campo, original, formato)
        resumen[campo] = normalizado
        resumen[f"{campo}_original"] = original
        if dudoso:
            resumen_dudosos.append(campo)
    resumen["dudosos"] = resumen_dudosos

    transacciones: list[dict[str, Any]] = []
    adicionales_por_fila: list[tuple[str, list[ValorAdicional]]] = []
    dudosos_total = len(resumen_dudosos)
    filas_de_saldo_con_importe = 0
    for item in extraction.transacciones:
        fila_de_saldo = es_fila_de_saldo(item.concepto)
        if fila_de_saldo and not item.cargo.strip() and not item.abono.strip():
            # Fila informativa (SALDO INICIAL / ANTERIOR / FINAL): no es un movimiento.
            continue
        transaccion: dict[str, Any] = {
            "id": f"ia-{len(transacciones) + 1}",
            "fecha": item.fecha,
            "concepto": item.concepto,
            "referencia": item.referencia,
        }
        dudosos: list[str] = []
        for campo in CAMPOS_MONTO_TRANSACCION:
            original = getattr(item, campo)
            normalizado, _, dudoso = normalizar_monto(campo, original, formato)
            transaccion[campo] = normalizado
            transaccion[f"{campo}_original"] = original
            if dudoso:
                dudosos.append(campo)
        transaccion["origen"] = "ia"
        transaccion["dudosos"] = dudosos
        transaccion["huella"] = _huella(item.fecha, item.concepto, item.referencia, transaccion["cargo"], transaccion["abono"])
        if fila_de_saldo:
            # Una fila de saldo con importe se conserva, pero no se suma y requiere revision.
            transaccion["revision"] = "fila_de_saldo_con_importe"
            filas_de_saldo_con_importe += 1
        dudosos_total += len(dudosos)
        transacciones.append(transaccion)
        adicionales_por_fila.append((transaccion["huella"], item.adicionales))

    if dudosos_total:
        warnings.append(f"{dudosos_total} importe(s) quedaron marcados como dudosos y requieren revision.")
    if filas_de_saldo_con_importe:
        warnings.append(f"{filas_de_saldo_con_importe} fila(s) de saldo traen importe: no se suman y requieren revision.")
    validacion = validar_contabilidad(resumen, transacciones, formato)
    if validacion["cuadra"] is False:
        warnings.append("La validacion contable encontro diferencias.")
    elif validacion["cuadra"] is None:
        warnings.append("La validacion contable no pudo completarse con los datos extraidos.")
    return {
        "filename": filename,
        "model": model,
        "prompt_version": PROMPT_VERSION,
        "formato_numerico": formato,
        "resumen": resumen,
        "transacciones": transacciones,
        "validacion": validacion,
        "sugerencias_campos": _sugerencias_campos(adicionales_por_fila, extraction.campos_adicionales, excluir={clave_campo(nombre) for nombre in campos_solicitados}),
        "resultados_campos": _resultados_campos(list(campos_solicitados), adicionales_por_fila, extraction.campos_solicitados),
        "warnings": _unique_text(warnings),
    }


def _limpiar_texto(valor: str, maximo: int) -> str:
    return re.sub(r"\s+", " ", valor or "").strip()[:maximo].strip()


def clave_campo(nombre: str) -> str:
    """Clave estable de un campo adicional: sin acentos, minúsculas y guiones ("Número de crédito" → "numero-de-credito")."""
    sin_acentos = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", sin_acentos.casefold()).strip("-")[:64]


def normalizar_campos_solicitados(nombres: list[str] | tuple[str, ...]) -> list[str]:
    """Nombres de columnas pedidas, limpios y sin repetir (por clave), como máximo MAX_CAMPOS_SOLICITADOS."""
    resultado: dict[str, str] = {}
    for nombre in nombres:
        limpio = _limpiar_texto(nombre if isinstance(nombre, str) else "", MAX_NOMBRE_CAMPO)
        clave = clave_campo(limpio)
        if clave and clave not in resultado:
            resultado[clave] = limpio
    return list(resultado.values())[:MAX_CAMPOS_SOLICITADOS]


def _resultados_campos(campos: list[str], filas: list[tuple[str, list[ValorAdicional]]], respuestas: list[CampoSolicitadoExtraido]) -> list[dict[str, Any]]:
    """Resultado de cada columna pedida: valores por fila (por huella), un valor único del documento, o no encontrado.

    Si Gemini responde ``encontrado`` = false se descarta cualquier valor; un "encontrado" sin ningún valor cuenta
    como no encontrado. Así nunca se llena una celda con algo que la IA no vio en el documento.
    """
    por_clave = {clave_campo(respuesta.nombre): respuesta for respuesta in respuestas}
    resultados: list[dict[str, Any]] = []
    for nombre in campos:
        clave = clave_campo(nombre)
        respuesta = por_clave.get(clave)
        valores: list[dict[str, str]] = []
        for huella, adicionales in filas:
            for adicional in adicionales:
                valor = _limpiar_texto(adicional.valor, MAX_VALOR_CAMPO)
                if clave_campo(adicional.campo) == clave and valor:
                    valores.append({"huella": huella, "valor": valor})
                    break
        unico = "" if valores or respuesta is None else _limpiar_texto(respuesta.valor_documento, MAX_VALOR_CAMPO)
        if respuesta is not None and not respuesta.encontrado:
            valores, unico = [], ""
        resultado: dict[str, Any] = {"nombre": nombre, "clave": clave, "encontrado": bool(valores or unico), "valores": valores}
        if unico:
            resultado["valor_documento"] = unico
        resultados.append(resultado)
    return resultados


def resultado_llenado(nombre: str, respuesta: CampoLlenado, total_filas: int) -> dict[str, Any]:
    """Respuesta de "Llenar con IA" validada: índices dentro de las filas enviadas, sin repetidos ni vacíos."""
    valores: list[dict[str, Any]] = []
    vistos: set[int] = set()
    if respuesta.encontrado:
        for item in respuesta.valores:
            valor = _limpiar_texto(item.valor, MAX_VALOR_CAMPO)
            if 0 <= item.indice < total_filas and item.indice not in vistos and valor:
                vistos.add(item.indice)
                valores.append({"indice": item.indice, "valor": valor})
    unico = "" if valores or not respuesta.encontrado else _limpiar_texto(respuesta.valor_documento, MAX_VALOR_CAMPO)
    resultado: dict[str, Any] = {"nombre": nombre, "clave": clave_campo(nombre), "encontrado": bool(valores or unico), "valores": valores}
    if unico:
        resultado["valor_documento"] = unico
    return resultado


def _sugerencias_campos(filas: list[tuple[str, list[ValorAdicional]]], documento: list[CampoAdicional], excluir: set[str] | None = None,
                        estandar: bool = True, limite: int = MAX_SUGERENCIAS_CAMPOS) -> list[dict[str, Any]]:
    """Campos adicionales que la IA encontró en el documento, sin inventar ninguno.

    Se descartan los que no tienen ningún valor, los que repiten un campo estándar y los duplicados. Los valores por
    fila se asocian a la huella del movimiento (la lista conserva el orden, así dos filas con la misma huella no se
    pisan). Quedan como máximo MAX_SUGERENCIAS_CAMPOS: primero los que tienen valor en más filas; los de valor único
    del documento van después.
    """
    por_clave: dict[str, dict[str, Any]] = {}
    for huella, adicionales in filas:
        vistos: set[str] = set()
        for adicional in adicionales:
            nombre = _limpiar_texto(adicional.campo, MAX_NOMBRE_CAMPO)
            valor = _limpiar_texto(adicional.valor, MAX_VALOR_CAMPO)
            clave = clave_campo(nombre)
            if not clave or not valor or clave in vistos or clave in (excluir or ()) or (estandar and clave.replace("-", " ") in NOMBRES_ESTANDAR):
                continue
            vistos.add(clave)
            sugerencia = por_clave.setdefault(clave, {"clave": clave, "nombre": nombre, "valores": []})
            sugerencia["valores"].append({"huella": huella, "valor": valor})
    por_fila = sorted(por_clave.values(), key=lambda sugerencia: -len(sugerencia["valores"]))
    unicos: list[dict[str, Any]] = []
    for campo in documento:
        nombre = _limpiar_texto(campo.nombre, MAX_NOMBRE_CAMPO)
        valor = _limpiar_texto(campo.valor_documento, MAX_VALOR_CAMPO)
        clave = clave_campo(nombre)
        if not clave or not valor or clave in por_clave or clave in (excluir or ()) or (estandar and clave.replace("-", " ") in NOMBRES_ESTANDAR):
            continue
        por_clave[clave] = {"clave": clave, "nombre": nombre, "valores": [], "valor_documento": valor}
        unicos.append(por_clave[clave])
    return (por_fila + unicos)[:limite]


# Alternativas cuando el modelo configurado falla (saturado, caído o retirado). gemini-2.5-flash y -lite dejaron de
# servirse a claves nuevas (404 «no longer available to new users», aunque sigan en la lista de modelos de la API);
# los alias «-latest» siguen al modelo vigente.
FALLBACKS_PREDETERMINADOS = "gemini-flash-lite-latest,gemini-3.5-flash-lite"


MAX_RESPALDOS = 2
# Modelos que generan contenido pero no sirven para leer documentos (embeddings, audio, imagen, video, tiempo real).
NO_TEXTO = re.compile(r"embed|aqa|tts|imagen|image|audio|live|veo|robotics|computer-use", re.IGNORECASE)


def es_modelo_de_texto(modelo: str) -> bool:
    return not NO_TEXTO.search(modelo)


def validar_respaldos(model: str, respaldos: list[str]) -> list[str]:
    """Hasta ``MAX_RESPALDOS`` modelos de respaldo, sin repetir ni repetir el principal."""
    limpios = list(dict.fromkeys(str(valor).strip() for valor in respaldos if str(valor).strip()))
    if model.strip() in limpios:
        raise ValueError("Un modelo de respaldo no puede ser el mismo que el modelo principal.")
    if len(limpios) > MAX_RESPALDOS:
        raise ValueError(f"Se admiten hasta {MAX_RESPALDOS} modelos de respaldo.")
    return limpios


def _huella_llave(api_key: str) -> str:
    """Identifica la key sin guardarla (para saber con qué key se hizo una prueba): 16 hex de su sha256."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]


def _model_candidates(model: str, respaldos: list[str] | None = None, proveedor: str = PROVEEDOR) -> list[str]:
    """El modelo configurado y sus respaldos. ``respaldos`` son los elegidos en Configuración de IA (hasta 2, puede ser una
    lista vacía); ``None`` (configuración de antes de elegirlos) usa ``GEMINI_FALLBACK_MODELS`` o los predeterminados."""
    configured = [model.strip()] if model.strip() else []
    if respaldos is None and proveedor != PROVEEDOR:
        fallbacks = []
    elif respaldos is None:
        fallbacks = [value.strip() for value in os.getenv("GEMINI_FALLBACK_MODELS", FALLBACKS_PREDETERMINADOS).split(",")]
    else:
        fallbacks = [str(value).strip() for value in respaldos]
    return list(dict.fromkeys(value for value in configured + fallbacks if value))


def _is_model_error(message: str) -> bool:
    lowered = message.lower()
    return "modelo" in lowered or "model" in lowered or "not found" in lowered


def _strip_json_fences(value: str) -> str:
    cleaned = value.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[1] if "\n" in cleaned else cleaned
        cleaned = cleaned.rsplit("```", 1)[0]
    return cleaned.strip()


def _unique_text(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value.strip() for value in values if isinstance(value, str) and value.strip()))


# --- Conectores → «Cargar imagen»: estructura del cuerpo a partir de una captura ---------------------------------

MIMES_IMAGEN_ESTRUCTURA = {"image/png", "image/jpeg", "image/webp"}
MAX_IMAGEN_ESTRUCTURA = 5 * 1024 * 1024
# «Cargar imagen»: espera máxima en el backend; la pantalla corta a los 45 s.
LIMITE_ESTRUCTURA_SEGUNDOS = 40
# Mismos límites que la estructura del cuerpo (cuerpos.MAX_PROFUNDIDAD y MAX_NODOS).
MAX_PROFUNDIDAD_ESTRUCTURA = 8
MAX_NODOS_ESTRUCTURA = 300

PROMPT_ESTRUCTURA = """La imagen adjunta es una captura o foto de un EJEMPLO del cuerpo de una petición a un servicio web, en JSON o en XML.

Devuelve SOLO la ESTRUCTURA de ese cuerpo como un objeto JSON:
- Conserva exactamente los nombres de las propiedades (o etiquetas XML), con sus mayúsculas, minúsculas y acentos, y en el mismo orden.
- Conserva la anidación: un objeto sigue siendo objeto y una lista sigue siendo lista ([ ... ]).
- En una lista pon UN solo elemento como plantilla (las repeticiones del mismo formato se omiten).
- Si es XML: cada etiqueta con hijos es un objeto; una etiqueta que se repite es una lista; la etiqueta raíz NO se incluye (devuelve su contenido).
- Los valores de ejemplo van VACÍOS: "" en vez de textos, números, fechas o true/false. Nunca copies datos de personas, pólizas, RFC, cuentas ni importes.
- Una lista de valores simples queda con un elemento "" (por ejemplo "Tipo": [""]).
- No inventes propiedades que no se vean en la imagen. Si una parte no se lee, omítela.
- Si la imagen no muestra un cuerpo JSON o XML, devuelve {}.

Ejemplo de respuesta: {"Nombre": "", "Poliza": "", "RFC": "", "Tipo": [""], "Coberturas": [{"Nombre": "", "Suma": ""}]}
Responde únicamente con el objeto JSON, sin explicaciones ni bloques de código."""


FIRMA_PNG = bytes.fromhex("89504e470d0a1a0a")
FIRMA_JPEG = bytes.fromhex("ffd8ff")


def _firma_imagen(data: bytes) -> str | None:
    if data.startswith(FIRMA_PNG):
        return "image/png"
    if data.startswith(FIRMA_JPEG):
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def validar_imagen_estructura(data: bytes, mime_type: str) -> str:
    """PNG, JPG o WEBP de hasta 5 MB. El tipo se toma del contenido (la firma), no solo de lo que declara el navegador."""
    if not data:
        raise GeminiRequestError("La imagen está vacía.", code="imagen_vacia", status_code=422)
    if len(data) > MAX_IMAGEN_ESTRUCTURA:
        raise GeminiRequestError("La imagen admite hasta 5 MB.", code="imagen_grande", status_code=413)
    real = _firma_imagen(data)
    if real is None or (mime_type or "").split(";")[0].strip().lower() not in MIMES_IMAGEN_ESTRUCTURA | {"", "application/octet-stream"}:
        raise GeminiRequestError("Sube una imagen PNG, JPG o WEBP.", code="imagen_no_soportada", status_code=415)
    return real


def _medir(valor: Any, profundidad: int, contador: list[int]) -> None:
    if profundidad > MAX_PROFUNDIDAD_ESTRUCTURA:
        raise ValueError(f"tiene más de {MAX_PROFUNDIDAD_ESTRUCTURA} niveles de anidación")
    hijos = valor.values() if isinstance(valor, dict) else valor if isinstance(valor, list) else ()
    for hijo in hijos:
        contador[0] += 1
        if contador[0] > MAX_NODOS_ESTRUCTURA:
            raise ValueError(f"pasa de {MAX_NODOS_ESTRUCTURA} propiedades")
        _medir(hijo, profundidad + 1, contador)


def _vaciar(valor: Any) -> Any:
    """Valores de ejemplo vacíos: solo quedan nombres y anidación (las listas conservan un elemento como plantilla)."""
    if isinstance(valor, dict):
        return {str(clave): _vaciar(hijo) for clave, hijo in valor.items()}
    if isinstance(valor, list):
        return [_vaciar(valor[0])] if valor else []
    return ""


def parse_estructura(texto: str) -> dict[str, Any]:
    """Respuesta de la IA → objeto JSON con la estructura. Falla con un error claro si no es JSON o no es un objeto."""
    try:
        datos = json.loads(_strip_json_fences(texto))
    except (ValueError, TypeError) as error:
        raise GeminiRequestError("La IA no devolvió un JSON válido. Intenta con una imagen más clara o arma la estructura manualmente.",
                                 code="estructura_invalida", status_code=422) from error
    if not isinstance(datos, dict):
        raise GeminiRequestError("La IA no devolvió un objeto JSON ({ … }). Intenta con otra imagen o arma la estructura manualmente.",
                                 code="estructura_invalida", status_code=422)
    if not datos:
        raise GeminiRequestError("La IA no encontró un cuerpo JSON o XML en la imagen. Intenta con una captura más clara o arma la estructura manualmente.",
                                 code="estructura_vacia", status_code=422)
    try:
        _medir(datos, 1, [0])
    except ValueError as error:
        raise GeminiRequestError(f"La estructura que devolvió la IA {error}. Recórtala o ármala manualmente.", code="estructura_invalida", status_code=422) from error
    return _vaciar(datos)
