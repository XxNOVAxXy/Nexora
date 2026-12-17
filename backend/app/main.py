from __future__ import annotations

import contextlib
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import logging
import re
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import OperationalError, ProgrammingError

from .adjuntos import content_disposition
from .marca import NOMBRE_PRODUCTO
from .acceso import ConfigAcceso, ServicioAcceso
from .acceso_http import MiddlewareAcceso, crear_rutas as crear_rutas_acceso
from .contexto_usuario import es_admin, usuario_actual
from .originales import AlmacenOriginales
from .recepcion import MOTIVOS_BANDEJA, ServicioRecepcion
from .almacenamiento import crear_repositorios, salud_db
from .cuenta_correo import ClienteCorreo, CuentaCorreoRequest, misma_cuenta, motivo as motivo_error_correo
from .imap import ClienteImap, DatosCuentaImap, ImapError, ImapSinConexion
from .tiempos import medir_extraccion
from .seguridad import Cifrador, LlaveCifradoInvalida
from .comparaciones import AlmacenComparaciones
from .flujo import armar_flujo
from .automatico import MAX_INTENTOS, ExtractorAutomatico, IntervaloInvalido, ProgramacionAutomatico, intervalo_desde_entorno, minutos_de
from .plantilla_campos import AlmacenPlantillas, PlantillaRequest, aplicar_plantilla, comparable, deducir_campos, sugerencias_para_configurar
from .config import advertencias_produccion, origenes_cors, settings
from . import cuerpo_html
from .preferencias import AlmacenClasificaciones, ClasificacionRequest, ConfiguracionCuenta, MigracionRequest, RemitentesRequest
from .remitentes import ListaRemitentesInvalida, coincide
from . import filtro_estados
from . import migracion_savedata
from .conectores import AlmacenConectores, ConectorInvalido, ConectorRequest, PruebaRequest, cuerpo_final, probar as probar_conector
from .repos.siniestros import FaltaMigracionSiniestros
from .siniestros import CatalogoSiniestros, PlantillaSiniestroRequest, SiniestroInvalido, TipoSiniestroRequest, extraer_aviso, usa_catalogo
from .siniestros import comparable as comparable_siniestro
from .siniestros import MAX_CAMPOS as MAX_CAMPOS_SINIESTRO
from .siniestros import campos_activos as campos_activos_siniestro
from .cuerpos import DATOS_SISTEMA, AlmacenCuerpos, CuerpoInvalido, CuerpoRequest, Estructura, armar_cuerpo, campos_disponibles, datos_sistema
from .seguridad import CredencialIlegible
from .savedata import Destino, EnvioRequest, NoSePuedeEnviar, ServicioEnvio, eliminar_de_savedata, historial_envios
from .tipos_documento import (
    TIPO_EC_ID,
    UMBRAL_CONFIANZA,
    AlmacenTipos,
    ConflictoTipos,
    EstructuraRequest,
    TipoRequest,
    huella_documento,
    deteccion_manual,
    detectar_tipo,
    direccion,
    para_clasificar,
    tipo_para_extraer,
    campos_version,
    aplicar_estructura_inicial,
)
from .cuerpo_html import es_cuerpo
from .plantilla_campos import CampoPlantilla
from .estado_envio import estado_envio
from .extracciones import migrar_columnas_unicas
from .extracciones import ID_DOCUMENTO_SEGURO, AlmacenExtracciones, ConflictoVersion, EnvioEnCurso, ExtraccionDanada, GuardarExtraccionRequest, RevisionConProblemas, cuenta_id
from .gemini import MAX_IMAGEN_ESTRUCTURA, GeminiRequestError, GeminiSettings, GeminiUnavailableError, configurar_descartados, configurar_eventos, configurar_registro
from .multipart import archivo_multipart
from .gmail import GmailAttachmentError, GmailNotConnectedError, GmailRateLimitError


logger = logging.getLogger("nexora.correo")
logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    for aviso in advertencias_produccion(settings):
        logger.warning("Configuración de producción: %s", aviso)
    # El hilo arranca con el backend; si el proceso está pausado, cada ciclo termina sin consultar nada.
    # 0011: la sucursal predeterminada y SAVEDATA_URL pasan al conector (Configuración → SaveData ya no existe).
    migracion_savedata.migrar(settings.savedata_settings_path, conectores, cuerpos, settings.savedata_url)
    # 0014 (modo db): gemini_settings.json pasa a la tabla ia_proveedores (renglón «gemini» activo) y queda como .migrado.
    gemini.migrar_a_base()
    # La API key de la IA que quedaba en texto plano en gemini_settings.json se cifra (NEXORA_LLAVE_CIFRADO).
    gemini.migrar_llave()
    automatico.iniciar()
    try:
        yield
    finally:
        automatico.detener()


app = FastAPI(title=f"{NOMBRE_PRODUCTO} API", version="0.1.0", lifespan=lifespan)
# Login: exige sesión (y rol) cuando está encendido. Va antes de CORS para que CORS quede por fuera y los 401 lleven
# sus cabeceras.
app.add_middleware(MiddlewareAcceso, servicio=lambda: servicio_acceso, rutas=lambda: app.router.routes)
app.add_middleware(
    CORSMiddleware,
    allow_origins=origenes_cors(settings.entorno, settings.frontend_urls),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # El frontend distingue "falta iniciar sesión" de otros 401 por esta cabecera.
    expose_headers=["X-Nexora-Sesion", "X-Nexora-Vence-En"],
)

gemini = GeminiSettings()
# NEXORA_ALMACEN=json|db (por defecto json): documentos, extracciones, eventos y envíos en archivos o en la base de datos.
repositorios = crear_repositorios(settings.almacen, almacen=AlmacenExtracciones(settings.extracciones_path), documentos_path=settings.documentos_path,
                                  eventos_path=settings.eventos_path, database_url=settings.database_url, llave_cifrado=settings.llave_cifrado,
                                  imap_path=settings.imap_cuentas_path, acceso_path=settings.acceso_path, conectores_path=settings.conectores_path)
almacen = repositorios.extracciones
almacen.envios = repositorios.envios
configuracion = ConfiguracionCuenta(settings.configuracion_path)
clasificaciones = AlmacenClasificaciones(settings.clasificaciones_path)
# Configuración de campos por cuenta; mientras no se guarde, se deduce de las extracciones guardadas.
plantillas = AlmacenPlantillas(settings.plantilla_campos_path, lambda email: deducir_campos(almacen, email))
# Tipos de documento; "Estado de cuenta" usa la configuración de campos de siempre.
tipos = AlmacenTipos(settings.tipos_documento_path, plantillas)


def tipo_del_documento(email: str, documento: dict[str, Any]) -> dict[str, Any] | None:
    """Tipo actual de un documento guardado. Sin ``tipo_documento`` (documentos de antes de los tipos): Estado de cuenta."""
    tipo_documento = documento.get("tipo_documento")
    if not tipo_documento:
        return tipos.obtener(email, TIPO_EC_ID)
    tipo = tipos.obtener(email, tipo_documento.get("tipo_id")) if tipo_documento.get("tipo_id") else None
    if tipo is None or tipo.get("contable"):
        return tipo
    # Los campos de la versión con que se extrajo el documento (v1, v2…), no siempre los de la versión activa.
    try:
        campos, _numero = campos_version(tipo, tipo_documento.get("estructura_id"), tipo_documento.get("version_campos"))
    except KeyError:
        campos, _numero = campos_version(tipo, tipo_documento.get("estructura_id"))
    return {**tipo, "campos": campos}


def campos_del_documento(email: str, documento: dict[str, Any]) -> list[dict[str, Any]]:
    tipo = tipo_del_documento(email, documento)
    if tipo is None:
        return []
    return plantillas.efectiva(email) if tipo.get("contable") else list(tipo.get("campos") or [])


# Registro de cada llamada a la IA (tabla ia_llamadas; en modo json, ia_llamadas.json): sin contenido ni llaves.
configurar_registro(repositorios.ia_llamadas)
# Modelos que respondieron 404 o están retirados: no se intentan en cada documento, tampoco tras reiniciar.
configurar_descartados(repositorios.ia_descartados)
# Configuración de la IA: un renglón por proveedor en la tabla ia_proveedores (modo db); en modo json, gemini_settings.json.
gemini.configurar_almacen(repositorios.ia_proveedores)
# Conectores (tabla conectores; en modo json, conectores.json). SaveData usa la URL de SAVEDATA_URL, leída en cada uso.
conectores = AlmacenConectores(repositorios.conectores, lambda: Cifrador(settings.llave_cifrado), lambda: settings.savedata_url)
# Estructura del cuerpo de cada tipo de documento (mapeo manual) y sus versiones.
cuerpos = AlmacenCuerpos(repositorios.cuerpos, lambda conector_id: conectores.obtener(conector_id) is not None)
# La cuenta de correo de Nexora: una sola, por IMAP (también Gmail). Sin cuenta configurada, todo responde "sin cuenta".
correo = ClienteCorreo(lambda: repositorios.cuenta_correo)
# Originales en disco, diagnóstico, eventos y Bandeja de captura manual.
recepcion = ServicioRecepcion(repositorios.documentos, repositorios.eventos, AlmacenOriginales(settings.originales_path, lambda: Cifrador(settings.llave_cifrado)))
# Llave inválida (401/403) y su corrección quedan en la bitácora de configuración.
configurar_eventos(lambda codigo, mensaje, detalle: recepcion.eventos.registrar(None, etapa="configuracion", codigo=codigo, mensaje=mensaje,
                                                                                origen="automatico", detalle=detalle))
# La URL se lee en cada envío para que las pruebas puedan sustituirla.
def _destino_conector(clave: str, tipo: dict[str, Any] | None, estructura: dict[str, Any] | None = None, raiz_xml: str = "Documento",
                      version: int | None = None) -> Destino:
    """Destino con el conector ``clave``; ``motivo`` dice por qué no se puede enviar (no existe, desactivado, sin URL)."""
    try:
        conector = conectores.obtener(clave)
    except ConectorInvalido as error:
        return Destino(None, "", [], motivo=str(error))
    if conector is None:
        return Destino(None, "", [], motivo="El tipo de documento no tiene un conector que exista: elígelo en Tipos de documento → Envío.")
    nombre = conector.get("nombre") or "El conector"
    if not conector.get("activo", True):
        return Destino(None, "", [], motivo=f"El conector {nombre} está desactivado: no se envía nada.")
    url = conectores.url_efectiva(conector)
    if not url:
        return Destino(None, "", [], motivo=f"El conector {nombre} no tiene URL" + (" (SAVEDATA_URL no esta configurada en el backend)." if conector.get("usa_savedata_url") else "."))
    try:
        headers = conectores.headers_descifrados(conector)
    except (LlaveCifradoInvalida, CredencialIlegible) as error:
        return Destino(None, "", [], motivo=f"No se pueden leer los headers sensibles del conector {nombre}: {error}")
    return Destino(conector, url, headers, estructura, raiz_xml or "Documento", version, None, tipo)


def _destino_por_defecto(tipo: dict[str, Any] | None) -> Destino:
    """Tipo sin conector elegido: el conector «Por defecto»; si no hay, el único activo."""
    try:
        clave, motivo = conectores.para_envio()
    except ConectorInvalido as error:
        return Destino(None, "", [], motivo=str(error))
    if clave is None:
        return Destino(None, "", [], motivo=motivo)
    return _destino_conector(clave, tipo)


def _siniestro_de(documento: dict[str, Any]) -> str:
    """Clave del tipo de siniestro con que se extrajo un aviso ('' si no tiene)."""
    return str((((documento.get("tipo_documento") or {}).get("siniestro")) or {}).get("id") or "")


def _cuerpo_del_documento(email: str, tipo_id: str, tipo: dict[str, Any] | None, documento: dict[str, Any]) -> dict[str, Any]:
    """La configuración del cuerpo con que se manda el documento. Aviso de siniestro: la de su tipo de siniestro; lo que
    ese tipo no tenga (conector o estructura) sale de la compartida del Aviso de siniestro (respaldo). En el Aviso de
    siniestro, ``_origen`` dice de dónde salió cada parte: {"estructura": "propia"|"respaldo", "conector": "propio"|"respaldo"}."""
    compartido = cuerpos.obtener(email, tipo_id)
    clave = _siniestro_de(documento)
    if not usa_catalogo(tipo):
        return compartido
    if not clave or not cuerpos.propio(email, tipo_id, clave):
        return {**compartido, "_origen": {"estructura": "respaldo", "conector": "respaldo"}}
    propio = cuerpos.obtener(email, tipo_id, clave)
    con_estructura = bool(propio.get("version_activa")) and bool((propio.get("estructura") or {}).get("propiedades"))
    elegido = propio if con_estructura else {**propio, **{llave: compartido[llave] for llave in ("estructura", "version_activa", "raiz_xml")}}
    origen = {"estructura": "propia" if con_estructura else "respaldo", "conector": "propio" if propio.get("conector_id") else "respaldo"}
    return {**elegido, "conector_id": propio.get("conector_id") or compartido.get("conector_id"), "_origen": origen}


def _siniestro_del_documento(email: str, documento: dict[str, Any]) -> dict[str, Any] | None:
    """{id, nombre} del tipo de siniestro del aviso (el nombre actual del catálogo, o el guardado si ya no existe)."""
    guardado = ((documento.get("tipo_documento") or {}).get("siniestro")) or {}
    clave = str(guardado.get("id") or "")
    if not clave:
        return None
    try:
        nombre = siniestros.obtener(email, clave)["nombre"]
    except Exception:
        nombre = str(guardado.get("nombre") or clave)
    return {"id": clave, "nombre": nombre}


def _campos_aviso(email: str, documento: dict[str, Any], tipo: dict[str, Any] | None) -> list[dict[str, Any]] | None:
    """Aviso de siniestro: los campos con que se ligan los del documento al enviar. Primero la plantilla de SU tipo de
    siniestro, luego los propios del tipo (de antes del catálogo) y al final los de las demás plantillas: así un campo
    capturado a mano («Número de siniestro») queda ligado por nombre a su id sc-… y la estructura lo encuentra. None si
    el tipo no es el Aviso de siniestro."""
    if not usa_catalogo(tipo):
        return None
    assert tipo is not None
    campos: list[dict[str, Any]] = []
    clave = _siniestro_de(documento)
    if clave:
        try:
            campos += siniestros.plantilla_de(email, clave)[1]
        except Exception:
            logger.warning("Aviso de siniestro: no se pudo leer la plantilla del tipo de siniestro %s", clave)
    campos += list(tipo.get("campos") or [])
    campos = _con_campos_catalogo(email, tipo, campos)
    vistos_id: set[str] = set()
    vistos_nombre: set[str] = set()
    salida = []
    for campo in campos:
        nombre = comparable_siniestro(str(campo.get("nombre") or ""))
        if str(campo["id"]) in vistos_id or nombre in vistos_nombre:
            continue
        vistos_id.add(str(campo["id"]))
        vistos_nombre.add(nombre)
        salida.append({**campo, "alcance": campo.get("alcance") or "documento"})
    return salida


def _usos_de_campos(nodos: list[dict[str, Any]], usados: set[str], ids: set[str]) -> None:
    """Junta los campos que asigna una estructura (``origen.campo``) y los ids de sus nodos, en todo el árbol."""
    for nodo in nodos:
        ids.add(str(nodo.get("id") or ""))
        origen = nodo.get("origen") or {}
        if origen.get("tipo") == "campo" and origen.get("campo"):
            usados.add(str(origen["campo"]))
        _usos_de_campos(list(nodo.get("propiedades") or []), usados, ids)
        _usos_de_campos(list(nodo.get("elementos") or []), usados, ids)


