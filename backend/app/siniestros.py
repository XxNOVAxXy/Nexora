"""Catálogo de tipos de siniestro del «Aviso de siniestro» (decisión de Mike: la estructura es por TIPO DE SINIESTRO, no
por aseguradora).

Cada tipo del catálogo (Colisión, Sin clasificar…) tiene nombre, palabras clave que lo detectan en el asunto o el cuerpo
del correo, activo/inactivo y su plantilla (los campos que se llenan), versionada v1, v2… como las demás estructuras.

Flujo de un aviso:
1. ``detectar``: la palabra clave más larga de un tipo ACTIVO en el asunto y, si no, en el cuerpo. Sin coincidencia:
   «Sin clasificar».
2. Con plantilla: Gemini recibe el TEXTO del cuerpo y los campos de la plantilla y los llena por significado (las
   aseguradoras usan etiquetas distintas para el mismo dato). Nada fuera de la plantilla; lo que no encuentre, vacío.
3. Sin plantilla: la IA lee las etiquetas del correo y se guardan como v1 editable de ESE tipo de siniestro.

El catálogo se guarda con ``repos/siniestros.py`` (json o tablas de la migración 0010). Se siembra por cuenta la primera
vez que se lee; si el tipo «Aviso de siniestro» ya tenía la v1 del primer correo (antes del catálogo), queda como v1 de
«Colisión».
"""

from __future__ import annotations

import logging
import re
import threading
import unicodedata
from datetime import datetime, timezone
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field, field_validator

logger = logging.getLogger("nexora.siniestros")

CODIGO_PLANTILLA = "AS"
CLAVE_SIN_CLASIFICAR = "sin-sin-clasificar"
MAX_TIPOS = 40
MAX_PALABRAS = 30
MAX_CAMPOS = 30
INICIALES: tuple[dict[str, Any], ...] = (
    {"clave": "sin-colision", "nombre": "Colisión", "palabras_clave": ["colisión", "choque", "colisión y vuelco", "accidente vial"], "sistema": False, "orden": 1},
    {"clave": CLAVE_SIN_CLASIFICAR, "nombre": "Sin clasificar", "palabras_clave": [], "sistema": True, "orden": 999},
)


class SiniestroInvalido(ValueError):
    """Datos del catálogo que no se pueden guardar (nombre repetido, tipo inexistente, etc.)."""


def _ahora() -> str:
    return datetime.now(timezone.utc).isoformat()


def comparable(texto: str) -> str:
    sin_acentos = "".join(letra for letra in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(letra))
    return re.sub(r"\s+", " ", re.sub(r"[^0-9a-z]+", " ", sin_acentos.lower())).strip()


def _contiene(texto_normal: str, palabra: str) -> bool:
    buscada = comparable(palabra)
    return bool(buscada) and f" {buscada} " in f" {texto_normal} "


def _clave_de(nombre: str, usadas: set[str]) -> str:
    base = "sin-" + (comparable(nombre).replace(" ", "-")[:30] or "tipo")
    clave, indice = base, 2
    while clave in usadas:
        clave, indice = f"{base}-{indice}", indice + 1
    return clave


def usa_catalogo(tipo: dict[str, Any] | None) -> bool:
    """El tipo de documento que llena sus datos con el catálogo de tipos de siniestro (el de la plantilla «Aviso de siniestro»)."""
    return bool(tipo) and not (tipo or {}).get("contable") and ((tipo or {}).get("plantilla") or {}).get("codigo") == CODIGO_PLANTILLA


def campos_activos(entrada: dict[str, Any], version: int | None = None) -> tuple[list[dict[str, Any]], int | None]:
    """(campos, número) de la versión pedida o la activa de la plantilla; ([], None) si no tiene plantilla."""
    versiones = entrada.get("versiones") or []
    numero = version or entrada.get("version_activa")
    elegida = next((item for item in versiones if item["numero"] == numero), None) if numero else None
    if elegida is None and version:
        elegida = next((item for item in versiones if item["numero"] == entrada.get("version_activa")), None)
    if elegida is None:
        return [], None
    return [dict(campo) for campo in elegida["campos"]], int(elegida["numero"])


