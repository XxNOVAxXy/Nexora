"""Conectores: a dónde se mandan los datos de los documentos (reemplaza al "SaveData" fijo).

Un conector es un servicio HTTP configurable:

- Nombre, URL, método (POST / GET / PUT) y headers (lista clave/valor). Un header marcado como **sensible** guarda su
  valor cifrado con ``NEXORA_LLAVE_CIFRADO`` (Fernet) y la API nunca lo devuelve: solo dice que tiene valor.
- Formato del cuerpo: JSON o XML.
- "Enviar el cuerpo como texto dentro de un campo" (``envolver``): el cuerpo se serializa y va como texto dentro de un
  campo (``{"data": "<json como string>"}``), que es como funciona SaveData desde siempre. En XML: ``<data>…</data>``
  con el XML escapado.
- ``validar_code``: la respuesta JSON trae ``code`` (200 = éxito, 404 = el registro ya no existe), como SaveData. Sin
  esta opción, cualquier HTTP 2xx es éxito.
- Con GET el cuerpo viaja en la URL: cada propiedad de primer nivel de un objeto JSON es un parámetro; en cualquier otro
  caso (XML, cuerpo envuelto) el texto completo va en el parámetro del campo de envoltura (``data``).

El conector **SaveData** se crea solo la primera vez, con la configuración de siempre: POST, JSON dentro de "data",
``validar_code`` y la URL de ``SAVEDATA_URL`` (``usa_savedata_url``: se lee del entorno en cada envío, así cambiar el
.env sigue funcionando). Si se le escribe una URL, esa manda.

Dónde se guardan (``repos/conectores.py``): con ``NEXORA_ALMACEN=db`` en la tabla ``<prefijo>conectores`` (migración
0008, que crea SaveData); en modo json (pruebas) en ``<datos>/conectores.json``, que crea SaveData la primera vez. Al
pasar a la base, lo que hubiera en ``conectores.json`` se importa a la tabla una sola vez.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal
from xml.sax.saxutils import escape

from .marca import NOMBRE_PRODUCTO
from .repos.conectores import FaltaMigracion, conector_savedata  # noqa: F401  (conector_savedata: el SaveData de siempre)

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


logger = logging.getLogger("nexora.conectores")

CONECTOR_SAVEDATA_ID = "conector-savedata"
TIMEOUT_SEGUNDOS = 30
# «Probar conector»: espera máxima en total (conectar, mandar y recibir), para no dejar la pantalla colgada.
PRUEBA_TIMEOUT_SEGUNDOS = 8
MAX_RESPUESTA = 10_000
MAX_CONECTORES = 30
MAX_HEADERS = 30
METODOS = ("POST", "GET", "PUT")
FORMATOS = ("json", "xml")
# Headers que arma Nexora: no se pueden sobrescribir desde la configuración.
HEADERS_RESERVADOS = {"content-length", "host", "transfer-encoding", "connection"}
OCULTO = "••••••"

Metodo = Literal["POST", "GET", "PUT"]
Formato = Literal["json", "xml"]
Resultado = Literal["exito", "error", "incierto", "no_existe"]


def _ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ConectorInvalido(ValueError):
    """Nombre repetido, conector inexistente, en uso, etc. (mensaje para la persona)."""

    def __init__(self, mensaje: str, status_code: int = 409, code: str = "conector_invalido") -> None:
        super().__init__(mensaje)
        self.status_code = status_code
        self.code = code


# --- Modelos de la API ----------------------------------------------------------------------------

class HeaderRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    clave: str = Field(min_length=1, max_length=100)
    # En un header sensible ya guardado, vacío (o null) = conservar el valor guardado.
    valor: str | None = Field(default=None, max_length=4000)
    sensible: bool = False

    @field_validator("clave")
    @classmethod
    def _clave(cls, valor: str) -> str:
        clave = valor.strip()
        if not re.fullmatch(r"[A-Za-z0-9!#$%&'*+.^_`|~-]{1,100}", clave):
            raise ValueError(f"«{valor}» no es un nombre de header válido (letras, números y - _ . sin espacios).")
        if clave.lower() in HEADERS_RESERVADOS:
            raise ValueError(f"El header {clave} lo pone {NOMBRE_PRODUCTO}; no se puede configurar.")
        return clave

    @field_validator("valor")
    @classmethod
    def _valor(cls, valor: str | None) -> str | None:
        if valor is not None and ("\n" in valor or "\r" in valor):
            raise ValueError("El valor de un header no puede tener saltos de línea.")
        return valor


class ConectorRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    nombre: str = Field(min_length=1, max_length=80)
    url: str = Field(default="", max_length=2000)
    # Solo el conector SaveData: la URL sale de SAVEDATA_URL mientras no se escriba otra.
    usa_savedata_url: bool = False
    metodo: Metodo = "POST"
    headers: list[HeaderRequest] = Field(default_factory=list, max_length=MAX_HEADERS)
    formato: Formato = "json"
    envolver: bool = False
    campo_envoltura: str = Field(default="data", max_length=60)
    validar_code: bool = False
    activo: bool = True
    # «Por defecto»: None = como estaba (editar no lo cambia). Solo uno puede serlo.
    por_defecto: bool | None = None

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, valor: str) -> str:
        texto = re.sub(r"\s+", " ", valor).strip()
        if not texto:
            raise ValueError("El conector necesita un nombre.")
        return texto

    @field_validator("url")
    @classmethod
    def _url(cls, valor: str) -> str:
        url = valor.strip()
        if url and not re.match(r"^https?://[^\s/]+", url, re.IGNORECASE):
            raise ValueError("La URL debe empezar con http:// o https:// y no llevar espacios.")
        return url

    @field_validator("campo_envoltura")
    @classmethod
    def _campo(cls, valor: str) -> str:
        return valor.strip() or "data"

    @model_validator(mode="after")
    def _coherente(self) -> "ConectorRequest":
        if self.url:
            self.usa_savedata_url = False
        if not self.url and not self.usa_savedata_url:
            raise ValueError("Escribe la URL del servicio.")
        if self.envolver and self.formato == "xml" and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", self.campo_envoltura):
            raise ValueError("En XML el campo de envoltura debe ser un nombre de etiqueta válido.")
        claves = [header.clave.lower() for header in self.headers]
        repetidas = sorted({clave for clave in claves if claves.count(clave) > 1})
        if repetidas:
            raise ValueError(f"Headers repetidos: {', '.join(repetidas)}.")
        return self


class PruebaRequest(BaseModel):
    """«Probar conector»: lo que está en el formulario (aunque no se haya guardado) y, opcional, el cuerpo de ejemplo."""

    model_config = ConfigDict(extra="ignore")

    conector_id: str | None = Field(default=None, max_length=80)
    conector: ConectorRequest
    # Cuerpo de ejemplo (sin envolver) en el formato del conector; vacío = el de Nexora.
    cuerpo: str | None = Field(default=None, max_length=100_000)


# --- Serialización del cuerpo ---------------------------------------------------------------------

def _etiqueta(nombre: str) -> str:
    """Nombre de etiqueta XML válido a partir del nombre de una propiedad ("Fecha de pago" → "Fecha_de_pago")."""
    limpio = re.sub(r"[^A-Za-z0-9_.-]", "_", str(nombre).strip()) or "campo"
    return limpio if re.match(r"[A-Za-z_]", limpio) else f"_{limpio}"


def _texto_xml(valor: Any) -> str:
    if valor is None:
        return ""
    if isinstance(valor, bool):
        return "true" if valor else "false"
    return escape(str(valor))


def _xml_de(nombre: str, valor: Any, sangria: str) -> list[str]:
    etiqueta = _etiqueta(nombre)
    if isinstance(valor, dict):
        if not valor:
            return [f"{sangria}<{etiqueta}/>"]
        lineas = [f"{sangria}<{etiqueta}>"]
        for clave, hijo in valor.items():
            lineas.extend(_xml_de(clave, hijo, sangria + "  "))
        return [*lineas, f"{sangria}</{etiqueta}>"]
    if isinstance(valor, list):
        # Una lista repite la etiqueta de la propiedad: {"Tipo": ["A", "B"]} → <Tipo>A</Tipo><Tipo>B</Tipo>.
        lineas: list[str] = []
        for elemento in valor:
            lineas.extend(_xml_de(nombre, elemento, sangria))
        return lineas
    texto = _texto_xml(valor)
    return [f"{sangria}<{etiqueta}>{texto}</{etiqueta}>" if texto else f"{sangria}<{etiqueta}/>"]


def a_xml(valor: Any, raiz: str = "Documento") -> str:
    """XML con sangría. Un objeto se vuelve elementos; una lista repite la etiqueta; null es un elemento vacío."""
    cuerpo = _xml_de(raiz, valor if isinstance(valor, dict) else {"valor": valor}, "")
    return "\n".join(['<?xml version="1.0" encoding="UTF-8"?>', *cuerpo])


def serializar(valor: Any, formato: str, raiz: str = "Documento") -> str:
    # json.dumps de siempre (acentos escapados): el cuerpo de SaveData queda idéntico al de antes de los conectores.
    return a_xml(valor, raiz) if formato == "xml" else json.dumps(valor)


def envolver_texto(texto: str, formato: str, campo: str) -> str:
    """El cuerpo como texto dentro de un campo: {"data": "<texto>"} o <data>texto escapado</data>."""
    if formato == "xml":
        etiqueta = _etiqueta(campo)
        return f'<?xml version="1.0" encoding="UTF-8"?>\n<{etiqueta}>{escape(texto)}</{etiqueta}>'
    return json.dumps({campo: texto})


def cuerpo_final(valor: Any, conector: dict[str, Any], raiz: str = "Documento") -> str:
    """Texto exacto que se manda (antes de pasarlo a la URL si el método es GET)."""
    texto = valor if isinstance(valor, str) else serializar(valor, conector.get("formato", "json"), raiz)
    if conector.get("envolver"):
        return envolver_texto(texto, conector.get("formato", "json"), conector.get("campo_envoltura") or "data")
    return texto


def muestra_prueba() -> dict[str, Any]:
    """Cuerpo de ejemplo de «Probar conector»: no corresponde a ningún documento."""
    return {"Id": "prueba-conector", "Prueba": True, "Fecha": _ahora(), "Mensaje": f"Prueba de conector desde {NOMBRE_PRODUCTO}"}


# --- Cliente HTTP ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class Peticion:
    """Lo que se manda: método, URL final (con parámetros si es GET), headers (sin ocultar) y cuerpo."""

    metodo: str
    url: str
    headers: dict[str, str]
    cuerpo: str | None
    # Headers sensibles: se ocultan al guardar la petición o mostrarla.
    sensibles: frozenset[str] = field(default_factory=frozenset)

    def publica(self) -> dict[str, Any]:
        return {"metodo": self.metodo, "url": self.url, "cuerpo": self.cuerpo,
                "headers": {clave: (OCULTO if clave.lower() in self.sensibles else valor) for clave, valor in self.headers.items()}}


@dataclass(frozen=True)
class RespuestaConector:
    resultado: Resultado
    http_status: int | None
    respuesta: str
    mensaje: str
    duracion_ms: int | None = None
    sin_respuesta: bool = False  # se agotó el tiempo (al conectar o esperando la respuesta)
    no_conecto: bool = False  # la conexión nunca se abrió: no se mandó nada y se puede reintentar


def _url_get(url: str, texto: str, conector: dict[str, Any]) -> str:
    parametros: list[tuple[str, str]] = []
    datos: Any = None
    if conector.get("formato", "json") == "json" and not conector.get("envolver"):
        try:
            datos = json.loads(texto)
        except ValueError:
            datos = None
    if isinstance(datos, dict):
        for clave, valor in datos.items():
            parametros.append((str(clave), "" if valor is None else valor if isinstance(valor, str) else json.dumps(valor, ensure_ascii=False)))
    else:
        parametros.append((conector.get("campo_envoltura") or "data", texto))
    separador = "&" if urllib.parse.urlsplit(url).query else "?"
    return f"{url}{separador}{urllib.parse.urlencode(parametros)}" if parametros else url


def armar_peticion(conector: dict[str, Any], url: str, texto: str, headers: list[dict[str, Any]]) -> Peticion:
    """``headers``: [{clave, valor (ya descifrado), sensible}]. Content-Type/Accept por formato, salvo que se configuren."""
    formato = conector.get("formato", "json")
    tipo = "application/json" if formato == "json" else "application/xml"
    finales: dict[str, str] = {}
    metodo = conector.get("metodo", "POST")
    if metodo != "GET":
        finales["Content-Type"] = f"{tipo}; charset=utf-8" if formato == "xml" else tipo
    finales["Accept"] = f"{tipo}, */*;q=0.5"
    sensibles = set()
    for header in headers:
        for existente in [clave for clave in finales if clave.lower() == header["clave"].lower()]:
            del finales[existente]
        finales[header["clave"]] = header.get("valor") or ""
        if header.get("sensible"):
            sensibles.add(header["clave"].lower())
    if metodo == "GET":
        return Peticion(metodo, _url_get(url, texto, conector), finales, None, frozenset(sensibles))
    return Peticion(metodo, url, finales, texto, frozenset(sensibles))


# --- Registro de la llamada (para reenviar tal como fue creada) -----------------------------------

def config_llamada(conector: dict[str, Any], url: str) -> dict[str, Any]:
    """La configuración del conector que define la llamada (sin valores de headers sensibles)."""
    return {
        "metodo": conector.get("metodo", "POST"),
        "url": (url or "").strip(),
        "formato": conector.get("formato", "json"),
        "envolver": bool(conector.get("envolver")),
        "campo_envoltura": conector.get("campo_envoltura") or "data",
        "validar_code": bool(conector.get("validar_code")),
        "headers": [{"clave": header["clave"], "sensible": bool(header.get("sensible")), **({} if header.get("sensible") else {"valor": header.get("valor", "")})}
                    for header in conector.get("headers") or []],
    }


def registro_llamada(conector: dict[str, Any], url: str, peticion: Peticion, raiz_xml: str = "Documento") -> dict[str, Any]:
    """Lo que se guarda de cada envío para poder repetirlo: conector, método, URL final, formato, headers NO sensibles
    (con su valor), los nombres de los sensibles (su valor nunca se guarda: al reenviar se toma cifrado del conector)
    y el cuerpo exacto (None con GET: los datos viajan en la URL)."""
    return {
        "conector_id": conector.get("id"),
        "conector_nombre": conector.get("nombre"),
        "metodo": peticion.metodo,
        "url": peticion.url,
        "formato": conector.get("formato", "json"),
        "headers": {clave: valor for clave, valor in peticion.headers.items() if clave.lower() not in peticion.sensibles},
        "headers_sensibles": [clave for clave in peticion.headers if clave.lower() in peticion.sensibles],
        "cuerpo": peticion.cuerpo,
        "validar_code": bool(conector.get("validar_code")),
        "raiz_xml": raiz_xml or "Documento",
        "config": config_llamada(conector, url),
    }


def llamada_de_intento(intento: dict[str, Any]) -> dict[str, Any] | None:
    """La llamada guardada de un intento. Los intentos anteriores a este registro se reconstruyen con su petición
    pública (los headers ocultos eran los sensibles) o, sin conector, con el POST JSON de SaveData de siempre."""
    if isinstance(intento.get("llamada"), dict):
        return intento["llamada"]
    conector = intento.get("conector") or {}
    peticion = intento.get("peticion")
    if isinstance(peticion, dict) and peticion.get("metodo") and peticion.get("url"):
        headers = peticion.get("headers") or {}
        return {"conector_id": conector.get("id"), "conector_nombre": conector.get("nombre"), "metodo": peticion["metodo"], "url": peticion["url"],
                "formato": conector.get("formato", "json"), "headers": {clave: valor for clave, valor in headers.items() if valor != OCULTO},
                "headers_sensibles": [clave for clave, valor in headers.items() if valor == OCULTO], "cuerpo": peticion.get("cuerpo"),
                "validar_code": None, "raiz_xml": "Documento", "config": None}
    if intento.get("url") and intento.get("cuerpo") is not None and not conector:
        return {"conector_id": CONECTOR_SAVEDATA_ID, "conector_nombre": None, "metodo": "POST", "url": intento["url"], "formato": "json",
                "headers": {"Content-Type": "application/json", "Accept": "application/json"}, "headers_sensibles": [], "cuerpo": intento["cuerpo"],
                "validar_code": True, "raiz_xml": "Documento", "config": None}
    return None


_ETIQUETAS_CONFIG = {"metodo": "Método", "url": "URL", "formato": "Formato", "envolver": "Cuerpo como texto en un campo", "campo_envoltura": "Campo de envoltura",
                     "validar_code": "Validar \"code\" en la respuesta"}


def _texto_config(valor: Any) -> str:
    if isinstance(valor, bool):
        return "sí" if valor else "no"
    return str(valor).upper() if valor in FORMATOS else str(valor)


def cambios_conector(llamada: dict[str, Any], conector: dict[str, Any], url: str) -> list[str]:
    """Qué cambió en el conector desde que se creó la llamada (vacío si nada). Los valores de los headers sensibles
    no cuentan: en los dos modos se usan los actuales."""
    antes = llamada.get("config")
    ahora = config_llamada(conector, url)
    cambios: list[str] = []
    if antes is None:
        # Intento anterior al registro de la llamada: se compara lo que se sabe.
        antes = {"metodo": llamada.get("metodo"), "formato": llamada.get("formato")}
        if llamada.get("metodo") != "GET":
            antes["url"] = llamada.get("url")
    for clave, etiqueta in _ETIQUETAS_CONFIG.items():
        if clave in antes and antes[clave] != ahora[clave]:
            if clave == "campo_envoltura" and not (antes.get("envolver") or ahora["envolver"]):
                continue
            cambios.append(f"{etiqueta}: {_texto_config(antes[clave])} → {_texto_config(ahora[clave])}")
    if "headers" in antes:
        previos = {header["clave"].lower(): header for header in antes["headers"]}
        actuales = {header["clave"].lower(): header for header in ahora["headers"]}
        for clave in previos.keys() - actuales.keys():
            cambios.append(f"Header {previos[clave]['clave']}: se quitó")
        for clave in actuales.keys() - previos.keys():
            cambios.append(f"Header {actuales[clave]['clave']}: se agregó")
        for clave in previos.keys() & actuales.keys():
            if previos[clave] != actuales[clave]:
                cambios.append(f"Header {actuales[clave]['clave']}: cambió")
    if (llamada.get("conector_nombre") or None) not in (None, conector.get("nombre")):
        cambios.append(f"Nombre: {llamada['conector_nombre']} → {conector.get('nombre')}")
    return cambios


def peticion_de_llamada(llamada: dict[str, Any], headers_actuales: list[dict[str, Any]]) -> Peticion:
    """La petición tal como fue creada: mismo método, URL, headers no sensibles y cuerpo. Los sensibles salen del
    conector actual (descifrados); si el conector ya no tiene alguno, no se puede repetir tal cual."""
    headers = dict(llamada.get("headers") or {})
    sensibles = set()
    actuales = {header["clave"].lower(): header for header in headers_actuales if header.get("sensible")}
    for clave in llamada.get("headers_sensibles") or []:
        actual = actuales.get(clave.lower())
        if actual is None:
            raise ConectorInvalido(f"El conector ya no tiene el header sensible {clave}: no se puede repetir tal cual; regenera con la configuración actual.", 409,
                                   "header_sensible_faltante")
        headers[clave] = actual.get("valor") or ""
        sensibles.add(clave.lower())
    return Peticion(llamada["metodo"], llamada["url"], headers, llamada.get("cuerpo"), frozenset(sensibles))


def _code_de(texto: str) -> tuple[Any, Any, bool]:
    """(code, message, es_json_objeto)."""
    try:
        datos = json.loads(texto)
    except ValueError:
        return None, None, False
    if not isinstance(datos, dict):
        return None, None, False
    return datos.get("code"), datos.get("message"), True


def _es_code(code: Any, numero: int) -> bool:
    return code == numero and not isinstance(code, bool)


def interpretar(nombre: str, conector: dict[str, Any], status: int, texto: str) -> RespuestaConector:
    """Éxito: HTTP 2xx (y, con ``validar_code``, HTTP 200 con "code": 200). "code": 404 → el registro ya no existe."""
    texto = texto[:MAX_RESPUESTA]
    if conector.get("validar_code"):
        code, mensaje, es_objeto = _code_de(texto)
        if _es_code(code, 404):
            base = f"{nombre} indica que el registro ya no existe (lo borraron)."
            return RespuestaConector("no_existe", status, texto, f"{base} {mensaje}" if mensaje else base)
        if status != 200:
            return RespuestaConector("error", status, texto, f"{nombre} respondio HTTP {status}.")
        if not es_objeto:
            return RespuestaConector("error", status, texto, f"{nombre} respondio HTTP 200, pero la respuesta no es JSON.")
        if not _es_code(code, 200):
            return RespuestaConector("error", status, texto, f"{nombre} respondio HTTP 200 con code={code!r}: {mensaje or 'sin mensaje'}.")
        return RespuestaConector("exito", status, texto, f"{nombre} confirmo el envio: {mensaje or 'Exito'}.")
    if 200 <= status < 300:
        return RespuestaConector("exito", status, texto, f"{nombre} respondio HTTP {status}.")
    return RespuestaConector("error", status, texto, f"{nombre} respondio HTTP {status}.")


def ejecutar(peticion: Peticion, *, nombre: str, conector: dict[str, Any], timeout: float = TIMEOUT_SEGUNDOS) -> RespuestaConector:
    """Manda la petición. "error" si el servicio respondió con error o si la conexión nunca se abrió (no se mandó nada);
    "incierto" si la conexión se abrió y no llegó una respuesta completa (pudo haberlo recibido)."""
    # Mismos manejadores que SaveData: sin proxies del entorno, sin seguir redirecciones y distinguiendo
    # "nunca conectó" de "se cortó a medias".
    from .savedata import _ManejadorHTTP, _ManejadorHTTPS, _SinRedirecciones, _leer_cuerpo, _sin_conexion

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _SinRedirecciones(), _ManejadorHTTP(), _ManejadorHTTPS())
    datos = peticion.cuerpo.encode("utf-8") if peticion.cuerpo is not None else None
    solicitud = urllib.request.Request(peticion.url, data=datos, method=peticion.metodo, headers=peticion.headers)
    inicio = time.monotonic()

    def _ms() -> int:
        return int((time.monotonic() - inicio) * 1000)

    try:
        with opener.open(solicitud, timeout=timeout) as respuesta:
            status = respuesta.status
            texto = _leer_cuerpo(respuesta)
    except urllib.error.HTTPError as error:
        try:
            texto = _leer_cuerpo(error)
        finally:
            error.close()
        resultado = interpretar(nombre, conector, error.code, texto)
        return RespuestaConector(resultado.resultado, resultado.http_status, resultado.respuesta, resultado.mensaje, _ms())
    except OSError as error:
        if _sin_conexion(error):
            return RespuestaConector("error", None, "", f"No se pudo conectar con {nombre}; no se envió nada.", _ms(), sin_respuesta=_hubo_timeout(error), no_conecto=True)
        motivo = error.reason if isinstance(error, urllib.error.URLError) else error
        if isinstance(motivo, TimeoutError):
            return RespuestaConector("incierto", None, "", f"{nombre} no respondio en {timeout:g} s; no se sabe si recibio el envio.", _ms(), sin_respuesta=True)
        if isinstance(error, urllib.error.URLError) and not isinstance(motivo, OSError):
            return RespuestaConector("error", None, "", f"No se pudo conectar con {nombre}: {motivo}", _ms())
        return RespuestaConector("incierto", None, "", f"La conexion con {nombre} se interrumpio: {motivo}", _ms())
    resultado = interpretar(nombre, conector, status, texto)
    return RespuestaConector(resultado.resultado, resultado.http_status, resultado.respuesta, resultado.mensaje, _ms())


def _hubo_timeout(error: BaseException | None) -> bool:
    """True si en la cadena del error (reason, __cause__, __context__) hay un TimeoutError."""
    vistos: set[int] = set()
    while error is not None and id(error) not in vistos:
        if isinstance(error, TimeoutError):
            return True
        vistos.add(id(error))
        motivo = getattr(error, "reason", None)
        error = motivo if isinstance(motivo, BaseException) else (error.__cause__ or error.__context__)
    return False


ClienteConector = Callable[..., RespuestaConector]


# --- Almacén --------------------------------------------------------------------------------------

class AlmacenConectores:
    """Reglas de los conectores sobre un repositorio (``ConectoresJson`` o ``ConectoresDb``). El cifrador se pide solo
    cuando hay un header sensible que guardar o usar."""

    def __init__(self, repo: Any, cifrador: Callable[[], Any], savedata_url: Callable[[], str] = lambda: "") -> None:
        self.repo = repo
        self.cifrador = cifrador
        self.savedata_url = savedata_url
        self._lock = threading.RLock()

    def _todos(self) -> list[dict[str, Any]]:
        try:
            return self.repo.todos()
        except FaltaMigracion as error:
            raise ConectorInvalido(str(error), 503, "falta_migracion") from error

    # Vista pública ------------------------------------------------------------------------------

    def url_efectiva(self, conector: dict[str, Any]) -> str:
        return (conector.get("url") or "").strip() or ((self.savedata_url() or "").strip() if conector.get("usa_savedata_url") else "")

    def publico(self, conector: dict[str, Any]) -> dict[str, Any]:
        headers = [{"clave": header["clave"], "sensible": bool(header.get("sensible")),
                    "valor": None if header.get("sensible") else header.get("valor", ""),
                    "tiene_valor": bool(header.get("valor_cifrado") if header.get("sensible") else header.get("valor"))}
                   for header in conector.get("headers") or []]
        url = self.url_efectiva(conector)
        return {**{clave: valor for clave, valor in conector.items() if clave != "headers" and not clave.startswith("_")}, "headers": headers,
                "url_efectiva": url or None, "configurado": bool(url)}

    def listar(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self.publico(item) for item in self._todos()]

    def obtener(self, conector_id: str | None) -> dict[str, Any] | None:
        """El conector guardado (con headers cifrados), o None."""
        if not conector_id:
            return None
        with self._lock:
            return next((dict(item) for item in self._todos() if item.get("id") == conector_id), None)

    # Guardar ------------------------------------------------------------------------------------

    def _headers_guardados(self, solicitud: ConectorRequest, anteriores: list[dict[str, Any]]) -> list[dict[str, Any]]:
        previos = {header["clave"].lower(): header for header in anteriores}
        guardados = []
        for header in solicitud.headers:
            if header.sensible:
                previo = previos.get(header.clave.lower())
                if header.valor:
                    cifrado = self.cifrador().cifrar(header.valor)
                elif previo is not None and previo.get("sensible") and previo.get("valor_cifrado"):
                    cifrado = previo["valor_cifrado"]
                elif previo is not None and not previo.get("sensible") and previo.get("valor"):
                    # Se marcó como sensible un header que ya tenía valor: se cifra el que tenía.
                    cifrado = self.cifrador().cifrar(previo["valor"])
                else:
                    raise ConectorInvalido(f"Escribe el valor del header sensible {header.clave}.", 422, "header_sin_valor")
                guardados.append({"clave": header.clave, "sensible": True, "valor_cifrado": cifrado})
            else:
                guardados.append({"clave": header.clave, "sensible": False, "valor": header.valor or ""})
        return guardados

    def guardar(self, solicitud: ConectorRequest, conector_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            conectores = self._todos()
            actual = next((item for item in conectores if item.get("id") == conector_id), None) if conector_id else None
            if conector_id and actual is None:
                raise ConectorInvalido("El conector ya no existe.", 404, "conector_no_existe")
            if any(item.get("nombre", "").casefold() == solicitud.nombre.casefold() and item is not actual for item in conectores):
                raise ConectorInvalido(f"Ya hay un conector llamado «{solicitud.nombre}».")
            if actual is None and len(conectores) >= MAX_CONECTORES:
                raise ConectorInvalido(f"Se permiten hasta {MAX_CONECTORES} conectores.")
            usa_savedata = solicitud.usa_savedata_url and (actual or {}).get("id") == CONECTOR_SAVEDATA_ID
            if not solicitud.url and not usa_savedata:
                raise ConectorInvalido("Escribe la URL del servicio.", 422, "sin_url")
            ahora = _ahora()
            valores = {
                "nombre": solicitud.nombre, "url": solicitud.url, "usa_savedata_url": usa_savedata, "metodo": solicitud.metodo,
                "headers": self._headers_guardados(solicitud, (actual or {}).get("headers") or []),
                "formato": solicitud.formato, "envolver": solicitud.envolver, "campo_envoltura": solicitud.campo_envoltura,
                "validar_code": solicitud.validar_code, "activo": solicitud.activo, "actualizado": ahora,
            }
            por_defecto = bool((actual or {}).get("por_defecto")) if solicitud.por_defecto is None else solicitud.por_defecto
            if por_defecto and not solicitud.activo:
                if solicitud.por_defecto:
                    raise ConectorInvalido("Un conector desactivado no puede ser el de por defecto.", 422, "por_defecto_inactivo")
                por_defecto = False
            valores["por_defecto"] = por_defecto
            if actual is None:
                actual = {"id": f"conector-{uuid.uuid4().hex[:10]}", "creado": ahora, "predeterminado": False, **valores}
            else:
                actual.update(valores)
            guardado = self.repo.guardar(actual)
            if por_defecto:
                self._quitar_por_defecto(conectores, excepto=guardado["id"])
            return self.publico(guardado)

    def _quitar_por_defecto(self, conectores: list[dict[str, Any]], excepto: str) -> None:
        """Solo uno es «Por defecto»: al marcar otro se desmarca el anterior."""
        for item in conectores:
            if item.get("id") != excepto and item.get("por_defecto"):
                item["por_defecto"] = False
                item["actualizado"] = _ahora()
                self.repo.guardar(item)

    def cambiar_activo(self, conector_id: str, activo: bool) -> dict[str, Any]:
        with self._lock:
            actual = next((item for item in self._todos() if item.get("id") == conector_id), None)
            if actual is None:
                raise ConectorInvalido("El conector ya no existe.", 404, "conector_no_existe")
            actual["activo"] = activo
            if not activo:
                # Desactivado ya no recibe envíos: deja de ser el de por defecto.
                actual["por_defecto"] = False
            actual["actualizado"] = _ahora()
            return self.publico(self.repo.guardar(actual))

    def cambiar_por_defecto(self, conector_id: str, por_defecto: bool) -> list[dict[str, Any]]:
        """Marca (o desmarca) el conector «Por defecto»; marcarlo desmarca al anterior. Devuelve la lista completa."""
        with self._lock:
            conectores = self._todos()
            actual = next((item for item in conectores if item.get("id") == conector_id), None)
            if actual is None:
                raise ConectorInvalido("El conector ya no existe.", 404, "conector_no_existe")
            if por_defecto and not actual.get("activo", True):
                raise ConectorInvalido("Activa el conector antes de marcarlo como «Por defecto».", 422, "por_defecto_inactivo")
            actual["por_defecto"] = por_defecto
            actual["actualizado"] = _ahora()
            self.repo.guardar(actual)
            if por_defecto:
                self._quitar_por_defecto(conectores, excepto=conector_id)
            return [self.publico(item) for item in self._todos()]

    def para_envio(self) -> tuple[str | None, str | None]:
        """(id, motivo) del conector que usa el envío cuando el tipo de documento no elige uno: el «Por defecto» (si está
        activo); si no hay, el único activo. Sin ninguno de los dos, ``motivo`` dice qué hacer."""
        with self._lock:
            conectores = self._todos()
        activos = [item for item in conectores if item.get("activo", True)]
        defecto = next((item for item in activos if item.get("por_defecto")), None)
        if defecto is not None:
            return defecto["id"], None
        if len(activos) == 1:
            return activos[0]["id"], None
        if not activos:
            return None, "No hay ningún conector activo: activa uno en Conectores."
        return None, "Hay varios conectores activos y ninguno «Por defecto»: márcalo en Conectores (o elige el conector del tipo de documento)."

    def eliminar(self, conector_id: str, en_uso: Callable[[str], list[str]] = lambda _id: []) -> None:
        """Solo un conector inactivo y que ningún tipo de documento use."""
        with self._lock:
            actual = next((item for item in self._todos() if item.get("id") == conector_id), None)
            if actual is None:
                raise ConectorInvalido("El conector ya no existe.", 404, "conector_no_existe")
            if actual.get("activo", True):
                raise ConectorInvalido("Desactiva el conector antes de eliminarlo.")
            usan = en_uso(conector_id)
            if usan:
                raise ConectorInvalido(f"No se puede eliminar: lo usan {', '.join(usan)}. Cámbiales el conector primero.")
            self.repo.borrar(conector_id)

    # Uso ----------------------------------------------------------------------------------------

    def headers_descifrados(self, conector: dict[str, Any]) -> list[dict[str, Any]]:
        headers = []
        for header in conector.get("headers") or []:
            if header.get("sensible"):
                headers.append({"clave": header["clave"], "valor": self.cifrador().descifrar(header.get("valor_cifrado") or ""), "sensible": True})
            else:
                headers.append({"clave": header["clave"], "valor": header.get("valor", ""), "sensible": False})
        return headers

    def para_probar(self, solicitud: PruebaRequest) -> tuple[dict[str, Any], str, list[dict[str, Any]]]:
        """(conector, url, headers descifrados) con lo que está en el formulario; los sensibles vacíos usan lo guardado."""
        guardado = self.obtener(solicitud.conector_id) or {}
        previos = {header["clave"].lower(): header for header in guardado.get("headers") or []}
        headers = []
        for header in solicitud.conector.headers:
            valor = header.valor or ""
            if header.sensible and not valor:
                previo = previos.get(header.clave.lower())
                if previo is not None and previo.get("sensible") and previo.get("valor_cifrado"):
                    valor = self.cifrador().descifrar(previo["valor_cifrado"])
                elif previo is not None:
                    valor = previo.get("valor", "")
            headers.append({"clave": header.clave, "valor": valor, "sensible": header.sensible})
        conector = solicitud.conector.model_dump()
        url = conector["url"] or ((self.savedata_url() or "").strip() if conector["usa_savedata_url"] and guardado.get("id") == CONECTOR_SAVEDATA_ID else "")
        return conector, url, headers


def mensaje_sin_respuesta(timeout: float = PRUEBA_TIMEOUT_SEGUNDOS) -> str:
    return f"No se pudo conectar con el servicio (sin respuesta en {timeout:g} s). Revisa la URL y la red."


def _con_limite(trabajo: Callable[[], RespuestaConector], segundos: float) -> RespuestaConector | None:
    """Corre ``trabajo`` en un hilo y espera a lo más ``segundos``; None si no terminó (el hilo acaba solo después)."""
    salida: list[RespuestaConector] = []
    fallo: list[BaseException] = []

    def correr() -> None:
        try:
            salida.append(trabajo())
        except BaseException as error:  # noqa: BLE001 - se vuelve a lanzar en el hilo que espera
            fallo.append(error)

    hilo = threading.Thread(target=correr, name="prueba-conector", daemon=True)
    hilo.start()
    hilo.join(segundos)
    if fallo:
        raise fallo[0]
    return salida[0] if salida else None


def probar(almacen: AlmacenConectores, solicitud: PruebaRequest, cliente: ClienteConector = ejecutar, timeout: float = PRUEBA_TIMEOUT_SEGUNDOS) -> dict[str, Any]:
    """Manda un cuerpo de ejemplo con lo que está en el formulario y devuelve la petición (sensibles ocultos) y la respuesta.

    Espera como máximo ``timeout`` segundos en total: el socket tiene ese límite por operación, pero la resolución DNS o
    un servidor que manda la respuesta a goteo no, así que la petición corre en un hilo y se deja de esperar al vencer."""
    conector, url, headers = almacen.para_probar(solicitud)
    if not url:
        raise ConectorInvalido("El conector no tiene URL (SAVEDATA_URL está vacía): escribe una.", 422, "sin_url")
    ejemplo = (solicitud.cuerpo or "").strip()
    if ejemplo and conector["formato"] == "json":
        try:
            json.loads(ejemplo)
        except ValueError as error:
            raise ConectorInvalido(f"El cuerpo de ejemplo no es JSON válido: {error}", 422, "cuerpo_invalido") from error
    texto = cuerpo_final(ejemplo or muestra_prueba(), conector)
    peticion = armar_peticion(conector, url, texto, headers)
    respuesta = _con_limite(lambda: cliente(peticion, nombre=conector["nombre"], conector=conector, timeout=timeout), timeout)
    if respuesta is None or respuesta.sin_respuesta:
        duracion = respuesta.duracion_ms if respuesta is not None else int(timeout * 1000)
        respuesta = RespuestaConector("error", None, "", mensaje_sin_respuesta(timeout), duracion, sin_respuesta=True)
    logger.info("Prueba de conector %s resultado=%s http=%s", conector["nombre"], respuesta.resultado, respuesta.http_status)
    return {"resultado": respuesta.resultado, "http_status": respuesta.http_status, "respuesta": respuesta.respuesta, "mensaje": respuesta.mensaje,
            "duracion_ms": respuesta.duracion_ms, "peticion": peticion.publica()}
