import { API_URL } from './apiBase'
import { request } from './extraccionesApi'
import type { EstadoComparacion } from './compararResultados'

export type CampoMapeado = { nombre: string; alcance: 'documento' | 'movimiento'; valor: string | null; filas_con_valor?: number }
export type FilaFlujo = { campo: string; manual: string; ia: string; estado: EstadoComparacion; cuenta: boolean }
export type DecisionComparacion = 'sin_diferencias' | 'enviar_con_manual' | 'detener' | 'sin_comparar'
type NoDisponible = { disponible: false; motivo: string }

export type FlujoDocumento = {
  message_id: string
  part_id: string
  pasos: {
    documento: { nombre: string; mime: string | null; recibido_en: string | null; remitente: string | null; asunto: string | null; origen: 'automatico' | 'manual'; diagnostico: string | null; original_disponible: boolean }
    mapeo: NoDisponible | {
      disponible: true; tipo: { id: string | null; nombre: string | null; codigo: string | null }; modo: 'manual' | 'ia' | null; version_campos: number | null
      metodo_deteccion: string | null; encontrados: number | null; total_campos: number | null; faltantes: string[]; campos: CampoMapeado[]; movimientos: number; estado: string; version: number
    }
    ia: NoDisponible | {
      disponible: true; fuente: 'comparacion' | 'extraccion'; modelo: string | null; fecha: string | null; origen: string | null
      valores: { nombre: string; valor: string }[]; encontrados: number | null; sugerencias: { nombre: string; ejemplo?: string }[]; nota?: string
    }
    comparacion: NoDisponible | {
      disponible: true; filas: FilaFlujo[]; resumen: Partial<Record<EstadoComparacion, number>>; diferencias: string[]; sugerencias: { nombre: string; ejemplo?: string }[]
      decision: DecisionComparacion | null; texto_decision: string | null; si_difiere: string | null; origen: string | null; fecha: string | null
    }
    objeto: NoDisponible | {
      disponible: true; fuente: 'envio' | 'vista_previa'; interno: Record<string, unknown> | null; fecha?: string | null; resultado?: string | null
      /** Conector al que se mandó (o se mandaría) y la versión de la estructura del cuerpo. */
      conector?: string | null; version_cuerpo?: number | null
      puede_enviar?: boolean; motivos?: string[]; nota?: string
    }
    envio: {
      estado: string; etiqueta: string; motivo: string | null; fecha?: string | null
      intentos: { id: string; fecha: string | null; resultado: string; http_status: number | null; respuesta: string | null; error: string | null; origen: string | null; conector?: string | null }[]
      automatico: { estado: string | null; motivos: string[]; error: string | null } | null
    }
  }
}

const ruta = (messageId: string, partId: string) => `${encodeURIComponent(messageId)}/${encodeURIComponent(partId)}`

/** Dirección de la vista de flujo de un documento. */
export const urlFlujo = (messageId: string, partId: string) => `/flujo/${ruta(messageId, partId)}`

export const flujoApi = {
  obtener: (messageId: string, partId: string) => request<FlujoDocumento>(`/documentos/${ruta(messageId, partId)}/flujo`),
  urlOriginal: (messageId: string, partId: string) => `${API_URL}/documentos/${ruta(messageId, partId)}/original`,
}
