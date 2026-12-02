// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ConfigAcceso, EstadoAcceso } from './services/accesoApi'
import { ErrorApi } from './services/extraccionesApi'
import { EVENTO_SESION, esDeLaApi, instalarSesionEnFetch } from './services/sesionFetch'

const { api } = vi.hoisted(() => ({
  api: { estado: vi.fn(), entrar: vi.fn(), salir: vi.fn(), config: vi.fn(), guardarConfig: vi.fn(), crearUsuario: vi.fn(), seguir: vi.fn() },
}))
vi.mock('./services/accesoApi', async (importOriginal) => {
  const real = await importOriginal<typeof import('./services/accesoApi')>()
  return { ...real, accesoApi: api }
})

const { ProveedorAcceso, SeccionAcceso, UsuarioEnSesion } = await import('./Acceso')

const admin = { id: '1', usuario: 'admin', nombre: 'Administración', correo: null, rol: 'admin' as const, sistema: false, doble_factor: false }
const sinSesion: EstadoAcceso = { habilitado: true, autenticado: false, estado_sesion: null, usuario: null, exigir_doble_factor: false }
const conSesion: EstadoAcceso = { habilitado: true, autenticado: true, estado_sesion: 'activa', usuario: admin, exigir_doble_factor: false }
const configBase = (cambios: Partial<ConfigAcceso> = {}): ConfigAcceso => ({ habilitado: false, minutos_inactividad: 15, horas_maximas: 8, exigir_doble_factor: false, hay_admin: false, actualizado: null, actualizado_por: null, ...cambios })

beforeEach(() => { Object.values(api).forEach((simulado) => simulado.mockReset()) })
afterEach(() => cleanup())

describe('ProveedorAcceso', () => {
  it('con el login apagado muestra la app sin pedir nada', async () => {
    api.estado.mockResolvedValue({ ...sinSesion, habilitado: false, autenticado: true })
    render(<ProveedorAcceso><div>Pantalla de la app</div></ProveedorAcceso>)
    expect(await screen.findByText('Pantalla de la app')).toBeTruthy()
    expect(screen.queryByRole('form', { name: 'Iniciar sesión' })).toBeNull()
  })

  it('encendido y sin sesión: solo el login; el error es genérico y al entrar aparece la app', async () => {
    api.estado.mockResolvedValue(sinSesion)
    api.entrar.mockRejectedValueOnce(new ErrorApi('Correo o contraseña incorrectos.', 401, 'credenciales_invalidas', null)).mockResolvedValueOnce(conSesion)
    render(<ProveedorAcceso><div>Pantalla de la app</div></ProveedorAcceso>)
    await screen.findByRole('form', { name: 'Iniciar sesión' })
    expect(screen.queryByText('Pantalla de la app')).toBeNull()
    // La marca del login es «Servicios», sin «Nexora» ni el subtítulo en inglés.
    expect(screen.getAllByText('Servicios').length).toBeGreaterThan(0)
    expect(document.body.textContent).not.toMatch(/nexora|transaction intelligence/i)
    fireEvent.change(screen.getByLabelText('Correo'), { target: { value: ' Admin@Empresa.com ' } })
    fireEvent.change(screen.getByLabelText('Contraseña'), { target: { value: 'equivocada' } })
    fireEvent.click(screen.getByRole('button', { name: 'Entrar' }))
    expect((await screen.findByRole('alert')).textContent).toBe('Correo o contraseña incorrectos.')
    expect((screen.getByLabelText('Contraseña') as HTMLInputElement).value).toBe('')
    fireEvent.change(screen.getByLabelText('Contraseña'), { target: { value: 'la-buena-123' } })
    fireEvent.click(screen.getByRole('button', { name: 'Entrar' }))
    expect(await screen.findByText('Pantalla de la app')).toBeTruthy()
    expect(api.entrar).toHaveBeenLastCalledWith('admin@empresa.com', 'la-buena-123')
  })

  it('si la sesión vence (401 de sesión), vuelve al login', async () => {
    api.estado.mockResolvedValueOnce(conSesion).mockResolvedValueOnce(sinSesion)
    render(<ProveedorAcceso><div>Pantalla de la app</div></ProveedorAcceso>)
    await screen.findByText('Pantalla de la app')
    act(() => { window.dispatchEvent(new CustomEvent(EVENTO_SESION, { detail: 'requerida' })) })
    await screen.findByRole('form', { name: 'Iniciar sesión' })
  })

  it('"Cerrar sesión" aparece con el login encendido', async () => {
    api.estado.mockResolvedValue(conSesion)
    api.salir.mockResolvedValue({ ok: true })
    const asignar = vi.fn()
    vi.stubGlobal('location', { ...window.location, assign: asignar })
    render(<MemoryRouter><ProveedorAcceso><UsuarioEnSesion /></ProveedorAcceso></MemoryRouter>)
    fireEvent.click(await screen.findByRole('button', { name: /Cerrar sesión/ }))
    await waitFor(() => expect(asignar).toHaveBeenCalledWith('/'))
    expect(api.salir).toHaveBeenCalled()
    vi.unstubAllGlobals()
  })
})

