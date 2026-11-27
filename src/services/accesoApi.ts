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
export type UsuarioNuevo = { usuario: string; nombre: string; correo?: string | null; rol: Rol; contrasena: string; pestanas?: string[] }
export type EdicionUsuario = Partial<{ nombre: string; correo: string | null; rol: Rol; activo: boolean; pestanas: string[] }>
export type CuentaCorreo = { correo: string; proveedor: 'gmail' | 'imap'; usuario_id: string | null }
/** Paso 1 del doble factor: el QR (imagen SVG) y el secreto para escribirlo a mano en la app autenticadora. */
export type InicioDobleFactor = { secreto: string; uri: string; qr: string }

/** Lo que el usuario sin sesión ve si no hay backend o el login está apagado: el usuario "sistema" con todos los permisos. */
export const ESTADO_SIN_LOGIN: EstadoAcceso = {
  habilitado: false, autenticado: true, estado_sesion: 'activa', exigir_doble_factor: false, pestanas: IDS_PESTANAS,
  usuario: { id: null, usuario: 'sistema', nombre: 'Sistema', correo: null, rol: 'admin', sistema: true, doble_factor: false },
}

const json = (valor: unknown) => JSON.stringify(valor)

export const accesoApi = {
  // Se consulta al abrir y al perder la sesión: no cuenta como actividad (si no, abrir Nexora renovaría la sesión).
  estado: () => request<EstadoAcceso>('/acceso/estado', automatica()),
  /** "Seguir conectado" y la actividad local (teclado, clics, scroll): renueva la sesión. */
  seguir: () => request<{ vence_en: number | null }>('/acceso/seguir', { method: 'POST' }),
  entrar: (usuario: string, contrasena: string) => request<EstadoAcceso>('/acceso/login', { method: 'POST', body: json({ usuario, contrasena }) }),
  salir: () => request<{ ok: boolean }>('/acceso/logout', { method: 'POST' }),
  config: () => request<ConfigAcceso>('/acceso/config'),
  guardarConfig: (cambios: Partial<Pick<ConfigAcceso, 'habilitado' | 'minutos_inactividad' | 'horas_maximas' | 'exigir_doble_factor'>>) =>
    request<ConfigAcceso>('/acceso/config', { method: 'PUT', body: json(cambios) }),
  crearUsuario: (usuario: UsuarioNuevo) => request<{ usuario: UsuarioAcceso }>('/usuarios', { method: 'POST', body: json(usuario) }),
  usuarios: () => request<{ usuarios: UsuarioAcceso[] }>('/usuarios'),
  editarUsuario: (id: string, cambios: EdicionUsuario) => request<{ usuario: UsuarioAcceso }>(`/usuarios/${encodeURIComponent(id)}`, { method: 'PUT', body: json(cambios) }),
  restablecerContrasena: (id: string, contrasena: string) => request<{ usuario: UsuarioAcceso }>(`/usuarios/${encodeURIComponent(id)}/contrasena`, { method: 'POST', body: json({ contrasena }) }),
  cuentas: () => request<{ cuentas: CuentaCorreo[] }>('/usuarios/cuentas'),
  asignarCuenta: (correo: string, usuarioId: string | null) => request<{ cuentas: CuentaCorreo[] }>('/usuarios/cuentas', { method: 'PUT', body: json({ correo, usuario_id: usuarioId }) }),
  perfil: () => request<{ usuario: UsuarioAcceso }>('/perfil'),
  editarPerfil: (nombre: string, correo: string | null) => request<{ usuario: UsuarioAcceso }>('/perfil', { method: 'PUT', body: json({ nombre, correo }) }),
  cambiarContrasena: (actual: string, nueva: string) => request<{ usuario: UsuarioAcceso }>('/perfil/contrasena', { method: 'POST', body: json({ actual, nueva }) }),
  // Doble factor (TOTP)
  verificarCodigo: (codigo: string) => request<EstadoAcceso>('/acceso/login/codigo', { method: 'POST', body: json({ codigo }) }),
  iniciarDobleFactor: () => request<InicioDobleFactor>('/perfil/doble-factor/iniciar', { method: 'POST' }),
  activarDobleFactor: (codigo: string) => request<{ usuario: UsuarioAcceso; codigos_respaldo: string[] }>('/perfil/doble-factor/activar', { method: 'POST', body: json({ codigo }) }),
  regenerarCodigos: (contrasena: string) => request<{ codigos_respaldo: string[] }>('/perfil/doble-factor/codigos', { method: 'POST', body: json({ contrasena }) }),
  quitarDobleFactor: (contrasena: string) => request<{ usuario: UsuarioAcceso }>('/perfil/doble-factor/quitar', { method: 'POST', body: json({ contrasena }) }),
  quitarDobleFactorDe: (id: string) => request<{ usuario: UsuarioAcceso }>(`/usuarios/${encodeURIComponent(id)}/doble-factor`, { method: 'DELETE' }),
}