def _mapear_en_estructura(email: str, clave: str, campos: list[dict[str, Any]]) -> dict[str, Any]:
    """Aviso de siniestro: agrega los campos ``[{id, nombre}]`` (recién agregados a la plantilla del tipo de siniestro
    ``clave``) al final del nodo principal de la estructura del cuerpo de ESE tipo de siniestro, como versión nueva.

    - Nodo principal: el único objeto de la raíz si la raíz tiene solo ese; si no, la raíz.
    - No pisa nada: un campo que la estructura ya asigna no se repite; si la llave ya existe se agrega con sufijo
      (_2, _3…) y queda una advertencia.
    - Si el tipo de siniestro aún no tiene estructura propia, parte de la compartida (respaldo) y la guarda como suya,
      con su conector (o ninguno: sigue el del respaldo). Sin ninguna estructura no se crea una (se enviaría solo con
      los campos nuevos): se envía con el formato de siempre y se avisa.

    Devuelve ``{"version": número nuevo o None, "llaves": [{campo, llave}], "advertencias": [texto]}``."""
    import copy

    from .cuerpos import llave_de

    tipo = next((item for item in tipos.leer(email) if usa_catalogo(item)), None)
    if tipo is None:
        return {"version": None, "llaves": [], "advertencias": ["No existe el tipo «Aviso de siniestro»: los campos nuevos no se agregaron a ninguna estructura."]}
    tipo_id = tipo["id"]
    propio = cuerpos.obtener(email, tipo_id, clave) if cuerpos.propio(email, tipo_id, clave) else None
    if propio is not None and propio.get("version_activa") and (propio.get("estructura") or {}).get("propiedades"):
        base = propio
    else:
        base = cuerpos.obtener(email, tipo_id)
        if not (base.get("estructura") or {}).get("propiedades"):
            return {"version": None, "llaves": [], "advertencias": ["El tipo de siniestro no tiene estructura del cuerpo: se envía con el formato de siempre (los campos nuevos van incluidos)."]}
    estructura = copy.deepcopy(base["estructura"])
    usados: set[str] = set()
    ids: set[str] = set()
    _usos_de_campos(estructura["propiedades"], usados, ids)
    raiz = estructura["propiedades"]
    principal = raiz[0]["propiedades"] if len(raiz) == 1 and raiz[0].get("tipo") == "objeto" else raiz
    llaves: list[dict[str, str]] = []
    advertencias: list[str] = []
    for campo in campos:
        campo_id = str(campo["id"])
        if campo_id in usados:
            continue
        usados.add(campo_id)
        existentes = {str(nodo.get("nombre") or "") for nodo in principal}
        llave = inicial = llave_de(str(campo.get("nombre") or campo_id))
        numero = 1
        while llave in existentes:
            numero += 1
            llave = f"{inicial}_{numero}"
        if llave != inicial:
            advertencias.append(f"«{campo.get('nombre')}» se agregó a la estructura como «{llave}» porque «{inicial}» ya existe.")
        nodo_id = base_id = f"auto-{llave}"[:36]
        indice = 2
        while nodo_id in ids:
            nodo_id, indice = f"{base_id}-{indice}", indice + 1
        ids.add(nodo_id)
        principal.append({"id": nodo_id, "nombre": llave, "tipo": "valor", "origen": {"tipo": "campo", "campo": campo_id}, "obligatorio": False})
        llaves.append({"campo": campo_id, "llave": llave})
    if not llaves:
        return {"version": None, "llaves": [], "advertencias": advertencias}
    nota = f"Campos agregados automáticamente: {', '.join(str(campo.get('nombre')) for campo in campos if str(campo['id']) in {item['campo'] for item in llaves})}."[:300]
    try:
        # El conector propio se conserva; sin él, sigue el del respaldo. La raíz XML, la de la estructura de partida.
        solicitud = CuerpoRequest(conector_id=(propio or {}).get("conector_id"), raiz_xml=base.get("raiz_xml") or "Documento", estructura=estructura, nota=nota)
        guardado = cuerpos.guardar(email, tipo_id, solicitud, clave)
    except (ValueError, CuerpoInvalido) as error:
        logger.warning("No se pudo agregar a la estructura del tipo de siniestro %s: %s", clave, error)
        return {"version": None, "llaves": [], "advertencias": [*advertencias, f"No se pudieron agregar a la estructura del cuerpo: {error}"]}
    logger.info("Estructura del tipo de siniestro %s: v%s con %d campo(s) nuevo(s)", clave, guardado.get("version_nueva"), len(llaves))
    return {"version": guardado.get("version_nueva") or guardado.get("version_activa"), "llaves": llaves, "advertencias": advertencias}


def destino_del_documento(email: str, documento: dict[str, Any]) -> Destino:
    """Conector y estructura del tipo del documento. Sin conector elegido: el «Por defecto» con el formato de siempre. Con
    conector pero sin estructura guardada: ese conector con el formato de siempre. Aviso de siniestro: los de su tipo de
    siniestro (con la compartida de respaldo)."""
    tipo = tipo_del_documento(email, documento)
    tipo_id = (tipo or {}).get("id") or TIPO_EC_ID
    try:
        cuerpo = _cuerpo_del_documento(email, tipo_id, tipo, documento)
    except CuerpoInvalido:
        logger.exception("No se pudo leer la estructura del cuerpo de %s", tipo_id)
        cuerpo = None
    clave = (cuerpo or {}).get("conector_id")
    if not clave:
        # Sin conector elegido para el tipo: el «Por defecto» o, si no hay, el único activo.
        return _con_info_aviso(email, documento, tipo, cuerpo, _destino_por_defecto(tipo))
    activa = cuerpo.get("version_activa") if cuerpo else None
    estructura = cuerpo.get("estructura") if activa and (cuerpo.get("estructura") or {}).get("propiedades") else None
    return _con_info_aviso(email, documento, tipo, cuerpo, _destino_conector(clave, tipo, estructura, cuerpo.get("raiz_xml") or "Documento", activa if estructura else None))


def _con_info_aviso(email: str, documento: dict[str, Any], tipo: dict[str, Any] | None, cuerpo: dict[str, Any] | None, destino: Destino) -> Destino:
    """Aviso de siniestro: anota con qué tipo de siniestro se manda y si el conector y la estructura son los suyos o el
    respaldo compartido (la vista previa y el historial lo muestran)."""
    if not usa_catalogo(tipo):
        return destino
    origen = dict((cuerpo or {}).get("_origen") or {"estructura": "respaldo", "conector": "respaldo"})
    if destino.estructura is None:
        origen["estructura"] = "ninguna"
    if not (cuerpo or {}).get("conector_id"):
        origen["conector"] = "por_defecto"
    return replace(destino, info={"siniestro": _siniestro_del_documento(email, documento), "estructura": {**origen, "version": destino.version_cuerpo}})


def _hay_destino() -> bool:
    try:
        return any(conector.get("activo") and conector.get("configurado") for conector in conectores.listar())
    except Exception:
        logger.exception("No se pudieron leer los conectores")
        return False


# Envío: al conector y con la estructura del cuerpo del tipo de cada documento (Fase C3).
envios = ServicioEnvio(almacen, lambda: settings.savedata_url, configurados=lambda email: plantillas.efectiva(email), tipo_de=lambda email, documento: tipo_del_documento(email, documento),
                       registrar_evento=lambda *args, **kwargs: recepcion.evento(*args, **kwargs), destino=lambda email, documento: destino_del_documento(email, documento),
                       hay_destino=lambda: _hay_destino(),
                       destino_por_conector=lambda clave, documento: _destino_conector(clave, None),
                       campos_catalogo=lambda email, tipo: _con_campos_catalogo(email, tipo, []),
                       campos_aviso=lambda email, documento, tipo: _campos_aviso(email, documento, tipo))
# Intervalo del ciclo: el guardado desde la pantalla o, si no hay, NEXORA_INTERVALO_MINUTOS (o 20).
programacion = ProgramacionAutomatico(settings.programacion_path, intervalo_desde_entorno(settings.intervalo_minutos))
# Comparación manual vs IA de cada documento (la del ciclo y la de «Comparar con IA»).
comparaciones = AlmacenComparaciones(settings.comparaciones_path)
# Catálogo de tipos de siniestro (Aviso de siniestro): la plantilla de cada tipo, en json o en las tablas de la 0010.
siniestros = CatalogoSiniestros(repositorios.siniestros, tipos)
automatico = ExtractorAutomatico(settings.automatico_path, correo, gemini, almacen, plantillas=plantillas, envios=envios, tipos=tipos,
                                 recepcion=recepcion, programacion=programacion, comparaciones=comparaciones, siniestros=siniestros)
# Aviso de siniestro con IA en el ciclo: los campos nuevos que encuentre van también a la estructura de su tipo de siniestro.
automatico.mapear_aviso = lambda email, clave, campos: _mapear_en_estructura(email, clave, campos)
# Login (apagado por defecto). Los eventos de acceso van a la bitácora sin cuenta de correo.
servicio_acceso = ServicioAcceso(repositorios.usuarios, repositorios.sesiones, ConfigAcceso(settings.acceso_path / "config.json"),
                                 registrar_evento=lambda *args, **kwargs: recepcion.eventos.registrar(*args, **kwargs),
                                 cifrador=lambda: Cifrador(settings.llave_cifrado), pestanas=repositorios.pestanas)
app.include_router(crear_rutas_acceso(lambda: servicio_acceso, lambda: repositorios.propietarios, lambda: _cuentas_conocidas()))


@app.exception_handler(RequestValidationError)
async def _validacion_sin_secretos(request: Request, error: RequestValidationError) -> JSONResponse:
    """Errores 422 de siempre, pero sin repetir lo enviado donde podría ir una contraseña (correo, login, usuarios, perfil)."""
    from fastapi.encoders import jsonable_encoder

    errores = error.errors()
    if request.url.path.startswith(("/api/correo", "/api/acceso", "/api/usuarios", "/api/perfil")):
        errores = [{clave: valor for clave, valor in item.items() if clave not in {"input", "ctx", "url"}} for item in errores]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errores)})


def _rate_limited(error: GmailRateLimitError) -> HTTPException:
    return HTTPException(status_code=429, detail=str(error), headers={"Retry-After": "60"})


GEMINI_API_KEY_MIN = 10


# Proveedores de IA que se pueden elegir en Configuración de IA: uno solo activo a la vez.
PROVEEDORES_IA = ("gemini", "anthropic", "openai")
NOMBRES_PROVEEDOR_IA = {"gemini": "Gemini", "anthropic": "Anthropic", "openai": "OpenAI"}


class GeminiConfigRequest(BaseModel):
    proveedor: str = Field(default="gemini", max_length=20)
    # Vacía, solo espacios o ausente: se conserva la key guardada (p. ej. al cambiar solo el modelo).
    apiKey: str | None = Field(default=None, max_length=512)
    model: str = Field(min_length=1, max_length=200)
    # Modelos de respaldo, en orden (hasta 2). Ausente: se conservan los guardados.
    respaldos: list[str] | None = Field(default=None, max_length=5)


def _validar_proveedor(proveedor: str) -> str:
    if proveedor not in PROVEEDORES_IA:
        raise HTTPException(status_code=422, detail="Proveedor de IA desconocido: elige Google Gemini, Claude (Anthropic) u OpenAI.")
    return NOMBRES_PROVEEDOR_IA[proveedor]


class GeminiExtractionRequest(BaseModel):
    messageId: str = Field(min_length=1)
    attachmentId: str = Field(min_length=1)
    # True al re-extraer: ignora la cache de Gemini y reemplaza su entrada.
    forzar: bool = False
    # Nombres de las columnas manuales que Gemini debe buscar en el documento.
    campos_solicitados: list[Annotated[str, Field(max_length=200)]] = Field(default_factory=list, max_length=30)
    # Tipos de documento: ``detectar`` detecta el tipo (reglas o IA); ``tipo_id`` lo fija. Sin ninguno, estado de cuenta.
    detectar: bool = False
    tipo_id: str | None = Field(default=None, max_length=64)
    # Parte del correo (clave estable del documento); sin ella se busca por attachmentId en el correo.
    partId: str | None = Field(default=None, max_length=128)


# Diagnósticos con los que "Extraer" no llama a la IA. Un PDF escaneado sí se extrae: la IA lo lee como imagen.
DIAGNOSTICOS_BLOQUEANTES = {"pdf_protegido", "pdf_danado", "formato_no_soportado"}


class FilaParaCampo(BaseModel):
    """Movimiento ya capturado que se envía a "Llenar con IA" para que Gemini lo ubique por su índice."""

    model_config = ConfigDict(extra="ignore")

    fecha: str = Field(default="", max_length=200)
    concepto: str = Field(default="", max_length=2000)
    referencia: str = Field(default="", max_length=500)
    cargo: str = Field(default="", max_length=200)
    abono: str = Field(default="", max_length=200)


class GeminiCampoRequest(BaseModel):
    messageId: str = Field(min_length=1)
    attachmentId: str = Field(min_length=1)
    nombre: str = Field(min_length=1, max_length=200)
    filas: list[FilaParaCampo] = Field(default_factory=list, max_length=5000)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "nexora-api"}


@app.get("/api/correo/estado")
def estado_correo() -> dict[str, Any]:
    """La cuenta de correo configurada (para el menú y la bandeja). No se conecta al servidor."""
    try:
        email = str(correo.profile().get("email") or "")
    except GmailNotConnectedError:
        return {"connected": False, "configurada": False, "provider": "imap", "email": None}
    if email and not _puede_ver(email):
        # La cuenta no está asignada a este operador: para él es como si no hubiera cuenta.
        return {"connected": False, "configurada": True, "provider": "imap", "email": None, "sinAcceso": True}
    return {"connected": True, "configurada": True, "provider": "imap", "email": email, "cuentaId": cuenta_id(email)}


@app.get("/api/gemini/status")
def gemini_status(proveedor: str | None = None) -> dict[str, Any]:
    """Estado del proveedor activo; con ``?proveedor=`` el de ese proveedor (al elegirlo en Configuración de IA)."""
    if proveedor is not None:
        _validar_proveedor(proveedor)
    return gemini.status(proveedor)


@app.post("/api/gemini/config")
def save_gemini_config(payload: GeminiConfigRequest) -> dict[str, Any]:
    nombre = _validar_proveedor(payload.proveedor)
    api_key = (payload.apiKey or "").strip() or None
    model = payload.model.strip()
    if not model:
        raise HTTPException(status_code=422, detail=f"Selecciona un modelo de {nombre}.")
    if api_key is not None and len(api_key) < GEMINI_API_KEY_MIN:
        raise HTTPException(status_code=422, detail=f"La API key de {nombre} es demasiado corta; revisa que este completa.")
    if api_key is None and not gemini.status(payload.proveedor)["configured"]:
        raise HTTPException(status_code=422, detail=f"Escribe una API key de {nombre} para activar la integracion.")
    logger.info("IA configuration saved proveedor=%s model=%s new_key=%s", payload.proveedor, model, api_key is not None)
    try:
        return _guardar_config_ia(lambda: gemini.save(api_key, model, payload.respaldos, proveedor=payload.proveedor))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


def _guardar_config_ia(guardar: Any) -> dict[str, Any]:
    """Guarda la configuración de IA; sin NEXORA_LLAVE_CIFRADO la key no se guarda (422 ``sin_llave``)."""
    try:
        return guardar()
    except GeminiRequestError as error:
        raise HTTPException(status_code=error.status_code, detail={"code": error.code, "message": str(error), "retryable": error.retryable}) from error


class GeminiProbarRequest(BaseModel):
    proveedor: str = Field(default="gemini", max_length=20)
    # Vacía o ausente: se prueba la key guardada.
    apiKey: str | None = Field(default=None, max_length=512)
    model: str = Field(min_length=1, max_length=200)


@app.post("/api/gemini/probar")
def probar_gemini(payload: GeminiProbarRequest) -> dict[str, Any]:
    """Configuración de IA > «Probar conexión»: una llamada mínima al modelo con la key escrita o la guardada.

    No guarda nada. La respuesta nunca incluye la key; un fallo de Gemini responde 200 con ``ok: false`` y el motivo.
    """
    nombre = _validar_proveedor(payload.proveedor)
    api_key = (payload.apiKey or "").strip() or None
    if api_key is not None and len(api_key) < GEMINI_API_KEY_MIN:
        raise HTTPException(status_code=422, detail=f"La API key de {nombre} es demasiado corta; revisa que este completa.")
    try:
        return gemini.probar(api_key, payload.model, proveedor=payload.proveedor)
    except GeminiUnavailableError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/api/gemini/modelos")
def modelos_gemini() -> dict[str, Any]:
    """Configuración de IA > «Modelos disponibles»: la lista real de modelos de la API (con la key guardada) y si el
    modelo configurado y sus alternativas existen. Los que no existen ya no se intentan en cada documento."""
    try:
        return gemini.modelos()
    except GeminiUnavailableError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except GeminiRequestError as error:
        raise HTTPException(status_code=error.status_code, detail={"code": error.code, "message": str(error), "retryable": error.retryable}) from error


class BuscarModelosRequest(BaseModel):
    proveedor: str = Field(default="gemini", max_length=20)
    # Vacía o ausente: se usa la key guardada.
    apiKey: str | None = Field(default=None, max_length=512)


@app.post("/api/gemini/modelos/buscar")
def buscar_modelos_ia(payload: BuscarModelosRequest) -> dict[str, Any]:
    """Configuración de IA > «Buscar modelos»: los modelos que la key (escrita o guardada) puede usar para generar
    contenido. Hasta que esta consulta funcione, la pantalla no deja elegir modelo. No guarda nada ni devuelve la key."""
    nombre = _validar_proveedor(payload.proveedor)
    api_key = (payload.apiKey or "").strip() or None
    if api_key is not None and len(api_key) < GEMINI_API_KEY_MIN:
        raise HTTPException(status_code=422, detail=f"La API key de {nombre} es demasiado corta; revisa que este completa.")
    try:
        return gemini.buscar_modelos(api_key, proveedor=payload.proveedor)
    except GeminiUnavailableError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except GeminiRequestError as error:
        raise HTTPException(status_code=error.status_code, detail={"code": error.code, "message": str(error), "retryable": error.retryable}) from error


@app.get("/api/gemini/llamadas")
def llamadas_ia(dias: int = 7, limite: int = 50) -> dict[str, Any]:
    """Configuración de IA > registro de llamadas: por modelo, llamadas, tasa de éxito, tiempo promedio y errores por
    código en los últimos ``dias``; y las últimas ``limite`` llamadas. Nunca contenido de documentos ni llaves."""
    dias = max(1, min(dias, 365))
    desde = datetime.now(timezone.utc) - timedelta(days=dias)
    try:
        return {"dias": dias, "resumen": repositorios.ia_llamadas.resumen(desde), "recientes": repositorios.ia_llamadas.recientes(max(1, min(limite, 500)))}
    except (OperationalError, ProgrammingError) as error:
        raise HTTPException(status_code=503, detail="No existe la tabla del registro de llamadas: aplica la migración 0012_ia_llamadas (ver docs/db/LEEME.md).") from error


class CompararAutoRequest(BaseModel):
    activo: bool


@app.put("/api/gemini/comparar-auto")
def configurar_comparar_auto(payload: CompararAutoRequest) -> dict[str, Any]:
    """Configuración de IA > «Comparar automáticamente con IA»: el ciclo compara el mapeo manual con la IA."""
    logger.info("Comparacion automatica con IA: %s", "encendida" if payload.activo else "apagada")
    return _guardar_config_ia(lambda: gemini.guardar_comparar_auto(payload.activo))


