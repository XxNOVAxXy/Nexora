/** Correos → Correo: la cuenta de correo de Nexora (una sola, por IMAP). Solo administradores.
 * La contraseña solo viaja al guardar; el backend nunca la devuelve. */
import { request } from './extraccionesApi'

export type SeguridadCorreo = 'ssl' | 'starttls'

export type CuentaCorreo = {
  id: string
  correo: string
  servidor: string
  puerto: number
  seguridad: SeguridadCorreo | null
  actualizado: string | null
}

export type AyudaCorreo = {
  gmail: { servidor: string; seguridad: SeguridadCorreo; puerto: number; texto: string }
  puertos: Record<SeguridadCorreo, number>
}

/** ``contrasena`` vacía al editar = se conserva la guardada. */
export type SolicitudCuentaCorreo = { correo: string; servidor: string; seguridad: SeguridadCorreo; puerto: number; contrasena: string }

/** Puerto habitual de cada seguridad: 993 con SSL/TLS, 143 con STARTTLS. */
export const puertoPara = (seguridad: SeguridadCorreo) => (seguridad === 'ssl' ? 993 : 143)

export const cuentaCorreoApi = {
  obtener: () => request<{ cuenta: CuentaCorreo | null; ayuda: AyudaCorreo }>('/correo/configuracion'),
  /** «Comprobar conexión»: prueba lo escrito sin guardar. Si no conecta responde 422 con el motivo. */
  probar: (solicitud: SolicitudCuentaCorreo) =>
    request<{ ok: true; mensaje: string; mensajes: number }>('/correo/probar', {
      method: 'POST',
      body: JSON.stringify({ ...solicitud, contrasena: solicitud.contrasena || null }),
    }),
  /** Prueba la conexión y, solo si conecta, guarda. Si falla responde 422 con el motivo (no guarda nada). */
  guardar: (solicitud: SolicitudCuentaCorreo) =>
    request<{ cuenta: CuentaCorreo; mensaje: string }>('/correo/configuracion', {
      method: 'PUT',
      body: JSON.stringify({ ...solicitud, contrasena: solicitud.contrasena || null }),
    }),
}
