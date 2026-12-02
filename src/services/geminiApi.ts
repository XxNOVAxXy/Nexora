import type { Resumen, ResultadoCampo, SugerenciaCampo, Transaccion } from '../types'
import type { FormatoNumerico, ValidacionContable } from './contabilidad'
import type { CampoPlantilla } from './plantillaCampos'
import type { TipoDocumentoDetectado } from './tiposDocumentoApi'

import { API_URL } from './apiBase'
import { errorDeRed } from './fallaRed'

export type GeminiStatus = {
  /** Proveedor de IA (por ahora solo "gemini"). */
  proveedor?: string
  configured: boolean
  enabled: boolean
  model: string
  maskedKey: string | null
  /** El ciclo automático compara el mapeo manual con la IA (encendido por defecto). */
  compararAuto?: boolean
}

export type GeminiExtractionResponse = {
  filename: string
  model: string
  /** Versión del prompt con que se extrajo; se guarda junto a la extracción. */
  prompt_version: string
  formato_numerico: FormatoNumerico | null
  resumen: Resumen
  transacciones: Transaccion[]
  validacion: ValidacionContable
  /** Campos que la IA encontró en el documento y no están entre los estándar (como máximo 8). */
  sugerencias_campos?: SugerenciaCampo[]
  /** Lo que encontró la IA para cada columna manual que se le pidió buscar. */
  resultados_campos?: ResultadoCampo[]
  warnings: string[]
  /** Tipo de documento detectado (o el elegido con `tipoId`). */
  tipo_documento?: TipoDocumentoDetectado
  /** Campos del tipo cuando no es Estado de cuenta (Estado de cuenta usa la configuración de campos de siempre). */
  campos_tipo?: CampoPlantilla[] | null
  /** Aseguradora (o emisor) que la IA leyó en el documento. */
  aseguradora?: string
}

/** Resultado de «Probar conexión»: nunca incluye la key. */
export type PruebaConexionIa = {
  ok: boolean
  proveedor: string
  modelo: string
  latencia_ms: number | null
  codigo: string | null
  mensaje: string
  clave: 'escrita' | 'guardada'
}

/** Respuesta de "Llenar con IA": valores por índice de las filas enviadas, o un valor único del documento. */
export type RespuestaLlenarCampo = {
  nombre: string
  encontrado: boolean
  valores: { indice: number; valor: string }[]
  valor_documento?: string
}

/** «Modelos disponibles»: la lista real de la API y si el modelo configurado y sus alternativas existen. */
export type ModelosIa = {
  disponibles: { id: string; nombre: string }[]
  modelos: { id: string; rol: 'configurado' | 'alternativa'; existe: boolean }[]
  /** Modelos que ya no se intentan en esta sesión del backend (respondieron 404 / no existen), con el motivo. */
  descartados: Record<string, string>
  timeout_segundos: number
}

export type FilaParaCampo = Pick<Transaccion, 'fecha' | 'concepto' | 'referencia' | 'cargo' | 'abono'>

const SIN_BACKEND = 'No se pudo contactar FastAPI para la extracción con Gemini.'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const pedir = () => fetch(`${API_URL}${path}`, { ...init, headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) } })
  let response: Response
  try {
    response = await pedir()
  } catch (error) {
    if (init?.signal?.aborted) throw error
    // Sin respuesta no significa backend apagado: se comprueba antes de decirlo (ver fallaRed.ts).
    const fallo = await errorDeRed(path === '/gemini/extract' ? 'la extracción con Gemini' : 'la consulta a la IA', SIN_BACKEND)
    // Una consulta (GET) se repite una vez si el backend sí responde; una extracción no (no se gasta otra llamada a la IA).
    if (fallo.message === SIN_BACKEND || (init?.method ?? 'GET') !== 'GET') throw fallo
    try {
      response = await pedir()
    } catch {
      throw fallo
    }
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: string | { message?: string } } | null
    const detail = typeof body?.detail === 'string' ? body.detail : body?.detail?.message
    throw new Error(detail ?? `La API respondió con ${response.status}.`)
  }
  return response.json() as Promise<T>
}

export const geminiApi = {
  status: () => request<GeminiStatus>('/gemini/status'),
  /** Sin `apiKey` (o vacía) el backend conserva la key guardada: así se cambia solo el modelo. */
  save: (apiKey: string, model: string) => {
    const key = apiKey.trim()
    return request<GeminiStatus>('/gemini/config', { method: 'POST', body: JSON.stringify(key ? { apiKey: key, model } : { model }) })
  },
  disable: () => request<GeminiStatus>('/gemini/config', { method: 'DELETE' }),
  /** Interruptor «Comparar automáticamente con IA». */
  compararAuto: (activo: boolean) => request<GeminiStatus>('/gemini/comparar-auto', { method: 'PUT', body: JSON.stringify({ activo }) }),
  /** «Probar conexión»: con la key escrita o, si va vacía, con la guardada. No guarda nada. */
  probar: (apiKey: string, model: string) => {
    const key = apiKey.trim()
    return request<PruebaConexionIa>('/gemini/probar', { method: 'POST', body: JSON.stringify(key ? { apiKey: key, model } : { model }) })
  },
  /** Consulta la lista de modelos de la API con la key guardada (no gasta tokens). */
  modelos: () => request<ModelosIa>('/gemini/modelos'),
  /** `forzar` ignora la caché del backend (re-extracción); `signal` cancela la petición al cambiar de documento. */
  /** `campos` son los nombres de las columnas manuales que Gemini debe buscar en el documento. */
  /** Sin `tipoId` el backend detecta el tipo (reglas o IA); con `tipoId` extrae con ese tipo. */
  extract: (messageId: string, attachmentId: string, { forzar = false, signal, campos = [], tipoId = null }: { forzar?: boolean; signal?: AbortSignal; campos?: string[]; tipoId?: string | null } = {}) =>
    request<GeminiExtractionResponse>('/gemini/extract', { method: 'POST', body: JSON.stringify({ messageId, attachmentId, forzar, ...(campos.length > 0 ? { campos_solicitados: campos } : {}), ...(tipoId ? { tipo_id: tipoId } : { detectar: true }) }), signal }),
  /** "Llenar con IA": busca una sola columna para las filas actuales, sin re-extraer los movimientos. */
  llenarCampo: (messageId: string, attachmentId: string, nombre: string, filas: FilaParaCampo[]) =>
    request<RespuestaLlenarCampo>('/gemini/campos', { method: 'POST', body: JSON.stringify({ messageId, attachmentId, nombre, filas }) }),
}
