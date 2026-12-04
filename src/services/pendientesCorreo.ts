/**
 * Correos PENDIENTES de revisar (insignia de Correos y punto rojo de cada correo).
 *
 * Un correo es pendiente si (a) este usuario no lo ha abierto en Nexora o (b) sigue «Sin extraer» (ningún documento
 * suyo se ha extraído). Deja de serlo cuando ya se abrió Y ya se extrajo (automático o manual). Los que están en error
 * («Error al extraer», «Error al enviar») o no tienen nada que extraer no cuentan.
 *
 * «Abierto» es un estado propio de Nexora, por usuario (tabla correos_vistos): nunca cambia el leído del buzón.
 */
import type { GmailMessage } from './gmailApi'
import type { EstadoDocumento } from './estadoAutomatico'
import type { CorreosVistos } from './preferenciasApi'
import type { EstadoAutomatico } from './automaticoApi'

/** Lo que se sabe de lo visto: lo recibido hasta `corte` cuenta como visto, más los abiertos uno por uno. */
export type Vistos = { cuentaId: string; corte: number | null; ids: Set<string> }

/** Mismo recorte que el backend (VARCHAR(255)). */
export const LARGO_ID_VISTO = 255
export const claveVisto = (mail: Pick<GmailMessage, 'id' | 'rfcMessageId'>) => (mail.rfcMessageId || mail.id).slice(0, LARGO_ID_VISTO)

/** Estados de error: no cuentan como pendientes (se atienden en Envíos / diagnóstico, no abriendo el correo). */
export const ESTADOS_ERROR: ReadonlySet<EstadoDocumento> = new Set<EstadoDocumento>(['error_auto', 'error_envio'])

export function aVistos(respuesta: CorreosVistos): Vistos {
  const corte = respuesta.corte ? Date.parse(respuesta.corte) : NaN
  return { cuentaId: respuesta.cuentaId, corte: Number.isNaN(corte) ? null : corte, ids: new Set(respuesta.vistos.map((id) => id.slice(0, LARGO_ID_VISTO))) }
}

/** Visto por este usuario: lo abrió, o llegó antes del corte («Marcar todos como vistos» o los que ya existían). */
export function estaVisto(mail: Pick<GmailMessage, 'id' | 'rfcMessageId' | 'receivedAt'>, vistos: Vistos | null): boolean {
  if (!vistos) return true // Mientras no se sabe, nada se marca como pendiente por (a).
  if (vistos.ids.has(claveVisto(mail))) return true
  const recibido = mail.receivedAt ? Date.parse(mail.receivedAt) : NaN
  return vistos.corte !== null && !Number.isNaN(recibido) && recibido <= vistos.corte
}

/**
 * `estadoCorreo`: el estado que muestra la etiqueta del correo (null si no tiene nada que extraer).
 * `visto`: si este usuario ya lo abrió.
 */
export function esPendiente(estadoCorreo: EstadoDocumento | null, visto: boolean): boolean {
  if (estadoCorreo === null || ESTADOS_ERROR.has(estadoCorreo)) return false
  return !visto || estadoCorreo === 'sin_extraer'
}

export function contarPendientes(messages: GmailMessage[], estadoCorreo: (mail: GmailMessage) => EstadoDocumento | null, vistos: Vistos | null): number {
  return messages.filter((mail) => esPendiente(estadoCorreo(mail), estaVisto(mail, vistos))).length
}

/** Cambia cuando termina un ciclo automático o cambia lo que extrajo: entonces se vuelven a leer los correos y estados. */
export function firmaCiclo(estado: EstadoAutomatico | null): string | null {
  if (!estado) return null
  const extraidos = Object.values(estado.adjuntos).filter((adjunto) => adjunto.estado === 'extraido' || adjunto.estado === 'error').length
  return `${estado.ultimo_ciclo?.fin ?? estado.ultima_revision ?? ''}|${extraidos}`
}
