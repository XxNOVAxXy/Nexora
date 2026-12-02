// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const { clearMock, loadStatusMock } = vi.hoisted(() => ({ clearMock: vi.fn(), loadStatusMock: vi.fn(async () => ({ connected: true })) }))
vi.mock('./services/inboxStore', () => ({ inboxStore: { clear: clearMock, loadStatus: loadStatusMock } }))

const { CuentaCorreoPage } = await import('./CuentaCorreo')

const AYUDA = { gmail: { servidor: 'imap.gmail.com', seguridad: 'ssl', puerto: 993, texto: 'Para Gmail: servidor imap.gmail.com, SSL/TLS, puerto 993 y una contraseña de aplicación.' }, puertos: { ssl: 993, starttls: 143 } }
const GUARDADA = { id: '1', correo: 'estados@empresa.test', servidor: 'imap.gmail.com', puerto: 993, seguridad: 'ssl', actualizado: '2026-11-30T16:00:00+00:00' }

type Peticion = { url: string; metodo: string; cuerpo: Record<string, unknown> | null }
let peticiones: Peticion[]
let cuentaInicial: typeof GUARDADA | null
let respuestaGuardar: () => Response
let respuestaProbar: () => Response

const json = (cuerpo: unknown, status = 200) => new Response(JSON.stringify(cuerpo), { status, headers: { 'Content-Type': 'application/json' } })

beforeEach(() => {
  peticiones = []
  cuentaInicial = null
  respuestaGuardar = () => json({ cuenta: GUARDADA, mensaje: 'Configuración guardada' })
  respuestaProbar = () => json({ ok: true, mensaje: 'Conexión correcta', mensajes: 12 })
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const metodo = init?.method ?? 'GET'
    peticiones.push({ url: String(url), metodo, cuerpo: init?.body ? JSON.parse(String(init.body)) as Record<string, unknown> : null })
    if (metodo === 'POST') return respuestaProbar()
    return metodo === 'PUT' ? respuestaGuardar() : json({ cuenta: cuentaInicial, ayuda: AYUDA })
  }))
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks() })

const campo = (nombre: string) => screen.getByLabelText(nombre) as HTMLInputElement
const llenar = (valores: Record<string, string>) => { for (const [nombre, valor] of Object.entries(valores)) fireEvent.change(campo(nombre), { target: { value: valor } }) }

