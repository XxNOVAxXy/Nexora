/**
 * Conectores (pantalla Conectores, solo administradores): a dónde se mandan los datos de los documentos. El navegador nunca llama al
 * servicio: el backend arma la petición, la manda y devuelve la respuesta. Los headers sensibles nunca regresan.
 */
import { API_URL } from './apiBase'
import { ErrorApi } from './extraccionesApi'
import { NOMBRE_PRODUCTO } from '../compartido/marca'

export type MetodoConector = 'POST' | 'GET' | 'PUT'
export type FormatoConector = 'json' | 'xml'

/** Header guardado. Un sensible nunca trae su valor: solo ``tiene_valor``. */
export type HeaderConector = { clave: string; valor: string | null; sensible: boolean; tiene_valor: boolean }

export type Conector = {
  id: string
  nombre: string
  url: string
  /** Solo SaveData: la URL sale de SAVEDATA_URL mientras no se escriba otra. */
  usa_savedata_url: boolean
  url_efectiva: string | null
  configurado: boolean
  metodo: MetodoConector
  headers: HeaderConector[]
  formato: FormatoConector
  /** "Enviar el cuerpo como texto dentro de un campo" ({"data": "<json como string>"}). */
  envolver: boolean
  campo_envoltura: string
  /** La respuesta JSON trae "code" (200 éxito, 404 ya no existe), como SaveData. */
  validar_code: boolean
  activo: boolean
  predeterminado?: boolean
  /** «Por defecto»: a este se envía cuando el tipo de documento no elige conector (solo uno). */
  por_defecto?: boolean
  creado?: string
  actualizado?: string
}

/** Lo que se manda al guardar o probar. En un header sensible ya guardado, valor vacío = conservar el guardado. */
export type ConectorEntrada = {
  nombre: string
  url: string
  usa_savedata_url: boolean
  metodo: MetodoConector
  headers: { clave: string; valor: string; sensible: boolean }[]
  formato: FormatoConector
  envolver: boolean
  campo_envoltura: string
  validar_code: boolean
  activo: boolean
}

export type ResultadoPrueba = {
  resultado: 'exito' | 'error' | 'incierto' | 'no_existe'
  http_status: number | null
  respuesta: string
  mensaje: string
  duracion_ms: number | null
  peticion: { metodo: string; url: string; headers: Record<string, string>; cuerpo: string | null }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    // Con FormData (la imagen de «Cargar imagen») el navegador pone el Content-Type multipart con su boundary.
    const json: Record<string, string> = init?.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }
    response = await fetch(`${API_URL}${path}`, { ...init, headers: { ...json, ...(init?.headers as Record<string, string> | undefined) } })
  } catch (error) {
    if (init?.signal?.aborted) throw error
    throw new ErrorApi('No se pudo contactar el backend FastAPI.', null, 'red', null)
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null) as { detail?: unknown } | null
    const detalle = body?.detail
    const mensaje = typeof detalle === 'string' ? detalle
      : Array.isArray(detalle) ? `Datos inválidos: ${detalle.map((item: { msg?: string }) => (item.msg ?? 'valor inválido').replace(/^Value error, /, '')).join('; ')}`
      : (detalle as { message?: string } | undefined)?.message ?? `La API respondió con ${response.status}.`
    const code = detalle && typeof detalle === 'object' && !Array.isArray(detalle) ? (detalle as { code?: string }).code ?? null : null
    throw new ErrorApi(mensaje, response.status, code, detalle)
  }
  return response.json() as Promise<T>
}

const ruta = (id: string) => `/conectores/${encodeURIComponent(id)}`

export const conectoresApi = {
  listar: () => request<{ conectores: Conector[] }>('/conectores'),
  crear: (datos: ConectorEntrada) => request<{ conector: Conector }>('/conectores', { method: 'POST', body: JSON.stringify(datos) }),
  editar: (id: string, datos: ConectorEntrada) => request<{ conector: Conector }>(ruta(id), { method: 'PUT', body: JSON.stringify(datos) }),
  activar: (id: string, activo: boolean) => request<{ conector: Conector }>(`${ruta(id)}/activo`, { method: 'PUT', body: JSON.stringify({ activo }) }),
  porDefecto: (id: string, porDefecto: boolean) => request<{ conectores: Conector[] }>(`${ruta(id)}/por-defecto`, { method: 'PUT', body: JSON.stringify({ por_defecto: porDefecto }) }),
  eliminar: (id: string) => request<{ eliminado: boolean }>(ruta(id), { method: 'DELETE' }),
  /** Manda un cuerpo de ejemplo con lo que está en el formulario (aunque no se haya guardado). */
  probar: (datos: ConectorEntrada, conectorId: string | null, cuerpo: string | null) =>
    request<ResultadoPrueba>('/conectores/probar', { method: 'POST', body: JSON.stringify({ conector_id: conectorId, conector: datos, cuerpo }) }),
  /** «Cargar imagen»: la IA propone la estructura de un cuerpo de ejemplo (JSON o XML) a partir de una captura. No guarda nada. */
  estructuraDesdeImagen: (imagen: File, signal?: AbortSignal) => {
    const datos = new FormData()
    datos.append('imagen', imagen)
    return request<EstructuraDesdeImagen>('/conectores/estructura-desde-imagen', { method: 'POST', body: datos, signal })
  },
}