@app.delete("/api/gemini/config")
def disable_gemini_config() -> dict[str, Any]:
    logger.info("Gemini integration disabled")
    return _guardar_config_ia(gemini.disable)


@app.post("/api/gemini/extract")
def extract_gemini_document(payload: GeminiExtractionRequest) -> dict[str, Any]:
    """«Extraer» a mano (IA). Cuánto tarda cada etapa queda en el log ``nexora.tiempos`` (ver ``tiempos.py``)."""
    # Proveedor y modelo quedan fijos para todo el documento (detectar el tipo y extraer usan los mismos).
    fijar = getattr(gemini, "fijar", None)
    with medir_extraccion("manual_ia", forzar=payload.forzar or None), (fijar() if callable(fijar) else contextlib.nullcontext()):
        return _extract_gemini_document(payload)


def _extract_gemini_document(payload: GeminiExtractionRequest) -> dict[str, Any]:
    try:
        data, media_type, filename = _cliente_de(payload.messageId).attachment(payload.messageId, payload.attachmentId)
        logger.info(
            "Gemini extraction input message_id=%s attachment_id=%s filename=%s size=%d mime_type=%s pdf_signature=%s",
            payload.messageId,
            payload.attachmentId,
            filename,
            len(data),
            media_type,
            data.startswith(b"%PDF-"),
        )
        recibido = _recibir_manual(payload, data, media_type, filename)
        if recibido is not None:
            email_recibido, part_id, diagnostico = recibido
            if diagnostico.get("codigo") in DIAGNOSTICOS_BLOQUEANTES:
                raise HTTPException(status_code=422, detail={"code": diagnostico["codigo"], "message": f"{diagnostico.get('mensaje')} Quedo en la Bandeja de captura manual.",
                                                             "retryable": False, "bandeja": True})
            media_type = diagnostico.get("mime") or media_type
        try:
            if payload.detectar or payload.tipo_id:
                result = _extraer_con_tipo(payload, data, media_type, filename)
            else:
                result = gemini.extract_document(data, media_type, filename, forzar=payload.forzar, campos_solicitados=payload.campos_solicitados)
        except GeminiRequestError as error:
            if recibido is not None:
                recepcion.evento(email_recibido, "extraccion", f"gemini_http_{error.status_code}", str(error), message_id=payload.messageId, part_id=part_id, origen="manual")
                _marcar_si_sin_terminar(email_recibido, payload.messageId, part_id, "error", f"gemini_http_{error.status_code}", str(error))
            raise
        if recibido is not None:
            recepcion.evento(email_recibido, "extraccion", "ok", f"Extraido con IA ({result.get('model') or 'Gemini'}).", message_id=payload.messageId, part_id=part_id, origen="manual")
        logger.info(
            "Gemini extraction result attachment_id=%s result=success transacciones=%d cuadra=%s",
            payload.attachmentId,
            len(result.get("transacciones", [])),
            result.get("validacion", {}).get("cuadra"),
        )
        return result
    except HTTPException:
        raise
    except GmailNotConnectedError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except GmailRateLimitError as error:
        raise _rate_limited(error) from error
    except GmailAttachmentError as error:
        logger.warning(
            "Gemini extraction input rejected message_id=%s attachment_id=%s reason=%s",
            payload.messageId,
            payload.attachmentId,
            error,
        )
        raise HTTPException(status_code=422, detail=str(error)) from error
    except GeminiUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except GeminiRequestError as error:
        logger.exception("Gemini document extraction failed for filename=%s", payload.attachmentId)
        raise HTTPException(
            status_code=error.status_code,
            detail={"code": error.code, "message": str(error), "retryable": error.retryable},
        ) from error
    except Exception as error:
        logger.exception("Document extraction failed for message=%s attachment=%s", payload.messageId, payload.attachmentId)
        raise HTTPException(status_code=502, detail=f"No se pudo extraer el documento: {error}") from error


def _estado_por_extraccion(extraccion: dict[str, Any]) -> tuple[str, None]:
    return ("enviado" if extraccion.get("estado") == "enviado" else "extraido"), None


def _marcar_si_sin_terminar(email: str, message_id: str, part_id: str, estado: str, motivo: str | None, mensaje: str | None = None) -> bool:
    """Estado final para un documento que seguía en ``leido`` (o en ``error``, si el nuevo estado no es error).

    El flujo manual («Extraer» y «Guardar») no pasaba por el ciclo automático, que es quien marcaba el estado: el
    documento se quedaba en ``leido`` y la bandeja lo mostraba como «no se terminó de extraer» aunque ya estuviera
    guardado. Nunca baja un documento ya extraído o enviado. True si lo marcó."""
    try:
        registro = recepcion.documentos.obtener(email, message_id, part_id)
        if registro is None:
            return False
        actual = recepcion.estado(registro)[0]
        if actual != "leido" and not (actual == "error" and estado != "error"):
            return False
        return recepcion.marcar(email, message_id, part_id, estado, motivo, mensaje) is not None
    except Exception:
        logger.exception("No se pudo marcar el estado del documento message_id=%s part_id=%s", message_id, part_id)
        return False


def _recibir_manual(payload: GeminiExtractionRequest, data: bytes, media_type: str, filename: str) -> tuple[str, str, dict[str, Any]] | None:
    """"Extraer" a mano: guarda el original, lo diagnostica y registra el evento de lectura.

    Devuelve (cuenta, partId, diagnóstico), o None si no se pudo identificar la cuenta o la parte del correo: en ese
    caso se extrae como antes, sin diagnóstico (nunca se bloquea la extracción por no poder registrar)."""
    try:
        email = _email_de(payload.messageId)
        if not email:
            return None
        mensaje = _cliente_de(payload.messageId).get_message(payload.messageId)
        part_id = payload.partId
        if not part_id:
            adjunto = next((item for item in mensaje.get("attachments") or [] if str(item.get("id")) == payload.attachmentId), None)
            part_id = str((adjunto or {}).get("partId") or "")
        if not part_id or not ID_DOCUMENTO_SEGURO.fullmatch(part_id) or not ID_DOCUMENTO_SEGURO.fullmatch(payload.messageId):
            return None
        documento = recepcion.recibir(email, message_id=payload.messageId, part_id=part_id, data=data, mime_type=media_type, filename=filename,
                                      attachment_id=payload.attachmentId, recibido_en=mensaje.get("receivedAt"), asunto=mensaje.get("subject"),
                                      remitente=direccion(mensaje.get("senderEmail", "")) or None, origen="manual")
    except Exception:
        logger.exception("No se pudo registrar la lectura del documento message_id=%s", payload.messageId)
        return None
    return email, part_id, documento.get("diagnostico") or {}


def _extraer_con_tipo(payload: GeminiExtractionRequest, data: bytes, media_type: str, filename: str) -> dict[str, Any]:
    """Extracción según el tipo de documento: el elegido (``tipo_id``) o el detectado. Estado de cuenta usa los
    campos que pide el frontend (como siempre); los demás tipos, los campos de su configuración."""
    email = _email_de(payload.messageId)
    lista = tipos.leer(email)
    mensaje = _cliente_de(payload.messageId).get_message(payload.messageId)
    if payload.tipo_id:
        tipo = next((item for item in lista if item["id"] == payload.tipo_id), None)
        if tipo is None:
            raise HTTPException(status_code=404, detail="El tipo de documento no existe.")
        deteccion = {**deteccion_manual(tipo), "remitente": direccion(mensaje.get("senderEmail", ""))}
    else:
        # Las palabras clave del cuerpo del correo cuentan si el documento es el cuerpo o si el asunto no es de póliza ni
        # de estado de cuenta (una póliza cuyo correo dice «en caso de siniestro» sigue siendo póliza).
        deteccion = detectar_tipo(lista, remitente=mensaje.get("senderEmail", ""), asunto=mensaje.get("subject", ""),
                                  clasificar=lambda: gemini.clasificar_documento(data, media_type, filename, para_clasificar(lista)),
                                  cuerpo=str(mensaje.get("body") or "")
                                  if es_cuerpo(data) or filtro_estados.asunto_coincide(mensaje.get("subject", "")) is None else "")
        tipo = next((item for item in lista if item["id"] == deteccion.get("tipo_id")), None)
    contable = tipo is not None and tipo.get("contable")
    campos = list(payload.campos_solicitados) if contable else [campo["nombre"] for campo in (tipo or {}).get("campos") or []]
    extraer = tipo_para_extraer(tipo)
    if usa_catalogo(tipo):
        # Aviso de siniestro: tipo de siniestro del catálogo y su plantilla (llenada por significado o creada como v1).
        assert tipo is not None
        deteccion, campos_plantilla, numero, result = extraer_aviso(
            siniestros, email, tipo, deteccion, asunto=str(mensaje.get("subject") or ""), cuerpo=str(mensaje.get("body") or ""),
            extraer=lambda nombres, para: gemini.extract_document(data, media_type, filename, forzar=payload.forzar, campos_solicitados=nombres, tipo=para),
            mapear=_mapear_en_estructura)
        if not deteccion.get("aseguradora") and result.get("aseguradora"):
            deteccion["aseguradora"] = result["aseguradora"]
        return {**result, "tipo_documento": deteccion, "campos_tipo": campos_plantilla}
    result = gemini.extract_document(data, media_type, filename, forzar=payload.forzar, campos_solicitados=campos, **({} if extraer is None else {"tipo": extraer}))
    if tipo is not None and (extraer or {}).get("descubrir"):
        # Tipo sin campos (Aviso de siniestro): las etiquetas que leyó la IA se guardan como v1 del tipo.
        tipo, deteccion, campos_v1, numero, result = aplicar_estructura_inicial(tipos, email, tipo, deteccion, result)
        deteccion["version_campos"] = numero
        tipo = {**tipo, "campos": campos_v1}
    if not deteccion.get("aseguradora") and result.get("aseguradora"):
        deteccion["aseguradora"] = result["aseguradora"]
    if tipo is not None and not contable:
        # Avisos de cambios de estructura: nunca detienen la extracción.
        try:
            tipos.registrar_extraccion(email, tipo["id"], deteccion.get("aseguradora") or "", result, huella_documento(data))
        except Exception:
            logger.exception("No se pudieron registrar los avisos de estructura")
    return {**result, "tipo_documento": deteccion, "campos_tipo": None if contable else list((tipo or {}).get("campos") or [])}


@app.post("/api/gemini/campos")
def fill_gemini_field(payload: GeminiCampoRequest) -> dict[str, Any]:
    """"Llenar con IA": busca una sola columna en el documento para las filas actuales, sin re-extraer."""
    try:
        data, media_type, filename = _cliente_de(payload.messageId).attachment(payload.messageId, payload.attachmentId)
        return gemini.fill_field(data, media_type, filename, payload.nombre, [fila.model_dump() for fila in payload.filas])
    except GmailNotConnectedError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except GmailRateLimitError as error:
        raise _rate_limited(error) from error
    except GmailAttachmentError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except GeminiUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except GeminiRequestError as error:
        logger.exception("Gemini field fill failed for attachment=%s", payload.attachmentId)
        raise HTTPException(status_code=error.status_code, detail={"code": error.code, "message": str(error), "retryable": error.retryable}) from error
    except Exception as error:
        logger.exception("Field fill failed for message=%s attachment=%s", payload.messageId, payload.attachmentId)
        raise HTTPException(status_code=502, detail=f"No se pudo buscar el campo en el documento: {error}") from error


def _error_correo(error: Exception, accion: str) -> HTTPException:
    """Error del servidor de correo → respuesta HTTP. Sin cuenta configurada: 401 (como antes "Gmail no conectado")."""
    if isinstance(error, GmailRateLimitError):
        return _rate_limited(error)
    if isinstance(error, GmailNotConnectedError) and getattr(error, "codigo", "sin_cuenta") == "sin_cuenta":
        return HTTPException(status_code=401, detail=str(error))
    if isinstance(error, GmailAttachmentError):
        return HTTPException(status_code=422, detail=str(error))
    if isinstance(error, ImapError) and error.codigo == "historico":
        return HTTPException(status_code=410, detail=str(error))
    if isinstance(error, ImapError) and error.codigo == "carpeta":
        return HTTPException(status_code=404, detail=str(error))
    if isinstance(error, (ImapError, ImapSinConexion)):
        return HTTPException(status_code=502, detail=f"{accion}: {motivo_error_correo(error)[1]}")
    logger.exception("%s", accion)
    return HTTPException(status_code=502, detail=f"{accion}: {error}")


@app.get("/api/correo/carpetas")
def carpetas_correo() -> dict[str, Any]:
    """Carpetas de la cuenta (la Bandeja de entrada primero), guardadas en memoria hasta "Sincronizar"."""
    _cuenta_correo()
    try:
        return {"carpetas": correo.carpetas()}
    except Exception as error:
        raise _error_correo(error, "No se pudieron leer las carpetas del correo") from error


@app.post("/api/correo/sincronizar")
def sincronizar_correo() -> dict[str, Any]:
    """Botón "Sincronizar": vuelve a leer las carpetas de la cuenta; la pantalla vuelve a pedir los mensajes."""
    _cuenta_correo()
    try:
        return {"carpetas": correo.carpetas(recargar=True)}
    except Exception as error:
        raise _error_correo(error, "No se pudo sincronizar el correo") from error


@app.get("/api/correo/mensajes")
def listar_mensajes(
    carpeta: str = Query("INBOX", min_length=1, max_length=300),
    limit: int = Query(25, ge=1, le=50),
    filtro: str = Query("estados", pattern="^(estados|remitentes|todos)$"),
    pageToken: str | None = Query(None, max_length=500, pattern=r"^[A-Za-z0-9_-]+$"),
) -> dict[str, Any]:
    """Una página de correos de una carpeta de la cuenta.

    - ``filtro=estados`` (por defecto): estados de cuenta y pólizas de cualquier remitente (o de los remitentes de las
      reglas de los tipos). Primero se revisan asunto y remitente; se descartan los que no traen un PDF o una imagen.
    - ``filtro=remitentes``: solo lo que llega de los remitentes configurados (comparación exacta de la dirección).
    - ``filtro=todos``: la carpeta sin filtro.
    """
    email = _cuenta_correo()
    config = configuracion.leer(email)
    reglas = config["remitentes"]
    # El filtro de documentos también toma lo que llega de los remitentes de las reglas de los tipos.
    reglas_tipos = tipos.remitentes(email) if filtro == "estados" else []
    # Y lo que traiga una palabra clave de los tipos (Aviso de siniestro: «siniestro»…) en el asunto o en el cuerpo.
    palabras = tipos.palabras_clave(email) if filtro == "estados" else []
    ignorados = tipos.adjuntos_ignorados(email)
    firma = filtro_estados.firma_filtro(reglas_tipos) if filtro == "estados" else config["firma"]
    base = {"folder": carpeta, "filtro": filtro, "firmaFiltro": firma, "remitentes": len(reglas)}
    if filtro == "remitentes" and not reglas:
        # Sin remitentes no se consulta el correo: la interfaz pide configurarlos o ver todos los correos.
        return {**base, "sinRemitentes": True, "messages": [], "nextPageToken": None, "descartados": 0, "count": 0}
    if filtro == "estados":
        candidato: Any = lambda asunto, remitente: filtro_estados.es_candidato(asunto, remitente, reglas_tipos, palabras=palabras)  # noqa: E731
    elif filtro == "remitentes":
        candidato = lambda _asunto, remitente: coincide(remitente, reglas) is not None  # noqa: E731
    else:
        candidato = None
    try:
        pagina = correo.list_messages(folder=carpeta, max_results=limit, page_token=pageToken, candidato=candidato)
    except Exception as error:
        raise _error_correo(error, "No se pudieron consultar los mensajes del correo") from error
    messages: list[dict[str, Any]] = []
    descartados = 0
    for message in pagina["messages"]:
        regla = coincide(message.get("senderEmail", ""), reglas)
        termino = filtro_estados.asunto_coincide(message.get("subject", ""))
        if filtro == "remitentes" and regla is None:
            descartados += 1
            continue
        candidato_ok = filtro_estados.es_candidato(message.get("subject", ""), message.get("senderEmail", ""), reglas_tipos, palabras=palabras, cuerpo=message.get("body") or "")
        message = {**message, "attachments": filtro_estados.marcar_informativos(message.get("attachments") or [], ignorados)}
        if filtro == "estados" and (not candidato_ok or not filtro_estados.tiene_documento(message.get("attachments", []))):
            descartados += 1  # Se exige la frase completa en el asunto (o un remitente de las reglas) y un PDF o imagen.
            continue
        messages.append({**message, "remitenteCoincide": regla is not None, "reglaRemitente": regla, "asuntoCoincide": termino is not None, "terminoAsunto": termino})
    return {**base, "sinRemitentes": False, "messages": messages, "nextPageToken": pagina["nextPageToken"], "descartados": descartados, "count": len(messages)}


@app.get("/api/correo/mensajes/{message_id}")
def obtener_mensaje(message_id: str) -> dict[str, Any]:
    cliente = _cliente_de(message_id)
    try:
        return cliente.get_message(message_id)
    except Exception as error:
        raise _error_correo(error, "No se pudo leer el mensaje") from error


@app.get("/api/correo/mensajes/{message_id}/adjuntos/{attachment_id}")
def descargar_adjunto(message_id: str, attachment_id: str) -> StreamingResponse:
    cliente = _cliente_de(message_id)
    try:
        data, media_type, filename = cliente.attachment(message_id, attachment_id)
    except Exception as error:
        raise _error_correo(error, "No se pudo descargar el adjunto") from error
    try:
        disposicion = content_disposition(filename, media_type)
    except Exception:
        # Último recurso: un nombre que no se pudo procesar nunca debe producir un 500.
        logger.exception("No se pudo construir Content-Disposition para el adjunto %s", attachment_id)
        disposicion = content_disposition("", media_type)
    return StreamingResponse(
        iter([data]),
        media_type=media_type,
        headers={"Content-Disposition": disposicion, **_cabeceras_documento(data)},
    )