describe('fetch con sesión', () => {
  it('manda la cookie a la API y avisa en un 401 de sesión', async () => {
    const llamadas: RequestInit[] = []
    const respuesta = new Response('{}', { status: 401, headers: { 'X-Nexora-Sesion': 'requerida' } })
    const destino = { fetch: async (_url: RequestInfo | URL, init?: RequestInit) => { llamadas.push(init ?? {}); return respuesta }, dispatchEvent: vi.fn(() => true) }
    instalarSesionEnFetch(destino as unknown as Window, '/api')
    await destino.fetch('/api/bandeja')
    expect(llamadas[0].credentials).toBe('include')
    expect(destino.dispatchEvent).toHaveBeenCalledTimes(1)
  })

  it('un 401 sin la cabecera (Gmail sin conectar) no es de sesión', async () => {
    const respuesta = new Response('{}', { status: 401 })
    const llamadas: RequestInit[] = []
    const destino = { fetch: async (_url: RequestInfo | URL, init?: RequestInit) => { llamadas.push(init ?? {}); return respuesta }, dispatchEvent: vi.fn(() => true) }
    instalarSesionEnFetch(destino as unknown as Window, '/api')
    await destino.fetch('/api/correo/mensajes')
    await destino.fetch('https://otro.example/archivo')
    expect(llamadas[0].credentials).toBe('include')
    expect(llamadas[1].credentials).toBeUndefined()
    expect(destino.dispatchEvent).not.toHaveBeenCalled()
  })

  it('reconoce las rutas de la API', () => {
    expect(esDeLaApi('/api/x', '/api')).toBe(true)
    expect(esDeLaApi('http://localhost:8000/api/x', 'http://localhost:8000/api')).toBe(true)
    expect(esDeLaApi('/pdfjs/wasm/x', '/api')).toBe(false)
  })
})

describe('Configuración → Acceso', () => {
  const pintar = () => render(<SeccionAcceso onNotice={vi.fn()} onError={vi.fn()} />)

  it('sin administrador, encender pide crearlo primero y luego enciende', async () => {
    api.config.mockResolvedValue(configBase())
    api.crearUsuario.mockResolvedValue({ usuario: admin })
    api.guardarConfig.mockResolvedValue(configBase({ habilitado: true, hay_admin: true }))
    pintar()
    const interruptor = await screen.findByRole('switch', { name: 'Habilitar login' })
    expect(interruptor.getAttribute('aria-checked')).toBe('false')
    fireEvent.click(interruptor)
    expect(api.guardarConfig).not.toHaveBeenCalled()
    fireEvent.change(screen.getByLabelText('Correo del administrador'), { target: { value: 'Admin@Empresa.com' } })
    fireEvent.change(screen.getByLabelText('Nombre del administrador'), { target: { value: 'Administración' } })
    fireEvent.change(screen.getByLabelText('Contraseña del administrador'), { target: { value: 'clave-segura-1' } })
    fireEvent.change(screen.getByLabelText('Repite la contraseña'), { target: { value: 'otra-cosa-123' } })
    fireEvent.click(screen.getByRole('button', { name: 'Crear administrador y encender' }))
    expect((await screen.findByRole('alert')).textContent).toBe('Las contraseñas no coinciden.')
    fireEvent.change(screen.getByLabelText('Repite la contraseña'), { target: { value: 'clave-segura-1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Crear administrador y encender' }))
    await waitFor(() => expect(api.guardarConfig).toHaveBeenCalledWith({ habilitado: true }))
    expect(api.crearUsuario).toHaveBeenCalledWith({ correo: 'admin@empresa.com', nombre: 'Administración', rol: 'admin', contrasena: 'clave-segura-1' })
    await waitFor(() => expect(screen.getByRole('switch', { name: 'Habilitar login' }).getAttribute('aria-checked')).toBe('true'))
  })

  it('apagarlo pide confirmación', async () => {
    api.config.mockResolvedValue(configBase({ habilitado: true, hay_admin: true, actualizado_por: 'admin' }))
    api.guardarConfig.mockResolvedValue(configBase({ habilitado: false, hay_admin: true }))
    pintar()
    fireEvent.click(await screen.findByRole('switch', { name: 'Habilitar login' }))
    expect(api.guardarConfig).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Sí, apagar' }))
    await waitFor(() => expect(api.guardarConfig).toHaveBeenCalledWith({ habilitado: false }))
  })

  it('guarda los minutos de inactividad (5 a 240) y la duración máxima (1 a 72 h)', async () => {
    api.config.mockResolvedValue(configBase({ hay_admin: true }))
    api.guardarConfig.mockResolvedValue(configBase({ hay_admin: true, minutos_inactividad: 30, horas_maximas: 4 }))
    pintar()
    const minutos = await screen.findByLabelText('Minutos de inactividad')
    const horas = screen.getByLabelText('Duración máxima en horas')
    expect((minutos as HTMLInputElement).value).toBe('15')
    const guardar = () => screen.getByRole('button', { name: 'Guardar' }) as HTMLButtonElement
    expect(guardar().disabled).toBe(true)
    for (const invalido of ['4', '241']) {
      fireEvent.change(minutos, { target: { value: invalido } })
      expect(guardar().disabled).toBe(true)
    }
    fireEvent.change(minutos, { target: { value: '30' } })
    fireEvent.change(horas, { target: { value: '99' } })
    expect(guardar().disabled).toBe(true)
    fireEvent.change(horas, { target: { value: '4' } })
    fireEvent.click(guardar())
    await waitFor(() => expect(api.guardarConfig).toHaveBeenCalledWith({ minutos_inactividad: 30, horas_maximas: 4 }))
  })
})
