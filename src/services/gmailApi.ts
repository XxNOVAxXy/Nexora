/**
 * La cuenta de correo de Nexora (una sola, leída por IMAP en el backend; también Gmail con una contraseña de
 * aplicación). Los tipos conservan el nombre ``Gmail*`` de cuando se leía con la API de Gmail: la forma de los
 * mensajes y adjuntos es la misma.
 */
import { API_URL } from './apiBase'
import { errorDeRed } from './fallaRed'
import { automatica } from './sesionFetch'
import { NOMBRE_PRODUCTO } from '../compartido/marca'

export type GmailAttachment = {
  id: string
  filename: string
  mimeType: string
  size: number
  /** Estable entre consultas (el id del adjunto no lo es): identifica el documento guardado. */
  partId: string
  /** "Cuerpo del correo": el HTML del correo con datos, como documento (id y partId ``cuerpo-html``). */
  cuerpo?: boolean
  /** El cuerpo cuando el correo además trae un PDF o imagen: la extracción automática usa el adjunto. */
  secundario?: boolean
}

export type GmailMessage = {
  id: string
  threadId: string
  sender: string
  senderEmail: string
  to: string
  subject: string
  snippet: string
  body: string
  receivedAt: string | null
  unread: boolean
  attachments: GmailAttachment[]
  labels: string[]
  /** Message-ID del encabezado (normalizado); identifica el correo en «vistos» aunque cambie de carpeta. */
  rfcMessageId?: string | null
  /** El backend comprobó que la dirección del remitente coincide con un remitente configurado. */
  remitenteCoincide?: boolean
  reglaRemitente?: string | null
  /** Filtro automático: el asunto contiene una frase de estado de cuenta (ver backend/app/filtro_estados.py). */
  asuntoCoincide?: boolean
  terminoAsunto?: string | null
}

/** `estados`: automático por asunto + PDF o imagen (por defecto). `remitentes`: por lista configurada. `todos`: sin filtro. */
export type FiltroCorreo = 'estados' | 'remitentes' | 'todos'

/** Una carpeta de la cuenta (``id``: el nombre en el servidor; ``INBOX`` es la Bandeja de entrada). */
export type CarpetaCorreo = { id: string; nombre: string; especial: string | null }

/** Una página del listado de una carpeta. */
export type PaginaGmail = {
  folder: string
  filtro: FiltroCorreo
  /** Identifica la configuración de remitentes con que se filtró (clave de caché). */
  firmaFiltro: string
  remitentes: number
  /** No hay remitentes configurados: no se consultó el correo. */
  sinRemitentes: boolean
  messages: GmailMessage[]
  nextPageToken: string | null
  /** Correos revisados que no pasaron el filtro (sin la frase en el asunto, sin PDF o imagen o de otro remitente). */
  descartados: number
}

export type GmailStatus = {
  /** Hay cuenta de correo configurada (y este usuario puede verla). */
  connected: boolean
  provider: 'imap'
  /** Un administrador ya configuró la cuenta (aunque este usuario no la tenga asignada). */
  configurada?: boolean
  email?: string | null
  /** Hash de la cuenta; separa datos locales y guardados entre cuentas. */
  cuentaId?: string | null
  /** Con el login encendido: la cuenta existe pero no está asignada a este usuario. */
  sinAcceso?: boolean
  error?: string
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${API_URL}${path}`
  let response: Response
  try {
    response = await fetch(url, init)
  } catch (error) {
    if (init?.signal?.aborted) throw error
    const fallo = await errorDeRed('la consulta del correo', 'No se pudo contactar el backend FastAPI. Ejecuta npm run dev:all.')
    console.error(`[${NOMBRE_PRODUCTO}][Correo] Falló la petición sin respuesta`, { url, error, mensaje: fallo.message })
    throw fallo
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => null) as { detail?: string | { message?: string } } | null
    const detalle = typeof payload?.detail === 'string' ? payload.detail : payload?.detail?.message
    console.error(`[${NOMBRE_PRODUCTO}][Correo] Error de API`, { url, status: response.status, detail: detalle })
    throw new Error(detalle ?? `La API respondió con ${response.status}.`)
  }
  return response.json() as Promise<T>
}

export const gmailApi = {
  // ``automatica``: recarga silenciosa (tras el ciclo automático), no cuenta como actividad del usuario.
  status: ({ automatica: esAutomatica = false }: { automatica?: boolean } = {}) => request<GmailStatus>('/correo/estado', esAutomatica ? automatica() : undefined),
  carpetas: () => request<{ carpetas: CarpetaCorreo[] }>('/correo/carpetas'),
  /** Botón "Sincronizar": vuelve a leer las carpetas de la cuenta (después se vuelven a pedir los mensajes). */
  sincronizar: () => request<{ carpetas: CarpetaCorreo[] }>('/correo/sincronizar', { method: 'POST' }),
  listar: (carpeta: string, { filtro, pageToken, automatica: esAutomatica = false }: { filtro: FiltroCorreo; pageToken?: string | null; automatica?: boolean }) =>
    request<PaginaGmail>(`/correo/mensajes?carpeta=${encodeURIComponent(carpeta)}&limit=25&filtro=${filtro}${pageToken ? `&pageToken=${encodeURIComponent(pageToken)}` : ''}`, esAutomatica ? automatica() : undefined),
  message: (id: string) => request<GmailMessage>(`/correo/mensajes/${encodeURIComponent(id)}`),
  attachmentUrl: (messageId: string, attachmentId: string) => `${API_URL}/correo/mensajes/${encodeURIComponent(messageId)}/adjuntos/${encodeURIComponent(attachmentId)}`,
}
