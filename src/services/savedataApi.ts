/**
 * Envío a SaveData a través del backend. El navegador nunca contacta SaveData directamente:
 * el backend construye el cuerpo, lo envía y audita cada intento.
 */
import type { EstadoEnvioAutomatico } from './automaticoApi'
import { ErrorApi, type EstadoExtraccion, type ExtraccionGuardada, type IntentoEnvio, type ResultadoIntento } from './extraccionesApi'

import { API_URL } from './apiBase'

/** ``articulo``: opcional (no va en ningún cuerpo; solo queda en el historial del intento). */
export type DatosEnvio = { articulo?: string; carga_inicial: boolean }

export type VistaPreviaEnvio = {
  /** Cuerpo exacto que se enviaría a SaveData. */
  cuerpo: string
  interno: {
    /** Id fijo del documento: es el mismo en cada reenvío para que SaveData actualice ese registro. */
    Id: string | null
    /** true si el documento ya se había enviado antes. */
    Actualizacion: boolean
    Archivo: string | null
    Resumen: Record<string, string>
    /** Campos "Una vez" (datos del documento): {"Nombre del campo": valor}; null si no se encontró. */
    Datos: Record<string, string | null>
    /** Campos fijos más los campos "En cada movimiento" con su nombre (null si están vacíos). */
    Transacciones: ({ fecha: string; concepto: string; referencia: string; cargo: string; abono: string; saldo: string } & Record<string, string | null>)[]
    Validacion: { cuadra: boolean | null; suma_cargos: string; suma_abonos: string }
  }
  totales: { abonos: string; cargos: string } | null
  version: number
  estado: string
  url_configurada: boolean
  puede_enviar: boolean
  motivos: string[]
  requiere_confirmar_reenvio: boolean
  envio_previo: IntentoEnvio | null
  /** El último envío regresó que SaveData ya no tiene el registro (lo borraron). */
  borrado_en_savedata: boolean
  /** Lo eliminamos de SaveData desde Nexora: el siguiente envío es un alta nueva. */
  eliminado_de_savedata: boolean
  /** SaveData tiene este documento y se puede eliminar. */
  puede_eliminar: boolean
  /** Conector al que se mandaría (el del tipo de documento) y la versión de su estructura del cuerpo. */
  conector?: { id: string; nombre: string; metodo: string; formato: 'json' | 'xml'; url: string; version_cuerpo: number | null } | null
  /** Petición que se mandaría (headers sensibles ocultos). */
  peticion?: { metodo: string; url: string; headers: Record<string, string>; cuerpo: string | null } | null
  /** Obligatorios de la estructura del cuerpo que el documento no tiene: no se envía. */
  faltantes?: string[]
  /** Aviso de siniestro: el tipo de siniestro con que se manda (null si el documento no tiene uno). */
  siniestro?: SiniestroEnvio | null
  /** Aviso de siniestro: si la estructura y el conector son los del tipo de siniestro o el respaldo compartido. */
  estructura?: OrigenCuerpoEnvio | null
  /** Aviso de siniestro: datos que ninguna propiedad de la estructura usa, agregados al final de la raíz. */
  agregados_auto?: AgregadoAuto[]
  /** Avisos al armar el cuerpo con la estructura (p. ej. una llave agregada con sufijo para no pisar otra). */
  advertencias?: string[]
}

/** Dato agregado automáticamente al final del cuerpo: su llave en el cuerpo y el campo del documento de donde sale. */
export type AgregadoAuto = { llave: string; campo: string; nombre: string }

export type SiniestroEnvio = { id: string; nombre: string }
/** propia/propio: la del tipo de siniestro; respaldo: la compartida del Aviso de siniestro; ninguna: formato de siempre. */
export type OrigenCuerpoEnvio = { estructura: 'propia' | 'respaldo' | 'ninguna'; conector: 'propio' | 'respaldo' | 'por_defecto'; version: number | null }

