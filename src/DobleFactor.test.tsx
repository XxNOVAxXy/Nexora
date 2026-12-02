// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { EstadoAcceso, UsuarioAcceso } from './services/accesoApi'
import { ErrorApi } from './services/extraccionesApi'

const { api } = vi.hoisted(() => ({
  api: {
    estado: vi.fn(), entrar: vi.fn(), salir: vi.fn(), config: vi.fn(), guardarConfig: vi.fn(), crearUsuario: vi.fn(), usuarios: vi.fn(), editarUsuario: vi.fn(),
    restablecerContrasena: vi.fn(), cuentas: vi.fn(), asignarCuenta: vi.fn(), perfil: vi.fn(), editarPerfil: vi.fn(), cambiarContrasena: vi.fn(),
    verificarCodigo: vi.fn(), iniciarDobleFactor: vi.fn(), activarDobleFactor: vi.fn(), regenerarCodigos: vi.fn(), quitarDobleFactor: vi.fn(), quitarDobleFactorDe: vi.fn(),
  },
}))
vi.mock('./services/accesoApi', async (importOriginal) => {
  const real = await importOriginal<typeof import('./services/accesoApi')>()
  return { ...real, accesoApi: api }
})

const { ProveedorAcceso, ProveedorAccesoFijo, SeccionAcceso, SeccionDobleFactor } = await import('./Acceso')
const { UsuariosPage } = await import('./Usuarios')

const ana: UsuarioAcceso = { id: '2', usuario: 'ana', nombre: 'Ana', correo: null, rol: 'operador', sistema: false, doble_factor: false, activo: true }
const estado = (cambios: Partial<EstadoAcceso>): EstadoAcceso => ({ habilitado: true, autenticado: false, estado_sesion: null, usuario: ana, exigir_doble_factor: false, ...cambios })
const dentro = estado({ autenticado: true, estado_sesion: 'activa' })
const CODIGOS = ['abcd-efgh', 'jkmn-pqrs']

beforeEach(() => { Object.values(api).forEach((simulado) => simulado.mockReset()) })
afterEach(() => cleanup())