def publico(entrada: dict[str, Any]) -> dict[str, Any]:
    campos, numero = campos_activos(entrada)
    return {"id": entrada["clave"], "nombre": entrada["nombre"], "palabras_clave": list(entrada.get("palabras_clave") or []),
            "activo": bool(entrada.get("activo", True)), "sistema": bool(entrada.get("sistema")), "orden": int(entrada.get("orden") or 0),
            "version_activa": numero, "campos": campos,
            "versiones": [{"numero": item["numero"], "origen": item.get("origen") or "manual", "nota": item.get("nota"), "creado": item.get("creado"),
                           "campos": [dict(campo) for campo in item["campos"]]} for item in entrada.get("versiones") or []]}


def _campos_limpios(nombres: list[str], origen: str) -> list[dict[str, Any]]:
    campos: list[dict[str, Any]] = []
    vistas: set[str] = set()
    for nombre in nombres:
        limpio = re.sub(r"\s+", " ", str(nombre or "")).strip().rstrip(":").strip()[:60]
        clave = comparable(limpio)
        if not clave or clave in vistas or len(campos) >= MAX_CAMPOS:
            continue
        vistas.add(clave)
        base = "sc-" + clave.replace(" ", "-")[:40]
        campo_id, indice = base, 2
        while any(campo["id"] == campo_id for campo in campos):
            campo_id, indice = f"{base}-{indice}", indice + 1
        campos.append({"id": campo_id, "nombre": limpio, "alcance": "documento", "origen": origen})
    return campos


class TipoSiniestroRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    nombre: str = Field(min_length=1, max_length=80)
    palabras_clave: list[str] = Field(default_factory=list, max_length=MAX_PALABRAS)
    activo: bool = True

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, valor: str) -> str:
        limpio = re.sub(r"\s+", " ", valor).strip()
        if not comparable(limpio):
            raise ValueError("Escribe el nombre del tipo de siniestro.")
        return limpio

    @field_validator("palabras_clave")
    @classmethod
    def _palabras(cls, valor: list[str]) -> list[str]:
        vistas: set[str] = set()
        limpias: list[str] = []
        for palabra in valor:
            texto = re.sub(r"\s+", " ", str(palabra or "")).strip()[:60]
            if comparable(texto) and comparable(texto) not in vistas:
                vistas.add(comparable(texto))
                limpias.append(texto)
        return limpias


class PlantillaSiniestroRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    campos: list[str] = Field(min_length=1, max_length=MAX_CAMPOS)
    nota: str | None = Field(default=None, max_length=300)


