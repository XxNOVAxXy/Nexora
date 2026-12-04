"""Persistencia de extracciones revisadas: un archivo JSON por documento y por cuenta de Gmail.

Ruta: ``<raiz>/<cuenta_id>/<messageId>__<partId>.json``, donde ``cuenta_id`` es un hash del email.
La clave usa ``partId`` porque Gmail rota el ``attachmentId`` entre consultas.

- Escritura atómica: archivo temporal en el mismo directorio + fsync + ``os.replace``.
- Control de versión optimista: cada guardado incrementa ``version``; una versión base vieja es un conflicto.
- La validación contable se recalcula siempre aquí; nunca se acepta la que envía el cliente.
- El lock por documento es de este proceso (uvicorn de un solo proceso). Con varios workers haría falta SQLite.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .contabilidad import validar_contabilidad

logger = logging.getLogger("nexora.extracciones")

SCHEMA_VERSION = 1
MAX_TRANSACCIONES = 5000
# Columnas adicionales de la tabla de Movimientos (botón "+ Campo"): no entran en la validación contable ni en SaveData.
MAX_CAMPOS_EXTRA = 30
MAX_NOMBRE_CAMPO = 60
MAX_VALOR_CAMPO = 500
MAX_SUGERENCIAS_CAMPOS = 20
ID_DOCUMENTO_SEGURO = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")

CampoMonto = Literal["cargo", "abono", "saldo"]
CampoMontoResumen = Literal["saldo_inicial", "total_cargos", "total_abonos", "saldo_final"]


def _nombre_campo(valor: str) -> str:
    nombre = re.sub(r"\s+", " ", valor).strip()
    if not nombre:
        raise ValueError("El nombre del campo no puede estar vacio.")
    if len(nombre) > MAX_NOMBRE_CAMPO:
        raise ValueError(f"El nombre del campo admite hasta {MAX_NOMBRE_CAMPO} caracteres.")
    return nombre


class CampoExtraGuardado(BaseModel):
    """Campo adicional. ``clave`` enlaza el campo con la sugerencia de la IA que lo creó.

    ``alcance="documento"``: dato que aparece una sola vez en el estado de cuenta (RFC, número de crédito…); su valor
    se guarda una sola vez en ``valor`` y nunca en cada movimiento. Sin ``alcance``: un valor por movimiento.
    """

    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=64)
    nombre: str = Field(max_length=200)
    origen: Literal["ia", "manual"]
    clave: str | None = Field(default=None, max_length=64)
    alcance: Literal["movimiento", "documento"] | None = None
    valor: str | None = Field(default=None, max_length=MAX_VALOR_CAMPO)
    valor_ia: bool | None = None
    # Id del campo en la configuración de campos: así un campo renombrado en la configuración se reconoce.
    plantilla_id: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def _valor_solo_del_documento(self) -> "CampoExtraGuardado":
        if self.alcance != "documento":
            self.alcance, self.valor, self.valor_ia = None, None, None
        else:
            self.valor = (self.valor or "").strip()
            self.valor_ia = True if self.valor_ia and self.valor else None
        return self

    @field_validator("nombre")
    @classmethod
    def _nombre_valido(cls, valor: str) -> str:
        return _nombre_campo(valor)


class ValorSugerido(BaseModel):
    model_config = ConfigDict(extra="ignore")

    huella: str = Field(max_length=64)
    valor: str = Field(max_length=MAX_VALOR_CAMPO)


class SugerenciaGuardada(BaseModel):
    """Campo adicional que propuso la IA; se guarda para que el menú "+ Campo" siga disponible al recargar."""

    model_config = ConfigDict(extra="ignore")

    clave: str = Field(min_length=1, max_length=64)
    nombre: str = Field(max_length=200)
    valores: list[ValorSugerido] = Field(default_factory=list, max_length=MAX_TRANSACCIONES)
    valor_documento: str | None = Field(default=None, max_length=MAX_VALOR_CAMPO)

    @field_validator("nombre")
    @classmethod
    def _nombre_valido(cls, valor: str) -> str:
        return _nombre_campo(valor)


class TransaccionGuardada(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=200)
    fecha: str = Field(default="", max_length=200)
    concepto: str = Field(default="", max_length=2000)
    referencia: str = Field(default="", max_length=500)
    cargo: str = Field(default="", max_length=200)
    abono: str = Field(default="", max_length=200)
    saldo: str = Field(default="", max_length=200)
    cargo_original: str | None = Field(default=None, max_length=200)
    abono_original: str | None = Field(default=None, max_length=200)
    saldo_original: str | None = Field(default=None, max_length=200)
    origen: Literal["ia", "manual", "ia_editada"]
    dudosos: list[CampoMonto] = Field(default_factory=list)
    huella: str | None = Field(default=None, max_length=64)
    revision: Literal["no_aparece_en_extraccion", "fila_de_saldo_con_importe"] | None = None
    # Valores de las columnas adicionales: {id de la columna: valor}.
    extras: dict[str, str] | None = None
    # Ids de las columnas cuyas celdas en esta fila llenó la IA (se distinguen de lo escrito a mano).
    extras_ia: list[str] | None = Field(default=None, max_length=MAX_CAMPOS_EXTRA)

    @field_validator("dudosos")
    @classmethod
    def _sin_repetidos(cls, valor: list[str]) -> list[str]:
        return list(dict.fromkeys(valor))

    @field_validator("extras")
    @classmethod
    def _extras_validos(cls, valor: dict[str, str] | None) -> dict[str, str] | None:
        if not valor:
            return None
        if len(valor) > MAX_CAMPOS_EXTRA:
            raise ValueError(f"Un movimiento admite hasta {MAX_CAMPOS_EXTRA} campos adicionales.")
        for clave, texto in valor.items():
            if len(clave) > 64 or len(texto) > MAX_VALOR_CAMPO:
                raise ValueError(f"Los valores de los campos adicionales admiten hasta {MAX_VALOR_CAMPO} caracteres.")
        return valor


class ResumenGuardado(BaseModel):
    model_config = ConfigDict(extra="ignore")

    banco: str = Field(default="", max_length=500)
    titular: str = Field(default="", max_length=500)
    cuenta: str = Field(default="", max_length=200)
    periodo: str = Field(default="", max_length=200)
    moneda: str = Field(default="", max_length=50)
    saldo_inicial: str = Field(default="", max_length=200)
    total_cargos: str = Field(default="", max_length=200)
    total_abonos: str = Field(default="", max_length=200)
    saldo_final: str = Field(default="", max_length=200)
    saldo_inicial_original: str | None = Field(default=None, max_length=200)
    total_cargos_original: str | None = Field(default=None, max_length=200)
    total_abonos_original: str | None = Field(default=None, max_length=200)
    saldo_final_original: str | None = Field(default=None, max_length=200)
    dudosos: list[CampoMontoResumen] = Field(default_factory=list)


# Id fijo del tipo "Estado de cuenta" (ver tipos_documento.py): el único con columnas fijas y validación contable.
TIPO_EC_ID = "tipo-ec"


class SiniestroGuardado(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(max_length=40)
    nombre: str = Field(max_length=80)
    metodo: Literal["palabras", "sin_coincidencia", "ia", "manual"] = "palabras"
    regla: str | None = Field(default=None, max_length=254)
    version: int | None = None


class TipoDocumentoGuardado(BaseModel):
    """Tipo detectado (o elegido) para el documento. Sin él, el documento es un estado de cuenta (como siempre)."""

    model_config = ConfigDict(extra="ignore")

    tipo_id: str | None = Field(default=None, max_length=64)
    codigo: str | None = Field(default=None, max_length=5)
    nombre: str | None = Field(default=None, max_length=80)
    color: str | None = Field(default=None, max_length=16)
    contable: bool = False
    estructura_id: str | None = Field(default=None, max_length=64)
    estructura: str | None = Field(default=None, max_length=120)
    estructura_version: int | None = None
    # Versión de los campos de la estructura con que se extrajo (v1, v2…); en la base, documentos.version.
    version_campos: int | None = None
    metodo: Literal["remitente", "aseguradora", "asunto", "ia", "manual", "texto", "palabras"] = "manual"
    # Cómo se extrajo: manual (reglas, sin IA) o ia (Gemini); y cuántos campos se encontraron de cuántos.
    modo: Literal["manual", "ia"] | None = None
    encontrados: int | None = None
    total_campos: int | None = None
    faltantes: list[str] | None = Field(default=None, max_length=30)
    confianza: float | None = Field(default=None, ge=0, le=1)
    aseguradora: str | None = Field(default=None, max_length=120)
    regla: str | None = Field(default=None, max_length=254)
    # Dirección del remitente del correo (para "todo lo que llegue de <remitente>").
    remitente: str | None = Field(default=None, max_length=254)
    requiere_revision: bool = False
    motivo: str | None = Field(default=None, max_length=300)
    detectado_en: str | None = Field(default=None, max_length=40)
    # Aviso de siniestro: el tipo de siniestro del catálogo, cómo se detectó y la versión de su plantilla con que se llenó.
    siniestro: SiniestroGuardado | None = None


def es_contable(tipo_documento: dict[str, Any] | None) -> bool:
    """Solo Estado de cuenta (o un documento sin tipo, de antes de los tipos) lleva validación contable."""
    return not tipo_documento or tipo_documento.get("tipo_id") == TIPO_EC_ID


def validacion_no_aplica() -> dict[str, Any]:
    return {"cuadra": None, "aplica": False, "comprobaciones": [], "importes_invalidos": []}


class GuardarExtraccionRequest(BaseModel):
    """Cuerpo del PUT. Campos desconocidos (p. ej. una ``validacion`` del cliente) se ignoran."""

    model_config = ConfigDict(extra="ignore")

    version_base: int | None = Field(default=None, ge=1)
    # "enviado" queda reservado para el envío del bloque 4: no se acepta desde este endpoint.
    estado: Literal["borrador", "revisado"]
    confirmar_problemas: bool = False
    resumen: ResumenGuardado = Field(default_factory=ResumenGuardado)
    transacciones: list[TransaccionGuardada] = Field(default_factory=list, max_length=MAX_TRANSACCIONES)
    formato_numerico: Literal["us", "eu"] | None = None
    modelo: str | None = Field(default=None, max_length=200)
    prompt_version: str | None = Field(default=None, max_length=100)
    filename: str = Field(default="", max_length=500)
    attachmentId: str | None = Field(default=None, max_length=4000)
    campos_extra: list[CampoExtraGuardado] = Field(default_factory=list, max_length=MAX_CAMPOS_EXTRA)
    sugerencias_campos: list[SugerenciaGuardada] = Field(default_factory=list, max_length=MAX_SUGERENCIAS_CAMPOS)
    # Sin tipo en la solicitud se conserva el que ya tenía el documento.
    tipo_documento: TipoDocumentoGuardado | None = None

    @field_validator("transacciones")
    @classmethod
    def _ids_unicos(cls, valor: list[TransaccionGuardada]) -> list[TransaccionGuardada]:
        ids = [item.id for item in valor]
        if len(ids) != len(set(ids)):
            raise ValueError("Los ids de las transacciones deben ser unicos.")
        return valor

    @field_validator("campos_extra")
    @classmethod
    def _campos_unicos(cls, valor: list[CampoExtraGuardado]) -> list[CampoExtraGuardado]:
        ids = [campo.id for campo in valor]
        if len(ids) != len(set(ids)):
            raise ValueError("Los ids de los campos adicionales deben ser unicos.")
        return valor

    @model_validator(mode="after")
    def _extras_de_campos_existentes(self) -> "GuardarExtraccionRequest":
        """Descarta valores de columnas que no existen (y los vacíos): nunca se guardan datos huérfanos."""
        # Los campos del documento guardan su valor una sola vez: nunca se repite en cada movimiento.
        ids = {campo.id for campo in self.campos_extra if campo.alcance != "documento"}
        for transaccion in self.transacciones:
            if transaccion.extras:
                limpios = {clave: texto for clave, texto in transaccion.extras.items() if clave in ids and texto.strip()}
                transaccion.extras = limpios or None
            # Solo se marca como de la IA una celda que existe y tiene valor.
            marcadas = [campo for campo in dict.fromkeys(transaccion.extras_ia or []) if transaccion.extras and campo in transaccion.extras]
            transaccion.extras_ia = marcadas or None
        return self


class ConflictoVersion(Exception):
    def __init__(self, actual: dict[str, Any] | None) -> None:
        super().__init__("La extraccion guardada cambio desde que se cargo.")
        self.actual = actual


class RevisionConProblemas(Exception):
    def __init__(self, problemas: dict[str, Any]) -> None:
        super().__init__("La extraccion tiene problemas pendientes; confirma explicitamente para marcarla como revisada.")
        self.problemas = problemas


class ExtraccionDanada(Exception):
    pass


class EnvioEnCurso(Exception):
    """Hay un envío a SaveData en curso para este documento: no se puede editar ni enviar otra vez a la vez."""


def cuenta_id(email: str) -> str:
    """Identificador estable de la cuenta (no expone el email en rutas de archivo)."""
    return hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()[:16]


def contar_problemas(validacion: dict[str, Any], resumen: dict[str, Any], transacciones: list[dict[str, Any]], contable: bool = True) -> dict[str, Any]:
    """Problemas que exigen confirmación explícita para marcar como revisado (mismo cálculo en el frontend).

    Sin validación contable (tipos que no son estado de cuenta) solo cuentan los importes dudosos y las filas en revisión."""
    diferencias = sum(1 for item in validacion["comprobaciones"] if item["estado"] == "diferencia")
    dudosos_por_fila = {(t["id"], campo) for t in transacciones for campo in t.get("dudosos", [])}
    dudosos = len(resumen.get("dudosos", [])) + len(dudosos_por_fila)
    invalidos = sum(1 for item in validacion["importes_invalidos"] if (item["id"], item["campo"]) not in dudosos_por_fila)
    en_revision = sum(1 for t in transacciones if t.get("revision"))
    incompleta = contable and validacion["cuadra"] is None
    total = diferencias + dudosos + invalidos + en_revision + (1 if incompleta else 0)
    return {
        "cuadra": validacion["cuadra"],
        "diferencias": diferencias,
        "dudosos": dudosos,
        "invalidos": invalidos,
        "en_revision": en_revision,
        "validacion_incompleta": incompleta,
        "total": total,
    }


def migrar_columnas_unicas(documento: dict[str, Any]) -> dict[str, Any]:
    """Extracciones guardadas antes de los datos del documento: una columna por movimiento con el mismo valor (no
    vacío) en todos los movimientos (2 o más) se devuelve como dato del documento, con ese valor una sola vez.
    No reescribe el archivo: queda así en disco la próxima vez que el usuario guarde."""
    campos = documento.get("campos_extra") or []
    transacciones = documento.get("transacciones") or []
    if len(transacciones) < 2 or not campos:
        return documento
    nuevos_campos: list[dict[str, Any]] = []
    convertidos: set[str] = set()
    for campo in campos:
        if campo.get("alcance") == "documento":
            nuevos_campos.append(campo)
            continue
        valores = {(t.get("extras") or {}).get(campo.get("id"), "").strip() for t in transacciones}
        if len(valores) != 1 or "" in valores:
            nuevos_campos.append(campo)
            continue
        de_ia = all(campo.get("id") in (t.get("extras_ia") or []) for t in transacciones)
        nuevo = {**campo, "alcance": "documento", "valor": valores.pop()}
        if de_ia:
            nuevo["valor_ia"] = True
        nuevos_campos.append(nuevo)
        convertidos.add(campo.get("id"))
    if not convertidos:
        return documento
    nuevas: list[dict[str, Any]] = []
    for transaccion in transacciones:
        fila = dict(transaccion)
        extras = {clave: valor for clave, valor in (fila.get("extras") or {}).items() if clave not in convertidos}
        marcadas = [clave for clave in (fila.get("extras_ia") or []) if clave not in convertidos]
        fila.pop("extras", None)
        fila.pop("extras_ia", None)
        if extras:
            fila["extras"] = extras
        if marcadas:
            fila["extras_ia"] = marcadas
        nuevas.append(fila)
    return {**documento, "campos_extra": nuevos_campos, "transacciones": nuevas}


def escribir_atomico(ruta: Path, datos: dict[str, Any]) -> None:
    """Escribe JSON sin dejar nunca un archivo a medias: si algo falla, el archivo anterior queda intacto."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporal = tempfile.mkstemp(dir=ruta.parent, prefix=f".{ruta.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as archivo:
            json.dump(datos, archivo, ensure_ascii=False, indent=2)
            archivo.flush()
            os.fsync(archivo.fileno())
        os.replace(temporal, ruta)
    except BaseException:
        try:
            os.unlink(temporal)
        except FileNotFoundError:
            pass
        raise


def _ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _validar_id(valor: str, nombre: str) -> str:
    if not ID_DOCUMENTO_SEGURO.fullmatch(valor):
        raise ValueError(f"{nombre} invalido.")
    return valor


class AlmacenExtracciones:
    def __init__(self, raiz: Path | None) -> None:
        self.raiz = raiz
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._envios_en_curso: set[str] = set()
        # Repositorio de envíos (repos/envios.py): se le avisa cada vez que cambia la lista ``envios`` de un documento.
        # Los intentos siguen guardándose aquí, con su formato; en modo db, además, en la tabla ``envios``.
        self.envios: Any = None

    def _clave(self, email: str, message_id: str, part_id: str) -> str:
        _validar_id(message_id, "messageId")
        _validar_id(part_id, "partId")
        return f"{cuenta_id(email)}:{message_id}__{part_id}"

    def _ruta(self, email: str, message_id: str, part_id: str) -> Path:
        _validar_id(message_id, "messageId")
        _validar_id(part_id, "partId")
        assert self.raiz is not None
        return self.raiz / cuenta_id(email) / f"{message_id}__{part_id}.json"

    def _lock(self, clave: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(clave, threading.Lock())

    @staticmethod
    def _leer(ruta: Path) -> dict[str, Any] | None:
        if not ruta.exists():
            return None
        try:
            return json.loads(ruta.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ExtraccionDanada(f"El archivo guardado de esta extraccion esta danado: {ruta.name}") from error

    def _leer_doc(self, email: str, message_id: str, part_id: str) -> dict[str, Any] | None:
        return self._leer(self._ruta(email, message_id, part_id))

    def _escribir_doc(self, email: str, message_id: str, part_id: str, documento: dict[str, Any]) -> None:
        escribir_atomico(self._ruta(email, message_id, part_id), documento)

    def _iterar_docs(self, email: str) -> list[dict[str, Any]]:
        assert self.raiz is not None
        directorio = self.raiz / cuenta_id(email)
        if not directorio.is_dir():
            return []
        documentos: list[dict[str, Any]] = []
        for ruta in sorted(directorio.glob("*.json")):
            try:
                documento = self._leer(ruta)
            except ExtraccionDanada:
                logger.warning("Extraccion danada omitida del listado: %s", ruta.name)
                continue
            if documento:
                documentos.append(documento)
        return documentos

    @staticmethod
    def _publica(documento: dict[str, Any]) -> dict[str, Any]:
        return {clave: valor for clave, valor in documento.items() if clave != "cuenta"}

    def obtener(self, email: str, message_id: str, part_id: str) -> dict[str, Any] | None:
        self._clave(email, message_id, part_id)
        documento = self._leer_doc(email, message_id, part_id)
        return None if documento is None else migrar_columnas_unicas(self._publica(documento))

    def listar(self, email: str) -> list[dict[str, Any]]:
        resultado = []
        for documento in self._iterar_docs(email):
            resultado.append({
                "messageId": documento.get("messageId"),
                "partId": documento.get("partId"),
                "filename": documento.get("filename", ""),
                "estado": documento.get("estado"),
                "version": documento.get("version"),
                "actualizado": documento.get("actualizado"),
                "cuadra": documento.get("validacion", {}).get("cuadra"),
                "problemas": documento.get("problemas", {}).get("total", 0),
                "creado": documento.get("creado"),
                "tipo_documento": documento.get("tipo_documento"),
                "attachmentId": documento.get("attachmentId"),
                "envio_automatico": (documento.get("envio_automatico") or {}).get("estado"),
            })
        return resultado

    def guardar(self, email: str, message_id: str, part_id: str, solicitud: GuardarExtraccionRequest) -> dict[str, Any]:
        clave = self._clave(email, message_id, part_id)
        with self._lock(clave):
            if clave in self._envios_en_curso:
                raise EnvioEnCurso()
            actual = self._leer_doc(email, message_id, part_id)
            if solicitud.version_base is None and actual is not None:
                raise ConflictoVersion(self._publica(actual))
            if solicitud.version_base is not None and (actual is None or actual.get("version") != solicitud.version_base):
                raise ConflictoVersion(None if actual is None else self._publica(actual))

            resumen = solicitud.resumen.model_dump(exclude_none=True)
            transacciones = [item.model_dump(exclude_none=True) for item in solicitud.transacciones]
            tipo_documento = solicitud.tipo_documento.model_dump() if solicitud.tipo_documento else (actual or {}).get("tipo_documento")
            contable = es_contable(tipo_documento)
            # Nunca se confía en la validación del cliente: se recalcula con los datos recibidos (solo en estados de cuenta).
            validacion = validar_contabilidad(resumen, transacciones, solicitud.formato_numerico) if contable else validacion_no_aplica()
            problemas = contar_problemas(validacion, resumen, transacciones, contable)
            if solicitud.estado == "revisado" and problemas["total"] > 0 and not solicitud.confirmar_problemas:
                raise RevisionConProblemas(problemas)

            ahora = _ahora()
            ya_revisado = actual is not None and actual.get("estado") == "revisado"
            documento = {
                "schema": SCHEMA_VERSION,
                "cuenta": email.strip().lower(),
                "messageId": message_id,
                "partId": part_id,
                "attachmentId": solicitud.attachmentId,
                "filename": solicitud.filename,
                "estado": solicitud.estado,
                "version": 1 if actual is None else int(actual.get("version", 0)) + 1,
                "creado": ahora if actual is None else actual.get("creado", ahora),
                "actualizado": ahora,
                "revisado_en": (actual.get("revisado_en") if ya_revisado else ahora) if solicitud.estado == "revisado" else None,
                "revisado_con_problemas": solicitud.estado == "revisado" and problemas["total"] > 0,
                # El historial de envíos se conserva aunque el documento se edite después de enviarlo.
                "enviado_en": None if actual is None else actual.get("enviado_en"),
                "envios": [] if actual is None else actual.get("envios", []),
                "modelo": solicitud.modelo,
                "prompt_version": solicitud.prompt_version,
                "formato_numerico": solicitud.formato_numerico,
                "resumen": resumen,
                "transacciones": transacciones,
                "campos_extra": [campo.model_dump(exclude_none=True) for campo in solicitud.campos_extra],
                "sugerencias_campos": [sugerencia.model_dump(exclude_none=True) for sugerencia in solicitud.sugerencias_campos],
                "validacion": validacion,
                "problemas": problemas,
            }
            if tipo_documento:
                documento["tipo_documento"] = tipo_documento
            self._escribir_doc(email, message_id, part_id, documento)
            return self._publica(documento)

    # --- Soporte para el envío a SaveData (ver savedata.py) ---------------------------------------

    def actualizar(self, email: str, message_id: str, part_id: str, cambio: Callable[[dict[str, Any] | None], dict[str, Any]]) -> dict[str, Any]:
        """Lee, aplica ``cambio`` y escribe atómicamente bajo el lock del documento."""
        clave = self._clave(email, message_id, part_id)
        with self._lock(clave):
            previo = self._leer_doc(email, message_id, part_id)
            documento = cambio(previo)
            self._escribir_doc(email, message_id, part_id, documento)
            if self.envios is not None and documento.get("envios") != (previo or {}).get("envios"):
                self._sincronizar_envios(email, message_id, part_id, list(documento.get("envios") or []))
            return self._publica(documento)

    def _sincronizar_envios(self, email: str, message_id: str, part_id: str, envios: list[dict[str, Any]]) -> None:
        """Un fallo del repositorio nunca pierde el envío: ya quedó guardado y se vuelve a sincronizar en el siguiente cambio."""
        try:
            self.envios.sincronizar(email, message_id, part_id, envios)
        except Exception:
            logger.exception("No se pudieron sincronizar los envios message_id=%s part_id=%s", message_id, part_id)

    def leer_completo(self, email: str, message_id: str, part_id: str) -> dict[str, Any] | None:
        self._clave(email, message_id, part_id)
        return self._leer_doc(email, message_id, part_id)

    def reservar_envio(self, email: str, message_id: str, part_id: str) -> str:
        """Marca un envío en curso (en este proceso). Lanza EnvioEnCurso si ya hay uno."""
        clave = self._clave(email, message_id, part_id)
        with self._locks_guard:
            if clave in self._envios_en_curso:
                raise EnvioEnCurso()
            self._envios_en_curso.add(clave)
        return clave

    def liberar_envio(self, reserva: str) -> None:
        with self._locks_guard:
            self._envios_en_curso.discard(reserva)
