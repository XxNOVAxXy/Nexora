"""Mapeo manual = estructura del cuerpo que espera el conector de cada tipo de documento (Fase C2).

Por cada tipo de documento se elige su conector y se arma un árbol:

- **valor**: una propiedad final. Su ``origen`` dice de dónde sale: un **campo** extraído del documento (por su id de la
  configuración, así sobrevive a renombrarlo), un valor **fijo** (texto, número, verdadero/falso o null) o un **dato del
  sistema** (fecha de envío, Id del documento, aseguradora, código del tipo, archivo, si es actualización). Puede ser
  ``obligatorio``: si queda vacío, el documento no se envía (Fase C3: "Requiere revisión").
- **objeto**: propiedades anidadas.
- **lista**: sus ``elementos``. Si ``recorre_seccion``, tiene un solo elemento (la plantilla) que se repite por cada fila de
  la sección repetible (Coberturas, Asegurados, Movimientos…); dentro, los campos "En cada movimiento" toman el valor de
  esa fila. Si no, cada elemento se evalúa una vez (``"Tipo": ["Activo"]``).

Cada guardado con una estructura distinta crea la versión siguiente (v1, v2…) y la deja activa; una versión guardada no
cambia. ``armar_cuerpo`` evalúa la estructura sobre un documento y devuelve el valor, lo que faltó (obligatorios vacíos)
y advertencias; ``conectores.cuerpo_final`` lo serializa como lo espera el conector (JSON o XML, envuelto o no).
"""

from __future__ import annotations

import json
import re
import threading
import unicodedata
from datetime import datetime, timezone
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_NODOS = 300
MAX_PROFUNDIDAD = 8
MAX_VERSIONES = 200

# Columnas fijas del estado de cuenta (no están en la configuración de campos).
CAMPOS_RESUMEN_EC = (("banco", "Banco"), ("titular", "Titular"), ("cuenta", "Cuenta"), ("periodo", "Periodo"), ("moneda", "Moneda"),
                     ("saldo_inicial", "Saldo inicial"), ("total_cargos", "Total cargos"), ("total_abonos", "Total abonos"), ("saldo_final", "Saldo final"))
CAMPOS_MOVIMIENTO_EC = (("fecha", "Fecha"), ("concepto", "Concepto"), ("referencia", "Referencia"), ("cargo", "Cargo"), ("abono", "Abono"), ("saldo", "Saldo"))

DATOS_SISTEMA: dict[str, str] = {
    "fecha_envio": "Fecha de envío",
    "id_documento": "Id del documento",
    "aseguradora": "Aseguradora",
    "tipo_codigo": "Código del tipo",
    "tipo_nombre": "Nombre del tipo",
    "archivo": "Nombre del archivo",
    "actualizacion": "Es actualización (true/false)",
}
DatoSistema = Literal["fecha_envio", "id_documento", "aseguradora", "tipo_codigo", "tipo_nombre", "archivo", "actualizacion"]


def _ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --- Modelo de la estructura -------------------------------------------------------------------------------

class Origen(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tipo: Literal["campo", "fijo", "sistema", "ninguno"] = "ninguno"
    campo: str | None = Field(default=None, max_length=80)
    valor: str | None = Field(default=None, max_length=2000)
    tipo_valor: Literal["texto", "numero", "booleano", "nulo"] = "texto"
    dato: DatoSistema | None = None

    @model_validator(mode="after")
    def _completo(self) -> "Origen":
        if self.tipo == "campo" and not self.campo:
            raise ValueError("Elige el campo del documento.")
        if self.tipo == "sistema" and not self.dato:
            raise ValueError("Elige el dato del sistema.")
        if self.tipo == "fijo" and self.tipo_valor == "numero":
            try:
                float(str(self.valor or "").replace(",", ""))
            except ValueError as error:
                raise ValueError(f"«{self.valor}» no es un número.") from error
        if self.tipo == "fijo" and self.tipo_valor == "booleano" and str(self.valor or "").lower() not in {"true", "false"}:
            raise ValueError("Un valor verdadero/falso debe ser true o false.")
        return self


class Nodo(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_-]+$")
    nombre: str = Field(default="", max_length=100)
    tipo: Literal["valor", "objeto", "lista"]
    origen: Origen | None = None
    obligatorio: bool = False
    propiedades: list["Nodo"] = Field(default_factory=list)
    elementos: list["Nodo"] = Field(default_factory=list)
    recorre_seccion: bool = False

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, valor: str) -> str:
        return valor.strip()


Nodo.model_rebuild()


