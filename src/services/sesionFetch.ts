/**
 * Todas las llamadas a la API llevan la cookie de sesión (``credentials: 'include'``) y, si el backend responde 401
 * por falta de sesión (cabecera ``X-Nexora-Sesion``), se avisa con el evento ``EVENTO_SESION`` para mostrar el login.
 *
 * Un 401 sin esa cabecera (p. ej. "Conecta Gmail") no es de sesión y no se toca.
 *
 * Inactividad (Fase 1): cada respuesta con sesión trae ``X-Nexora-Vence-En`` (segundos que le quedan a la sesión) y
 * se publica con ``EVENTO_VENCE_EN``. Las consultas automáticas (estado del ciclo, contadores, recarga silenciosa de la
 * bandeja) se marcan con ``automatica()``: el backend las valida pero no las cuenta como actividad del usuario.
 */
export const EVENTO_SESION = 'nexora:sesion-requerida'
export const CABECERA_SESION = 'X-Nexora-Sesion'
export const CABECERA_AUTOMATICA = 'X-Nexora-Automatica'
export const CABECERA_VENCE = 'X-Nexora-Vence-En'
/** ``detail``: segundos que le quedan a la sesión según el backend. */
export const EVENTO_VENCE_EN = 'nexora:sesion-vence-en'
/** Antes de cerrar la sesión por inactividad: cada pantalla con cambios sin guardar escribe su borrador local ya. */
export const EVENTO_GUARDAR_BORRADORES = 'nexora:guardar-borradores'

const API_URL = import.meta.env.DEV ? '/api' : (import.meta.env.VITE_API_URL ?? '/api').replace(/\/$/, '')

const urlDe = (entrada: RequestInfo | URL) => (typeof entrada === 'string' ? entrada : entrada instanceof URL ? entrada.href : entrada.url)

export function esDeLaApi(url: string, base: string = API_URL): boolean {
  if (url.startsWith('/api')) return true
  return Boolean(base) && /^https?:/i.test(base) && url.startsWith(base)
}

/** Marca una petición como consulta automática: no renueva la sesión del usuario. */
export function automatica(init: Omit<RequestInit, 'headers'> & { headers?: Record<string, string> } = {}): RequestInit {
  // Objeto simple (no ``Headers``): los ayudantes ``request`` combinan las cabeceras con un spread.
  return { ...init, headers: { ...(init.headers ?? {}), [CABECERA_AUTOMATICA]: '1' } }
}

let instalado = false

export function instalarSesionEnFetch(objetivo: { fetch: typeof fetch; dispatchEvent: (evento: Event) => boolean } = window, base: string = API_URL): void {
  if (instalado && objetivo === window) return
  if (objetivo === window) instalado = true
  const original = objetivo.fetch.bind(objetivo)
  objetivo.fetch = async (entrada: RequestInfo | URL, init?: RequestInit) => {
    const api = esDeLaApi(urlDe(entrada), base)
    const respuesta = await original(entrada, api ? { ...init, credentials: init?.credentials ?? 'include' } : init)
    if (!api) return respuesta
    const vence = respuesta.headers?.get(CABECERA_VENCE)
    if (vence !== null && vence !== undefined && vence !== '' && Number.isFinite(Number(vence))) {
      objetivo.dispatchEvent(new CustomEvent(EVENTO_VENCE_EN, { detail: Number(vence) }))
    }
    const motivo = respuesta.status === 401 ? respuesta.headers?.get(CABECERA_SESION) : null
    if (motivo) objetivo.dispatchEvent(new CustomEvent(EVENTO_SESION, { detail: motivo }))
    return respuesta
  }
}
