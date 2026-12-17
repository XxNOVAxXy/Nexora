import type { CampoExtra, Resumen, SugerenciaCampo, Transaccion } from '../types'
import type { FormatoNumerico, ValidacionContable } from './contabilidad'
import type { TipoDocumentoDetectado } from './tiposDocumentoApi'
import type { ConfiguracionAviso } from './avisoSiniestro'
import { automatica } from './sesionFetch'

import { API_URL } from './apiBase'

export type EstadoExtraccion = 'borrador' | 'revisado' | 'enviado'

export type ProblemasRevision = {
  cuadra: boolean | null
  diferencias: number
  dudosos: number
  invalidos: number
  en_revision: number
  validacion_incompleta: boolean
  total: number
}

/** Extracción revisada tal como la persiste el backend (fuente de verdad). */
export type ExtraccionGuardada = {
  schema: number
  messageId: string
  partId: string
  attachmentId: string | null
  filename: string
  estado: EstadoExtraccion
  version: number
  creado: string
  actualizado: string
  revisado_en: string | null
  revisado_con_problemas: boolean
  enviado_en: string | null
  /** Historial auditado de envíos a SaveData (se conserva aunque el documento se edite después). */
  envios: IntentoEnvio[]
  modelo: string | null
  prompt_version: string | null
  formato_numerico: FormatoNumerico | null
  resumen: Resumen
  transacciones: Transaccion[]
  /** Ausentes en documentos guardados antes de las columnas adicionales. */
  campos_extra?: CampoExtra[]
  sugerencias_campos?: SugerenciaCampo[]
  validacion: ValidacionContable
  problemas: ProblemasRevision
  /** Tipo de documento; ausente en documentos de antes de los tipos (son estados de cuenta). */
  tipo_documento?: TipoDocumentoDetectado
  /** Solo en la respuesta de guardar un Aviso de siniestro: campos nuevos que el backend agregó a la plantilla y a la
   * estructura del cuerpo de su tipo de siniestro. */
  configuracion_aviso?: ConfiguracionAviso
}

/** no_existe: se actualizó un registro que alguien borró en SaveData. */
export type ResultadoIntento = 'exito' | 'error' | 'incierto' | 'en_curso' | 'no_existe'

/** Un intento de envío a SaveData, tal como queda auditado en el backend. */
export type IntentoEnvio = {
  id: string
  /** enviar (por defecto en intentos viejos) o eliminar de SaveData. */
  accion?: 'enviar' | 'eliminar'
  iniciado_en: string
  terminado_en: string | null
  resultado: ResultadoIntento
  url: string
  /** Cuerpo exacto enviado: {"data": "<JSON interno>"}. */
  cuerpo: string
  http_status: number | null
  respuesta: string | null
  error: string | null
  /** null en una eliminación. */
  sucursal: number | null
  articulo: string | null
  carga_inicial: boolean | null
  totales: { abonos: string; cargos: string } | null
  version_extraccion: number
  reenvio: boolean
  /** Se envió como actualización del mismo Id. */
  actualizacion?: boolean
  /** Se volvió a agregar después de que SaveData lo reportó borrado. */
  agregado_de_nuevo?: boolean
  /** Lo envió el proceso automático. */
  automatico?: boolean
  /** Conector al que se mandó (Fase C3); sin él, el SaveData de siempre. */
  conector?: { id: string; nombre: string; formato: 'json' | 'xml' } | null
  /** Aviso de siniestro: el tipo de siniestro y el origen de la estructura con que se mandó. */
  siniestro?: { id: string; nombre: string } | null
  estructura?: { estructura: 'propia' | 'respaldo' | 'ninguna'; conector: 'propio' | 'respaldo' | 'por_defecto'; version: number | null } | null
  /** Versión de la estructura del cuerpo con que se armó (null: formato de siempre). */
  version_cuerpo?: number | null
  /** Petición enviada: método, URL y headers (los sensibles ocultos). */
  peticion?: { metodo: string; url: string; headers: Record<string, string>; cuerpo: string | null } | null
  /** Llamada guardada para reenviarla tal como fue creada (sin los valores de los headers sensibles). */
  llamada?: { conector_id: string | null; metodo: string; url: string; formato: 'json' | 'xml'; headers: Record<string, string>; headers_sensibles: string[]; cuerpo: string | null } | null
  /** Es un reenvío de este intento. */
  reenvio_de?: string | null
  modo_reenvio?: 'tal_cual' | 'regenerar' | null
  /** Qué había cambiado en el conector al reenviar. */
  conector_cambio?: string[] | null
}

export type EntradaListado = {
  messageId: string
  partId: string
  filename: string
  estado: EstadoExtraccion
  version: number
  actualizado: string
  cuadra: boolean | null
  problemas: number
}

export type SolicitudGuardado = {
  /** Versión sobre la que se editó; null para crear. Si no coincide con la guardada, el backend responde 409. */
  version_base: number | null
  estado: 'borrador' | 'revisado'
  confirmar_problemas: boolean
  resumen?: Resumen
  transacciones: Transaccion[]
  formato_numerico: FormatoNumerico | null
  modelo: string | null
  prompt_version: string | null
  filename: string
  attachmentId: string | null
  campos_extra?: CampoExtra[]
  sugerencias_campos?: SugerenciaCampo[]
  /** Sin tipo, el backend conserva el que ya tenía el documento. */
  tipo_documento?: TipoDocumentoDetectado
}

export class ErrorApi extends Error {
  constructor(message: string, readonly status: number | null, readonly code: string | null, readonly detalle: unknown) {
    super(message)
    this.name = 'ErrorApi'
  }
}

type DetalleError = string | { code?: string; message?: string } | { msg?: string; loc?: unknown[] }[] | undefined

function mensajeDeDetalle(detalle: DetalleError, status: number): string {
  if (typeof detalle === 'string') return detalle
  // Pydantic antepone "Value error, " a los mensajes de nuestros validadores: se quita para que se lean bien.
  if (Array.isArray(detalle)) return `Datos inválidos: ${detalle.map((item) => (item.msg ?? 'valor inválido').replace(/^Value error, /, '')).join('; ')}`
  return detalle?.message ?? `La API respondió con ${status}.`
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_URL}${path}`, { ...init, headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) } })
  } catch {
    throw new ErrorApi('No se pudo contactar el backend FastAPI.', null, 'red', null)
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: DetalleError } | null
    const detalle = body?.detail
    const code = detalle && typeof detalle === 'object' && !Array.isArray(detalle) ? detalle.code ?? null : null
    throw new ErrorApi(mensajeDeDetalle(detalle, response.status), response.status, code, detalle)
  }
  return response.json() as Promise<T>
}

const ruta = (messageId: string, partId: string) => `/extracciones/${encodeURIComponent(messageId)}/${encodeURIComponent(partId)}`

export const extraccionesApi = {
  /** null si el documento no tiene extracción guardada (404). */
  obtener: async (messageId: string, partId: string): Promise<ExtraccionGuardada | null> => {
    try {
      return await request<ExtraccionGuardada>(ruta(messageId, partId))
    } catch (error) {
      if (error instanceof ErrorApi && error.status === 404) return null
      throw error
    }
  },
  guardar: (messageId: string, partId: string, solicitud: SolicitudGuardado) =>
    request<ExtraccionGuardada>(ruta(messageId, partId), { method: 'PUT', body: JSON.stringify(solicitud) }),
  listar: ({ automatica: esAutomatica = false }: { automatica?: boolean } = {}) =>
    request<{ cuentaId: string; extracciones: EntradaListado[] }>('/extracciones', esAutomatica ? automatica() : undefined),
}