class CatalogoSiniestros:
    def __init__(self, repo: Any, tipos: Any = None) -> None:
        self.repo = repo
        self.tipos = tipos
        self._lock = threading.RLock()

    # --- Lectura y sembrado -------------------------------------------------------------------------------------

    def _v1_heredada(self, email: str) -> list[dict[str, Any]]:
        """Los campos de la v1 que el primer aviso creó en el tipo «Aviso de siniestro» (antes del catálogo)."""
        if self.tipos is None:
            return []
        try:
            tipo = next((item for item in self.tipos.leer(email) if usa_catalogo(item)), None)
        except Exception:
            logger.exception("No se pudo leer el tipo Aviso de siniestro para el catálogo")
            return []
        if tipo is None:
            return []
        for estructura in tipo.get("estructuras") or []:
            versiones = estructura.get("versiones") or []
            if versiones:
                return [dict(campo) for campo in versiones[0]["campos"]]
        return [dict(campo) for campo in tipo.get("campos") or []]

    def leer(self, email: str) -> list[dict[str, Any]]:
        with self._lock:
            entradas = self.repo.leer(email)
            if entradas:
                return entradas
            heredada = self._v1_heredada(email)
            for inicial in INICIALES:
                entrada = {**inicial, "palabras_clave": list(inicial["palabras_clave"]), "activo": True, "version_activa": None, "versiones": []}
                if inicial["clave"] == "sin-colision" and heredada:
                    entrada["versiones"] = [{"numero": 1, "campos": heredada, "origen": "ia", "creado": _ahora(),
                                             "nota": "Estructura v1 del primer aviso de siniestro (antes del catálogo), vinculada a Colisión."}]
                    entrada["version_activa"] = 1
                self.repo.escribir(email, entrada)
            logger.info("Catálogo de tipos de siniestro creado (v1 heredada=%s campos=%d)", bool(heredada), len(heredada))
            return self.repo.leer(email)

    def listar(self, email: str) -> list[dict[str, Any]]:
        return [publico(entrada) for entrada in self.leer(email)]

    def plantilla_de(self, email: str, clave: str) -> tuple[dict[str, Any], list[dict[str, Any]], int | None]:
        """(entrada, campos de su plantilla activa, número de versión) de un tipo de siniestro. KeyError si no existe."""
        entrada = self.obtener(email, clave)
        campos, numero = campos_activos(entrada)
        return entrada, campos, numero

    def campos_plantillas(self, email: str) -> list[dict[str, Any]]:
        """Los campos de la plantilla activa de cada tipo de siniestro, sin repetir id (un campo con el mismo nombre en
        dos tipos ya comparte id). Es lo que la estructura del cuerpo del «Aviso de siniestro» puede asignar."""
        campos: dict[str, dict[str, Any]] = {}
        for entrada in self.leer(email):
            for campo in campos_activos(entrada)[0]:
                campos.setdefault(str(campo["id"]), campo)
        return list(campos.values())

    def obtener(self, email: str, clave: str) -> dict[str, Any]:
        entrada = next((item for item in self.leer(email) if item["clave"] == clave), None)
        if entrada is None:
            raise KeyError(clave)
        return entrada

    # --- Edición (solo administradores: la ruta lo exige) --------------------------------------------------------

    def guardar(self, email: str, datos: TipoSiniestroRequest, clave: str | None = None) -> dict[str, Any]:
        with self._lock:
            entradas = self.leer(email)
            if any(comparable(item["nombre"]) == comparable(datos.nombre) and item["clave"] != clave for item in entradas):
                raise SiniestroInvalido("Ya hay un tipo de siniestro con ese nombre.")
            if clave is None:
                if len(entradas) >= MAX_TIPOS:
                    raise SiniestroInvalido(f"El catálogo admite hasta {MAX_TIPOS} tipos de siniestro.")
                entrada = {"clave": _clave_de(datos.nombre, {item["clave"] for item in entradas}), "sistema": False, "version_activa": None, "versiones": [],
                           "orden": max((int(item.get("orden") or 0) for item in entradas if not item.get("sistema")), default=0) + 1}
            else:
                entrada = next((item for item in entradas if item["clave"] == clave), None)
                if entrada is None:
                    raise KeyError(clave)
            if entrada.get("sistema") and not datos.activo:
                raise SiniestroInvalido("«Sin clasificar» recibe los avisos sin tipo: no se puede desactivar.")
            entrada = {**entrada, "nombre": datos.nombre, "palabras_clave": [] if entrada.get("sistema") else datos.palabras_clave,
                       "activo": True if entrada.get("sistema") else datos.activo}
            try:
                self.repo.escribir(email, entrada)
            except ValueError as error:
                raise SiniestroInvalido(str(error)) from error
            return publico(self.obtener(email, entrada["clave"]))

    def nueva_version(self, email: str, clave: str, nombres: list[str], *, nota: str | None = None, origen: str = "manual") -> dict[str, Any]:
        """Guarda la plantilla como la versión siguiente (v1, v2…) y la deja activa. Las anteriores no cambian."""
        with self._lock:
            entrada = self.obtener(email, clave)
            campos = _campos_limpios(nombres, origen)
            if not campos:
                raise SiniestroInvalido("La plantilla necesita al menos un campo.")
            actuales, _ = campos_activos(entrada)
            if [campo["nombre"] for campo in actuales] == [campo["nombre"] for campo in campos]:
                return publico(entrada)
            # Los campos que ya existían conservan su id (el envío y el mapeo los siguen encontrando).
            ids = {comparable(campo["nombre"]): campo for campo in actuales}
            campos = [{**campo, "id": ids[comparable(campo["nombre"])]["id"], "origen": ids[comparable(campo["nombre"])].get("origen", origen)}
                      if comparable(campo["nombre"]) in ids else campo for campo in campos]
            numero = max((item["numero"] for item in entrada.get("versiones") or []), default=0) + 1
            version = {"numero": numero, "campos": campos, "origen": origen, "creado": _ahora(), "nota": (nota or None) and nota[:300]}
            self.repo.escribir(email, {**entrada, "version_activa": numero, "versiones": [*(entrada.get("versiones") or []), version]})
            return publico(self.obtener(email, clave))

    def agregar_campos(self, email: str, clave: str, nombres: list[str], *, origen: str, nota: str) -> dict[str, Any]:
        """Agrega a la plantilla activa del tipo de siniestro los campos REALMENTE nuevos (por nombre comparable) como la
        versión siguiente. Sin ninguno nuevo no crea versión. Lo usan la captura manual («+ Campo» y guardar) y la IA (datos
        con valor fuera de la plantilla); no exige administrador: lo decide el backend.

        Devuelve ``{"nuevos": [campo con su id sc-…], "version": número activo, "omitidos": [nombre]}`` (``omitidos``: los
        que no caben en la plantilla, que admite hasta MAX_CAMPOS)."""
        with self._lock:
            entrada = self.obtener(email, clave)
            actuales, numero = campos_activos(entrada)
            vistos = {comparable(campo["nombre"]) for campo in actuales}
            agregar: list[str] = []
            omitidos: list[str] = []
            for nombre in nombres:
                limpio = re.sub(r"\s+", " ", str(nombre or "")).strip().rstrip(":").strip()[:60]
                clave_nombre = comparable(limpio)
                if not clave_nombre or clave_nombre in vistos:
                    continue
                vistos.add(clave_nombre)
                if len(actuales) + len(agregar) >= MAX_CAMPOS:
                    omitidos.append(limpio)
                    continue
                agregar.append(limpio)
            if not agregar:
                return {"nuevos": [], "version": numero, "omitidos": omitidos}
            publicado = self.nueva_version(email, clave, [*(campo["nombre"] for campo in actuales), *agregar], nota=nota, origen=origen)
            nuevos_nombres = {comparable(nombre) for nombre in agregar}
            nuevos = [dict(campo) for campo in publicado["campos"] if comparable(campo["nombre"]) in nuevos_nombres]
            logger.info("Plantilla de tipo de siniestro %s: v%s con %d campo(s) nuevo(s) (origen=%s)", clave, publicado["version_activa"], len(nuevos), origen)
            return {"nuevos": nuevos, "version": publicado["version_activa"], "omitidos": omitidos}

    def activar_version(self, email: str, clave: str, numero: int) -> dict[str, Any]:
        with self._lock:
            entrada = self.obtener(email, clave)
            if not any(item["numero"] == numero for item in entrada.get("versiones") or []):
                raise KeyError(f"v{numero}")
            self.repo.escribir(email, {**entrada, "version_activa": numero})
            return publico(self.obtener(email, clave))

    # --- Detección y plantilla en la extracción ------------------------------------------------------------------

    def detectar(self, email: str, *, asunto: str, cuerpo: str) -> dict[str, Any]:
        """El tipo de siniestro del aviso: palabras clave (activas) en el asunto y luego en el cuerpo; si no, «Sin clasificar»."""
        entradas = self.leer(email)
        for donde, texto in (("asunto", asunto), ("cuerpo", cuerpo)):
            normal = comparable(texto or "")
            mejor: tuple[int, dict[str, Any], str] | None = None
            for entrada in entradas:
                if not entrada.get("activo", True) or entrada.get("sistema"):
                    continue
                for palabra in entrada.get("palabras_clave") or []:
                    if _contiene(normal, palabra) and (mejor is None or len(comparable(palabra)) > mejor[0]):
                        mejor = (len(comparable(palabra)), entrada, palabra)
            if mejor is not None:
                return {"entrada": mejor[1], "metodo": "palabras", "regla": f"{mejor[2]} ({donde})"}
        sin_clasificar = next((item for item in entradas if item.get("sistema")), None) or self.obtener(email, CLAVE_SIN_CLASIFICAR)
        return {"entrada": sin_clasificar, "metodo": "sin_coincidencia", "regla": None}

    def crear_v1(self, email: str, clave: str, nombres: list[str]) -> dict[str, Any]:
        """v1 de un tipo de siniestro sin plantilla, con las etiquetas que la IA leyó en el correo. Si otro correo ya la
        creó, se deja la que hay."""
        with self._lock:
            entrada = self.obtener(email, clave)
            if campos_activos(entrada)[1] is not None or not _campos_limpios(nombres, "ia"):
                return entrada
            self.nueva_version(email, clave, nombres, origen="ia", nota="Creada por la IA con las etiquetas del primer aviso de este tipo de siniestro.")
            logger.info("Plantilla v1 creada por la IA tipo_siniestro=%s", clave)
            return self.obtener(email, clave)


