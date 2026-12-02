/** Login de Nexora: estado de la sesión, entrar y salir, y la configuración del acceso (solo administradores). */
import { request } from './extraccionesApi'
import { automatica } from './sesionFetch'
import { IDS_PESTANAS } from '../compartido/pestanas'

export type Rol = 'admin' | 'operador'
export type EstadoSesion = 'activa' | 'falta_codigo' | 'falta_configurar'
export type UsuarioAcceso = {
  id: string | null
  usuario: string
  nombre: string
  correo: string | null
  rol: Rol
  sistema: boolean
  doble_factor: boolean
  activo?: boolean
  ultimo_acceso?: string | null
  creado?: string | null
  bloqueado_hasta?: string | null
  /** Pestañas que ve (todas para un administrador). */
  pestanas?: string[]
  /** El primer administrador: no se elimina, no se da de baja ni cambia de rol, y solo él administra a los administradores. */
  superadmin?: boolean
}
export type EstadoAcceso = {
  habilitado: boolean
  autenticado: boolean
  estado_sesion: EstadoSesion | null
  usuario: UsuarioAcceso | null
  exigir_doble_factor: boolean
  /** Pestañas del usuario en sesión (todas para un administrador o para «sistema» con el login apagado). */
  pestanas?: string[]
}
export type ConfigAcceso = {
  habilitado: boolean
  /** Minutos sin actividad del usuario tras los que se cierra la sesión (5 a 240). */
  minutos_inactividad: number
  /** Tope absoluto de la sesión desde que se abrió, aunque haya actividad (1 a 72 h). */
  horas_maximas: number
  exigir_doble_factor: boolean
  hay_admin: boolean
  actualizado: string | null
  actualizado_por: string | null
}
/** Alta (modal «Agregar usuario»). El nombre de usuario de la bitácora lo arma el backend a partir del correo. */
export type UsuarioNuevo = { correo: string; nombre: string; rol: Rol; contrasena: string; activo?: boolean; pestanas?: string[] }
/** Lo que no venga se queda igual; ``contrasena`` vacía tampoco la cambia. */
export type EdicionUsuario = Partial<{ nombre: string; correo: string; rol: Rol; activo: boolean; contrasena: string; pestanas: string[] }>
export type CuentaCorreo = { correo: string; proveedor: 'imap' | 'historico'; usuario_id: string | null }
/** Una página del tablero de usuarios (el backend pagina y busca con LIKE en correo y nombre). */
export type PaginaUsuarios = { usuarios: UsuarioAcceso[]; total: number; pagina: number; por_pagina: number }
export type ConsultaUsuarios = { pagina?: number; por_pagina?: number; buscar?: string }
/** Para elegir el dueño de una cuenta de correo: todos los usuarios vigentes, sin paginar. */
export type OpcionUsuario = { id: string; nombre: string; correo: string | null; usuario: string }
/** Paso 1 del doble factor: el QR (imagen SVG) y el secreto para escribirlo a mano en la app autenticadora. */
export type InicioDobleFactor = { secreto: string; uri: string; qr: string }

/** Lo que el usuario sin sesión ve si no hay backend o el login está apagado: el usuario "sistema" con todos los permisos. */
export const ESTADO_SIN_LOGIN: EstadoAcceso = {
  habilitado: false, autenticado: true, estado_sesion: 'activa', exigir_doble_factor: false, pestanas: IDS_PESTANAS,
  usuario: { id: null, usuario: 'sistema', nombre: 'Sistema', correo: null, rol: 'admin', sistema: true, doble_factor: false, superadmin: true },
}

/** Mismo criterio que el backend: sin espacios, en minúsculas, con @ y dominio con punto; 191 caracteres como máximo. */
export const MAX_CORREO = 191
export const normalizarCorreo = (texto: string) => texto.trim().toLowerCase()
export const correoValido = (texto: string) => {
  const correo = normalizarCorreo(texto)
  return correo.length <= MAX_CORREO && /^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$/.test(correo)
}

/** «Administrador (SuperAdmin)», «Administrador» u «Operador». */
export const etiquetaRol = (usuario: Pick<UsuarioAcceso, 'rol' | 'superadmin'>) =>
  usuario.rol === 'admin' ? (usuario.superadmin ? 'Administrador (SuperAdmin)' : 'Administrador') : 'Operador'

const json = (valor: unknown) => JSON.stringify(valor)