# --- Extracciones guardadas --------------------------------------------------------------------

def _puede_ver(correo: str) -> bool:
    """Un administrador (o "sistema", con el login apagado) ve todas las cuentas; un operador, solo las suyas."""
    if es_admin():
        return True
    actual = usuario_actual()
    return actual.get("id") is not None and repositorios.propietarios.propietario(correo) == str(actual["id"])


def _exigir_cuenta(correo: str) -> str:
    if not _puede_ver(correo):
        raise HTTPException(status_code=403, detail={"code": "cuenta_ajena", "message": "Esta cuenta de correo no está asignada a tu usuario."})
    return correo


def _cuenta_correo() -> str:
    """La cuenta de correo para pantallas de operación (correos, extracciones): solo si el usuario puede verla."""
    return _exigir_cuenta(_cuenta_actual())


def _anteriores() -> list[str]:
    """Cuentas históricas (la de Gmail de antes y cuentas anteriores): sus documentos se conservan."""
    try:
        return list(repositorios.cuenta_correo.anteriores())
    except Exception:
        logger.exception("No se pudieron leer las cuentas de correo anteriores")
        return []


def _cuentas_conocidas() -> list[dict[str, Any]]:
    """La cuenta de correo configurada y las históricas (sus documentos se conservan), para asignarlas a un usuario en
    la pantalla Usuarios."""
    cuentas: list[dict[str, Any]] = []
    try:
        email = correo.profile().get("email")
        if email:
            cuentas.append({"correo": str(email).lower(), "proveedor": "imap"})
    except Exception:
        pass
    for email in _anteriores():
        if email.lower() not in {cuenta["correo"] for cuenta in cuentas}:
            cuentas.append({"correo": email.lower(), "proveedor": "historico"})
    return cuentas


def _cuenta_actual() -> str:
    """Correo de la cuenta configurada en el backend (nunca según datos del cliente)."""
    try:
        email = correo.profile().get("email")
    except GmailNotConnectedError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except Exception as error:
        logger.exception("No se pudo identificar la cuenta de correo")
        raise HTTPException(status_code=502, detail=f"No se pudo identificar la cuenta de correo: {error}") from error
    if not email:
        raise HTTPException(status_code=401, detail="No hay una cuenta de correo configurada.")
    automatico._cuenta_conocida = email
    return email


def _tiene_documento(email: str, message_id: str, part_id: str | None) -> bool:
    try:
        if part_id:
            return almacen.leer_completo(email, message_id, part_id) is not None or recepcion.documentos.obtener(email, message_id, part_id) is not None
        return any(entrada.get("messageId") == message_id for entrada in almacen.listar(email))
    except Exception:
        return False


def _email_de(message_id: str, part_id: str | None = None) -> str:
    """Cuenta de un documento: la configurada o, si el mensaje es de una cuenta anterior (la de Gmail de antes u otro
    correo), la cuenta histórica donde está guardado."""
    anteriores = _anteriores()
    if anteriores and not correo.es_de_la_cuenta(message_id):
        for email in anteriores:
            if _tiene_documento(email, message_id, part_id):
                return _exigir_cuenta(email)
    return _cuenta_correo()


def _cliente_de(message_id: str) -> Any:
    """El cliente de la cuenta de correo (un mensaje de una cuenta anterior responde 410: es histórico)."""
    if not es_admin():
        _email_de(message_id)
    return correo


def _automatico_de(_message_id: str) -> ExtractorAutomatico:
    return automatico


def _correos() -> list[str]:
    """Cuentas visibles: la configurada y las históricas (sus documentos, envíos y bitácora se conservan); un operador,
    solo las suyas."""
    correos: list[str] = []
    try:
        correos.append(_cuenta_actual())
    except HTTPException:
        pass
    for email in _anteriores():
        if email not in correos:
            correos.append(email)
    if not correos:
        raise HTTPException(status_code=401, detail="No hay una cuenta de correo configurada: un administrador la configura en Correos → Correo.")
    visibles = [email for email in correos if _puede_ver(email)]
    if not visibles:
        raise HTTPException(status_code=403, detail={"code": "sin_cuentas", "message": "No tienes cuentas de correo asignadas: pide a un administrador que te asigne una."})
    return visibles


def _ids_validos(message_id: str, part_id: str) -> None:
    if not ID_DOCUMENTO_SEGURO.fullmatch(message_id) or not ID_DOCUMENTO_SEGURO.fullmatch(part_id):
        raise HTTPException(status_code=400, detail="Identificador de documento invalido.")


@app.get("/api/extracciones")
def listar_extracciones() -> dict[str, Any]:
    email = _cuenta_correo()
    return {"cuentaId": cuenta_id(email), "extracciones": almacen.listar(email)}


@app.get("/api/extracciones/{message_id}/{part_id}")
def obtener_extraccion(message_id: str, part_id: str) -> dict[str, Any]:
    _ids_validos(message_id, part_id)
    email = _email_de(message_id, part_id)
    try:
        documento = almacen.obtener(email, message_id, part_id)
    except ExtraccionDanada as error:
        logger.exception("Extraccion guardada danada")
        raise HTTPException(status_code=500, detail=str(error)) from error
    if documento is None:
        raise HTTPException(status_code=404, detail="Este documento no tiene una extraccion guardada.")
    # Campos de la configuración: los vinculados toman su nombre actual y los que faltan llegan vacíos. No se escribe
    # en disco; queda así cuando el usuario guarde.
    return aplicar_plantilla(documento, campos_del_documento(email, documento))


def _validar_siniestro_guardado(email: str, payload: GuardarExtraccionRequest) -> None:
    """Un Aviso de siniestro se guarda con un tipo de siniestro que exista en el catálogo (o sin ninguno)."""
    siniestro = payload.tipo_documento.siniestro if payload.tipo_documento is not None else None
    if siniestro is None:
        return
    try:
        siniestros.obtener(email, siniestro.id)
    except KeyError as error:
        raise HTTPException(status_code=422, detail={"code": "siniestro_inexistente", "message": f"El tipo de siniestro «{siniestro.nombre}» ya no existe: elige otro."}) from error


def _tipo_aviso_del_guardado(email: str, payload: GuardarExtraccionRequest) -> dict[str, Any] | None:
    """El tipo «Aviso de siniestro» si el documento que se guarda es uno; None si no."""
    tipo_id = payload.tipo_documento.tipo_id if payload.tipo_documento is not None else None
    if not tipo_id:
        return None
    try:
        tipo = tipos.obtener(email, tipo_id)
    except Exception:
        logger.exception("No se pudo leer el tipo %s al guardar", tipo_id)
        return None
    return tipo if usa_catalogo(tipo) else None


def _detectar_siniestro_al_guardar(email: str, message_id: str, payload: GuardarExtraccionRequest) -> GuardarExtraccionRequest:
    """Aviso de siniestro guardado sin tipo de siniestro (capturado a mano o cambiado a AS): se detecta como en la
    extracción, por las palabras clave del asunto y el cuerpo del correo; sin coincidencia, «Sin clasificar»."""
    from .extracciones import SiniestroGuardado

    if payload.tipo_documento is None or payload.tipo_documento.siniestro is not None or _tipo_aviso_del_guardado(email, payload) is None:
        return payload
    asunto, cuerpo = "", ""
    try:
        mensaje = _cliente_de(message_id).get_message(message_id)
        asunto, cuerpo = str(mensaje.get("subject") or ""), str(mensaje.get("body") or "")
    except Exception:
        logger.info("Aviso de siniestro sin correo legible al guardar message_id=%s: se detecta sin asunto ni cuerpo", message_id)
    encontrado = siniestros.detectar(email, asunto=asunto, cuerpo=cuerpo)
    entrada = encontrado["entrada"]
    siniestro = SiniestroGuardado(id=entrada["clave"], nombre=entrada["nombre"], metodo=encontrado["metodo"], regla=encontrado["regla"],
                                  version=campos_activos_siniestro(entrada)[1])
    return payload.model_copy(update={"tipo_documento": payload.tipo_documento.model_copy(update={"siniestro": siniestro})})


def _persistir_campos_manuales(email: str, payload: GuardarExtraccionRequest) -> dict[str, Any] | None:
    """Aviso de siniestro guardado: los datos «una vez» CON valor que no están en la plantilla de su tipo de siniestro
    (agregados con «+ Campo») se agregan a esa plantilla (versión nueva, solo si hay alguno realmente nuevo) y a la
    estructura del cuerpo de ese tipo de siniestro. Lo escribe el backend aunque quien captura no sea administrador.
    Devuelve lo que se agregó (para avisarlo) o None si no hubo nada nuevo."""
    siniestro = payload.tipo_documento.siniestro if payload.tipo_documento is not None else None
    if siniestro is None or _tipo_aviso_del_guardado(email, payload) is None:
        return None
    try:
        entrada, campos_plantilla, _numero = siniestros.plantilla_de(email, siniestro.id)
        ids = {str(campo["id"]) for campo in campos_plantilla}
        nombres = {comparable_siniestro(str(campo["nombre"])) for campo in campos_plantilla}
        nuevos: list[str] = []
        for campo in payload.campos_extra:
            nombre = comparable_siniestro(campo.nombre)
            if (campo.alcance != "documento" or not (campo.valor or "").strip() or not nombre or nombre in nombres
                    or (campo.plantilla_id or "") in ids or campo.id in ids):
                continue
            nombres.add(nombre)
            nuevos.append(campo.nombre)
        if not nuevos:
            return None
        agregado = siniestros.agregar_campos(email, siniestro.id, nuevos, origen="manual", nota=f"Agregados desde la captura de un aviso: {', '.join(nuevos)}."[:300])
        if not agregado["nuevos"]:
            return None
        mapeo = _mapear_en_estructura(email, siniestro.id, agregado["nuevos"])
    except Exception:
        logger.exception("No se pudieron agregar los campos nuevos del aviso a la configuración del tipo de siniestro %s", siniestro.id)
        return {"siniestro": {"id": siniestro.id, "nombre": siniestro.nombre}, "campos": [], "plantilla_version": None, "estructura_version": None,
                "advertencias": ["No se pudieron agregar los campos nuevos a la plantilla ni a la estructura: revisa Tipos de documento."]}
    advertencias = list(mapeo.get("advertencias") or [])
    if agregado.get("omitidos"):
        advertencias.append(f"No caben en la plantilla (máximo {MAX_CAMPOS_SINIESTRO} campos): {', '.join(agregado['omitidos'])}.")
    return {"siniestro": {"id": entrada["clave"], "nombre": entrada["nombre"]}, "campos": [campo["nombre"] for campo in agregado["nuevos"]],
            "plantilla_version": agregado["version"], "estructura_version": mapeo.get("version"), "advertencias": advertencias}


@app.put("/api/extracciones/{message_id}/{part_id}")
def guardar_extraccion(message_id: str, part_id: str, payload: GuardarExtraccionRequest) -> dict[str, Any]:
    _ids_validos(message_id, part_id)
    email = _email_de(message_id, part_id)
    _validar_siniestro_guardado(email, payload)
    payload = _detectar_siniestro_al_guardar(email, message_id, payload)
    try:
        documento = almacen.guardar(email, message_id, part_id, payload)
    except ConflictoVersion as conflicto:
        actual = conflicto.actual
        raise HTTPException(status_code=409, detail={
            "code": "conflicto_version",
            "message": "Otra pestaña o sesión guardó una versión más nueva de esta extracción." if actual else "La extracción guardada ya no existe.",
            "version_actual": None if actual is None else actual.get("version"),
            "actualizado": None if actual is None else actual.get("actualizado"),
        }) from conflicto
    except EnvioEnCurso as error:
        raise HTTPException(status_code=409, detail={"code": "envio_en_curso", "message": "Hay un envio a SaveData en curso para este documento; espera a que termine."}) from error
    except RevisionConProblemas as error:
        raise HTTPException(status_code=422, detail={
            "code": "revision_con_problemas",
            "message": str(error),
            "problemas": error.problemas,
        }) from error
    except ExtraccionDanada as error:
        logger.exception("Extraccion guardada danada")
        raise HTTPException(status_code=500, detail=str(error)) from error
    except OSError as error:
        logger.exception("No se pudo escribir la extraccion")
        raise HTTPException(status_code=500, detail=f"No se pudo guardar la extraccion en disco: {error}") from error
    logger.info("Extraccion guardada message_id=%s part_id=%s version=%s estado=%s", message_id, part_id, documento["version"], documento["estado"])
    _marcar_si_sin_terminar(email, message_id, part_id, *_estado_por_extraccion(documento))
    try:
        # Capturado a mano: si estaba en la Bandeja de captura manual, sale de ella.
        if recepcion.resolver(email, message_id, part_id, "capturado_a_mano") is not None:
            recepcion.evento(email, "extraccion", "captura_manual", "Capturado a mano desde la bandeja.", message_id=message_id, part_id=part_id, origen="manual")
    except Exception:
        logger.exception("No se pudo actualizar la bandeja message_id=%s part_id=%s", message_id, part_id)
    # Aviso de siniestro: los campos nuevos con valor quedan en la plantilla y la estructura de su tipo de siniestro.
    configuracion = _persistir_campos_manuales(email, payload)
    return {**documento, **({"configuracion_aviso": configuracion} if configuracion else {})}


# --- Bandeja de captura manual y eventos -------------------------------------------------------

def _documento_publico(registro: dict[str, Any]) -> dict[str, Any]:
    campos = ("message_id", "part_id", "attachment_id", "nombre", "mime", "tamano", "sha256", "recibido_en", "asunto", "remitente", "guardado_en",
              "actualizado", "diagnostico", "bandeja", "proceso")
    estado, motivo = recepcion.estado(registro)
    return {**{campo: registro.get(campo) for campo in campos}, "estado": estado, "motivo": motivo, "tiene_original": bool(registro.get("ruta"))}


# --- Correos → Correo: la cuenta de correo (solo administradores) ---------------------------------

AYUDA_CORREO = {
    "gmail": {"servidor": "imap.gmail.com", "seguridad": "ssl", "puerto": 993,
              "texto": "Para Gmail: servidor imap.gmail.com, SSL/TLS, puerto 993 y una contraseña de aplicación (Cuenta de Google → Seguridad → "
                       "Verificación en 2 pasos → Contraseñas de aplicaciones). La contraseña normal de la cuenta no funciona."},
    "puertos": {"ssl": 993, "starttls": 143},
}
SEGURIDAD_TEXTO = {"ssl": "SSL/TLS", "starttls": "STARTTLS"}


def _error_llave(error: Exception) -> HTTPException:
    return HTTPException(status_code=503, detail={"code": "sin_llave", "message": f"Para guardar la contraseña del correo hace falta la llave de cifrado: {error}"})


@app.get("/api/correo/configuracion")
def obtener_configuracion_correo() -> dict[str, Any]:
    """La cuenta configurada (nunca la contraseña) y la ayuda para Gmail."""
    try:
        cuenta = repositorios.cuenta_correo.leer()
    except LlaveCifradoInvalida as error:
        raise _error_llave(error) from error
    return {"cuenta": cuenta, "ayuda": AYUDA_CORREO}


def _al_cambiar_de_cuenta(anterior: str | None, nueva: str) -> None:
    """Cambió el buzón: el ciclo automático empieza desde ahora con la cuenta nueva (nunca reprocesa lo anterior) y,
    si el correo es otro, la configuración (tipos de documento, campos, remitentes) pasa a la cuenta nueva si esta
    todavía no tiene una."""
    if anterior and anterior != nueva:
        for raiz in (settings.tipos_documento_path, settings.plantilla_campos_path, settings.configuracion_path):
            origen, destino = raiz / f"{cuenta_id(anterior)}.json", raiz / f"{cuenta_id(nueva)}.json"
            try:
                if origen.exists() and not destino.exists():
                    destino.parent.mkdir(parents=True, exist_ok=True)
                    destino.write_bytes(origen.read_bytes())
            except OSError:
                logger.exception("No se pudo copiar la configuracion de la cuenta anterior (%s)", raiz.name)
    try:
        automatico.cambio_de_cuenta(nueva, es_de_la_cuenta=correo.es_de_la_cuenta, ajustes_de=anterior)
    except Exception:
        logger.exception("No se pudo reiniciar el ciclo automatico con la cuenta nueva")


def _probar_cuenta_correo(payload: CuentaCorreoRequest, guardada: Any, prefijo: str) -> tuple[str, bool, dict[str, Any]]:
    """Prueba la conexión con lo escrito (contraseña vacía = la guardada). Devuelve (contraseña, si es nueva, resultado
    de la prueba). Si no conecta: 422 con el motivo (servidor no encontrado, usuario o contraseña incorrectos…)."""
    nueva_contrasena = bool(payload.contrasena and payload.contrasena.strip())
    contrasena = payload.contrasena if nueva_contrasena else (guardada.contrasena if guardada is not None else "")
    if not contrasena:
        raise HTTPException(status_code=422, detail={"code": "falta_contrasena", "message": "Escribe la contraseña del correo (en Gmail, una contraseña de aplicación)."})
    datos = DatosCuentaImap(id="0", correo=payload.correo, servidor=payload.servidor, puerto=payload.puerto, seguridad=payload.seguridad,
                            usuario=payload.correo, contrasena=contrasena)
    try:
        resultado = ClienteImap(datos).probar()
    except (ImapError, ImapSinConexion) as error:
        codigo, mensaje = motivo_error_correo(error, payload.puerto, payload.servidor)
        logger.info("Prueba de la cuenta de correo: no conecto (%s)", codigo)
        raise HTTPException(status_code=422, detail={"code": codigo, "message": f"{prefijo}{mensaje}"}) from error
    return contrasena, nueva_contrasena, resultado