def detectar_plantilla(catalogo: CatalogoSiniestros, email: str, *, asunto: str, cuerpo: str, version: int | None = None
                       ) -> tuple[dict[str, Any], list[dict[str, Any]], int | None]:
    """Sin IA (extracción por reglas): el tipo de siniestro por palabras clave y los campos de su plantilla.
    Devuelve (siniestro para ``tipo_documento.siniestro``, campos, versión). Sin coincidencia: «Sin clasificar»."""
    encontrado = catalogo.detectar(email, asunto=asunto, cuerpo=cuerpo)
    entrada = encontrado["entrada"]
    campos, numero = campos_activos(entrada, version)
    siniestro = {"id": entrada["clave"], "nombre": entrada["nombre"], "metodo": encontrado["metodo"], "regla": encontrado["regla"], "version": numero}
    return siniestro, campos, numero


def nuevos_de_la_ia(resultado: dict[str, Any], campos: list[dict[str, Any]], asignados: list[str]) -> list[dict[str, str]]:
    """Datos que la IA leyó en el aviso, CON valor, que no están en la plantilla: ni por nombre (comparable) ni porque su
    valor ya llenó un campo de la plantilla (la IA busca por significado: «No. Siniestro» puede ser «Número de reporte»).
    Solo datos únicos del documento (no columnas de una tabla). Sin repetir nombre."""
    nombres = {comparable(campo["nombre"]) for campo in campos}
    valores = {comparable(valor) for valor in asignados if comparable(valor)}
    nuevos: list[dict[str, str]] = []
    for item in resultado.get("sugerencias_campos") or []:
        nombre = re.sub(r"\s+", " ", str(item.get("nombre") or "")).strip().rstrip(":").strip()
        valor = str(item.get("valor_documento") or "").strip()
        if not comparable(nombre) or not valor or item.get("valores") or comparable(nombre) in nombres or comparable(valor) in valores:
            continue
        nombres.add(comparable(nombre))
        nuevos.append({"nombre": nombre, "valor": valor})
    return nuevos