class Estructura(BaseModel):
    model_config = ConfigDict(extra="ignore")

    propiedades: list[Nodo] = Field(default_factory=list)

    @model_validator(mode="after")
    def _valida(self) -> "Estructura":
        contador = [0]
        _validar_hijos(self.propiedades, "", 1, contador, con_nombre=True)
        return self


def _validar_hijos(nodos: list[Nodo], ruta: str, profundidad: int, contador: list[int], *, con_nombre: bool) -> None:
    if profundidad > MAX_PROFUNDIDAD:
        raise ValueError(f"La estructura tiene más de {MAX_PROFUNDIDAD} niveles de anidación.")
    vistos: set[str] = set()
    for indice, nodo in enumerate(nodos):
        contador[0] += 1
        if contador[0] > MAX_NODOS:
            raise ValueError(f"La estructura pasa de {MAX_NODOS} propiedades.")
        aqui = f"{ruta}.{nodo.nombre}" if con_nombre and ruta else nodo.nombre if con_nombre else f"{ruta}[{indice + 1}]"
        if con_nombre:
            if not nodo.nombre:
                raise ValueError(f"Hay una propiedad sin nombre{f' dentro de {ruta}' if ruta else ''}.")
            if nodo.nombre in vistos:
                raise ValueError(f"La propiedad «{aqui}» está repetida.")
            vistos.add(nodo.nombre)
        if nodo.tipo == "lista":
            if nodo.recorre_seccion and len(nodo.elementos) != 1:
                raise ValueError(f"La lista «{aqui}» recorre la sección: debe tener exactamente un elemento (el que se repite por fila).")
            _validar_hijos(nodo.elementos, aqui, profundidad + 1, contador, con_nombre=False)
        elif nodo.tipo == "objeto":
            _validar_hijos(nodo.propiedades, aqui, profundidad + 1, contador, con_nombre=True)


def normalizar(estructura: dict[str, Any] | Estructura) -> dict[str, Any]:
    """Estructura validada como dict limpio (sin claves extra): lo que se guarda y se compara entre versiones."""
    modelo = estructura if isinstance(estructura, Estructura) else Estructura.model_validate(estructura)
    return modelo.model_dump(mode="json")


# --- Campos disponibles ------------------------------------------------------------------------------------