@app.post("/api/correo/probar")
def probar_configuracion_correo(payload: CuentaCorreoRequest) -> dict[str, Any]:
    """«Comprobar conexión»: prueba lo escrito sin guardar nada. 422 con el motivo si no conecta."""
    try:
        guardada = repositorios.cuenta_correo.privada() if repositorios.cuenta_correo.leer() is not None else None
    except LlaveCifradoInvalida as error:
        raise _error_llave(error) from error
    _contrasena, _nueva, resultado = _probar_cuenta_correo(payload, guardada, "")
    return {"ok": True, "mensaje": "Conexión correcta", "mensajes": int(resultado.get("mensajes") or 0)}


@app.put("/api/correo/configuracion")
def guardar_configuracion_correo(payload: CuentaCorreoRequest) -> dict[str, Any]:
    """«Guardar»: prueba la conexión con lo escrito y solo si conecta guarda (contraseña cifrada con Fernet).

    Contraseña vacía = se conserva la guardada. Si no conecta, no se guarda nada y se responde 422 con el motivo
    (usuario o contraseña incorrectos, servidor no encontrado…). Queda en la bitácora quién lo hizo (nunca la contraseña)."""
    repo = repositorios.cuenta_correo
    try:
        anterior = repo.leer()
        guardada = repo.privada() if anterior is not None else None
        principal = repo.principal_anterior()
    except LlaveCifradoInvalida as error:
        raise _error_llave(error) from error
    contrasena, nueva_contrasena, _resultado = _probar_cuenta_correo(payload, guardada, "No se guardó: ")
    try:
        cuenta = repo.guardar(payload, contrasena)
    except LlaveCifradoInvalida as error:
        raise _error_llave(error) from error
    correo.recargar()
    automatico._cuenta_conocida = cuenta["correo"]
    if not misma_cuenta(anterior, cuenta):
        _al_cambiar_de_cuenta(principal, cuenta["correo"])
    _registrar_configuracion_correo(anterior, cuenta, contrasena_cambiada=nueva_contrasena)
    logger.info("Cuenta de correo guardada id=%s", cuenta["id"])
    return {"cuenta": cuenta, "mensaje": "Configuración guardada"}


def _registrar_configuracion_correo(anterior: dict[str, Any] | None, cuenta: dict[str, Any], *, contrasena_cambiada: bool) -> None:
    """Bitácora (etapa ``configuracion``, sin cuenta de correo, como los eventos del login): qué cambió y quién lo hizo
    (el usuario lo pone la bitácora). Nunca la contraseña: solo si se cambió."""
    def resumen(datos: dict[str, Any]) -> dict[str, Any]:
        return {clave: datos.get(clave) for clave in ("correo", "servidor", "puerto", "seguridad")}

    seguridad = SEGURIDAD_TEXTO.get(str(cuenta.get("seguridad") or ""), cuenta.get("seguridad"))
    texto = f"{cuenta['correo']} ({cuenta['servidor']}:{cuenta['puerto']}, {seguridad})"
    if anterior is None:
        codigo, mensaje = "correo_configurado", f"Cuenta de correo configurada: {texto}."
    elif anterior.get("correo") != cuenta["correo"]:
        codigo, mensaje = "correo_cambiado", f"Cuenta de correo cambiada de {anterior.get('correo')} a {texto}."
    else:
        codigo, mensaje = "correo_actualizado", f"Configuración de la cuenta de correo actualizada: {texto}."
    cambios = [clave for clave in ("correo", "servidor", "puerto", "seguridad") if anterior is None or anterior.get(clave) != cuenta.get(clave)]
    if contrasena_cambiada:
        cambios.append("contrasena")
    try:
        recepcion.eventos.registrar(None, etapa="configuracion", codigo=codigo, mensaje=mensaje, origen="manual",
                                    detalle={"cuenta": resumen(cuenta), "anterior": None if anterior is None else resumen(anterior), "cambios": cambios})
    except Exception:
        logger.exception("No se pudo registrar el cambio de la cuenta de correo en la bitacora")


@app.get("/api/salud/db")
def salud_base_datos() -> dict[str, Any]:
    """Si la base de datos conecta y cuántos registros hay por tabla (sin datos de conexión ni contraseñas)."""
    return {"almacen": repositorios.modo, **salud_db(repositorios.motor, settings.database_url)}


@app.get("/api/bandeja")
def listar_bandeja(estado: str = Query("pendiente", pattern="^(pendiente|resuelto|descartado|error)$")) -> dict[str, Any]:
    """``error``: documentos en error o que se quedaron sin terminar (``leido``), con el botón "Reintentar".
    Junta la cuenta configurada y las históricas; cada documento dice de qué cuenta es."""
    documentos = []
    for email in _correos():
        if estado != "error":
            documentos.extend({**_documento_publico(registro), "cuenta": email} for registro in recepcion.bandeja(email, estado))
        else:
            documentos.extend({**documento, "cuenta": email} for documento in _documentos_con_error(email))
    return {"documentos": documentos, "motivos": MOTIVOS_BANDEJA}


def _recuperar_estado_guardado(email: str, registro: dict[str, Any]) -> bool:
    """Un documento en ``leido`` que ya tiene su extracción guardada (de antes de que «Guardar» marcara el estado):
    toma el estado de esa extracción y sale de la lista de error. True si lo recuperó."""
    message_id, part_id = str(registro.get("message_id")), str(registro.get("part_id"))
    try:
        extraccion = almacen.obtener(email, message_id, part_id)
    except Exception:
        return False
    if extraccion is None:
        return False
    estado, motivo = _estado_por_extraccion(extraccion)
    if not _marcar_si_sin_terminar(email, message_id, part_id, estado, motivo):
        return False
    recepcion.evento(email, "extraccion", "estado_recuperado", f"Estado del documento tomado de su extracción guardada: {estado}.",
                     message_id=message_id, part_id=part_id, detalle={"estado": estado, "extraccion": extraccion.get("estado")})
    return True


def _documentos_con_error(email: str) -> list[dict[str, Any]]:
    """En error, sin terminar (leido) o en espera de reintento automático, con cuántos intentos van y cuándo es el siguiente."""
    try:
        adjuntos = automatico.registro_adjuntos(email)
    except Exception:
        logger.exception("No se pudo leer el registro del proceso automatico")
        adjuntos = {}
    registros = {f"{r['message_id']}__{r['part_id']}": r for r in recepcion.con_error(email)}
    for clave, registro in list(registros.items()):
        if recepcion.estado(registro)[0] == "leido" and _recuperar_estado_guardado(email, registro):
            del registros[clave]
    # En espera de reintento aunque su estado guardado diga otra cosa (nunca deben faltar en esta lista).
    for clave, entrada in adjuntos.items():
        if clave in registros or entrada.get("estado") != "pendiente" or not (entrada.get("proximo_intento") or entrada.get("intentos")):
            continue
        message_id, _, part_id = clave.partition("__")
        registro = recepcion.documentos.obtener(email, message_id, part_id)
        if registro is not None and recepcion.estado(registro)[0] not in {"captura_manual", "descartado", "extraido", "enviado"}:
            registros[clave] = registro
    ahora = datetime.now(timezone.utc)
    resultado = []
    for clave, registro in registros.items():
        entrada = adjuntos.get(clave) or {}
        proximo = entrada.get("proximo_intento") if entrada.get("estado") == "pendiente" else None
        try:
            en_espera = bool(proximo) and datetime.fromisoformat(str(proximo)) > ahora
        except ValueError:
            en_espera = False
        resultado.append({**_documento_publico(registro), "reintento": {
            "intentos": int(entrada.get("intentos") or 0), "max": MAX_INTENTOS, "proximo_intento": proximo, "en_espera": en_espera,
            "causa": entrada.get("causa"), "automatico": entrada.get("estado") == "pendiente"}})
    return resultado


@app.post("/api/documentos/{message_id}/{part_id}/reintentar")
def reintentar_documento(message_id: str, part_id: str) -> dict[str, Any]:
    """Botón "Reintentar" de un documento en error (o que se quedó en leido): lo vuelve a diagnosticar y extraer ya."""
    return reprocesar_bandeja(message_id, part_id)


@app.post("/api/bandeja/{message_id}/{part_id}/reprocesar")
def reprocesar_bandeja(message_id: str, part_id: str) -> dict[str, Any]:
    _ids_validos(message_id, part_id)
    email = _email_de(message_id, part_id)
    try:
        resultado = _automatico_de(message_id).reprocesar_bandeja(email, message_id, part_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail="El documento no esta en la bandeja.") from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except GmailNotConnectedError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except GmailRateLimitError as error:
        raise _rate_limited(error) from error
    except GeminiUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except GeminiRequestError as error:
        raise HTTPException(status_code=error.status_code, detail={"code": error.code, "message": str(error), "retryable": error.retryable}) from error
    except (ConflictoVersion, EnvioEnCurso) as error:
        raise HTTPException(status_code=409, detail="El documento se guardo mientras se reprocesaba; recarga la bandeja.") from error
    documento = resultado.get("documento")
    return {**resultado, "documento": _documento_publico(documento) if documento else None}


@app.post("/api/bandeja/{message_id}/{part_id}/descartar")
def descartar_de_bandeja(message_id: str, part_id: str) -> dict[str, Any]:
    _ids_validos(message_id, part_id)
    email = _email_de(message_id, part_id)
    registro = recepcion.resolver(email, message_id, part_id, "descartado_por_usuario", estado="descartado")
    if registro is None:
        raise HTTPException(status_code=404, detail="El documento no esta pendiente en la bandeja.")
    recepcion.evento(email, "lectura", "descartado", "Quitado de la bandeja por el usuario.", message_id=message_id, part_id=part_id, origen="manual")
    return {"documento": _documento_publico(registro)}


@app.get("/api/documentos/{message_id}/{part_id}/eventos")
def eventos_del_documento(message_id: str, part_id: str) -> dict[str, Any]:
    _ids_validos(message_id, part_id)
    email = _email_de(message_id, part_id)
    return {"eventos": recepcion.eventos.listar(email, message_id=message_id, part_id=part_id)}


@app.get("/api/eventos")
def listar_eventos(etapa: str | None = Query(None, pattern="^(lectura|diagnostico|extraccion|envio|login|configuracion)$"), desde: str | None = Query(None, max_length=40),
                   hasta: str | None = Query(None, max_length=40), limite: int = Query(200, ge=1, le=500)) -> dict[str, Any]:
    """Bitácora de todas las cuentas visibles. Los administradores ven además los eventos del login (etapa ``login``) y
    los cambios de la cuenta de correo (etapa ``configuracion``)."""
    correos: list[str] = []
    if etapa not in ("login", "configuracion"):
        try:
            correos = _correos()
        except HTTPException:
            if not es_admin():
                raise
    eventos = [evento for email in correos for evento in recepcion.eventos.listar(email, etapa=etapa, desde=desde, hasta=hasta, limite=limite)]
    if es_admin() and etapa in (None, "login", "configuracion"):
        eventos.extend(recepcion.eventos.listar(None, etapa=etapa, desde=desde, hasta=hasta, limite=limite))
    eventos.sort(key=lambda evento: str(evento.get("fecha") or ""), reverse=True)
    return {"eventos": eventos[:limite]}


@app.get("/api/documentos/{message_id}/{part_id}/flujo")
def flujo_documento(message_id: str, part_id: str) -> dict[str, Any]:
    """Vista de flujo: documento → campos mapeados → lo que extrajo la IA → comparación → objeto enviado → estado del
    envío. Solo lee lo guardado (nunca llama a la IA ni a SaveData); igual para documentos manuales y automáticos."""
    _ids_validos(message_id, part_id)
    email = _email_de(message_id, part_id)
    documento = almacen.leer_completo(email, message_id, part_id)
    recibido = recepcion.documentos.obtener(email, message_id, part_id)
    if documento is None and recibido is None:
        raise HTTPException(status_code=404, detail="No hay registro de este documento.")
    entrada_auto = _automatico_de(message_id).registro_adjuntos(email).get(f"{message_id}__{part_id}")
    vista = None
    if documento is not None and not documento.get("envios"):
        try:
            # El objeto no depende del artículo (solo se registra en el intento).
            vista = envios.vista_previa(email, message_id, part_id, articulo="-", carga_inicial=False)
        except Exception:
            logger.exception("Flujo: no se pudo armar la vista previa de %s__%s", message_id, part_id)
    return armar_flujo(message_id=message_id, part_id=part_id, documento=documento, recibido=recibido, entrada_auto=entrada_auto,
                       comparacion=comparaciones.obtener(email, message_id, part_id), vista_previa=vista)


@app.get("/api/documentos/{message_id}/{part_id}/original")
def descargar_original(message_id: str, part_id: str) -> StreamingResponse:
    _ids_validos(message_id, part_id)
    email = _email_de(message_id, part_id)
    original = recepcion.original(email, message_id, part_id)
    if original is None:
        raise HTTPException(status_code=404, detail="El original no esta guardado en disco.")
    data, mime, nombre = original
    return StreamingResponse(iter([data]), media_type=mime, headers={"Content-Disposition": content_disposition(nombre, mime), **_cabeceras_documento(data)})


def _cabeceras_documento(data: bytes) -> dict[str, str]:
    """El cuerpo del correo es HTML servido desde Nexora: aunque se abra directo en el navegador, sin scripts ni nada remoto."""
    return dict(cuerpo_html.CABECERAS_SEGURAS) if cuerpo_html.es_cuerpo(data) else {"X-Content-Type-Options": "nosniff"}


# --- SaveData ----------------------------------------------------------------------------------

class VistaPreviaEnvioRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # Opcional: no va en ningún cuerpo.
    articulo: str | None = Field(default=None, min_length=1, max_length=50)
    carga_inicial: bool = False


def _error_envio(error: NoSePuedeEnviar) -> HTTPException:
    return HTTPException(status_code=error.status_code, detail={"code": error.code, "message": str(error), **error.detalle})


# --- Conectores (pantalla propia, solo admin) ------------------------------------------------------

def _error_conector(error: Exception) -> HTTPException:
    if isinstance(error, ConectorInvalido):
        return HTTPException(status_code=error.status_code, detail={"code": error.code, "message": str(error)})
    if isinstance(error, LlaveCifradoInvalida):
        return HTTPException(status_code=503, detail={"code": "sin_llave", "message": f"Para guardar o usar headers sensibles hace falta la llave de cifrado: {error}"})
    if isinstance(error, CredencialIlegible):
        return HTTPException(status_code=503, detail={"code": "credencial_ilegible", "message": str(error)})
    raise error


@app.get("/api/conectores")
def listar_conectores() -> dict[str, Any]:
    return {"conectores": conectores.listar()}


@app.post("/api/conectores")
def crear_conector(payload: ConectorRequest) -> dict[str, Any]:
    try:
        return {"conector": conectores.guardar(payload)}
    except (ConectorInvalido, LlaveCifradoInvalida, CredencialIlegible) as error:
        raise _error_conector(error) from error


@app.put("/api/conectores/{conector_id}")
def editar_conector(conector_id: str, payload: ConectorRequest) -> dict[str, Any]:
    try:
        return {"conector": conectores.guardar(payload, conector_id)}
    except (ConectorInvalido, LlaveCifradoInvalida, CredencialIlegible) as error:
        raise _error_conector(error) from error


class ActivoRequest(BaseModel):
    activo: bool


@app.put("/api/conectores/{conector_id}/activo")
def activar_conector(conector_id: str, payload: ActivoRequest) -> dict[str, Any]:
    try:
        return {"conector": conectores.cambiar_activo(conector_id, payload.activo)}
    except ConectorInvalido as error:
        raise _error_conector(error) from error


class PorDefectoRequest(BaseModel):
    por_defecto: bool


@app.put("/api/conectores/{conector_id}/por-defecto")
def por_defecto_conector(conector_id: str, payload: PorDefectoRequest) -> dict[str, Any]:
    """Check «Por defecto»: solo uno; marcar otro desmarca el anterior (devuelve la lista completa)."""
    try:
        return {"conectores": conectores.cambiar_por_defecto(conector_id, payload.por_defecto)}
    except ConectorInvalido as error:
        raise _error_conector(error) from error


@app.delete("/api/conectores/{conector_id}")
def eliminar_conector(conector_id: str) -> dict[str, Any]:
    try:
        conectores.eliminar(conector_id, en_uso=_tipos_que_usan)
    except ConectorInvalido as error:
        raise _error_conector(error) from error
    return {"eliminado": True}


def _tipos_que_usan(conector_id: str) -> list[str]:
    """Tipos de documento que mandan a este conector («Pólizas (A)»): no se puede eliminar mientras tenga alguno."""
    nombres = []
    for cuenta, tipo_id in cuerpos.usos(conector_id):
        tipo = tipos.obtener(cuenta, tipo_id) if cuenta else None
        nombres.append(f"{tipo['nombre']} ({tipo['codigo']})" if tipo else tipo_id)
    return nombres


@app.post("/api/conectores/probar")
def probar_conector_endpoint(payload: PruebaRequest) -> dict[str, Any]:
    """«Probar conector»: manda un cuerpo de ejemplo con lo que está en el formulario (aunque no se haya guardado)."""
    try:
        return probar_conector(conectores, payload)
    except (ConectorInvalido, LlaveCifradoInvalida, CredencialIlegible) as error:
        raise _error_conector(error) from error


