/** Login de Nexora: estado de la sesión, entrar y salir, y la configuración del acceso (solo administradores). */
import { request } from './extraccionesApi'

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
}
export type EstadoAcceso = {
  habilitado: boolean
  autenticado: boolean
  estado_sesion: EstadoSesion | null
  usuario: UsuarioAcceso | null
  exigir_doble_factor: boolean
}
export type ConfigAcceso = {
  habilitado: boolean
  horas_inactividad: number
  exigir_doble_factor: boolean
  hay_admin: boolean
  actualizado: string | null
  actualizado_por: string | null
}
export type UsuarioNuevo = { usuario: string; nombre: string; correo?: string | null; rol: Rol; contrasena: string }

/** Lo que el usuario sin sesión ve si no hay backend o el login está apagado: el usuario "sistema" con todos los permisos. */
export const ESTADO_SIN_LOGIN: EstadoAcceso = {
  habilitado: false, autenticado: true, estado_sesion: 'activa', exigir_doble_factor: false,
  usuario: { id: null, usuario: 'sistema', nombre: 'Sistema', correo: null, rol: 'admin', sistema: true, doble_factor: false },
}

const json = (valor: unknown) => JSON.stringify(valor)

export const accesoApi = {
  estado: () => request<EstadoAcceso>('/acceso/estado'),
  entrar: (usuario: string, contrasena: string) => request<EstadoAcceso>('/acceso/login', { method: 'POST', body: json({ usuario, contrasena }) }),
  salir: () => request<{ ok: boolean }>('/acceso/logout', { method: 'POST' }),
  config: () => request<ConfigAcceso>('/acceso/config'),
  guardarConfig: (cambios: Partial<Pick<ConfigAcceso, 'habilitado' | 'horas_inactividad' | 'exigir_doble_factor'>>) =>
    request<ConfigAcceso>('/acceso/config', { method: 'PUT', body: json(cambios) }),
  crearUsuario: (usuario: UsuarioNuevo) => request<{ usuario: UsuarioAcceso }>('/usuarios', { method: 'POST', body: json(usuario) }),
}
