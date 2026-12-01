/**
 * Pestañas de Nexora (Fase 2): el mismo catálogo que usa el backend (``pestanas.json``) para el menú, las rutas y la
 * pantalla Usuarios. El backend es quien manda (403 por endpoint); aquí solo se ocultan y se redirigen las pantallas.
 */
import datos from './pestanas.json'

export type Pestana = { id: string; etiqueta: string; grupo: 'Operación' | 'Configuración' | 'Sistema'; ruta: string; solo_admin?: boolean; predeterminada?: boolean }

export const CATALOGO_PESTANAS = datos.pestanas as Pestana[]
export const IDS_PESTANAS = CATALOGO_PESTANAS.map((pestana) => pestana.id)
/** Las que el administrador puede marcar para un operador (sin Usuarios ni Configuración > Acceso). */
export const PESTANAS_ASIGNABLES = CATALOGO_PESTANAS.filter((pestana) => !pestana.solo_admin)
export const PESTANAS_PREDETERMINADAS = CATALOGO_PESTANAS.filter((pestana) => pestana.predeterminada).map((pestana) => pestana.id)

/** Lo que necesita saber la interfaz del usuario en sesión (subconjunto de ``EstadoAcceso``). */
type ConPestanas = { usuario: { rol: string } | null; pestanas?: string[] }

/** Pestañas que ve el usuario: todas para un administrador (o "sistema" con el login apagado). */
export function pestanasPermitidas(estado: ConPestanas): string[] {
  if (estado.usuario?.rol === 'admin') return IDS_PESTANAS
  return IDS_PESTANAS.filter((id) => estado.pestanas?.includes(id))
}

export const puedeVer = (estado: ConPestanas, id: string) => pestanasPermitidas(estado).includes(id)

export const pestanaPorId = (id: string) => CATALOGO_PESTANAS.find((pestana) => pestana.id === id) ?? null

/** La pestaña a la que pertenece una dirección (``/configuracion/conectores`` → ``config.savedata``). */
export function pestanaDeRuta(ruta: string): Pestana | null {
  const limpia = ruta.replace(/\/+$/, '') || '/'
  return CATALOGO_PESTANAS.find((pestana) => limpia === pestana.ruta || limpia.startsWith(`${pestana.ruta}/`)) ?? null
}

/** Pestaña de una sección de Configuración (``conectores`` → ``config.savedata``, que conserva su id de antes). */
export const pestanaDeSeccionConfig = (seccion: string) => pestanaDeRuta(`/configuracion/${seccion}`)?.id ?? `config.${seccion}`

/** Primera pantalla tras el login: la primera pestaña permitida (sin ninguna: el aviso «Sin pestañas asignadas»). */
export function primeraRuta(estado: ConPestanas): string {
  const primera = pestanasPermitidas(estado)[0]
  return primera ? pestanaPorId(primera)!.ruta : '/sin-pestanas'
}