TEXTO_IA_NO_DISPONIBLE = "La IA no está disponible. Puedes armar la estructura manualmente."
# «Cargar imagen»: cada falla de Gemini con su propio código y motivo (nunca todo como «IA no disponible»).
# código de gemini → (código para la pantalla, estado HTTP, motivo corto, qué hacer)
ERRORES_ESTRUCTURA_IA = {
    "sdk_missing": ("ia_no_configurada", 503, "IA no instalada", "Falta google-genai en el backend."),
    "llave_invalida": ("clave_invalida", 502, "llave inválida", "Revisa la API key en Configuración de IA."),
    "quota": ("cuota_agotada", 429, "cuota agotada", "Espera unos minutos o revisa el plan de Gemini."),
    "model_unavailable": ("modelo_no_disponible", 502, "modelo no disponible", "Elige otro modelo en Configuración de IA."),
    "unavailable": ("ia_saturada", 503, "IA saturada o caída", "Intenta de nuevo en unos minutos."),
    "timeout": ("tiempo_agotado", 504, "tiempo agotado", "Intenta de nuevo o con una imagen más pequeña."),
    "sin_red": ("sin_red", 503, "sin conexión", "Revisa la conexión a internet del servidor."),
    "parametros_no_soportados": ("parametros_no_soportados", 502, "parámetro rechazado", "Elige otro modelo o revisa la configuración del proveedor."),
    "version_api": ("version_api", 502, "versión de API no aceptada", "Revisa ANTHROPIC_VERSION en el servidor."),
    "solicitud_rechazada": ("solicitud_rechazada", 502, "solicitud rechazada", "Revisa la cuenta del proveedor."),
    "facturacion": ("facturacion", 502, "facturación", "Revisa el pago en la consola del proveedor."),
    "region_no_soportada": ("region_no_soportada", 502, "región no soportada", "El proveedor no atiende desde la ubicación del servidor; elige otro proveedor."),
    "estructura_invalida": ("respuesta_no_valida", 422, "respuesta no válida", ""),
    "invalid_response": ("respuesta_no_valida", 502, "respuesta no válida", "Intenta de nuevo."),
    "respuesta_truncada": ("respuesta_no_valida", 502, "respuesta no válida", "Intenta con una imagen más pequeña."),
    "respuesta_incompleta": ("respuesta_no_valida", 502, "respuesta no válida", "Intenta de nuevo."),
}
# Los errores de la imagen misma (vacía, grande, otro formato, sin cuerpo reconocible) conservan su código.
CODIGOS_IMAGEN = {"imagen_vacia", "imagen_grande", "imagen_no_soportada", "estructura_vacia"}


def _error_estructura_ia(error: GeminiRequestError) -> HTTPException:
    if error.code in CODIGOS_IMAGEN:
        return HTTPException(status_code=error.status_code, detail={"code": error.code, "message": str(error), "retryable": error.retryable})
    codigo, estado, motivo, accion = ERRORES_ESTRUCTURA_IA.get(error.code, ("error_ia", 502, "error de la IA", "Intenta de nuevo."))
    texto = str(error).rstrip(".")
    mensaje = f"No se pudo generar la estructura ({motivo}): {texto}." + (f" {accion}" if accion else "") + ("" if "manualmente" in texto else " También puedes armarla manualmente.")
    logger.warning("Cargar imagen: fallo de Gemini codigo=%s detalle=%s", error.code, texto[:300])
    return HTTPException(status_code=estado, detail={"code": codigo, "message": mensaje, "motivo": motivo, "retryable": error.retryable, "armar_manual": True})


# Holgura para los encabezados del multipart sobre los 5 MB de la imagen.
HOLGURA_MULTIPART = 64 * 1024


@app.post("/api/conectores/estructura-desde-imagen")
async def estructura_desde_imagen(request: Request) -> dict[str, Any]:
    """Conectores → «Cargar imagen»: la IA lee una captura de un cuerpo de ejemplo (JSON o XML) y propone su estructura.

    Multipart con el campo ``imagen`` (PNG, JPG o WEBP, hasta 5 MB). Solo se devuelve la propuesta: nada se guarda (el
    usuario la revisa y la guarda como versión desde el editor). La imagen solo vive en memoria durante la petición: no
    se escribe en disco, ni en la base de datos, ni en los logs.
    """
    declarado = request.headers.get("content-length")
    if declarado and declarado.isdigit() and int(declarado) > MAX_IMAGEN_ESTRUCTURA + HOLGURA_MULTIPART:
        raise HTTPException(status_code=413, detail={"code": "imagen_grande", "message": "La imagen admite hasta 5 MB."})
    cuerpo = await request.body()
    if len(cuerpo) > MAX_IMAGEN_ESTRUCTURA + HOLGURA_MULTIPART:
        raise HTTPException(status_code=413, detail={"code": "imagen_grande", "message": "La imagen admite hasta 5 MB."})
    archivo = archivo_multipart(request.headers.get("content-type", ""), cuerpo, "imagen")
    del cuerpo
    if archivo is None:
        raise HTTPException(status_code=422, detail={"code": "sin_imagen", "message": "Elige una imagen (PNG, JPG o WEBP) con el ejemplo del cuerpo."})
    data, media_type = archivo
    try:
        return await run_in_threadpool(gemini.estructura_desde_imagen, data, media_type)
    except GeminiUnavailableError as error:
        # De verdad no hay IA: sin API key o deshabilitada en Configuración de IA.
        raise HTTPException(status_code=503, detail={"code": "ia_no_disponible", "message": TEXTO_IA_NO_DISPONIBLE, "motivo": "IA no configurada",
                                                     "armar_manual": True}) from error
    except GeminiRequestError as error:
        raise _error_estructura_ia(error) from error
    except Exception as error:
        # Solo el tipo de error: su mensaje podría traer bytes de la imagen.
        logger.error("No se pudo generar la estructura desde la imagen: %s", type(error).__name__)
        raise HTTPException(status_code=502, detail={"code": "error_ia", "message": f"No se pudo generar la estructura (error inesperado: {type(error).__name__}). Intenta de nuevo o ármala manualmente.",
                                                     "motivo": "error inesperado", "armar_manual": True}) from error


class EliminarRequest(BaseModel):
    # Confirmación explícita del usuario: borra el registro en la base de datos de SaveData.
    confirmar: bool = False


@app.post("/api/extracciones/{message_id}/{part_id}/eliminar")
def eliminar_envio(message_id: str, part_id: str, payload: EliminarRequest) -> dict[str, Any]:
    """Pide a SaveData borrar el registro de este documento (mismo Id). El documento y su historial siguen en Nexora."""
    _ids_validos(message_id, part_id)
    if not payload.confirmar:
        raise HTTPException(status_code=400, detail={"code": "requiere_confirmar", "message": "Confirma que quieres eliminar el registro de SaveData."})
    email = _email_de(message_id, part_id)
    try:
        respuesta, intento, documento = eliminar_de_savedata(envios, email, message_id, part_id)
    except NoSePuedeEnviar as error:
        raise _error_envio(error) from error
    except EnvioEnCurso as error:
        raise HTTPException(status_code=409, detail={"code": "envio_en_curso", "message": "Ya hay un envio al servicio en curso para este documento."}) from error
    except ExtraccionDanada as error:
        raise HTTPException(status_code=500, detail=str(error)) from error
    except OSError as error:
        logger.exception("No se pudo registrar la eliminacion en SaveData")
        raise HTTPException(status_code=500, detail=f"No se pudo registrar la eliminacion en disco: {error}") from error
    if respuesta.resultado not in {"exito", "no_existe"}:
        raise HTTPException(status_code=502, detail={
            "code": "savedata_incierto" if respuesta.resultado == "incierto" else "savedata_error",
            "message": respuesta.mensaje,
            "intento": intento,
            "extraccion": documento,
        })
    mensaje = "SaveData elimino el registro." if respuesta.resultado == "exito" else "SaveData ya no tenia el registro; queda como eliminado."
    return {"resultado": "eliminado", "mensaje": mensaje, "intento": intento, "extraccion": documento}


@app.get("/api/envios")
def listar_envios() -> dict[str, Any]:
    """Historial de todos los documentos enviados a SaveData, con lo que faltó en cada intento."""
    documentos = [{**documento, "cuenta": email} for email in _correos() for documento in historial_envios(almacen, email)]
    documentos.sort(key=lambda item: (item.get("ultimo") or {}).get("terminado_en") or (item.get("ultimo") or {}).get("iniciado_en") or "", reverse=True)
    return {"documentos": documentos}


@app.post("/api/extracciones/{message_id}/{part_id}/enviar/vista-previa")
def vista_previa_envio(message_id: str, part_id: str, payload: VistaPreviaEnvioRequest) -> dict[str, Any]:
    """Cuerpo exacto que se enviaría a SaveData. No contacta SaveData."""
    _ids_validos(message_id, part_id)
    email = _email_de(message_id, part_id)
    try:
        return envios.vista_previa(email, message_id, part_id, articulo=(payload.articulo or "").strip(), carga_inicial=payload.carga_inicial)
    except NoSePuedeEnviar as error:
        raise _error_envio(error) from error
    except ExtraccionDanada as error:
        raise HTTPException(status_code=500, detail=str(error)) from error


@app.post("/api/extracciones/{message_id}/{part_id}/enviar")
def enviar_extraccion(message_id: str, part_id: str, payload: EnvioRequest) -> dict[str, Any]:
    """Envía la extracción revisada a SaveData. Éxito solo con HTTP 200 y code 200; cualquier otro caso queda auditado."""
    _ids_validos(message_id, part_id)
    email = _email_de(message_id, part_id)
    try:
        respuesta, intento, documento = envios.enviar(email, message_id, part_id, payload)
    except NoSePuedeEnviar as error:
        raise _error_envio(error) from error
    except EnvioEnCurso as error:
        raise HTTPException(status_code=409, detail={"code": "envio_en_curso", "message": "Ya hay un envio al servicio en curso para este documento."}) from error
    except ConflictoVersion as conflicto:
        actual = conflicto.actual
        raise HTTPException(status_code=409, detail={
            "code": "conflicto_version",
            "message": "La extraccion guardada cambio desde la vista previa; revisala antes de enviar.",
            "version_actual": None if actual is None else actual.get("version"),
        }) from conflicto
    except ExtraccionDanada as error:
        raise HTTPException(status_code=500, detail=str(error)) from error
    except OSError as error:
        logger.exception("No se pudo registrar el envio a SaveData")
        raise HTTPException(status_code=500, detail=f"No se pudo registrar el envio en disco: {error}") from error
    if respuesta.resultado == "no_existe":
        # 409: alguien borró el registro en SaveData. El usuario decide si agregarlo de nuevo (agregar_de_nuevo=true).
        raise HTTPException(status_code=409, detail={"code": "savedata_no_existe", "message": respuesta.mensaje, "intento": intento, "extraccion": documento})
    if respuesta.resultado != "exito":
        # 502: SaveData no confirmó el envío. El intento queda auditado y el documento sigue revisado.
        raise HTTPException(status_code=502, detail={
            "code": "savedata_incierto" if respuesta.resultado == "incierto" else "savedata_error",
            "message": respuesta.mensaje,
            "intento": intento,
            "extraccion": documento,
        })
    return {"resultado": "exito", "mensaje": respuesta.mensaje, "intento": intento, "extraccion": documento}



class ReenvioRequest(BaseModel):
    intento_id: str = Field(min_length=1, max_length=64)
    # tal_cual: la llamada como fue creada; regenerar: los mismos datos con la configuración actual del conector.
    modo: Literal["tal_cual", "regenerar"] = "tal_cual"
    # Confirmación explícita: repetir un envío puede duplicar el registro en el servicio.
    confirmar: bool = False


@app.get("/api/extracciones/{message_id}/{part_id}/reenvio/{intento_id}")
def vista_reenvio(message_id: str, part_id: str, intento_id: str) -> dict[str, Any]:
    """Qué llamada se repetiría y si el conector cambió desde entonces. No contacta al servicio."""
    _ids_validos(message_id, part_id)
    email = _email_de(message_id, part_id)
    try:
        return envios.vista_reenvio(email, message_id, part_id, intento_id)
    except NoSePuedeEnviar as error:
        raise _error_envio(error) from error
    except ExtraccionDanada as error:
        raise HTTPException(status_code=500, detail=str(error)) from error


@app.post("/api/extracciones/{message_id}/{part_id}/reenviar")
def reenviar_envio(message_id: str, part_id: str, payload: ReenvioRequest) -> dict[str, Any]:
    """Repite la llamada guardada de un envío (mismo método, URL, formato y cuerpo) o la regenera con el conector actual."""
    _ids_validos(message_id, part_id)
    if not payload.confirmar:
        raise HTTPException(status_code=400, detail={"code": "requiere_confirmar", "message": "Confirma que quieres reenviar la llamada al servicio."})
    email = _email_de(message_id, part_id)
    try:
        respuesta, intento, documento = envios.reenviar(email, message_id, part_id, payload.intento_id, payload.modo)
    except NoSePuedeEnviar as error:
        raise _error_envio(error) from error
    except EnvioEnCurso as error:
        raise HTTPException(status_code=409, detail={"code": "envio_en_curso", "message": "Ya hay un envio al servicio en curso para este documento."}) from error
    except ExtraccionDanada as error:
        raise HTTPException(status_code=500, detail=str(error)) from error
    except OSError as error:
        logger.exception("No se pudo registrar el reenvio")
        raise HTTPException(status_code=500, detail=f"No se pudo registrar el reenvio en disco: {error}") from error
    if respuesta.resultado != "exito":
        raise HTTPException(status_code=502, detail={
            "code": "savedata_incierto" if respuesta.resultado == "incierto" else "savedata_no_existe" if respuesta.resultado == "no_existe" else "savedata_error",
            "message": respuesta.mensaje,
            "intento": intento,
            "extraccion": documento,
        })
    return {"resultado": "exito", "mensaje": respuesta.mensaje, "intento": intento, "extraccion": documento}


# --- Remitentes y clasificaciones manuales (por cuenta, en el backend) ---------------------------

@app.get("/api/configuracion/remitentes")
def obtener_remitentes() -> dict[str, Any]:
    return configuracion.leer(_cuenta_actual())


@app.put("/api/configuracion/remitentes")
def guardar_remitentes(payload: RemitentesRequest) -> dict[str, Any]:
    email = _cuenta_actual()
    try:
        return configuracion.guardar_remitentes(email, payload.remitentes)
    except ListaRemitentesInvalida as error:
        raise HTTPException(status_code=422, detail={"code": "remitentes_invalidos", "message": "Revisa la lista de remitentes.", "errores": error.errores}) from error


# --- Correos vistos en Nexora (por usuario; NO cambia el leído del buzón) ---------------------------------------------
class VistosRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # Message-ID de cada correo abierto (o el id de Nexora si no trae Message-ID).
    mensajes: list[str] = Field(default_factory=list, max_length=500)


def _vistos_de_la_cuenta() -> tuple[int, str]:
    from .contexto_usuario import usuario_actual
    from .repos.vistos import id_usuario

    return id_usuario(usuario_actual()), cuenta_id(_cuenta_correo())


@app.get("/api/correos/vistos")
def correos_vistos() -> dict[str, Any]:
    """Qué correos ya abrió el usuario en Nexora: ``corte`` (lo recibido hasta ahí cuenta como visto) y ``vistos``."""
    from .repos import vistos

    usuario, cuenta = _vistos_de_la_cuenta()
    return vistos.estado(repositorios.correos_vistos, usuario, cuenta)


@app.post("/api/correos/vistos")
def marcar_correos_vistos(payload: VistosRequest) -> dict[str, Any]:
    """Abrir un correo lo marca como visto para ESTE usuario (estado de Nexora; el buzón no se toca)."""
    from .repos import vistos

    usuario, cuenta = _vistos_de_la_cuenta()
    repositorios.correos_vistos.marcar(usuario, cuenta, vistos.limpiar_ids(payload.mensajes))
    return vistos.estado(repositorios.correos_vistos, usuario, cuenta)


@app.post("/api/correos/vistos/todos")
def marcar_todos_los_correos_vistos() -> dict[str, Any]:
    """«Marcar todos como vistos»: todo lo recibido hasta ahora queda visto para este usuario. Los «Sin extraer» siguen
    contando como pendientes (eso lo decide la pantalla con los estados de extracción)."""
    from .repos import vistos

    usuario, cuenta = _vistos_de_la_cuenta()
    repositorios.correos_vistos.marcar_todos(usuario, cuenta)
    return vistos.estado(repositorios.correos_vistos, usuario, cuenta)


@app.get("/api/clasificaciones")
def obtener_clasificaciones() -> dict[str, Any]:
    return clasificaciones.leer(_cuenta_correo())


@app.put("/api/clasificaciones/{message_id}")
def poner_clasificacion(message_id: str, payload: ClasificacionRequest) -> dict[str, Any]:
    email = _email_de(message_id)
    try:
        return clasificaciones.poner(email, message_id, payload)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


@app.delete("/api/clasificaciones/{message_id}")
def quitar_clasificacion(message_id: str) -> dict[str, bool]:
    """Vuelve a la clasificación automática."""
    email = _email_de(message_id)
    try:
        clasificaciones.quitar(email, message_id)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    return {"automatica": True}


@app.post("/api/clasificaciones/migrar")
def migrar_clasificaciones(payload: MigracionRequest) -> dict[str, Any]:
    """Migración única desde el navegador: no sobrescribe y un segundo intento no cambia nada."""
    email = _cuenta_correo()
    try:
        return clasificaciones.migrar(email, payload)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error


# --- Extracción automática -----------------------------------------------------------------------

class AutomaticoRequest(BaseModel):
    activo: bool


