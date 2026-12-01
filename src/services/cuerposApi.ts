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
}

export type VistaPreviaReal = { valor: unknown; texto: string; formato: 'json' | 'xml'; faltantes: string[]; advertencias: string[]; conector: string | null; filename: string | null }

const ruta = (tipoId: string) => `/tipos/${encodeURIComponent(tipoId)}/cuerpo`

export const cuerposApi = {
  obtener: (tipoId: string) => request<CuerpoTipo>(ruta(tipoId)),
  guardar: (tipoId: string, datos: { conector_id: string | null; raiz_xml: string; estructura: Estructura; nota: string | null }) =>
    request<CuerpoTipo & { version_nueva: number | null }>(ruta(tipoId), { method: 'PUT', body: JSON.stringify(datos) }),
  version: (tipoId: string, numero: number) => request<{ numero: number; estructura: Estructura; nota: string | null; creado: string | null }>(`${ruta(tipoId)}/versiones/${numero}`),
  activar: (tipoId: string, numero: number) => request<CuerpoTipo>(`${ruta(tipoId)}/version-activa`, { method: 'PUT', body: JSON.stringify({ numero }) }),
  vistaPrevia: (tipoId: string, datos: { conector_id: string | null; raiz_xml: string; estructura: Estructura; messageId: string; partId: string }) =>
    request<VistaPreviaReal>(`${ruta(tipoId)}/vista-previa`, { method: 'POST', body: JSON.stringify(datos) }),
}