describe('login con doble factor', () => {
  it('después de la contraseña pide el código; acepta uno de respaldo', async () => {
    api.estado.mockResolvedValue(estado({ estado_sesion: 'falta_codigo' }))
    api.verificarCodigo.mockRejectedValueOnce(new ErrorApi('Código incorrecto.', 401, 'codigo_invalido', null)).mockResolvedValueOnce(dentro)
    render(<ProveedorAcceso><div>Pantalla de la app</div></ProveedorAcceso>)
    const forma = await screen.findByRole('form', { name: 'Código de verificación' })
    expect(screen.queryByText('Pantalla de la app')).toBeNull()
    fireEvent.change(within(forma).getByLabelText('Código de 6 dígitos'), { target: { value: '12a3456' } })
    expect((within(forma).getByLabelText('Código de 6 dígitos') as HTMLInputElement).value).toBe('123456')
    fireEvent.click(within(forma).getByRole('button', { name: 'Verificar' }))
    expect((await screen.findByRole('alert')).textContent).toBe('Código incorrecto.')
    fireEvent.click(screen.getByRole('button', { name: 'Usar un código de respaldo' }))
    fireEvent.change(screen.getByLabelText('Código de respaldo'), { target: { value: 'abcd-efgh' } })
    fireEvent.click(screen.getByRole('button', { name: 'Verificar' }))
    expect(await screen.findByText('Pantalla de la app')).toBeTruthy()
    expect(api.verificarCodigo).toHaveBeenLastCalledWith('abcd-efgh')
  })

  it('si el admin lo exige y no lo tiene, lo activa con el QR antes de entrar', async () => {
    api.estado.mockResolvedValueOnce(estado({ estado_sesion: 'falta_configurar', exigir_doble_factor: true })).mockResolvedValueOnce(dentro)
    api.iniciarDobleFactor.mockResolvedValue({ secreto: 'JBSWY3DPEHPK3PXP', uri: 'otpauth://totp/Servicios:ana', qr: 'data:image/png;base64,iVBORw0KGgo=' })
    api.activarDobleFactor.mockResolvedValue({ usuario: { ...ana, doble_factor: true }, codigos_respaldo: CODIGOS })
    render(<ProveedorAcceso><div>Pantalla de la app</div></ProveedorAcceso>)
    fireEvent.click(await screen.findByRole('button', { name: 'Activar doble factor' }))
    const qr = await screen.findByRole('img', { name: 'Código QR para la app autenticadora' })
    expect(qr.getAttribute('src')).toBe('data:image/png;base64,iVBORw0KGgo=')
    // Nítido y sin nada que cambie los píxeles; sobre fondo blanco propio.
    expect(qr.className.split(' ').filter((clase) => /^(h|w|p|max-w)-/.test(clase))).toEqual([])
    expect(qr.style.imageRendering).toBe('pixelated')
    expect([qr.style.filter, qr.style.opacity, qr.style.transform, qr.style.colorScheme, qr.style.backgroundColor]).toEqual(['none', '1', 'none', 'light', 'rgb(255, 255, 255)'])
    // Con el tamaño del PNG conocido, el ancho es un número entero de píxeles físicos por píxel del PNG.
    Object.defineProperty(qr, 'naturalWidth', { value: 490 })
    fireEvent.load(qr)
    expect(qr.style.width).toBe(`${490 / (window.devicePixelRatio || 1) * Math.max(1, Math.floor(window.devicePixelRatio || 1))}px`)
    // «Ampliar»: modal sobre fondo blanco; se cierra con Esc.
    fireEvent.click(screen.getByRole('button', { name: 'Ampliar' }))
    const modal = screen.getByRole('dialog', { name: 'Código QR ampliado' })
    expect(modal.style.backgroundColor).toBe('rgb(255, 255, 255)')
    expect(within(modal).getByRole('img').getAttribute('src')).toBe('data:image/png;base64,iVBORw0KGgo=')
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByRole('dialog', { name: 'Código QR ampliado' })).toBeNull()
    // La clave manual sigue ahí.
    expect(screen.getByText('JBSWY3DPEHPK3PXP')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Código para activar'), { target: { value: '654321' } })
    fireEvent.click(screen.getByRole('button', { name: 'Activar' }))
    const region = await screen.findByRole('region', { name: 'Códigos de respaldo' })
    expect(within(region).getAllByRole('listitem').map((item) => item.textContent)).toEqual(CODIGOS)
    expect(api.activarDobleFactor).toHaveBeenCalledWith('654321')
    fireEvent.click(within(region).getByRole('button', { name: 'Ya los guardé' }))
    expect(await screen.findByText('Pantalla de la app')).toBeTruthy()
  })
})

describe('Mi perfil → Doble factor', () => {
  it('con el doble factor activo: códigos nuevos (pide contraseña); no se puede quitar si es obligatorio', async () => {
    api.perfil.mockResolvedValue({ usuario: { ...ana, doble_factor: true } })
    api.regenerarCodigos.mockResolvedValue({ codigos_respaldo: CODIGOS })
    render(<ProveedorAccesoFijo estado={{ ...dentro, exigir_doble_factor: true }}><SeccionDobleFactor /></ProveedorAccesoFijo>)
    const seccion = await screen.findByRole('region', { name: 'Doble factor' })
    expect(within(seccion).queryByRole('button', { name: 'Quitar doble factor' })).toBeNull()
    const boton = within(seccion).getByRole('button', { name: 'Códigos de respaldo nuevos' }) as HTMLButtonElement
    expect(boton.disabled).toBe(true)
    fireEvent.change(within(seccion).getByLabelText('Contraseña para el doble factor'), { target: { value: 'mi-clave-123' } })
    fireEvent.click(boton)
    await waitFor(() => expect(api.regenerarCodigos).toHaveBeenCalledWith('mi-clave-123'))
    expect(await screen.findByRole('region', { name: 'Códigos de respaldo' })).toBeTruthy()
  })

  it('sin obligación se puede quitar con la contraseña', async () => {
    api.perfil.mockResolvedValue({ usuario: { ...ana, doble_factor: true } })
    api.quitarDobleFactor.mockResolvedValue({ usuario: ana })
    render(<ProveedorAccesoFijo estado={dentro}><SeccionDobleFactor /></ProveedorAccesoFijo>)
    const seccion = await screen.findByRole('region', { name: 'Doble factor' })
    fireEvent.change(within(seccion).getByLabelText('Contraseña para el doble factor'), { target: { value: 'mi-clave-123' } })
    fireEvent.click(within(seccion).getByRole('button', { name: 'Quitar doble factor' }))
    await waitFor(() => expect(api.quitarDobleFactor).toHaveBeenCalledWith('mi-clave-123'))
    expect(await within(seccion).findByRole('button', { name: 'Activar doble factor' })).toBeTruthy()
  })
})