@app.get("/api/automatico/estado")
def estado_automatico() -> dict[str, Any]:
    return automatico.estado(_cuenta_correo())


@app.put("/api/automatico")
def configurar_automatico(payload: AutomaticoRequest) -> dict[str, Any]:
    """Activa o pausa la extracción automática. La primera activación fija desde cuándo se procesan correos."""
    email = _cuenta_actual()
    try:
        return automatico.configurar(email, payload.activo)
    except OSError as error:
        logger.exception("No se pudo guardar el estado de la extraccion automatica")
        raise HTTPException(status_code=500, detail=f"No se pudo guardar la configuracion: {error}") from error


class IntervaloRequest(BaseModel):
    valor: float = Field(gt=0, le=24 * 60)
    unidad: Literal["minutos", "horas"] = "minutos"


@app.put("/api/automatico/intervalo")
def configurar_intervalo(payload: IntervaloRequest) -> dict[str, Any]:
    """Cada cuánto corre el ciclo automático (de 1 minuto a 24 horas). Aplica al siguiente ciclo, sin reiniciar."""
    email = _cuenta_actual()
    try:
        programacion.guardar(minutos_de(payload.valor, payload.unidad))
    except IntervaloInvalido as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except OSError as error:
        logger.exception("No se pudo guardar el intervalo del ciclo automatico")
        raise HTTPException(status_code=500, detail=f"No se pudo guardar el intervalo: {error}") from error
    automatico.reprogramar()
    logger.info("Intervalo del ciclo automatico: %s minutos", programacion.minutos())
    return automatico.estado(email)


class EnvioAutomaticoRequest(BaseModel):
    envio_activo: bool
    solo_si_cuadra: bool = True


@app.put("/api/automatico/envio")
def configurar_envio_automatico(payload: EnvioAutomaticoRequest) -> dict[str, Any]:
    """Envío automático a SaveData de lo que extraiga el proceso automático. Encenderlo exige SAVEDATA_URL."""
    email = _cuenta_actual()
    try:
        return automatico.configurar_envio(email, payload.envio_activo, payload.solo_si_cuadra)
    except ValueError as error:
        raise HTTPException(status_code=409, detail={"code": "savedata_sin_configurar", "message": str(error)}) from error
    except OSError as error:
        logger.exception("No se pudo guardar la configuracion del envio automatico")
        raise HTTPException(status_code=500, detail=f"No se pudo guardar la configuracion: {error}") from error


@app.post("/api/automatico/revisar")
def revisar_automatico() -> dict[str, Any]:
    """"Revisar ahora": adelanta la siguiente revisión. Nunca envía nada a SaveData."""
    email = _cuenta_correo()
    if not automatico.revisar_ahora(email):
        raise HTTPException(status_code=409, detail={"code": "revision_en_curso", "message": "Ya hay una revision en curso."})
    return automatico.estado(email)


class AvisosLeidosRequest(BaseModel):
    # Sin ids se marcan todos.
    ids: list[str] | None = None


@app.post("/api/automatico/avisos/leidos")
def marcar_avisos_leidos(payload: AvisosLeidosRequest) -> dict[str, Any]:
    """Marca como leídos los avisos de la extracción automática (campanita)."""
    email = _cuenta_correo()
    try:
        return automatico.marcar_avisos_leidos(email, payload.ids)
    except OSError as error:
        logger.exception("No se pudieron marcar los avisos")
        raise HTTPException(status_code=500, detail=f"No se pudieron marcar los avisos: {error}") from error


# --- Configuración de campos (se define una vez por cuenta) --------------------------------------

MAX_ARCHIVO_EJEMPLO = 20 * 1024 * 1024


@app.get("/api/configuracion/campos")
def obtener_campos_configurados() -> dict[str, Any]:
    return plantillas.leer(_cuenta_actual())


@app.put("/api/configuracion/campos")
def guardar_campos_configurados(payload: PlantillaRequest) -> dict[str, Any]:
    email = _cuenta_actual()
    try:
        return plantillas.guardar(email, payload)
    except OSError as error:
        logger.exception("No se pudo guardar la configuracion de campos")
        raise HTTPException(status_code=500, detail=f"No se pudo guardar la configuracion de campos: {error}") from error


@app.post("/api/configuracion/campos/sugerir")
async def sugerir_campos(request: Request, filename: str = Query("ejemplo.pdf", max_length=255), tipo: str = Query("", max_length=100)) -> dict[str, Any]:
    """Sugerencias de campos a partir de un estado de cuenta de ejemplo (PDF o imagen) enviado como cuerpo binario.

    Se reutilizan las sugerencias de la extracción (las mismas de "+ Campo"); la IA nunca inventa campos. El archivo
    solo vive en memoria durante la petición: no se escribe en disco ni se envía a SaveData.
    """
    await run_in_threadpool(_cuenta_actual)
    declarado = request.headers.get("content-length")
    if declarado and declarado.isdigit() and int(declarado) > MAX_ARCHIVO_EJEMPLO:
        raise HTTPException(status_code=413, detail="El archivo de ejemplo admite hasta 20 MB.")
    data = await request.body()
    if not data:
        raise HTTPException(status_code=422, detail="Elige un estado de cuenta de ejemplo (PDF o imagen).")
    if len(data) > MAX_ARCHIVO_EJEMPLO:
        raise HTTPException(status_code=413, detail="El archivo de ejemplo admite hasta 20 MB.")
    media_type = (tipo or request.headers.get("content-type") or "application/octet-stream").split(";")[0].strip().lower()
    try:
        resultado = await run_in_threadpool(gemini.extract_document, data, media_type, filename)
    except GeminiUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except GeminiRequestError as error:
        raise HTTPException(status_code=error.status_code, detail={"code": error.code, "message": str(error), "retryable": error.retryable}) from error
    except Exception as error:
        logger.exception("No se pudieron sugerir campos del archivo de ejemplo")
        raise HTTPException(status_code=502, detail=f"No se pudo leer el archivo de ejemplo: {error}") from error
    return {"sugerencias": sugerencias_para_configurar(resultado)}


# --- Tipos de documento ---------------------------------------------------------------------------

def _conteos(email: str) -> tuple[dict[str, int], dict[str, int]]:
    por_tipo: dict[str, int] = {}
    por_estructura: dict[str, int] = {}
    for entrada in almacen.listar(email):
        tipo_documento = entrada.get("tipo_documento") or {"tipo_id": TIPO_EC_ID}
        if tipo_documento.get("tipo_id"):
            por_tipo[tipo_documento["tipo_id"]] = por_tipo.get(tipo_documento["tipo_id"], 0) + 1
        if tipo_documento.get("estructura_id"):
            por_estructura[tipo_documento["estructura_id"]] = por_estructura.get(tipo_documento["estructura_id"], 0) + 1
    return por_tipo, por_estructura


DIAS_RESUMEN = 30


def _documentos_con_envio(email: str) -> list[dict[str, Any]]:
    """Documentos guardados con su tipo y su estado de envío (etiqueta y motivo), más recientes primero."""
    ec = tipos.obtener(email, TIPO_EC_ID) or {}
    try:
        registro = automatico.registro_adjuntos(email)
    except Exception:
        logger.exception("No se pudo leer el registro del proceso automatico")
        registro = {}
    documentos = []
    for entrada in almacen.listar(email):
        tipo_documento = entrada.get("tipo_documento") or {
            "tipo_id": TIPO_EC_ID, "codigo": ec.get("codigo"), "nombre": ec.get("nombre"), "color": ec.get("color"), "contable": True,
            "metodo": None, "confianza": None, "requiere_revision": False, "motivo": None,
        }
        try:
            completo = almacen.leer_completo(email, entrada["messageId"], entrada["partId"]) or {}
        except Exception:
            completo = {}
        clave = f"{entrada['messageId']}__{entrada['partId']}"
        documentos.append({**entrada, "tipo_documento": tipo_documento, "estado_envio": estado_envio({**completo, "tipo_documento": tipo_documento}, registro.get(clave))})
    documentos.sort(key=lambda item: item.get("creado") or item.get("actualizado") or "", reverse=True)
    return documentos


def _resumen_por_tipo(documentos: list[dict[str, Any]], dias: int = DIAS_RESUMEN, ahora: datetime | None = None) -> dict[str, dict[str, int]]:
    """Últimos ``dias`` días por tipo: recibidos, enviados (automáticamente, al configurar, a mano), pendientes,
    no enviados (requieren revisión) y con error."""
    desde = (ahora or datetime.now(timezone.utc)) - timedelta(days=dias)
    resumen: dict[str, dict[str, int]] = {}
    for documento in documentos:
        try:
            fecha = datetime.fromisoformat(str(documento.get("creado") or documento.get("actualizado") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if fecha.tzinfo is None:
            fecha = fecha.replace(tzinfo=timezone.utc)
        if fecha < desde or (ahora is not None and fecha > ahora):
            continue
        cuenta = resumen.setdefault(documento["tipo_documento"].get("tipo_id") or "", {
            "recibidos": 0, "enviados_automatico": 0, "enviados_configurar": 0, "enviados_manual": 0, "pendientes": 0, "no_enviados": 0, "con_error": 0})
        cuenta["recibidos"] += 1
        envio = documento["estado_envio"]
        if envio["estado"] == "enviado":
            cuenta[f"enviados_{envio.get('origen') or 'manual'}"] += 1
        else:
            cuenta[envio["filtro"]] += 1
    return resumen


def _tipos_publicos(email: str) -> dict[str, Any]:
    por_tipo, por_estructura = _conteos(email)
    resumen = _resumen_por_tipo(_documentos_con_envio(email))
    vacio = {"recibidos": 0, "enviados_automatico": 0, "enviados_configurar": 0, "enviados_manual": 0, "pendientes": 0, "no_enviados": 0, "con_error": 0}
    lista = [{
        **tipo,
        "documentos": por_tipo.get(tipo["id"], 0),
        "estructuras": [{**estructura, "documentos": por_estructura.get(estructura["id"], 0)} for estructura in tipo.get("estructuras") or []],
        "resumen_envios": {"dias": DIAS_RESUMEN, **(resumen.get(tipo["id"]) or vacio)},
    } for tipo in tipos.leer(email)]
    return {"tipos": lista, "umbral_confianza": UMBRAL_CONFIANZA}


def _error_tipos(error: Exception) -> HTTPException:
    if isinstance(error, KeyError):
        return HTTPException(status_code=404, detail="El tipo o la estructura no existe.")
    return HTTPException(status_code=409, detail={"code": "conflicto_tipos", "message": str(error)})


@app.get("/api/tipos")
def listar_tipos() -> dict[str, Any]:
    return _tipos_publicos(_cuenta_actual())


@app.post("/api/tipos")
def crear_tipo(payload: TipoRequest) -> dict[str, Any]:
    email = _cuenta_actual()
    try:
        tipo = tipos.guardar_tipo(email, payload)
    except ConflictoTipos as error:
        raise _error_tipos(error) from error
    return {"tipo": tipo, **_tipos_publicos(email)}


@app.put("/api/tipos/{tipo_id}")
def editar_tipo(tipo_id: str, payload: TipoRequest) -> dict[str, Any]:
    email = _cuenta_actual()
    try:
        tipo = tipos.guardar_tipo(email, payload, tipo_id)
    except (ConflictoTipos, KeyError) as error:
        raise _error_tipos(error) from error
    return {"tipo": tipo, **_tipos_publicos(email)}


class VersionNuevaRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    estructura_id: str | None = Field(default=None, max_length=64)
    campos: list[dict[str, Any]] = Field(min_length=1, max_length=30)
    nota: str | None = Field(default=None, max_length=300)


class VersionActivaRequest(BaseModel):
    version: int = Field(ge=1, le=999)


class CompararRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    attachmentId: str | None = Field(default=None, max_length=512)


class ReprocesarVersionRequest(CompararRequest):
    version: int = Field(ge=1, le=999)


@app.post("/api/tipos/{tipo_id}/versiones")
def crear_version(tipo_id: str, payload: VersionNuevaRequest) -> dict[str, Any]:
    """«Tienes 5 campos, la IA encontró 10. ¿Agregar?»: crea una versión nueva de la estructura (v1 → v2) sin borrar la anterior."""
    email = _cuenta_actual()
    try:
        resultado = tipos.nueva_version(email, tipo_id, payload.estructura_id, payload.campos, nota=payload.nota)
    except (ConflictoTipos, KeyError) as error:
        raise _error_tipos(error) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {**resultado, **_tipos_publicos(email)}


@app.put("/api/tipos/{tipo_id}/estructuras/{estructura_id}/version-activa")
def elegir_version(tipo_id: str, estructura_id: str, payload: VersionActivaRequest) -> dict[str, Any]:
    email = _cuenta_actual()
    try:
        tipos.activar_version(email, tipo_id, estructura_id, payload.version)
    except KeyError as error:
        raise HTTPException(status_code=404, detail="No existe esa estructura o esa version.") from error
    return _tipos_publicos(email)


@app.post("/api/extracciones/{message_id}/{part_id}/comparar")
def comparar_con_ia(message_id: str, part_id: str, payload: CompararRequest) -> dict[str, Any]:
    """«Comparar con IA»: reglas y Gemini sobre el mismo documento, lado a lado."""
    _ids_validos(message_id, part_id)
    email = _email_de(message_id, part_id)
    try:
        return _automatico_de(message_id).comparar(email, message_id, part_id, payload.attachmentId)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error.args[0]) if error.args else "No se encontro el documento.") from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except GeminiUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except GeminiRequestError as error:
        raise HTTPException(status_code=error.status_code, detail={"code": error.code, "message": str(error), "retryable": error.retryable}) from error
    except GmailNotConnectedError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error


@app.post("/api/extracciones/{message_id}/{part_id}/reprocesar-version")
def reprocesar_con_version(message_id: str, part_id: str, payload: ReprocesarVersionRequest) -> dict[str, Any]:
    """Reprocesa el documento con otra versión de los campos de su estructura (reemplaza la extracción; queda en borrador)."""
    _ids_validos(message_id, part_id)
    email = _email_de(message_id, part_id)
    try:
        return _automatico_de(message_id).reprocesar_version(email, message_id, part_id, payload.version, payload.attachmentId)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error.args[0]) if error.args else "No existe esa version.") from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (ConflictoVersion, EnvioEnCurso) as error:
        raise HTTPException(status_code=409, detail="El documento cambio mientras se reprocesaba; recargalo.") from error
    except GeminiUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except GeminiRequestError as error:
        raise HTTPException(status_code=error.status_code, detail={"code": error.code, "message": str(error), "retryable": error.retryable}) from error


# --- Mapeo manual: estructura del cuerpo de cada tipo de documento (Fase C2) ------------------------------

def _error_cuerpo(error: Exception) -> HTTPException:
    if isinstance(error, (CuerpoInvalido, ConectorInvalido)):
        return HTTPException(status_code=error.status_code, detail={"code": error.code, "message": str(error)})
    raise error