/** Objeto JSON con los nombres y la anidación del cuerpo; los valores de ejemplo vienen vacíos. */
export type EstructuraDesdeImagen = { ejemplo: Record<string, unknown>; modelo: string }
export const MIMES_IMAGEN_ESTRUCTURA = ['image/png', 'image/jpeg', 'image/webp']
export const MAX_IMAGEN_ESTRUCTURA = 5 * 1024 * 1024
export const TEXTO_IA_NO_DISPONIBLE = 'La IA no está disponible. Puedes armar la estructura manualmente.'
/** «Cargar imagen»: la pantalla nunca espera más que esto (el backend corta a los 40 s). */
export const LIMITE_ESTRUCTURA_MS = 45_000

export const ETIQUETA_FORMATO: Record<FormatoConector, string> = { json: 'JSON', xml: 'XML' }

/** Validación en pantalla (el backend vuelve a validar todo). */
export function erroresConector(forma: ConectorEntrada, guardados: HeaderConector[], esSaveData: boolean): Partial<Record<'nombre' | 'url' | 'headers' | 'campo_envoltura', string>> {
  const errores: Partial<Record<'nombre' | 'url' | 'headers' | 'campo_envoltura', string>> = {}
  if (!forma.nombre.trim()) errores.nombre = 'El nombre es obligatorio.'
  const url = forma.url.trim()
  if (!url && !(esSaveData && forma.usa_savedata_url)) errores.url = 'Escribe la URL del servicio.'
  else if (url && !/^https?:\/\/[^\s/]+\S*$/i.test(url)) errores.url = 'La URL debe empezar con http:// o https:// y no llevar espacios.'
  const claves = forma.headers.map((header) => header.clave.trim().toLowerCase())
  const invalido = forma.headers.find((header) => !/^[A-Za-z0-9!#$%&'*+.^_`|~-]{1,100}$/.test(header.clave.trim()))
  if (invalido) errores.headers = `«${invalido.clave || '(vacío)'}» no es un nombre de header válido.`
  else if (claves.some((clave, indice) => claves.indexOf(clave) !== indice)) errores.headers = 'Hay headers repetidos.'
  else {
    const sinValor = forma.headers.find((header) => header.sensible && !header.valor && !guardados.some((previo) => previo.clave.toLowerCase() === header.clave.trim().toLowerCase() && previo.tiene_valor))
    if (sinValor) errores.headers = `Escribe el valor del header sensible ${sinValor.clave}.`
  }
  if (forma.envolver && !forma.campo_envoltura.trim()) errores.campo_envoltura = 'Escribe el nombre del campo.'
  return errores
}

/** Formulario a partir de un conector guardado (los sensibles quedan vacíos: vacío = conservar). */
export function entradaDe(conector: Conector | null): ConectorEntrada {
  if (!conector) return { nombre: '', url: '', usa_savedata_url: false, metodo: 'POST', headers: [], formato: 'json', envolver: false, campo_envoltura: 'data', validar_code: false, activo: true }
  return {
    nombre: conector.nombre, url: conector.url, usa_savedata_url: conector.usa_savedata_url, metodo: conector.metodo,
    headers: conector.headers.map((header) => ({ clave: header.clave, valor: header.sensible ? '' : header.valor ?? '', sensible: header.sensible })),
    formato: conector.formato, envolver: conector.envolver, campo_envoltura: conector.campo_envoltura || 'data', validar_code: conector.validar_code, activo: conector.activo,
  }
}

/** Cómo se verá el cuerpo de ejemplo (sin envolver) en el formato elegido. */
export function ejemploCuerpo(formato: FormatoConector): string {
  const fecha = new Date().toISOString().slice(0, 19) + '+00:00'
  if (formato === 'xml') return `<?xml version="1.0" encoding="UTF-8"?>\n<Documento>\n  <Id>prueba-conector</Id>\n  <Prueba>true</Prueba>\n  <Fecha>${fecha}</Fecha>\n  <Mensaje>Prueba de conector desde ${NOMBRE_PRODUCTO}</Mensaje>\n</Documento>`
  return JSON.stringify({ Id: 'prueba-conector', Prueba: true, Fecha: fecha, Mensaje: `Prueba de conector desde ${NOMBRE_PRODUCTO}` }, null, 2)
}