/** «Tipo de siniestro · Estructura · Conector» del Aviso de siniestro, en palabras. */
export function textoOrigenAviso(siniestro: SiniestroEnvio | null | undefined, origen: OrigenCuerpoEnvio, conector: string | null): string {
  const version = origen.version ? ` v${origen.version}` : ''
  const estructura = origen.estructura === 'propia' ? `propia de ${siniestro?.nombre ?? 'su tipo de siniestro'}${version}`
    : origen.estructura === 'respaldo' ? `respaldo compartido del Aviso de siniestro${version}` : 'sin estructura (formato de siempre)'
  const deConector = origen.conector === 'propio' ? 'propio' : origen.conector === 'respaldo' ? 'respaldo compartido' : 'por defecto'
  return `Tipo de siniestro: ${siniestro?.nombre ?? 'sin elegir'} · Estructura: ${estructura} · Conector: ${conector ?? '—'} (${deConector})`
}

/** Un intento en el historial de envíos, con los campos que se mandaron vacíos. */
export type IntentoHistorial = {
  id: string
  iniciado_en: string
  terminado_en: string | null
  resultado: ResultadoIntento
  sucursal: number | null
  articulo: string | null
  error: string | null
  accion: 'enviar' | 'eliminar'
  reenvio: boolean
  agregado_de_nuevo: boolean
  version_extraccion: number | null
  /** Campos que llegaron a SaveData como null ("RFC", "Folio (3 mov.)"). */
  faltantes: string[]
  /** Lo envió el proceso automático. */
  automatico?: boolean
  /** Conector al que se mandó (null: el SaveData de siempre, antes de los conectores). */
  conector?: string | null
}

/** Estado del envío automático de un documento, tal como lo deja el backend en el documento. */
export type EnvioAutomaticoDocumento = {
  estado: EstadoEnvioAutomatico
  intentos: number | null
  error: string | null
  motivos: string[] | null
  problemas: string[] | null
  actualizado: string | null
}

/** Un documento enviado a SaveData (historial). */
export type DocumentoEnviado = {
  id: string | null
  messageId: string
  partId: string
  filename: string
  estado: EstadoExtraccion
  version: number
  enviado_en: string | null
  /** Se editó después del último intento: SaveData todavía no tiene esos cambios. */
  modificado_tras_envio: boolean
  /** presente | borrado (lo borraron en SaveData) | eliminado (lo eliminamos desde Nexora) | nunca */
  en_savedata: 'nunca' | 'presente' | 'borrado' | 'eliminado'
  /** null si nunca se envió (p. ej. el envío automático lo dejó en "Requiere revisión"). */
  ultimo: IntentoHistorial | null
  intentos: IntentoHistorial[]
  envio_automatico?: EnvioAutomaticoDocumento | null
}

type RespuestaEnvio = { resultado: 'exito'; mensaje: string; intento: IntentoEnvio; extraccion: ExtraccionGuardada }

/** Petición tal como se ve (headers sensibles ocultos). */
export type PeticionPublica = { metodo: string; url: string; headers: Record<string, string>; cuerpo: string | null }

/** Lo que se repetiría al reenviar un intento y si su conector cambió desde entonces. */
export type VistaReenvio = {
  intento_id: string
  conector: { id: string | null; nombre: string }
  /** La llamada tal como fue creada (null si ya no se puede repetir así; ver motivo_tal_cual). */
  llamada: PeticionPublica | null
  motivo_tal_cual: string | null
  conector_cambio: boolean
  /** Qué cambió en el conector ("Método: PUT → POST"). */
  cambios: string[]
  /** La misma llamada regenerada con la configuración actual del conector. */
  regenerada: PeticionPublica | null
  motivo_regenerar: string | null
  modo_predeterminado: 'tal_cual'
  resultado_original: ResultadoIntento
}