def texto_agregados(siniestro: str, agregado: dict[str, Any], mapeo: dict[str, Any] | None) -> str:
    """Aviso legible de los campos que se agregaron a la configuración del tipo de siniestro."""
    nombres = ", ".join(campo["nombre"] for campo in agregado["nuevos"])
    texto = f"Campos nuevos agregados a la plantilla de {siniestro} (v{agregado['version']})"
    if mapeo and mapeo.get("version"):
        texto += f" y a su estructura del cuerpo (v{mapeo['version']})"
    return f"{texto}: {nombres}."


def extraer_aviso(catalogo: CatalogoSiniestros, email: str, tipo: dict[str, Any], deteccion: dict[str, Any], *, asunto: str, cuerpo: str,
                  extraer: Callable[[list[str], dict[str, Any]], dict[str, Any]], version: int | None = None,
                  mapear: Callable[[str, str, list[dict[str, Any]]], dict[str, Any]] | None = None
                  ) -> tuple[dict[str, Any], list[dict[str, Any]], int | None, dict[str, Any]]:
    """Extracción de un aviso de siniestro con el catálogo: detecta el tipo de siniestro, llena su plantilla por
    significado o, si no tiene, crea su v1 con las etiquetas del correo. ``extraer(nombres_campos, tipo_para_gemini)``
    llama a Gemini. Devuelve (detección con el tipo de siniestro, campos de la plantilla, versión, resultado).

    Los datos con valor que la IA encuentra fuera de la plantilla se agregan a ella (versión nueva, solo si hay alguno
    realmente nuevo) y, con ``mapear(email, clave, campos)``, a la estructura del cuerpo de ese tipo de siniestro: el
    documento se llena y se envía ya con ellos. Al reprocesar con una versión pedida (``version``) no se cambia nada."""
    from .gemini import clave_campo

    encontrado = catalogo.detectar(email, asunto=asunto, cuerpo=cuerpo)
    entrada = encontrado["entrada"]
    campos, numero = campos_activos(entrada, version)
    base = {"codigo": tipo["codigo"], "nombre": f"{tipo['nombre']} - {entrada['nombre']}", "seccion": None, "solo_texto": True}
    agregado: dict[str, Any] | None = None
    if campos:
        resultado = extraer([campo["nombre"] for campo in campos], {**base, "por_significado": True})
        por_clave = {clave_campo(str(item.get("nombre") or "")): item for item in resultado.get("resultados_campos") or []}
        valores: dict[str, str] = {}
        for campo in campos:
            valor = str((por_clave.get(clave_campo(campo["nombre"])) or {}).get("valor_documento") or "").strip()
            if valor:
                valores[clave_campo(campo["nombre"])] = valor
        nuevos = nuevos_de_la_ia(resultado, campos, list(valores.values())) if version is None else []
        if nuevos:
            agregado = catalogo.agregar_campos(email, entrada["clave"], [dato["nombre"] for dato in nuevos], origen="ia",
                                               nota=f"Agregados por la IA desde un aviso: {', '.join(dato['nombre'] for dato in nuevos)}.")
            if agregado["nuevos"]:
                entrada = catalogo.obtener(email, entrada["clave"])
                campos, numero = campos_activos(entrada)
                valores.update({clave_campo(dato["nombre"]): dato["valor"] for dato in nuevos})
            else:
                agregado = None
    else:
        resultado = extraer([], {**base, "descubrir": True})
        datos = list(resultado.get("datos_descubiertos") or [])
        entrada = catalogo.crear_v1(email, entrada["clave"], [dato["nombre"] for dato in datos])
        campos, numero = campos_activos(entrada)
        valores = {clave_campo(dato["nombre"]): dato["valor"] for dato in datos if dato.get("valor")}
        con_valor = [campo for campo in campos if valores.get(clave_campo(campo["nombre"]))]
        if con_valor and version is None:
            # v1 recién creada: sus campos con valor también son nuevos para la estructura del cuerpo.
            agregado = {"nuevos": con_valor, "version": numero, "omitidos": []}
    # Solo los campos de la plantilla (con los recién agregados): lo demás que mande la IA no se toma.
    resultados = []
    for campo in campos:
        valor = valores.get(clave_campo(campo["nombre"]), "")
        resultados.append({"nombre": campo["nombre"], "clave": clave_campo(campo["nombre"]), "encontrado": bool(valor), "valores": [],
                           **({"valor_documento": valor} if valor else {})})
    resultado = {**resultado, "resultados_campos": resultados, "sugerencias_campos": []}
    avisos = list(resultado.get("warnings") or [])
    if agregado is not None:
        mapeo = None
        if mapear is not None:
            try:
                mapeo = mapear(email, entrada["clave"], agregado["nuevos"])
            except Exception:
                logger.exception("No se pudieron agregar los campos nuevos a la estructura del tipo de siniestro %s", entrada["clave"])
                mapeo = {"version": None, "advertencias": ["No se pudieron agregar los campos nuevos a la estructura del cuerpo: revísala en Tipos de documento."]}
        avisos.append(texto_agregados(entrada["nombre"], agregado, mapeo))
        avisos += list((mapeo or {}).get("advertencias") or [])
        if agregado.get("omitidos"):
            avisos.append(f"No caben en la plantilla (máximo {MAX_CAMPOS} campos): {', '.join(agregado['omitidos'])}.")
        resultado["configuracion_aviso"] = {"siniestro": {"id": entrada["clave"], "nombre": entrada["nombre"]}, "campos": [campo["nombre"] for campo in agregado["nuevos"]],
                                            "plantilla_version": agregado["version"], "estructura_version": (mapeo or {}).get("version"),
                                            "advertencias": list((mapeo or {}).get("advertencias") or [])}
    resultado = {**resultado, "warnings": avisos, "encontrados": sum(1 for item in resultado["resultados_campos"] if item["encontrado"]), "total_campos": len(campos)}
    siniestro = {"id": entrada["clave"], "nombre": entrada["nombre"], "metodo": encontrado["metodo"], "regla": encontrado["regla"], "version": numero}
    nueva = {**deteccion, "siniestro": siniestro, "version_campos": numero}
    if not campos:
        nueva.update(requiere_revision=True, motivo=f"El tipo de siniestro «{entrada['nombre']}» no tiene plantilla: no se encontraron etiquetas en el correo.")
    elif nueva.get("motivo") and "no tiene campos configurados" in str(nueva.get("motivo")):
        nueva.update(requiere_revision=False, motivo=None)
    logger.info("Aviso de siniestro tipo_siniestro=%s metodo=%s version=%s llenos=%s/%s agregados=%d", entrada["clave"], encontrado["metodo"], numero,
                resultado["encontrados"], len(campos), len((agregado or {}).get("nuevos") or []))
    return nueva, campos, numero, resultado