describe('administración del doble factor', () => {
  it('Configuración → Acceso: interruptor "Exigir doble factor a todos"', async () => {
    api.config.mockResolvedValue({ habilitado: true, minutos_inactividad: 15, horas_maximas: 8, exigir_doble_factor: false, hay_admin: true, actualizado: null, actualizado_por: null })
    api.guardarConfig.mockResolvedValue({ habilitado: true, minutos_inactividad: 15, horas_maximas: 8, exigir_doble_factor: true, hay_admin: true, actualizado: null, actualizado_por: 'admin' })
    render(<SeccionAcceso onNotice={vi.fn()} onError={vi.fn()} />)
    fireEvent.click(await screen.findByRole('switch', { name: 'Exigir doble factor a todos' }))
    await waitFor(() => expect(api.guardarConfig).toHaveBeenCalledWith({ exigir_doble_factor: true }))
    await waitFor(() => expect(screen.getByRole('switch', { name: 'Exigir doble factor a todos' }).getAttribute('aria-checked')).toBe('true'))
  })

  it('Usuarios: el admin quita el doble factor de quien perdió el teléfono', async () => {
    api.usuarios.mockResolvedValue({ usuarios: [{ ...ana, doble_factor: true }], total: 1, pagina: 1, por_pagina: 10 })
    api.cuentas.mockResolvedValue({ cuentas: [], usuarios: [] })
    api.quitarDobleFactorDe.mockResolvedValue({ usuario: ana })
    render(<MemoryRouter><ProveedorAccesoFijo estado={{ ...dentro, usuario: { ...ana, id: '1', usuario: 'admin', rol: 'admin' } }}><UsuariosPage /></ProveedorAccesoFijo></MemoryRouter>)
    // Está en el modal de edición (en la fila solo van las acciones según el estatus).
    fireEvent.click(await screen.findByRole('button', { name: /^Editar / }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Quitar doble factor' }))
    await waitFor(() => expect(api.quitarDobleFactorDe).toHaveBeenCalledWith('2'))
  })
})

describe('QR: píxeles enteros a cualquier escala', () => {
  it('cada píxel del PNG ocupa un número entero de píxeles físicos a 100 %, 125 %, 150 % y 200 %', async () => {
    const { anchoCss, vecesAmpliado, vecesEnLinea } = await import('./QrDobleFactor')
    for (const [dpr, veces] of [[1, 1], [1.25, 1], [1.5, 1], [2, 2]] as const) {
      expect(vecesEnLinea(dpr)).toBe(veces)
      const fisicos = anchoCss(490, dpr, vecesEnLinea(dpr)) * dpr
      expect(fisicos).toBe(490 * veces)
    }
    // Ampliado: el mayor múltiplo que cabe en el 85 % del lado corto (900 × 0.85 × 1.5 / 490 → 2).
    expect(vecesAmpliado(490, 1.5, 1366, 900)).toBe(2)
    expect(vecesAmpliado(490, 1, 400, 300)).toBe(1)
  })
})
