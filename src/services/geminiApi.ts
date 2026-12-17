import type { Resumen, ResultadoCampo, SugerenciaCampo, Transaccion } from '../types'
import type { FormatoNumerico, ValidacionContable } from './contabilidad'
import type { CampoPlantilla } from './plantillaCampos'
import type { TipoDocumentoDetectado } from './tiposDocumentoApi'

import { API_URL } from './apiBase'
import { errorDeRed } from './fallaRed'

/** Resultado guardado de la llamada mínima de prueba a un modelo (con la key guardada). */
export type PruebaModelo = {
  ok: boolean
  latencia_ms: number | null
  codigo: string | null
  mensaje: string
  fecha: string
}

export type GeminiStatus = {
  /** Proveedor de IA ("gemini", "anthropic" u "openai"). */
  proveedor?: string
  /** Si este proveedor es el activo (uno solo a la vez). */
  activo?: boolean
  /** false: el proveedor no ha tenido una prueba correcta con una API key real («Sin verificar con una llave real»). */
  verificado?: boolean
  /** Todos los proveedores: cuál está activo, cuáles tienen key y cuáles ya se verificaron. */
  proveedores?: { id: string; activo: boolean; configurado: boolean; verificado: boolean }[]
  configured: boolean
  enabled: boolean
  model: string
  maskedKey: string | null
  /** Modelos de respaldo elegidos (hasta 2); null = configuración de antes (respaldos del servidor). */
  respaldos?: string[] | null
  /** Última prueba de cada modelo con la key guardada: estado y latencia. */
  pruebas?: Record<string, PruebaModelo>
  /** El ciclo automático compara el mapeo manual con la IA (encendido por defecto). */
  compararAuto?: boolean
  /** Estado de la llave: `llave_invalida` = el proveedor respondió 401/403 (aviso persistente hasta corregirla). */
  estado?: 'sin_llave' | 'sin_probar' | 'ok' | 'llave_invalida'
  estadoMensaje?: string | null
  estadoFecha?: string | null
}

/** «Buscar modelos»: los modelos que la key puede usar para generar contenido (texto, imágenes y PDF). */
export type ModelosEncontrados = {
  proveedor: string
  modelos: { id: string; nombre: string; descartado: boolean; motivo: string | null }[]
  clave: 'escrita' | 'guardada'
}

/** Registro de llamadas a la IA, resumido por modelo (sin contenido ni llaves). */
export type ResumenLlamadasIa = {
  dias: number
  resumen: { proveedor: string; modelo: string; llamadas: number; exitos: number; tasa_exito: number; ms_promedio: number | null; ms_promedio_ok: number | null; errores: Record<string, number> }[]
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
  /** Sin `proveedor`, el activo; con él, lo guardado de ese proveedor. */
  status: (proveedor?: string) => request<GeminiStatus>(`/gemini/status${proveedor ? `?proveedor=${encodeURIComponent(proveedor)}` : ''}`),
  /** Sin `apiKey` (o vacía) el backend conserva la key guardada: así se cambia solo el modelo. Sin `respaldos`, conserva los guardados. */
  save: (apiKey: string, model: string, respaldos?: string[], proveedor = 'gemini') => {
    const key = apiKey.trim()
    return request<GeminiStatus>('/gemini/config', { method: 'POST', body: JSON.stringify({ proveedor, model, ...(key ? { apiKey: key } : {}), ...(respaldos ? { respaldos } : {}) }) })
  },
  /** «Buscar modelos» con la key escrita o, si va vacía, con la guardada. No guarda nada. */
  buscarModelos: (apiKey: string, proveedor = 'gemini') => {
    const key = apiKey.trim()
    return request<ModelosEncontrados>('/gemini/modelos/buscar', { method: 'POST', body: JSON.stringify({ proveedor, ...(key ? { apiKey: key } : {}) }) })
  },
  /** Confiabilidad por modelo en los últimos `dias` (registro de llamadas). */
  llamadas: (dias = 7) => request<ResumenLlamadasIa>(`/gemini/llamadas?dias=${dias}&limite=1`),
  disable: () => request<GeminiStatus>('/gemini/config', { method: 'DELETE' }),
  /** Interruptor «Comparar automáticamente con IA». */
  compararAuto: (activo: boolean) => request<GeminiStatus>('/gemini/comparar-auto', { method: 'PUT', body: JSON.stringify({ activo }) }),
  /** Llamada mínima de prueba al modelo con la key escrita o, si va vacía, con la guardada. Guarda estado y latencia. */
  probar: (apiKey: string, model: string, proveedor = 'gemini') => {
    const key = apiKey.trim()
    return request<PruebaConexionIa>('/gemini/probar', { method: 'POST', body: JSON.stringify({ proveedor, model, ...(key ? { apiKey: key } : {}) }) })
  },
  /** `forzar` ignora la caché del backend (re-extracción); `signal` cancela la petición al cambiar de documento. */
  /** `campos` son los nombres de las columnas manuales que Gemini debe buscar en el documento. */
  /** Sin `tipoId` el backend detecta el tipo (reglas o IA); con `tipoId` extrae con ese tipo. */
  extract: (messageId: string, attachmentId: string, { forzar = false, signal, campos = [], tipoId = null }: { forzar?: boolean; signal?: AbortSignal; campos?: string[]; tipoId?: string | null } = {}) =>
    request<GeminiExtractionResponse>('/gemini/extract', { method: 'POST', body: JSON.stringify({ messageId, attachmentId, forzar, ...(campos.length > 0 ? { campos_solicitados: campos } : {}), ...(tipoId ? { tipo_id: tipoId } : { detectar: true }) }), signal }),
  /** "Llenar con IA": busca una sola columna para las filas actuales, sin re-extraer los movimientos. */
  llenarCampo: (messageId: string, attachmentId: string, nombre: string, filas: FilaParaCampo[]) =>
    request<RespuestaLlenarCampo>('/gemini/campos', { method: 'POST', body: JSON.stringify({ messageId, attachmentId, nombre, filas }) }),
}