describe('Correos → Correo: configuración de cuenta de correo', () => {
  it('pide correo, servidor, seguridad, puerto y contraseña (sin «Usuario») y muestra la ayuda de Gmail', async () => {
    render(<CuentaCorreoPage />)
    expect(await screen.findByRole('heading', { name: 'Configuración de cuenta de correo' })).toBeTruthy()
    for (const nombre of ['Correo', 'Servidor', 'Seguridad', 'Puerto', 'Contraseña']) expect(screen.getByLabelText(nombre)).toBeTruthy()
    expect(screen.queryByLabelText('Usuario')).toBeNull()
    expect(screen.getByText('También es el usuario de IMAP.')).toBeTruthy()
    expect((await screen.findByRole('note')).textContent).toContain('imap.gmail.com')
    expect(screen.getByRole('note').textContent).toContain('contraseña de aplicación')
    expect(campo('Contraseña').type).toBe('password')
  })

  it('la seguridad cambia el puerto sugerido: SSL/TLS 993, STARTTLS 143', async () => {
    render(<CuentaCorreoPage />)
    await screen.findByText('Todavía no hay una cuenta configurada.')
    expect(campo('Puerto').value).toBe('993')
    fireEvent.change(screen.getByLabelText('Seguridad'), { target: { value: 'starttls' } })
    expect(campo('Puerto').value).toBe('143')
    fireEvent.change(screen.getByLabelText('Seguridad'), { target: { value: 'ssl' } })
    expect(campo('Puerto').value).toBe('993')
    expect(Array.from((screen.getByLabelText('Seguridad') as HTMLSelectElement).options).map((o) => o.textContent)).toEqual(['SSL/TLS (993)', 'STARTTLS (143)'])
  })

  it('si no conecta no guarda y muestra el motivo', async () => {
    respuestaGuardar = () => json({ detail: { code: 'credenciales', message: 'No se guardó: Usuario o contraseña incorrectos. En Gmail usa una contraseña de aplicación (no la contraseña normal de la cuenta).' } }, 422)
    render(<CuentaCorreoPage />)
    await screen.findByText('Todavía no hay una cuenta configurada.')
    const guardar = screen.getByRole('button', { name: 'Guardar' }) as HTMLButtonElement
    expect(guardar.disabled).toBe(true) // la primera vez la contraseña es obligatoria
    llenar({ Correo: 'estados@empresa.test', Servidor: 'imap.gmail.com', Contraseña: 'abcd efgh ijkl mnop' })
    fireEvent.click(guardar)
    expect((await screen.findByRole('alert')).textContent).toContain('Usuario o contraseña incorrectos')
    expect(screen.getByText('Todavía no hay una cuenta configurada.')).toBeTruthy()
    expect(campo('Correo').value).toBe('estados@empresa.test') // lo escrito se queda para corregirlo
    expect(clearMock).not.toHaveBeenCalled()
  })

  it('si conecta guarda, dice «Configuración guardada» y la contraseña no se queda en pantalla', async () => {
    render(<CuentaCorreoPage />)
    await screen.findByText('Todavía no hay una cuenta configurada.')
    llenar({ Correo: ' estados@empresa.test ', Servidor: 'imap.gmail.com', Contraseña: 'abcd efgh ijkl mnop' })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    expect((await screen.findByRole('status')).textContent).toContain('Configuración guardada')
    const guardado = peticiones.find((p) => p.metodo === 'PUT')
    expect(guardado?.url).toContain('/correo/configuracion')
    expect(guardado?.cuerpo).toEqual({ correo: 'estados@empresa.test', servidor: 'imap.gmail.com', seguridad: 'ssl', puerto: 993, contrasena: 'abcd efgh ijkl mnop' })
    expect(campo('Contraseña').value).toBe('')
    expect(screen.getByText(/Configurada:/).textContent).toContain('estados@empresa.test')
    // La bandeja vuelve a leer la cuenta.
    expect(clearMock).toHaveBeenCalled()
  })

  it('al editar, la contraseña vacía conserva la guardada', async () => {
    cuentaInicial = GUARDADA
    render(<CuentaCorreoPage />)
    await waitFor(() => expect(campo('Correo').value).toBe('estados@empresa.test'))
    expect(campo('Contraseña').value).toBe('')
    expect(campo('Contraseña').placeholder).toContain('guardada')
    expect(screen.getByText('Déjala vacía para conservar la guardada.')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Seguridad'), { target: { value: 'starttls' } })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar' }))
    await screen.findByRole('status')
    expect(peticiones.find((p) => p.metodo === 'PUT')?.cuerpo).toEqual({ correo: 'estados@empresa.test', servidor: 'imap.gmail.com', seguridad: 'starttls', puerto: 143, contrasena: null })
  })

  it('«Comprobar conexión» prueba sin guardar: «Conexión correcta»', async () => {
    render(<CuentaCorreoPage />)
    await screen.findByText('Todavía no hay una cuenta configurada.')
    expect((screen.getByRole('button', { name: 'Comprobar conexión' }) as HTMLButtonElement).disabled).toBe(true)
    llenar({ Correo: 'estados@empresa.test', Servidor: ' imap.gmail.com ', Contraseña: 'abcd efgh ijkl mnop' })
    fireEvent.click(screen.getByRole('button', { name: 'Comprobar conexión' }))
    expect((await screen.findByRole('status')).textContent).toContain('Conexión correcta')
    const prueba = peticiones.find((p) => p.metodo === 'POST')
    expect(prueba?.url).toContain('/correo/probar')
    expect(prueba?.cuerpo).toEqual({ correo: 'estados@empresa.test', servidor: 'imap.gmail.com', seguridad: 'ssl', puerto: 993, contrasena: 'abcd efgh ijkl mnop' })
    expect(peticiones.some((p) => p.metodo === 'PUT')).toBe(false)
    expect(screen.getByText('Todavía no hay una cuenta configurada.')).toBeTruthy()
    expect(campo('Contraseña').value).toBe('abcd efgh ijkl mnop')
  })

  it('«Comprobar conexión» con el servidor mal escrito dice «Servidor no encontrado»', async () => {
    respuestaProbar = () => json({ detail: { code: 'servidor_no_encontrado', message: 'Servidor no encontrado: «imap-gmail.com» no existe. Revisa el nombre del servidor (para Gmail, imap.gmail.com).' } }, 422)
    render(<CuentaCorreoPage />)
    await screen.findByText('Todavía no hay una cuenta configurada.')
    llenar({ Correo: 'estados@empresa.test', Servidor: 'imap-gmail.com', Contraseña: 'x' })
    fireEvent.click(screen.getByRole('button', { name: 'Comprobar conexión' }))
    expect((await screen.findByRole('alert')).textContent).toContain('Servidor no encontrado')
  })
})