def _tipo_y_campos(email: str, tipo_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """El tipo (con los campos de su versión activa) y lo que se puede asignar a una propiedad."""
    tipo = tipos.obtener(email, tipo_id)
    if tipo is None:
        raise HTTPException(status_code=404, detail="El tipo de documento ya no existe.")
    if tipo.get("contable"):
        configurados = plantillas.efectiva(email)
    else:
        configurados, _numero = campos_version(tipo)
        # Aviso de siniestro: sus campos son las plantillas del catálogo de tipos de siniestro, no los del tipo.
        configurados = _con_campos_catalogo(email, tipo, list(configurados))
        tipo = {**tipo, "campos": configurados}
    return tipo, campos_disponibles(tipo, list(configurados))


def _con_campos_catalogo(email: str, tipo: dict[str, Any] | None, configurados: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``configurados`` más los campos de las plantillas activas del catálogo de tipos de siniestro (sin repetir id), si
    el tipo es el «Aviso de siniestro». Si el catálogo no se puede leer se quedan los del tipo (y se registra)."""
    if not usa_catalogo(tipo):
        return configurados
    try:
        del_catalogo = siniestros.campos_plantillas(email)
    except Exception:
        logger.exception("No se pudieron leer las plantillas de los tipos de siniestro")
        return configurados
    ids = {str(campo["id"]) for campo in configurados}
    return [*configurados, *(campo for campo in del_catalogo if str(campo["id"]) not in ids)]


def _documentos_del_tipo(email: str, tipo_id: str, limite: int = 30, *, siniestro: str = "") -> list[dict[str, Any]]:
    """Extracciones guardadas de este tipo, para la vista previa con datos reales (más recientes primero). ``siniestro``:
    solo los avisos de ese tipo de siniestro."""
    lista = [entrada for entrada in almacen.listar(email)
             if ((entrada.get("tipo_documento") or {}).get("tipo_id") or TIPO_EC_ID) == tipo_id
             and (not siniestro or _siniestro_de(entrada) == siniestro)]
    lista.sort(key=lambda entrada: entrada.get("actualizado") or entrada.get("creado") or "", reverse=True)
    return [{"messageId": entrada["messageId"], "partId": entrada["partId"], "filename": entrada.get("filename", ""), "estado": entrada.get("estado"),
             "actualizado": entrada.get("actualizado")} for entrada in lista[:limite]]


# --- Catálogo de tipos de siniestro (Aviso de siniestro). Solo administradores ---------------------------------------

def _error_siniestros(error: Exception) -> HTTPException:
    if isinstance(error, KeyError):
        return HTTPException(status_code=404, detail="El tipo de siniestro o la versión no existe.")
    if isinstance(error, FaltaMigracionSiniestros):
        return HTTPException(status_code=503, detail={"code": "falta_migracion", "message": str(error)})
    return HTTPException(status_code=409, detail={"code": "conflicto_siniestros", "message": str(error)})


def _catalogo(trabajo: Any) -> dict[str, Any]:
    email = _cuenta_actual()
    try:
        resultado = trabajo(email)
        return {**({"tipo_siniestro": resultado} if resultado is not None else {}), "tipos_siniestro": siniestros.listar(email)}
    except (KeyError, SiniestroInvalido, FaltaMigracionSiniestros) as error:
        raise _error_siniestros(error) from error


@app.get("/api/siniestros")
def listar_siniestros() -> dict[str, Any]:
    return _catalogo(lambda email: None)


@app.post("/api/siniestros")
def crear_siniestro(payload: TipoSiniestroRequest) -> dict[str, Any]:
    return _catalogo(lambda email: siniestros.guardar(email, payload))


@app.put("/api/siniestros/{clave}")
def editar_siniestro(clave: str, payload: TipoSiniestroRequest) -> dict[str, Any]:
    return _catalogo(lambda email: siniestros.guardar(email, payload, clave))


@app.post("/api/siniestros/{clave}/versiones")
def version_siniestro(clave: str, payload: PlantillaSiniestroRequest) -> dict[str, Any]:
    """Guarda la plantilla del tipo de siniestro como la versión siguiente (v1 → v2) y la deja activa."""
    return _catalogo(lambda email: siniestros.nueva_version(email, clave, payload.campos, nota=payload.nota))


@app.put("/api/siniestros/{clave}/version-activa")
def activar_version_siniestro(clave: str, payload: VersionActivaRequest) -> dict[str, Any]:
    return _catalogo(lambda email: siniestros.activar_version(email, clave, payload.version))


_CLAVE_SINIESTRO = re.compile(r"^[a-z0-9-]{1,40}$")


def _siniestro_pedido(email: str, tipo: dict[str, Any], siniestro: str | None) -> tuple[str, list[dict[str, Any]]]:
    """(clave, campos de su plantilla activa) del tipo de siniestro pedido en ``?siniestro=``; ('', []) si no se pidió.
    Solo el «Aviso de siniestro» tiene estructura por tipo de siniestro, y el tipo de siniestro debe existir."""
    if not siniestro:
        return "", []
    if not usa_catalogo(tipo) or not _CLAVE_SINIESTRO.match(siniestro):
        raise HTTPException(status_code=422, detail="Solo el Aviso de siniestro tiene estructura por tipo de siniestro.")
    try:
        entrada = siniestros.obtener(email, siniestro)
    except KeyError as error:
        raise HTTPException(status_code=404, detail="El tipo de siniestro ya no existe.") from error
    except FaltaMigracionSiniestros as error:
        raise _error_siniestros(error) from error
    return siniestro, campos_activos_siniestro(entrada)[0]


@app.get("/api/tipos/{tipo_id}/cuerpo")
def obtener_cuerpo(tipo_id: str, siniestro: str | None = None) -> dict[str, Any]:
    """Conector, estructura activa y versiones del tipo. Con ``?siniestro=<clave>`` (Aviso de siniestro), los de ese tipo
    de siniestro y solo los campos de su plantilla; si aún no tiene configuración propia (``respaldo``), la compartida."""
    email = _cuenta_actual()
    tipo, campos = _tipo_y_campos(email, tipo_id)
    clave, de_la_plantilla = _siniestro_pedido(email, tipo, siniestro)
    try:
        respaldo = bool(clave) and not cuerpos.propio(email, tipo_id, clave)
        cuerpo = {**cuerpos.obtener(email, tipo_id), "version_activa": None, "versiones": []} if respaldo else cuerpos.obtener(email, tipo_id, clave)
    except CuerpoInvalido as error:
        raise _error_cuerpo(error) from error
    if clave:
        campos = campos_disponibles(tipo, de_la_plantilla)
    return {**cuerpo, "campos": campos, "seccion": (tipo.get("seccion") or {}).get("nombre"), "contable": bool(tipo.get("contable")),
            "datos_sistema": [{"id": clave_dato, "nombre": nombre} for clave_dato, nombre in DATOS_SISTEMA.items()],
            "documentos": _documentos_del_tipo(email, tipo_id, siniestro=clave), "siniestro": clave or None, "respaldo": respaldo}


@app.put("/api/tipos/{tipo_id}/cuerpo")
def guardar_cuerpo(tipo_id: str, payload: CuerpoRequest, siniestro: str | None = None) -> dict[str, Any]:
    """Guarda el conector y la estructura; si la estructura cambió crea la versión siguiente (v1, v2…) y la deja activa.
    Con ``?siniestro=<clave>``, la del tipo de siniestro (la primera vez crea su v1, aunque sea igual a la compartida)."""
    email = _cuenta_actual()
    tipo, _campos = _tipo_y_campos(email, tipo_id)
    clave, _plantilla = _siniestro_pedido(email, tipo, siniestro)
    try:
        return {**cuerpos.guardar(email, tipo_id, payload, clave), "siniestro": clave or None, "respaldo": False}
    except (CuerpoInvalido, ConectorInvalido) as error:
        raise _error_cuerpo(error) from error


@app.get("/api/tipos/{tipo_id}/cuerpo/versiones/{numero}")
def version_cuerpo(tipo_id: str, numero: int, siniestro: str | None = None) -> dict[str, Any]:
    email = _cuenta_actual()
    tipo, _campos = _tipo_y_campos(email, tipo_id)
    clave, _plantilla = _siniestro_pedido(email, tipo, siniestro)
    try:
        return cuerpos.version(email, tipo_id, numero, clave)
    except CuerpoInvalido as error:
        raise _error_cuerpo(error) from error


class VersionActivaCuerpoRequest(BaseModel):
    numero: int = Field(ge=1)


@app.put("/api/tipos/{tipo_id}/cuerpo/version-activa")
def activar_version_cuerpo(tipo_id: str, payload: VersionActivaCuerpoRequest, siniestro: str | None = None) -> dict[str, Any]:
    email = _cuenta_actual()
    tipo, _campos = _tipo_y_campos(email, tipo_id)
    clave, _plantilla = _siniestro_pedido(email, tipo, siniestro)
    try:
        return {**cuerpos.activar(email, tipo_id, payload.numero, clave), "siniestro": clave or None, "respaldo": False}
    except CuerpoInvalido as error:
        raise _error_cuerpo(error) from error


class VistaPreviaCuerpoRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    conector_id: str | None = Field(default=None, max_length=40)
    raiz_xml: str = Field(default="Documento", max_length=60)
    estructura: Estructura
    messageId: str = Field(min_length=1, max_length=200)
    partId: str = Field(min_length=1, max_length=100)


@app.post("/api/tipos/{tipo_id}/cuerpo/vista-previa")
def vista_previa_cuerpo(tipo_id: str, payload: VistaPreviaCuerpoRequest) -> dict[str, Any]:
    """La estructura (aunque no se haya guardado) armada con los datos de un documento ya extraído. No envía nada."""
    _ids_validos(payload.messageId, payload.partId)
    email = _email_de(payload.messageId, payload.partId)
    tipo, campos = _tipo_y_campos(email, tipo_id)
    documento = almacen.leer_completo(email, payload.messageId, payload.partId)
    if documento is None:
        raise HTTPException(status_code=404, detail="Ese documento no tiene una extracción guardada.")
    configurados = plantillas.efectiva(email) if tipo.get("contable") else list(tipo.get("campos") or [])
    normalizado = aplicar_plantilla(migrar_columnas_unicas(documento), configurados)
    resultado = armar_cuerpo(payload.estructura.model_dump(mode="json"), normalizado, tipo=tipo, campos=campos, sistema=datos_sistema(documento, tipo))
    conector = conectores.obtener(payload.conector_id) if payload.conector_id else None
    formato = (conector or {}).get("formato", "json")
    texto = cuerpo_final(resultado["valor"], conector, payload.raiz_xml) if conector else json.dumps(resultado["valor"], ensure_ascii=False)
    return {**resultado, "texto": texto, "formato": formato, "conector": (conector or {}).get("nombre"), "filename": documento.get("filename")}


@app.post("/api/tipos/{tipo_id}/estructuras")
def crear_estructura(tipo_id: str, payload: EstructuraRequest) -> dict[str, Any]:
    email = _cuenta_actual()
    try:
        tipos.guardar_estructura(email, tipo_id, payload)
    except (ConflictoTipos, KeyError) as error:
        raise _error_tipos(error) from error
    return _tipos_publicos(email)


@app.put("/api/tipos/{tipo_id}/estructuras/{estructura_id}")
def editar_estructura(tipo_id: str, estructura_id: str, payload: EstructuraRequest) -> dict[str, Any]:
    email = _cuenta_actual()
    try:
        tipos.guardar_estructura(email, tipo_id, payload, estructura_id)
    except (ConflictoTipos, KeyError) as error:
        raise _error_tipos(error) from error
    return _tipos_publicos(email)


@app.post("/api/tipos/{tipo_id}/restaurar-plantilla")
def restaurar_plantilla(tipo_id: str) -> dict[str, Any]:
    """Restaurar campos predeterminados: agrega los campos de la plantilla que falten, sin borrar ni renombrar."""
    email = _cuenta_actual()
    try:
        tipo, agregados = tipos.restaurar_plantilla(email, tipo_id)
    except (ConflictoTipos, KeyError) as error:
        raise _error_tipos(error) from error
    return {"tipo": tipo, "agregados": agregados, **_tipos_publicos(email)}


class SugerenciaEstructuraRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    aseguradora: str = Field(min_length=1, max_length=120)
    clave: str = Field(min_length=1, max_length=200)


@app.post("/api/tipos/{tipo_id}/sugerencias/{accion}")
def resolver_sugerencia_estructura(tipo_id: str, accion: str, payload: SugerenciaEstructuraRequest) -> dict[str, Any]:
    """Aviso de estructura: "agregar" pone el dato en el tipo; "ignorar" no lo vuelve a sugerir para esa aseguradora."""
    if accion not in ("agregar", "ignorar"):
        raise HTTPException(status_code=404, detail="Acción desconocida.")
    email = _cuenta_actual()
    try:
        tipo = tipos.resolver_sugerencia(email, tipo_id, payload.aseguradora, payload.clave, accion)
    except (ConflictoTipos, KeyError) as error:
        raise _error_tipos(error) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"tipo": tipo, **_tipos_publicos(email)}


@app.get("/api/tipos/documentos")
def documentos_recibidos(limit: int = Query(50, ge=1, le=200)) -> dict[str, Any]:
    """Últimos documentos guardados con su tipo detectado, cómo se detectó y su estado (más recientes primero)."""
    email = _cuenta_actual()
    # Cada documento trae su estado de envío ("Enviado automáticamente", "Pendiente de envío…", "No se envió: …").
    return {"documentos": _documentos_con_envio(email)[:limit], "umbral_confianza": UMBRAL_CONFIANZA}


class SugerirTipoRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    messageId: str = Field(min_length=1, max_length=200)
    attachmentId: str = Field(min_length=1, max_length=4000)
    nombre_tipo: str = Field(default="Documento", max_length=80)
    seccion: str | None = Field(default=None, max_length=60)
    # Campos que ya tiene el tipo (su plantilla): la IA los busca y solo sugiere los que no estén.
    campos: list[str] = Field(default_factory=list, max_length=30)


@app.post("/api/tipos/sugerir")
def sugerir_campos_tipo(payload: SugerirTipoRequest) -> dict[str, Any]:
    """La IA lee el documento y propone campos con un ejemplo de su valor y si van "Una vez" o en la sección."""
    _email_de(payload.messageId)
    try:
        data, media_type, filename = _cliente_de(payload.messageId).attachment(payload.messageId, payload.attachmentId)
        resultado = gemini.extract_document(data, media_type, filename, campos_solicitados=payload.campos, tipo={"nombre": payload.nombre_tipo or "Documento", "seccion": payload.seccion or ""})
    except GmailNotConnectedError as error:
        raise HTTPException(status_code=401, detail=str(error)) from error
    except GmailRateLimitError as error:
        raise _rate_limited(error) from error
    except GmailAttachmentError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except GeminiUnavailableError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except GeminiRequestError as error:
        raise HTTPException(status_code=error.status_code, detail={"code": error.code, "message": str(error), "retryable": error.retryable}) from error
    ya = {comparable(nombre) for nombre in payload.campos}
    sugerencias = [item for item in sugerencias_para_configurar(resultado) if comparable(item["nombre"]) not in ya]
    return {"sugerencias": sugerencias, "aseguradora": resultado.get("aseguradora") or None}


class TipoNuevoRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    nombre: str = Field(min_length=1, max_length=80)
    codigo: str = Field(min_length=1, max_length=5)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    seccion: str | None = Field(default=None, max_length=60)


class ReglasDocumentoRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    remitente: str | None = Field(default=None, max_length=254)
    aseguradora: str | None = Field(default=None, max_length=120)


class ConfigurarDocumentoRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    messageId: str = Field(min_length=1, max_length=200)
    partId: str = Field(min_length=1, max_length=200)
    attachmentId: str | None = Field(default=None, max_length=4000)
    # Paso 1: un tipo existente o uno nuevo.
    tipo_id: str | None = Field(default=None, max_length=64)
    nuevo: TipoNuevoRequest | None = None
    # Paso 2: reglas para reconocerlo la próxima vez; la estructura toma el nombre de la aseguradora.
    reglas: ReglasDocumentoRequest = Field(default_factory=ReglasDocumentoRequest)
    nombre_estructura: str | None = Field(default=None, max_length=120)
    # Paso 3: la lista final de campos del tipo.
    campos: list[CampoPlantilla] = Field(default_factory=list, max_length=30)
    extraer_y_enviar: bool = False


@app.post("/api/tipos/configurar-documento")
def configurar_con_documento(payload: ConfigurarDocumentoRequest) -> dict[str, Any]:
    """Crea o actualiza el tipo, agrega las reglas a su estructura y guarda los campos. Con ``extraer_y_enviar``
    vuelve a extraer el documento con la configuración nueva y lo envía a SaveData; si no, solo le asigna el tipo."""
    _ids_validos(payload.messageId, payload.partId)
    email = _email_de(payload.messageId, payload.partId)
    try:
        if payload.nuevo is not None:
            seccion = {"nombre": payload.nuevo.seccion} if payload.nuevo.seccion and payload.nuevo.seccion.strip() else None
            campos = payload.campos if seccion else [campo.model_copy(update={"alcance": "documento"}) for campo in payload.campos]
            tipo = tipos.guardar_tipo(email, TipoRequest(nombre=payload.nuevo.nombre, codigo=payload.nuevo.codigo, color=payload.nuevo.color or tipos.color_libre(email), seccion=seccion, campos=campos))
        else:
            actual = tipos.obtener(email, payload.tipo_id)
            if actual is None:
                raise KeyError(payload.tipo_id)
            tipo = tipos.guardar_tipo(email, TipoRequest(nombre=actual["nombre"], codigo=actual["codigo"], color=actual.get("color") or "#7c3aed", seccion=actual.get("seccion"), campos=payload.campos), actual["id"])
        remitente = payload.reglas.remitente.strip().lower() if payload.reglas.remitente else None
        aseguradora = (payload.reglas.aseguradora or "").strip() or None
        nombre_estructura = (payload.nombre_estructura or aseguradora or (remitente.split("@", 1)[-1] if remitente else "") or "Predeterminada").strip()
        estructura = tipos.agregar_reglas(email, tipo["id"], nombre_estructura=nombre_estructura, remitente=remitente, aseguradora=aseguradora)
    except (ConflictoTipos, KeyError) as error:
        raise _error_tipos(error) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    tipo = tipos.obtener(email, tipo["id"]) or tipo
    resultado: dict[str, Any] = {"tipo": tipo, "estructura": estructura, "documento": None, "envio": None, "motivos": [], "mensaje": None}
    if payload.extraer_y_enviar:
        try:
            resultado.update(_automatico_de(payload.messageId).reprocesar(email, payload.messageId, payload.partId, tipo["id"], attachment_id=payload.attachmentId, enviar=True))
        except GmailNotConnectedError as error:
            raise HTTPException(status_code=401, detail=str(error)) from error
        except GmailRateLimitError as error:
            raise _rate_limited(error) from error
        except GeminiUnavailableError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        except GeminiRequestError as error:
            raise HTTPException(status_code=error.status_code, detail={"code": error.code, "message": str(error), "retryable": error.retryable}) from error
        except (ConflictoVersion, EnvioEnCurso) as error:
            raise HTTPException(status_code=409, detail="El documento cambió o se está enviando; vuelve a intentarlo.") from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
    else:
        resultado["documento"] = _asignar_tipo(email, payload.messageId, payload.partId, tipo, estructura)
    return {**resultado, **_tipos_publicos(email)}


def _asignar_tipo(email: str, message_id: str, part_id: str, tipo: dict[str, Any], estructura: dict[str, Any] | None) -> dict[str, Any] | None:
    """Asigna el tipo elegido a la extracción guardada (sin volver a extraer): deja de pedir configuración."""
    def cambio(documento: dict[str, Any] | None) -> dict[str, Any]:
        if documento is None:
            raise KeyError("sin_documento")
        anterior = documento.get("tipo_documento") or {}
        deteccion = deteccion_manual(tipo, anterior.get("aseguradora") or "")
        if estructura is not None:
            deteccion.update(estructura_id=estructura["id"], estructura=estructura["nombre"], estructura_version=estructura.get("version"))
        deteccion["remitente"] = anterior.get("remitente")
        return {**documento, "tipo_documento": deteccion, "version": int(documento.get("version") or 0) + 1, "actualizado": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    try:
        return almacen.actualizar(email, message_id, part_id, cambio)
    except KeyError:
        return None
