/**
 * Todas las llamadas a la API llevan la cookie de sesión (``credentials: 'include'``) y, si el backend responde 401
 * por falta de sesión (cabecera ``X-Nexora-Sesion``), se avisa con el evento ``EVENTO_SESION`` para mostrar el login.
 *
 * Un 401 sin esa cabecera (p. ej. "Conecta Gmail") no es de sesión y no se toca.
 */
export const EVENTO_SESION = 'nexora:sesion-requerida'
export const CABECERA_SESION = 'X-Nexora-Sesion'

const API_URL = import.meta.env.DEV ? '/api' : (import.meta.env.VITE_API_URL ?? '/api').replace(/\/$/, '')

const urlDe = (entrada: RequestInfo | URL) => (typeof entrada === 'string' ? entrada : entrada instanceof URL ? entrada.href : entrada.url)

export function esDeLaApi(url: string, base: string = API_URL): boolean {
  if (url.startsWith('/api')) return true
  return Boolean(base) && /^https?:/i.test(base) && url.startsWith(base)
}

let instalado = false

export function instalarSesionEnFetch(objetivo: { fetch: typeof fetch; dispatchEvent: (evento: Event) => boolean } = window, base: string = API_URL): void {
  if (instalado && objetivo === window) return
  if (objetivo === window) instalado = true
  const original = objetivo.fetch.bind(objetivo)
  objetivo.fetch = async (entrada: RequestInfo | URL, init?: RequestInit) => {
    const api = esDeLaApi(urlDe(entrada), base)
    const respuesta = await original(entrada, api ? { ...init, credentials: init?.credentials ?? 'include' } : init)
    const motivo = api && respuesta.status === 401 ? respuesta.headers.get(CABECERA_SESION) : null
    if (motivo) objetivo.dispatchEvent(new CustomEvent(EVENTO_SESION, { detail: motivo }))
    return respuesta
  }
}
