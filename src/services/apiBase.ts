/**
 * Base de la API del backend. Siempre es una ruta del mismo origen ("/api"): en desarrollo la atiende el proxy de
 * Vite y en producción el ProxyPass de Apache (docs/despliegue). Así la cookie de sesión (SameSite=Lax) viaja sola y
 * el build no queda amarrado a localhost.
 *
 * VITE_API_URL solo se respeta si es una ruta relativa (por ejemplo "/nexora/api" si Apache publica en una subruta).
 * Una URL absoluta (como la que traía el .env de ejemplo, apuntando al puerto del backend) se ignora.
 */
export function resolverApiUrl(configurada: string | undefined, desarrollo: boolean): string {
  if (desarrollo) return '/api'
  const valor = (configurada ?? '').trim().replace(/\/+$/, '')
  return valor.startsWith('/') && !valor.startsWith('//') ? valor : '/api'
}

export const API_URL = resolverApiUrl(import.meta.env.VITE_API_URL, import.meta.env.DEV)
