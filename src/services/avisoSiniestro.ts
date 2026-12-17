/**
 * Aviso de siniestro (AS): el tipo de siniestro (GMM, Daños, Colisión, Sin clasificar…) lo decide la detección
 * automática (palabras clave del correo, con o sin IA). No se elige a mano: solo se muestra.
 *
 * Los datos nuevos con valor (agregados con «+ Campo» o encontrados por la IA) los agrega el backend a la plantilla y a
 * la estructura del cuerpo de ese tipo de siniestro: `textoConfiguracionAviso` lo dice en palabras.
 */
import type { TipoDocumentoDetectado } from './tiposDocumentoApi'

export const CLAVE_SIN_CLASIFICAR = 'sin-sin-clasificar'

type Siniestro = NonNullable<TipoDocumentoDetectado['siniestro']>

/** «Tipo de siniestro: GMM, detectado» · «Tipo de siniestro: Sin clasificar» · sin tipo aún: se detecta al guardar. */
export function textoTipoSiniestro(siniestro: Pick<Siniestro, 'id' | 'nombre' | 'metodo'> | null | undefined): string {
  if (!siniestro) return 'Tipo de siniestro: se detecta al guardar'
  if (siniestro.id === CLAVE_SIN_CLASIFICAR || siniestro.metodo === 'sin_coincidencia') return 'Tipo de siniestro: Sin clasificar'
  return `Tipo de siniestro: ${siniestro.nombre}, ${siniestro.metodo === 'manual' ? 'elegido a mano' : 'detectado'}`
}

/** Lo que el backend agregó a la configuración del tipo de siniestro al guardar o extraer un aviso. */
export type ConfiguracionAviso = {
  siniestro: { id: string; nombre: string }
  campos: string[]
  plantilla_version: number | null
  estructura_version: number | null
  advertencias: string[]
}

export function textoConfiguracionAviso(configuracion: ConfiguracionAviso): string {
  if (configuracion.campos.length === 0) return configuracion.advertencias.join(' ')
  const donde = [`la plantilla de ${configuracion.siniestro.nombre}${configuracion.plantilla_version ? ` (v${configuracion.plantilla_version})` : ''}`]
  if (configuracion.estructura_version) donde.push(`su estructura del cuerpo (v${configuracion.estructura_version})`)
  const campos = configuracion.campos.join(', ')
  return [`${configuracion.campos.length === 1 ? 'Campo nuevo agregado' : 'Campos nuevos agregados'} a ${donde.join(' y a ')}: ${campos}.`, ...configuracion.advertencias].join(' ')
}
