// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { CuentaCorreo, EstadoAcceso, UsuarioAcceso } from './services/accesoApi'
import { ErrorApi } from './services/extraccionesApi'
import { IDS_PESTANAS, PESTANAS_PREDETERMINADAS } from './compartido/pestanas'

const { api } = vi.hoisted(() => ({
  api: {
    estado: vi.fn(), entrar: vi.fn(), salir: vi.fn(), config: vi.fn(), guardarConfig: vi.fn(), crearUsuario: vi.fn(), usuarios: vi.fn(), editarUsuario: vi.fn(),
    restablecerContrasena: vi.fn(), cuentas: vi.fn(), asignarCuenta: vi.fn(), perfil: vi.fn(), editarPerfil: vi.fn(), cambiarContrasena: vi.fn(),
  },
}))
vi.mock('./services/accesoApi', async (importOriginal) => {
  const real = await importOriginal<typeof import('./services/accesoApi')>()
  return { ...real, accesoApi: api }
})
vi.mock('./services/inboxStore', () => ({
  claveEstado: (messageId: string, partId: string) => `${messageId}:${partId}`,
  inboxStore: {
    subscribe: () => () => undefined, version: () => 0, loadStatus: vi.fn(async () => ({ connected: false, email: null })), cachedStatus: () => ({ connected: false, email: null }),
    cachedListado: () => null, loadListado: vi.fn(async () => null), loadEstados: vi.fn(async () => null), loadMore: vi.fn(async () => null), lastFiltro: () => 'estados',
    lastFolder: () => 'inbox', setLastFolder: vi.fn(), clear: vi.fn(), invalidarEstados: vi.fn(),
  },
}))

const { ProveedorAccesoFijo } = await import('./Acceso')
const { PerfilPage, UsuariosPage } = await import('./Usuarios')
const { default: App } = await import('./App')

const usuario = (cambios: Partial<UsuarioAcceso>): UsuarioAcceso => ({ id: '1', usuario: 'admin', nombre: 'Admin', correo: null, rol: 'admin', sistema: false, doble_factor: false, activo: true,
  ultimo_acceso: null, creado: null, bloqueado_hasta: null, ...cambios })
const estadoDe = (rol: 'admin' | 'operador', pestanas: string[] = rol === 'admin' ? IDS_PESTANAS : PESTANAS_PREDETERMINADAS): EstadoAcceso => ({ habilitado: true, autenticado: true,
  estado_sesion: 'activa', exigir_doble_factor: false, pestanas,
  usuario: usuario({ id: rol === 'admin' ? '1' : '2', usuario: rol === 'admin' ? 'admin' : 'ana', nombre: rol === 'admin' ? 'Admin' : 'Ana', rol }) })

function Ruta() {
  return <div data-testid="ruta">{useLocation().pathname}</div>
}
const pintarApp = (rol: 'admin' | 'operador', ruta: string, pestanas?: string[]) =>
  render(<MemoryRouter initialEntries={[ruta]}><ProveedorAccesoFijo estado={estadoDe(rol, pestanas)}><App /><Ruta /></ProveedorAccesoFijo></MemoryRouter>)

