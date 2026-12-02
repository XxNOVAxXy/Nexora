/**
 * Mapa único estado → color de las etiquetas de estado (Correos, Extracción, Captura manual, Envíos, Tipos de
 * documento). El color nunca va solo: cada etiqueta conserva su texto.
 *
 * - gris: todavía no se extrae / sin revisar.
 * - verde: ya extraído (y también revisado o enviado).
 * - rojo: no se pudo extraer o hubo un error.
 * - ámbar / azul: estados intermedios que ya tenían color propio (requieren atención o están en curso).
 */
export type TonoEstado = 'gris' | 'verde' | 'rojo' | 'ambar' | 'azul'

/** Fondo claro + texto oscuro del mismo tono (contraste AA en modo claro). */
export const CLASE_TONO: Record<TonoEstado, string> = {
  gris: 'bg-slate-100 text-slate-600',
  verde: 'bg-emerald-50 text-emerald-700',
  rojo: 'bg-red-50 text-red-700',
  ambar: 'bg-amber-100 text-amber-800',
  azul: 'bg-blue-50 text-blue-700',
}

export const TONO_ESTADO: Record<string, TonoEstado> = {
  // Sin extraer / sin revisar
  sin_extraer: 'gris',
  en_cola: 'gris',
  no_enviado: 'gris',
  sin_savedata: 'gris',
  // Ya extraído (incluye revisado y enviado)
  extraido: 'verde',
  automatico: 'verde',
  borrador: 'verde',
  revisado: 'verde',
  enviado: 'verde',
  enviado_auto: 'verde',
  exito: 'verde',
  // No se pudo extraer / error
  error: 'rojo',
  error_auto: 'rojo',
  error_envio: 'rojo',
  error_extraccion: 'rojo',
  ia_no_disponible: 'rojo',
  pdf_protegido: 'rojo',
  pdf_danado: 'rojo',
  pdf_escaneado: 'rojo',
  formato_no_soportado: 'rojo',
  no_existe: 'rojo',
  // Intermedios con color propio
  requiere_revision: 'ambar',
  incierto: 'ambar',
  incierto_envio: 'ambar',
  interrumpido: 'ambar',
  borrador_local: 'ambar',
  extrayendo: 'azul',
  pendiente: 'azul',
  en_curso: 'azul',
}

export const tonoEstado = (estado: string): TonoEstado => TONO_ESTADO[estado] ?? 'gris'
export const claseEstado = (estado: string): string => CLASE_TONO[tonoEstado(estado)]