export const accesoApi = {
  // Se consulta al abrir y al perder la sesión: no cuenta como actividad (si no, abrir Nexora renovaría la sesión).
  estado: () => request<EstadoAcceso>('/acceso/estado', automatica()),
  /** "Seguir conectado" y la actividad local (teclado, clics, scroll): renueva la sesión. */
  seguir: () => request<{ vence_en: number | null }>('/acceso/seguir', { method: 'POST' }),
  /** Se entra con el correo (un usuario de antes de P-0 que aún no tiene correo escribe aquí su nombre de usuario). */
  entrar: (correo: string, contrasena: string) => request<EstadoAcceso>('/acceso/login', { method: 'POST', body: json({ correo, contrasena }) }),
  salir: () => request<{ ok: boolean }>('/acceso/logout', { method: 'POST' }),
  config: () => request<ConfigAcceso>('/acceso/config'),
  guardarConfig: (cambios: Partial<Pick<ConfigAcceso, 'habilitado' | 'minutos_inactividad' | 'horas_maximas' | 'exigir_doble_factor'>>) =>
    request<ConfigAcceso>('/acceso/config', { method: 'PUT', body: json(cambios) }),
  crearUsuario: (usuario: UsuarioNuevo) => request<{ usuario: UsuarioAcceso }>('/usuarios', { method: 'POST', body: json(usuario) }),
  usuarios: ({ pagina = 1, por_pagina = 10, buscar = '' }: ConsultaUsuarios = {}) => {
    const parametros = new URLSearchParams({ pagina: String(pagina), por_pagina: String(por_pagina) })
    if (buscar.trim()) parametros.set('buscar', buscar.trim())
    return request<PaginaUsuarios>(`/usuarios?${parametros}`)
  },
  editarUsuario: (id: string, cambios: EdicionUsuario) => request<{ usuario: UsuarioAcceso }>(`/usuarios/${encodeURIComponent(id)}`, { method: 'PUT', body: json(cambios) }),
  /** Borrado lógico: desaparece del tablero y no puede entrar; la bitácora conserva lo que hizo. */
  eliminarUsuario: (id: string) => request<{ usuario: UsuarioAcceso }>(`/usuarios/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  restablecerContrasena: (id: string, contrasena: string) => request<{ usuario: UsuarioAcceso }>(`/usuarios/${encodeURIComponent(id)}/contrasena`, { method: 'POST', body: json({ contrasena }) }),
  cuentas: () => request<{ cuentas: CuentaCorreo[]; usuarios: OpcionUsuario[] }>('/usuarios/cuentas'),
  asignarCuenta: (correo: string, usuarioId: string | null) => request<{ cuentas: CuentaCorreo[] }>('/usuarios/cuentas', { method: 'PUT', body: json({ correo, usuario_id: usuarioId }) }),
  perfil: () => request<{ usuario: UsuarioAcceso }>('/perfil'),
  editarPerfil: (nombre: string, correo: string) => request<{ usuario: UsuarioAcceso }>('/perfil', { method: 'PUT', body: json({ nombre, correo }) }),
  cambiarContrasena: (actual: string, nueva: string) => request<{ usuario: UsuarioAcceso }>('/perfil/contrasena', { method: 'POST', body: json({ actual, nueva }) }),
  // Doble factor (TOTP)
  verificarCodigo: (codigo: string) => request<EstadoAcceso>('/acceso/login/codigo', { method: 'POST', body: json({ codigo }) }),
  iniciarDobleFactor: () => request<InicioDobleFactor>('/perfil/doble-factor/iniciar', { method: 'POST' }),
  activarDobleFactor: (codigo: string) => request<{ usuario: UsuarioAcceso; codigos_respaldo: string[] }>('/perfil/doble-factor/activar', { method: 'POST', body: json({ codigo }) }),
  regenerarCodigos: (contrasena: string) => request<{ codigos_respaldo: string[] }>('/perfil/doble-factor/codigos', { method: 'POST', body: json({ contrasena }) }),
  quitarDobleFactor: (contrasena: string) => request<{ usuario: UsuarioAcceso }>('/perfil/doble-factor/quitar', { method: 'POST', body: json({ contrasena }) }),
  quitarDobleFactorDe: (id: string) => request<{ usuario: UsuarioAcceso }>(`/usuarios/${encodeURIComponent(id)}/doble-factor`, { method: 'DELETE' }),
}

/** Iniciales del usuario con sesión: primera letra de las dos primeras palabras del nombre (o del correo). */
export function iniciales(nombre: string | null | undefined, correo?: string | null): string {
  const palabras = (nombre ?? '').trim().split(/\s+/).filter((palabra) => /\p{L}|\d/u.test(palabra))
  const letra = (texto: string) => (texto.match(/[\p{L}\d]/u)?.[0] ?? '').toLocaleUpperCase('es-MX')
  if (palabras.length >= 2) return letra(palabras[0]) + letra(palabras[1])
  if (palabras.length === 1) return (palabras[0].match(/[\p{L}\d]/gu) ?? []).slice(0, 2).join('').toLocaleUpperCase('es-MX')
  const local = (correo ?? '').split('@')[0]
  return (local.match(/[\p{L}\d]/gu) ?? []).slice(0, 2).join('').toLocaleUpperCase('es-MX') || '?'
}