export type ModoReenvio = 'tal_cual' | 'regenerar'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_URL}${path}`, { ...init, headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) } })
  } catch (error) {
    // Cancelado o vencido desde la pantalla: quien llamó decide el mensaje.
    if (init?.signal?.aborted) throw error
    throw new ErrorApi('No se pudo contactar el backend FastAPI.', null, 'red', null)
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null
    const detalle = body?.detail
    const mensaje = typeof detalle === 'string' ? detalle
      : Array.isArray(detalle) ? `Datos inválidos: ${detalle.map((item: { msg?: string }) => item.msg ?? 'valor inválido').join('; ')}`
      : (detalle as { message?: string } | undefined)?.message ?? `La API respondió con ${response.status}.`
    const code = detalle && typeof detalle === 'object' && !Array.isArray(detalle) ? (detalle as { code?: string }).code ?? null : null
    throw new ErrorApi(mensaje, response.status, code, detalle)
  }
  return response.json() as Promise<T>
}

const ruta = (messageId: string, partId: string) => `/extracciones/${encodeURIComponent(messageId)}/${encodeURIComponent(partId)}/enviar`

export const savedataApi = {
  historial: () => request<{ documentos: DocumentoEnviado[] }>('/envios'),
  vistaPrevia: (messageId: string, partId: string, datos: DatosEnvio, signal?: AbortSignal) =>
    request<VistaPreviaEnvio>(`${ruta(messageId, partId)}/vista-previa`, { method: 'POST', body: JSON.stringify(datos), signal }),
  /** Pide a SaveData borrar el registro de este documento (mismo Id). */
  eliminar: (messageId: string, partId: string, signal?: AbortSignal) =>
    request<{ resultado: 'eliminado'; mensaje: string; intento: IntentoEnvio; extraccion: ExtraccionGuardada }>(`/extracciones/${encodeURIComponent(messageId)}/${encodeURIComponent(partId)}/eliminar`, { method: 'POST', body: JSON.stringify({ confirmar: true }), signal }),
  enviar: (messageId: string, partId: string, datos: DatosEnvio & { version_base: number; confirmar_reenvio: boolean; agregar_de_nuevo?: boolean }) =>
    request<RespuestaEnvio>(ruta(messageId, partId), { method: 'POST', body: JSON.stringify(datos) }),
  /** Qué llamada se repetiría al reenviar ese intento. No contacta al servicio. */
  vistaReenvio: (messageId: string, partId: string, intentoId: string) =>
    request<VistaReenvio>(`/extracciones/${encodeURIComponent(messageId)}/${encodeURIComponent(partId)}/reenvio/${encodeURIComponent(intentoId)}`),
  /** Repite la llamada guardada (tal_cual) o la regenera con la configuración actual del conector. */
  reenviar: (messageId: string, partId: string, intentoId: string, modo: ModoReenvio) =>
    request<RespuestaEnvio>(`/extracciones/${encodeURIComponent(messageId)}/${encodeURIComponent(partId)}/reenviar`, { method: 'POST', body: JSON.stringify({ intento_id: intentoId, modo, confirmar: true }) }),
}

export type ResultadoEnvio =
  | { ok: true; mensaje: string; intento: IntentoEnvio; extraccion: ExtraccionGuardada }
  | { ok: false; tipo: 'requiere_confirmar_reenvio' | 'no_existe' | 'incierto' | 'error' | 'conflicto'; mensaje: string; intento?: IntentoEnvio; extraccion?: ExtraccionGuardada }

/** Solo es éxito si el backend confirmó HTTP 200 + code 200 de SaveData. Los fallos traen la extracción ya auditada. */
export async function ejecutarEnvio(enviar: () => Promise<RespuestaEnvio>): Promise<ResultadoEnvio> {
  try {
    const respuesta = await enviar()
    if (respuesta?.resultado !== 'exito' || !respuesta.extraccion || !respuesta.intento) return { ok: false, tipo: 'error', mensaje: 'El backend respondió sin confirmar el envío.' }
    return { ok: true, mensaje: respuesta.mensaje, intento: respuesta.intento, extraccion: respuesta.extraccion }
  } catch (error) {
    if (error instanceof ErrorApi) {
      const detalle = (error.detalle ?? {}) as { intento?: IntentoEnvio; extraccion?: ExtraccionGuardada }
      const tipo = error.code === 'requiere_confirmar_reenvio' ? 'requiere_confirmar_reenvio' : error.code === 'savedata_no_existe' ? 'no_existe' : error.code === 'savedata_incierto' ? 'incierto' : error.code === 'conflicto_version' ? 'conflicto' : 'error'
      return { ok: false, tipo, mensaje: error.message, intento: detalle.intento, extraccion: detalle.extraccion }
    }
    return { ok: false, tipo: 'error', mensaje: error instanceof Error ? error.message : 'No se pudo enviar al servicio.' }
  }
}

export type ResultadoEliminacion =
  | { ok: true; mensaje: string; extraccion: ExtraccionGuardada }
  | { ok: false; mensaje: string; incierto: boolean; cancelado?: boolean; extraccion?: ExtraccionGuardada }

/** El backend corta la eliminación a los 10 s; la pantalla deja de esperar a los 15 s por si el backend no contesta. */
export const LIMITE_ELIMINAR_MS = 15_000
export const MENSAJE_ELIMINAR_CANCELADO = 'Dejaste de esperar. La petición ya había salido: el resultado aparecerá en el historial en unos segundos.'
export const MENSAJE_ELIMINAR_SIN_RESPUESTA = 'El backend no respondió en 15 s. Revisa el historial antes de volver a intentar.'

/** Eliminar del servicio: éxito si lo borró o ya no lo tenía. Los fallos traen la extracción auditada. */
export async function ejecutarEliminacion(messageId: string, partId: string, signal?: AbortSignal): Promise<ResultadoEliminacion> {
  try {
    const respuesta = await savedataApi.eliminar(messageId, partId, signal)
    if (respuesta?.resultado !== 'eliminado' || !respuesta.extraccion) return { ok: false, mensaje: 'El backend respondió sin confirmar la eliminación.', incierto: false }
    return { ok: true, mensaje: respuesta.mensaje, extraccion: respuesta.extraccion }
  } catch (error) {
    if (signal?.aborted) {
      const cancelado = signal.reason === 'cancelado'
      return { ok: false, mensaje: cancelado ? MENSAJE_ELIMINAR_CANCELADO : MENSAJE_ELIMINAR_SIN_RESPUESTA, incierto: !cancelado, cancelado }
    }
    if (error instanceof ErrorApi) {
      const detalle = (error.detalle ?? {}) as { extraccion?: ExtraccionGuardada }
      return { ok: false, mensaje: error.message, incierto: error.code === 'savedata_incierto', extraccion: detalle.extraccion }
    }
    return { ok: false, mensaje: error instanceof Error ? error.message : 'No se pudo eliminar del servicio.', incierto: false }
  }
}

export type EstadoEnServicio = 'nunca' | 'presente' | 'borrado' | 'eliminado'

/** Lo que el servicio tiene del documento según su historial (igual que estado_en_savedata del backend). */
export function estadoEnServicio(envios: readonly { accion?: string; resultado: ResultadoIntento }[]): EstadoEnServicio {
  let estado: EstadoEnServicio = 'nunca'
  for (const intento of envios) {
    if ((intento.accion ?? 'enviar') === 'eliminar') {
      if (intento.resultado === 'exito' || intento.resultado === 'no_existe') estado = 'eliminado'
    } else if (intento.resultado === 'exito' || intento.resultado === 'incierto' || intento.resultado === 'en_curso') estado = 'presente'
    else if (intento.resultado === 'no_existe') estado = 'borrado'
  }
  return estado
}

/** Por qué «Eliminar» está apagado (texto de ayuda al pasar el cursor), o null si se puede usar. */
export function motivoNoEliminar(estado: EstadoEnServicio, ocupado: { esta?: boolean; otra?: string | null; enviando?: boolean } = {}): string | null {
  if (ocupado.esta) return 'Ya se está eliminando este documento: espera la respuesta o pulsa «Cancelar».'
  if (ocupado.otra) return `Hay otra eliminación en curso («${ocupado.otra}»): espera a que termine o cancélala.`
  if (ocupado.enviando) return 'Hay un envío en curso para este documento: espera a que termine.'
  if (estado === 'nunca') return 'No hay nada que eliminar: este documento no tiene un envío que haya llegado al servicio.'
  if (estado === 'eliminado') return 'Ya se eliminó del servicio. Si lo envías de nuevo, se agrega como nuevo.'
  if (estado === 'borrado') return 'El servicio ya no tiene este documento: respondió que no existe.'
  return null
}

/** Texto del resultado de un intento: una eliminación dice si se eliminó (nunca «Borrado en SaveData»). */
export function textoResultadoIntento(intento: { accion?: string; resultado: ResultadoIntento }, etiquetas: Record<ResultadoIntento, { texto: string }>): string {
  if (intento.accion === 'eliminar') {
    if (intento.resultado === 'exito' || intento.resultado === 'no_existe') return 'Eliminado'
    if (intento.resultado === 'error') return 'No se eliminó'
    if (intento.resultado === 'incierto') return 'Eliminación incierta'
  }
  return etiquetas[intento.resultado].texto
}