beforeEach(() => {
  Object.values(api).forEach((simulado) => simulado.mockReset())
  vi.stubGlobal('fetch', vi.fn(() => new Promise(() => undefined)))
  api.perfil.mockResolvedValue({ usuario: usuario({ id: '2', usuario: 'ana', nombre: 'Ana', rol: 'operador' }) })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('Menú y pantallas según el rol', () => {
  it('el operador no ve Configuración, Cuentas IMAP ni Usuarios', async () => {
    pintarApp('operador', '/perfil')
    const menu = await screen.findByRole('navigation')
    expect(within(menu).queryByRole('link', { name: /Configuración/ })).toBeNull()
    expect(within(menu).queryByRole('link', { name: /Cuentas IMAP/ })).toBeNull()
    expect(within(menu).queryByRole('link', { name: /Usuarios/ })).toBeNull()
    expect(within(menu).getByRole('link', { name: /Correos/ })).toBeTruthy()
  })

  it('el operador que escribe la dirección de una pantalla de admin vuelve a Correos', async () => {
    for (const ruta of ['/configuracion/acceso', '/imap', '/usuarios']) {
      pintarApp('operador', ruta)
      await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/emails'))
      cleanup()
    }
  })

  it('el administrador sí ve las tres', async () => {
    api.usuarios.mockResolvedValue({ usuarios: [] })
    api.cuentas.mockResolvedValue({ cuentas: [] })
    pintarApp('admin', '/usuarios')
    const menu = await screen.findByRole('navigation')
    for (const nombre of [/Configuración/, /Cuentas IMAP/, /Usuarios/]) expect(within(menu).getByRole('link', { name: nombre })).toBeTruthy()
    expect(screen.getByTestId('ruta').textContent).toBe('/usuarios')
  })
})

describe('Usuarios', () => {
  const cuentas: CuentaCorreo[] = [{ correo: 'cuenta@example.com', proveedor: 'gmail', usuario_id: null }]
  const lista = [usuario({}), usuario({ id: '2', usuario: 'ana', nombre: 'Ana', rol: 'operador' })]

  it('crea, cambia rol, desactiva, restablece la contraseña y asigna cuentas', async () => {
    api.usuarios.mockResolvedValue({ usuarios: lista })
    api.cuentas.mockResolvedValue({ cuentas })
    api.crearUsuario.mockResolvedValue({ usuario: usuario({ id: '3', usuario: 'luis' }) })
    api.editarUsuario.mockResolvedValue({ usuario: lista[1] })
    api.restablecerContrasena.mockResolvedValue({ usuario: lista[1] })
    api.asignarCuenta.mockResolvedValue({ cuentas })
    render(<MemoryRouter><ProveedorAccesoFijo estado={estadoDe('admin')}><UsuariosPage /></ProveedorAccesoFijo></MemoryRouter>)
    const ana = await screen.findByRole('listitem', { name: 'Usuario ana' })

    fireEvent.change(screen.getByLabelText('Usuario nuevo'), { target: { value: 'luis' } })
    fireEvent.change(screen.getByLabelText('Nombre nuevo'), { target: { value: 'Luis' } })
    fireEvent.change(screen.getByLabelText('Contraseña nueva'), { target: { value: 'clave-segura-1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Crear usuario' }))
    await waitFor(() => expect(api.crearUsuario).toHaveBeenCalledWith({ usuario: 'luis', nombre: 'Luis', correo: null, rol: 'operador', contrasena: 'clave-segura-1' }))
    expect((await screen.findByRole('status')).textContent).toContain('luis')
    expect((screen.getByLabelText('Contraseña nueva') as HTMLInputElement).value).toBe('')

    fireEvent.change(within(ana).getByLabelText('Rol de ana'), { target: { value: 'admin' } })
    await waitFor(() => expect(api.editarUsuario).toHaveBeenCalledWith('2', { rol: 'admin' }))
    fireEvent.click(within(ana).getByRole('button', { name: 'Desactivar' }))
    await waitFor(() => expect(api.editarUsuario).toHaveBeenCalledWith('2', { activo: false }))

    fireEvent.click(within(ana).getByRole('button', { name: /Restablecer contraseña/ }))
    fireEvent.change(within(ana).getByLabelText('Contraseña nueva de ana'), { target: { value: 'otra-clave-22' } })
    fireEvent.click(within(ana).getByRole('button', { name: 'Guardar contraseña' }))
    await waitFor(() => expect(api.restablecerContrasena).toHaveBeenCalledWith('2', 'otra-clave-22'))

    fireEvent.change(screen.getByLabelText('Usuario de cuenta@example.com'), { target: { value: '2' } })
    await waitFor(() => expect(api.asignarCuenta).toHaveBeenCalledWith('cuenta@example.com', '2'))
  })

  it('muestra el error del backend (último administrador)', async () => {
    api.usuarios.mockResolvedValue({ usuarios: [usuario({})] })
    api.cuentas.mockResolvedValue({ cuentas: [] })
    api.editarUsuario.mockRejectedValue(new ErrorApi('No se puede quitar al último administrador activo: crea o activa otro primero.', 409, 'ultimo_admin', null))
    render(<MemoryRouter><ProveedorAccesoFijo estado={estadoDe('admin')}><UsuariosPage /></ProveedorAccesoFijo></MemoryRouter>)
    fireEvent.click(await screen.findByRole('button', { name: 'Desactivar' }))
    expect((await screen.findByRole('alert')).textContent).toContain('último administrador')
  })
})

describe('Mi perfil', () => {
  it('cambia los datos y la contraseña (pide la actual y que coincida)', async () => {
    api.editarPerfil.mockResolvedValue({ usuario: usuario({ id: '2', usuario: 'ana', nombre: 'Ana López', rol: 'operador' }) })
    api.cambiarContrasena.mockResolvedValue({ usuario: usuario({ id: '2' }) })
    render(<MemoryRouter><ProveedorAccesoFijo estado={estadoDe('operador')}><PerfilPage /></ProveedorAccesoFijo></MemoryRouter>)
    await waitFor(() => expect((screen.getByLabelText('Mi nombre') as HTMLInputElement).value).toBe('Ana'))
    fireEvent.change(screen.getByLabelText('Mi nombre'), { target: { value: 'Ana López' } })
    fireEvent.change(screen.getByLabelText('Mi correo'), { target: { value: 'ana@empresa.com' } })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar mis datos' }))
    await waitFor(() => expect(api.editarPerfil).toHaveBeenCalledWith('Ana López', 'ana@empresa.com'))

    fireEvent.change(screen.getByLabelText('Contraseña actual'), { target: { value: 'la-actual-1' } })
    fireEvent.change(screen.getByLabelText('Contraseña nueva'), { target: { value: 'la-nueva-12' } })
    fireEvent.change(screen.getByLabelText('Repite la contraseña nueva'), { target: { value: 'otra-cosa-1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Cambiar contraseña' }))
    expect((await screen.findByRole('alert')).textContent).toContain('no coinciden')
    expect(api.cambiarContrasena).not.toHaveBeenCalled()
    fireEvent.change(screen.getByLabelText('Repite la contraseña nueva'), { target: { value: 'la-nueva-12' } })
    fireEvent.click(screen.getByRole('button', { name: 'Cambiar contraseña' }))
    await waitFor(() => expect(api.cambiarContrasena).toHaveBeenCalledWith('la-actual-1', 'la-nueva-12'))
    expect((screen.getByLabelText('Contraseña actual') as HTMLInputElement).value).toBe('')
  })
})

describe('Permisos por pestaña', () => {
  it('el menú muestra solo las pestañas del operador; Configuración aparece con una sola sección', async () => {
    pintarApp('operador', '/perfil', ['envios', 'config.savedata'])
    const menu = await screen.findByRole('navigation')
    const enlaces = within(menu).getAllByRole('link').map((enlace) => enlace.textContent)
    expect(enlaces.some((texto) => texto?.includes('Envíos'))).toBe(true)
    expect(enlaces.some((texto) => texto?.includes('Configuración'))).toBe(true)
    for (const nombre of [/Correos/, /Extracción/, /Captura manual/, /Cuentas IMAP/, /Usuarios/]) expect(within(menu).queryByRole('link', { name: nombre })).toBeNull()
  })

  it('la URL directa a una pestaña no permitida redirige a la primera permitida con un aviso', async () => {
    pintarApp('operador', '/emails', ['envios'])
    await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/envios'))
    expect(screen.getByRole('alert').textContent).toContain('Correos')
  })

  it('la primera pantalla tras el login es la primera pestaña permitida', async () => {
    pintarApp('operador', '/', ['captura', 'envios'])
    await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/bandeja'))
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('Configuración lleva a la primera sección permitida y bloquea las demás', async () => {
    pintarApp('operador', '/configuracion', ['config.savedata'])
    await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/configuracion/savedata'))
    cleanup()
    pintarApp('operador', '/configuracion/conexiones', ['config.savedata'])
    await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/configuracion/savedata'))
    expect(screen.getByRole('alert').textContent).toContain('Conexiones')
  })

  it('sin pestañas: aviso de que no tiene ninguna, y Mi perfil sigue disponible', async () => {
    pintarApp('operador', '/', [])
    expect(await screen.findByText('Sin pestañas asignadas')).toBeTruthy()
    expect(screen.getByTestId('ruta').textContent).toBe('/sin-pestanas')
  })

  it('el admin ve todas aunque no traiga la lista', async () => {
    api.usuarios.mockResolvedValue({ usuarios: [] })
    api.cuentas.mockResolvedValue({ cuentas: [] })
    pintarApp('admin', '/imap', [])
    const menu = await screen.findByRole('navigation')
    for (const nombre of [/Correos/, /Configuración/, /Cuentas IMAP/, /Usuarios/]) expect(within(menu).getByRole('link', { name: nombre })).toBeTruthy()
    expect(screen.getByTestId('ruta').textContent).toBe('/imap')
  })

  it('en Usuarios el admin marca las pestañas de un operador; Usuarios y Acceso no se pueden marcar', async () => {
    const ana = usuario({ id: '2', usuario: 'ana', nombre: 'Ana', rol: 'operador', pestanas: ['correos', 'extraccion'] })
    api.usuarios.mockResolvedValue({ usuarios: [usuario({ pestanas: IDS_PESTANAS }), ana] })
    api.cuentas.mockResolvedValue({ cuentas: [] })
    api.editarUsuario.mockResolvedValue({ usuario: ana })
    render(<MemoryRouter><ProveedorAccesoFijo estado={estadoDe('admin')}><UsuariosPage /></ProveedorAccesoFijo></MemoryRouter>)
    const fila = await screen.findByRole('listitem', { name: 'Usuario ana' })
    expect(fila.textContent).toContain('Pestañas: Correos, Extracción')
    fireEvent.click(within(fila).getByRole('button', { name: 'Pestañas' }))
    const grupo = within(fila).getByRole('group', { name: 'Pestañas de ana' })
    expect((within(grupo).getByRole('checkbox', { name: 'Correos' }) as HTMLInputElement).checked).toBe(true)
    expect((within(grupo).getByRole('checkbox', { name: 'Usuarios (solo administradores)' }) as HTMLInputElement).disabled).toBe(true)
    expect((within(grupo).getByRole('checkbox', { name: 'Acceso (login) (solo administradores)' }) as HTMLInputElement).disabled).toBe(true)
    fireEvent.click(within(grupo).getByRole('checkbox', { name: 'Extracción' }))
    fireEvent.click(within(grupo).getByRole('checkbox', { name: 'SaveData' }))
    fireEvent.click(within(grupo).getByRole('button', { name: 'Guardar pestañas' }))
    await waitFor(() => expect(api.editarUsuario).toHaveBeenCalledWith('2', { pestanas: ['correos', 'config.savedata'] }))
    // Para un administrador no hay casillas: ve todo.
    const admin = screen.getByRole('listitem', { name: 'Usuario admin' })
    fireEvent.click(within(admin).getByRole('button', { name: 'Pestañas' }))
    expect(within(admin).queryAllByRole('checkbox')).toHaveLength(0)
    expect(admin.textContent).toContain('ve todas las pestañas')
  })
})
