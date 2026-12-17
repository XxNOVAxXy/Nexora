/**
 * Aviso de siniestro (AS): sus campos no son los del tipo de documento sino la plantilla de cada TIPO DE SINIESTRO
 * (Colisión, Daños, GMM, Sin clasificar…), y el envío usa la estructura y el conector de ese tipo de siniestro.
 *
 * - `elegirSiniestro`: el documento queda con ese tipo de siniestro y recibe los campos de su plantilla con sus ids
 *   reales (sc-…), vacíos y listos para llenar. Nunca se borra nada: lo ya capturado se conserva y un campo con el mismo
 *   nombre queda ligado al de la plantilla.
 * - `fueraDePlantilla`: los datos del documento que la plantilla no tiene (agregados a mano o por la IA).
 */
import type { CampoExtra } from '../types'
import { nombreComparable } from './camposExtra'
import { aplicarPlantilla } from './plantillaCampos'
import type { PlantillaSiniestro, TipoDocumentoDetectado } from './tiposDocumentoApi'

export type DocumentoAviso = { campos_extra: CampoExtra[]; tipo_documento?: TipoDocumentoDetectado }

export function elegirSiniestro(documento: DocumentoAviso, plantilla: PlantillaSiniestro): DocumentoAviso {
  const campos = aplicarPlantilla(documento.campos_extra, plantilla.campos.map((campo) => ({ ...campo, alcance: 'documento' as const })))
  const anterior = documento.tipo_documento
  if (!anterior) return { ...documento, campos_extra: campos }
  const siniestro = { id: plantilla.id, nombre: plantilla.nombre, metodo: 'manual' as const, regla: null, version: plantilla.version }
  const sinPlantilla = plantilla.campos.length === 0
  return {
    campos_extra: campos,
    tipo_documento: {
      ...anterior,
      siniestro,
      requiere_revision: sinPlantilla,
      motivo: sinPlantilla ? `El tipo de siniestro «${plantilla.nombre}» no tiene plantilla: captura sus datos con «+ Campo».` : null,
    },
  }
}

/** Ids de los datos del documento que no están en la plantilla del tipo de siniestro (ni por vínculo ni por nombre). */
export function fueraDePlantilla(campos: CampoExtra[], plantilla: PlantillaSiniestro | null): Set<string> {
  if (!plantilla) return new Set()
  const ids = new Set(plantilla.campos.map((campo) => campo.id))
  const nombres = new Set(plantilla.campos.map((campo) => nombreComparable(campo.nombre)))
  return new Set(campos.filter((campo) => campo.alcance === 'documento' && !ids.has(campo.plantilla_id ?? '') && !ids.has(campo.id) && !nombres.has(nombreComparable(campo.nombre)))
    .map((campo) => campo.id))
}

/** Nombres de la plantilla más los nuevos (sin repetir): la siguiente versión de la plantilla del tipo de siniestro. */
export function plantillaConNuevos(plantilla: PlantillaSiniestro, nuevos: string[]): string[] {
  const salida = plantilla.campos.map((campo) => campo.nombre)
  const vistos = new Set(salida.map(nombreComparable))
  for (const nombre of nuevos) {
    if (!vistos.has(nombreComparable(nombre))) {
      vistos.add(nombreComparable(nombre))
      salida.push(nombre)
    }
  }
  return salida
}