def campos_disponibles(tipo: dict[str, Any], configurados: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Lo que se puede asignar a una propiedad: ``[{id, nombre, alcance (documento|movimiento), grupo}]``.

    En un estado de cuenta, además de la configuración de campos, las columnas fijas del resumen y de los movimientos.
    """
    seccion = ((tipo.get("seccion") or {}).get("nombre")) or None
    campos: list[dict[str, Any]] = []
    if tipo.get("contable"):
        campos += [{"id": f"resumen.{clave}", "nombre": nombre, "alcance": "documento", "grupo": "Resumen"} for clave, nombre in CAMPOS_RESUMEN_EC]
        campos += [{"id": f"mov.{clave}", "nombre": nombre, "alcance": "movimiento", "grupo": seccion or "Movimientos"} for clave, nombre in CAMPOS_MOVIMIENTO_EC]
    for campo in configurados:
        alcance = "documento" if campo.get("alcance") == "documento" else "movimiento"
        campos.append({"id": str(campo["id"]), "nombre": str(campo.get("nombre") or campo["id"]), "alcance": alcance,
                       "grupo": "Datos del documento" if alcance == "documento" else (seccion or "Sección repetible")})
    return campos


# --- Evaluación --------------------------------------------------------------------------------------------

class _Contexto:
    def __init__(self, documento: dict[str, Any], tipo: dict[str, Any], campos: list[dict[str, Any]], sistema: dict[str, Any]) -> None:
        self.documento = documento
        self.tipo = tipo
        self.campos = {campo["id"]: campo for campo in campos}
        self.sistema = sistema
        self.faltantes: list[str] = []
        # Propiedades con origen "campo" que quedaron vacías (null), obligatorias o no: el historial de envíos las muestra.
        self.vacios: list[str] = []
        self.advertencias: list[str] = []
        # Ids de los campos del documento que alguna propiedad usa (con o sin valor).
        self.usados: set[str] = set()
        extras = [campo for campo in documento.get("campos_extra") or [] if isinstance(campo, dict)]
        # Campo de la configuración (id) → campo del documento (su id puede ser otro; lo liga plantilla_id).
        self.del_documento: dict[str, dict[str, Any]] = {}
        for campo in extras:
            for clave in (campo.get("plantilla_id"), campo.get("id")):
                if clave and clave not in self.del_documento:
                    self.del_documento[str(clave)] = campo

    def filas(self) -> list[dict[str, Any]]:
        """Filas de la sección repetible que tienen algún dato."""
        filas = []
        for fila in self.documento.get("transacciones") or []:
            if not isinstance(fila, dict):
                continue
            fijos = [str(fila.get(clave) or "").strip() for clave, _ in CAMPOS_MOVIMIENTO_EC]
            extras = [str(valor or "").strip() for valor in (fila.get("extras") or {}).values()]
            if any(fijos) or any(extras):
                filas.append(fila)
        return filas

    def advertir(self, texto: str) -> None:
        if texto not in self.advertencias:
            self.advertencias.append(texto)


def _texto(valor: Any) -> str | None:
    if valor is None:
        return None
    texto = str(valor).strip()
    return texto or None


def _valor_campo(contexto: _Contexto, campo_id: str, fila: dict[str, Any] | None, ruta: str) -> Any:
    descriptor = contexto.campos.get(campo_id)
    if descriptor is None:
        contexto.advertir(f"«{ruta}»: el campo asignado ya no existe en el tipo de documento.")
        return None
    if campo_id.startswith("resumen."):
        return _texto((contexto.documento.get("resumen") or {}).get(campo_id.split(".", 1)[1]))
    if descriptor["alcance"] == "movimiento":
        if fila is None:
            contexto.advertir(f"«{ruta}»: «{descriptor['nombre']}» es de la sección repetible; ponlo dentro de una lista que recorra la sección.")
            return None
        if campo_id.startswith("mov."):
            return _texto(fila.get(campo_id.split(".", 1)[1]))
        del_documento = contexto.del_documento.get(campo_id)
        contexto.usados.add(str(del_documento["id"]) if del_documento else campo_id)
        return _texto((fila.get("extras") or {}).get(del_documento["id"] if del_documento else campo_id))
    del_documento = contexto.del_documento.get(campo_id)
    if del_documento:
        contexto.usados.add(str(del_documento["id"]))
    return _texto(del_documento.get("valor")) if del_documento else None


def _valor_fijo(origen: Origen) -> Any:
    if origen.tipo_valor == "nulo":
        return None
    texto = origen.valor or ""
    if origen.tipo_valor == "numero":
        numero = float(texto.replace(",", ""))
        return int(numero) if numero.is_integer() and "." not in texto else numero
    if origen.tipo_valor == "booleano":
        return texto.lower() == "true"
    return texto


def _evaluar(nodo: Nodo, contexto: _Contexto, fila: dict[str, Any] | None, ruta: str) -> Any:
    if nodo.tipo == "objeto":
        return {hijo.nombre: _evaluar(hijo, contexto, fila, f"{ruta}.{hijo.nombre}" if ruta else hijo.nombre) for hijo in nodo.propiedades}
    if nodo.tipo == "lista":
        if nodo.recorre_seccion:
            if fila is not None:
                contexto.advertir(f"«{ruta}»: una lista que recorre la sección no puede ir dentro de otra.")
                return []
            plantilla = nodo.elementos[0]
            return [_evaluar(plantilla, contexto, una, f"{ruta}[{indice + 1}]") for indice, una in enumerate(contexto.filas())]
        return [_evaluar(elemento, contexto, fila, f"{ruta}[{indice + 1}]") for indice, elemento in enumerate(nodo.elementos)]
    origen = nodo.origen or Origen()
    if origen.tipo == "campo":
        valor = _valor_campo(contexto, origen.campo or "", fila, ruta)
        if valor is None:
            contexto.vacios.append(ruta)
    elif origen.tipo == "fijo":
        valor = _valor_fijo(origen)
    elif origen.tipo == "sistema":
        valor = contexto.sistema.get(origen.dato or "")
    else:
        valor = None
        contexto.advertir(f"«{ruta}» no tiene asignado de dónde sale su valor.")
    if nodo.obligatorio and (valor is None or valor == ""):
        contexto.faltantes.append(ruta)
    return valor


def llave_de(nombre: str) -> str:
    """Llave para el cuerpo a partir del nombre de un campo: minúsculas, sin acentos, con guiones bajos
    («Color del vehículo» → «color_del_vehiculo»). Si empieza con número lleva «campo_» (válida también en XML)."""
    sin_acentos = "".join(letra for letra in unicodedata.normalize("NFKD", str(nombre)) if not unicodedata.combining(letra))
    llave = re.sub(r"[^a-z0-9]+", "_", sin_acentos.lower()).strip("_")[:60] or "campo"
    return f"campo_{llave}" if llave[0].isdigit() else llave


def _agregar_sin_asignar(valor: dict[str, Any], contexto: _Contexto) -> list[dict[str, Any]]:
    """Los datos del documento con valor que ninguna propiedad usa van al final de la raíz, sin pisar nada: si la llave
    ya existe se agrega con sufijo (_2, _3…) y queda una advertencia."""
    agregados: list[dict[str, Any]] = []
    for campo in contexto.documento.get("campos_extra") or []:
        if not isinstance(campo, dict) or campo.get("alcance") != "documento" or str(campo.get("id")) in contexto.usados:
            continue
        texto = _texto(campo.get("valor"))
        if texto is None:
            continue
        nombre = str(campo.get("nombre") or campo.get("id"))
        base = llave_de(nombre)
        llave, numero = base, 1
        while llave in valor:
            numero += 1
            llave = f"{base}_{numero}"
        if llave != base:
            contexto.advertir(f"«{nombre}» se agregó como «{llave}» porque «{base}» ya existe en el cuerpo.")
        valor[llave] = texto
        agregados.append({"llave": llave, "campo": str(campo.get("id")), "nombre": nombre})
    return agregados


def armar_cuerpo(estructura: dict[str, Any], documento: dict[str, Any], *, tipo: dict[str, Any], campos: list[dict[str, Any]],
                 sistema: dict[str, Any], agregar_sin_asignar: bool = False) -> dict[str, Any]:
    """``{"valor": dict, "faltantes": [ruta], "vacios": [ruta], "advertencias": [texto], "agregados": [...]}``.
    ``campos``: los de ``campos_disponibles``. ``agregar_sin_asignar`` (Aviso de siniestro): los datos del documento con
    valor que no usa ninguna propiedad se agregan al final de la raíz; ``agregados``: ``[{llave, campo, nombre}]``."""
    modelo = Estructura.model_validate(estructura)
    contexto = _Contexto(documento, tipo, campos, sistema)
    valor = {nodo.nombre: _evaluar(nodo, contexto, None, nodo.nombre) for nodo in modelo.propiedades}
    agregados = _agregar_sin_asignar(valor, contexto) if agregar_sin_asignar else []
    return {"valor": valor, "faltantes": contexto.faltantes, "vacios": contexto.vacios, "advertencias": contexto.advertencias, "agregados": agregados}


def datos_sistema(documento: dict[str, Any], tipo: dict[str, Any]) -> dict[str, Any]:
    """Valores de los "datos del sistema" para un documento (los mismos que usa el envío)."""
    from .savedata import _aseguradora, _requiere_confirmar_reenvio, borrado_en_savedata, documento_id

    return {
        "fecha_envio": _ahora(),
        "id_documento": documento_id(documento),
        "aseguradora": _aseguradora(documento, bool(tipo.get("contable"))),
        "tipo_codigo": tipo.get("codigo"),
        "tipo_nombre": tipo.get("nombre"),
        "archivo": documento.get("filename"),
        "actualizacion": _requiere_confirmar_reenvio(documento) is not None and not borrado_en_savedata(documento),
    }


# --- Almacén ------------------------------------------------------------------------------------------------

class CuerpoRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    conector_id: str | None = Field(default=None, max_length=40)
    raiz_xml: str = Field(default="Documento", max_length=60)
    estructura: Estructura
    nota: str | None = Field(default=None, max_length=300)

    @field_validator("raiz_xml")
    @classmethod
    def _raiz(cls, valor: str) -> str:
        texto = valor.strip() or "Documento"
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,59}", texto):
            raise ValueError("La etiqueta raíz del XML admite letras, números, _ . - y no puede empezar con número.")
        return texto


class CuerpoInvalido(ValueError):
    def __init__(self, mensaje: str, status_code: int = 409, code: str = "cuerpo_invalido") -> None:
        super().__init__(mensaje)
        self.status_code = status_code
        self.code = code


def vacio() -> dict[str, Any]:
    return {"conector_id": None, "raiz_xml": "Documento", "version_activa": None, "versiones": []}


class AlmacenCuerpos:
    def __init__(self, repo: Any, conector_existe: Callable[[str], bool] = lambda _id: True) -> None:
        self.repo = repo
        self.conector_existe = conector_existe
        self._lock = threading.RLock()

    def _crudo(self, cuenta: str, tipo_id: str, siniestro: str) -> dict[str, Any] | None:
        from .repos.cuerpos import FaltaMigracionCuerpos

        try:
            return self.repo.leer(cuenta, tipo_id, siniestro) if siniestro else self.repo.leer(cuenta, tipo_id)
        except FaltaMigracionCuerpos as error:
            raise CuerpoInvalido(str(error), 503, "falta_migracion") from error

    def _escribir(self, cuenta: str, tipo_id: str, datos: dict[str, Any], siniestro: str) -> None:
        if siniestro:
            self.repo.escribir(cuenta, tipo_id, datos, siniestro)
        else:
            self.repo.escribir(cuenta, tipo_id, datos)

    def propio(self, cuenta: str, tipo_id: str, siniestro: str) -> bool:
        """Aviso de siniestro: si el tipo de siniestro ya tiene su propia configuración (conector o estructura)."""
        return self._crudo(cuenta, tipo_id, siniestro) is not None

    def _leer(self, cuenta: str, tipo_id: str, siniestro: str = "") -> dict[str, Any]:
        return self._crudo(cuenta, tipo_id, siniestro) or vacio()

    def obtener(self, cuenta: str, tipo_id: str, siniestro: str = "") -> dict[str, Any]:
        """Configuración con la estructura activa (``estructura``) y la lista de versiones (sin sus árboles). ``siniestro``:
        la del tipo de siniestro en el Aviso de siniestro (vacío = la del tipo de documento)."""
        datos = self._leer(cuenta, tipo_id, siniestro)
        activa = next((version for version in datos["versiones"] if version["numero"] == datos.get("version_activa")), None)
        return {"conector_id": datos.get("conector_id"), "raiz_xml": datos.get("raiz_xml") or "Documento", "version_activa": datos.get("version_activa"),
                "estructura": (activa or {}).get("estructura") or {"propiedades": []},
                "versiones": [{"numero": version["numero"], "nota": version.get("nota"), "creado": version.get("creado")} for version in datos["versiones"]]}

    def version(self, cuenta: str, tipo_id: str, numero: int, siniestro: str = "") -> dict[str, Any]:
        datos = self._leer(cuenta, tipo_id, siniestro)
        elegida = next((version for version in datos["versiones"] if version["numero"] == numero), None)
        if elegida is None:
            raise CuerpoInvalido(f"No existe la versión v{numero}.", 404, "version_no_existe")
        return elegida

    def guardar(self, cuenta: str, tipo_id: str, solicitud: CuerpoRequest, siniestro: str = "") -> dict[str, Any]:
        """Guarda conector y raíz; si la estructura cambió (o no había), crea la versión siguiente y la deja activa."""
        from .repos.cuerpos import FaltaMigracionCuerpos

        if solicitud.conector_id and not self.conector_existe(solicitud.conector_id):
            raise CuerpoInvalido("El conector elegido ya no existe.", 422, "conector_no_existe")
        estructura = normalizar(solicitud.estructura)
        with self._lock:
            datos = self._leer(cuenta, tipo_id, siniestro)
            activa = next((version for version in datos["versiones"] if version["numero"] == datos.get("version_activa")), None)
            nueva = None
            if activa is None or json.dumps(activa["estructura"], sort_keys=True) != json.dumps(estructura, sort_keys=True):
                if len(datos["versiones"]) >= MAX_VERSIONES:
                    raise CuerpoInvalido(f"Se permiten hasta {MAX_VERSIONES} versiones por tipo.")
                numero = max((version["numero"] for version in datos["versiones"]), default=0) + 1
                nueva = {"numero": numero, "estructura": estructura, "nota": (solicitud.nota or "").strip() or None, "creado": _ahora()}
                datos["versiones"].append(nueva)
                datos["version_activa"] = numero
            datos["conector_id"] = solicitud.conector_id
            datos["raiz_xml"] = solicitud.raiz_xml
            try:
                self._escribir(cuenta, tipo_id, datos, siniestro)
            except KeyError as error:
                raise CuerpoInvalido("El conector elegido ya no existe.", 422, "conector_no_existe") from error
            except FaltaMigracionCuerpos as error:
                raise CuerpoInvalido(str(error), 503, "falta_migracion") from error
        return {**self.obtener(cuenta, tipo_id, siniestro), "version_nueva": nueva["numero"] if nueva else None}

    def activar(self, cuenta: str, tipo_id: str, numero: int, siniestro: str = "") -> dict[str, Any]:
        with self._lock:
            datos = self._leer(cuenta, tipo_id, siniestro)
            if not any(version["numero"] == numero for version in datos["versiones"]):
                raise CuerpoInvalido(f"No existe la versión v{numero}.", 404, "version_no_existe")
            datos["version_activa"] = numero
            self._escribir(cuenta, tipo_id, datos, siniestro)
        return self.obtener(cuenta, tipo_id, siniestro)

    def usos(self, conector_id: str) -> list[tuple[str, str]]:
        from .repos.cuerpos import FaltaMigracionCuerpos

        try:
            return self.repo.usos(conector_id)
        except FaltaMigracionCuerpos:
            return []
