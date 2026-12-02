import { API_URL } from './apiBase'

/**
 * Cuando ``fetch`` falla sin respuesta (``TypeError: Failed to fetch``) NO siempre es que el backend esté apagado: la
 * conexión se puede cortar a medio camino (proxy, red, recarga del servidor) aunque el backend siga vivo. Antes se
 * decía siempre «No se pudo contactar FastAPI», también cuando el backend sí respondía. Ahora se pregunta a
 * ``/api/health`` (pública, sin sesión) y solo si tampoco responde se dice que no se pudo contactar.
 */
const ESPERA_SALUD_MS = 5000

export async function backendResponde(): Promise<boolean> {
  const controller = new AbortController()
  const temporizador = setTimeout(() => controller.abort(), ESPERA_SALUD_MS)
  try {
    const respuesta = await fetch(`${API_URL}/health`, { cache: 'no-store', signal: controller.signal })
    return respuesta.ok
  } catch {
    return false
  } finally {
    clearTimeout(temporizador)
  }
}

/**
 * Error para una petición que falló sin respuesta. ``sinBackend``: el mensaje cuando el backend de verdad no
 * responde. ``accion``: qué se estaba haciendo (p. ej. «la extracción con Gemini») para el mensaje de conexión cortada.
 */
export async function errorDeRed(accion: string, sinBackend: string): Promise<Error> {
  if (await backendResponde()) {
    return new Error(`Se cortó la conexión durante ${accion}, pero el servidor sí responde. Vuelve a intentarlo.`)
  }
  return new Error(sinBackend)
}
