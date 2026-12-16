/** Mapeo manual (Fase C2): estructura del cuerpo de cada tipo de documento, su conector y sus versiones. */
import { request } from './extraccionesApi'
import type { CampoDisponible, Estructura, OpcionSistema } from './cuerpoEstructura'

export type VersionCuerpo = { numero: number; nota: string | null; creado: string | null }

export type CuerpoTipo = {
  conector_id: string | null
  raiz_xml: string
  version_activa: number | null
  /** La estructura de la versión activa ({propiedades: []} si nunca se guardó). */
  estructura: Estructura
  versiones: VersionCuerpo[]
  /** Lo que se puede asignar a una propiedad (campos del tipo; en EC también las columnas fijas). */
  campos: CampoDisponible[]
  seccion: string | null
  contable: boolean
  datos_sistema: OpcionSistema[]
  /** Extracciones guardadas de este tipo, para la vista previa con datos reales. */
  documentos: { messageId: string; partId: string; filename: string; estado: string | null; actualizado: string | null }[]
  /** Aviso de siniestro: la clave del tipo de siniestro de esta configuración (null = la del tipo de documento). */
  siniestro?: string | null
  /** El tipo de siniestro aún no tiene configuración propia: se muestra la compartida; guardar crea su v1. */
  respaldo?: boolean
}

export type VistaPreviaReal = { valor: unknown; texto: string; formato: 'json' | 'xml'; faltantes: string[]; advertencias: string[]; conector: string | null; filename: string | null }

const ruta = (tipoId: string) => `/tipos/${encodeURIComponent(tipoId)}/cuerpo`
/** ``?siniestro=<clave>``: la configuración de ese tipo de siniestro (Aviso de siniestro). */
const conSiniestro = (camino: string, siniestro?: string | null) => (siniestro ? `${camino}?siniestro=${encodeURIComponent(siniestro)}` : camino)

export const cuerposApi = {
  obtener: (tipoId: string, siniestro?: string | null) => request<CuerpoTipo>(conSiniestro(ruta(tipoId), siniestro)),
  guardar: (tipoId: string, datos: { conector_id: string | null; raiz_xml: string; estructura: Estructura; nota: string | null }, siniestro?: string | null) =>
    request<CuerpoTipo & { version_nueva: number | null }>(conSiniestro(ruta(tipoId), siniestro), { method: 'PUT', body: JSON.stringify(datos) }),
  version: (tipoId: string, numero: number, siniestro?: string | null) => request<{ numero: number; estructura: Estructura; nota: string | null; creado: string | null }>(conSiniestro(`${ruta(tipoId)}/versiones/${numero}`, siniestro)),
  activar: (tipoId: string, numero: number, siniestro?: string | null) => request<CuerpoTipo>(conSiniestro(`${ruta(tipoId)}/version-activa`, siniestro), { method: 'PUT', body: JSON.stringify({ numero }) }),
  vistaPrevia: (tipoId: string, datos: { conector_id: string | null; raiz_xml: string; estructura: Estructura; messageId: string; partId: string }) =>
    request<VistaPreviaReal>(`${ruta(tipoId)}/vista-previa`, { method: 'POST', body: JSON.stringify(datos) }),
}
