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
    eliminarUsuario: vi.fn(), quitarDobleFactorDe: vi.fn(),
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
const estadoDe = (rol: 'admin' | 'operador', pestanas: string[] = rol === 'admin' ? IDS_PESTANAS : PESTANAS_PREDETERMINADAS, superadmin = rol === 'admin'): EstadoAcceso => ({ habilitado: true, autenticado: true,
  estado_sesion: 'activa', exigir_doble_factor: false, pestanas,
  usuario: usuario({ id: rol === 'admin' ? '1' : '2', usuario: rol === 'admin' ? 'admin' : 'ana', nombre: rol === 'admin' ? 'Admin' : 'Ana', rol, superadmin }) })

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

describe('Usuarios (P-0)', () => {
  const cuentas: CuentaCorreo[] = [{ correo: 'cuenta@example.com', proveedor: 'gmail', usuario_id: null }]
  const dueno = usuario({ correo: 'dueno@empresa.com', nombre: 'Dueño', superadmin: true })
  const ana = usuario({ id: '2', usuario: 'ana', nombre: 'Ana', correo: 'ana@empresa.com', rol: 'operador', pestanas: ['correos', 'extraccion'] })
  const jefa = usuario({ id: '3', usuario: 'jefa', nombre: 'Jefa', correo: 'jefa@empresa.com', rol: 'admin' })
  const pedro = usuario({ id: '4', usuario: 'pedro', nombre: 'Pedro', correo: null, rol: 'operador', activo: false })
  const pintar = (estado = estadoDe('admin')) => render(<MemoryRouter><ProveedorAccesoFijo estado={estado}><UsuariosPage /></ProveedorAccesoFijo></MemoryRouter>)
  const fila = (nombre: string) => screen.findByRole('row', { name: `Usuario ${nombre}` })
  const dialogo = () => screen.getByRole('dialog', { name: /usuario/ })

  beforeEach(() => {
    api.usuarios.mockResolvedValue({ usuarios: [dueno, ana, jefa, pedro] })
    api.cuentas.mockResolvedValue({ cuentas })
  })

  it('tablero: Correo, Nombre, Rol, Estatus y Acciones; SuperAdmin, falta de correo y búsqueda', async () => {
    pintar()
    const tabla = await screen.findByRole('table')
    expect(within(tabla).getAllByRole('columnheader').map((c) => c.textContent)).toEqual(['Correo', 'Nombre', 'Rol', 'Estatus', 'Acciones'])
    expect((await fila('dueno@empresa.com')).textContent).toContain('Administrador (SuperAdmin)')
    expect((await fila('jefa@empresa.com')).textContent).toContain('Administrador')
    const sinCorreo = await fila('pedro')
    expect(sinCorreo.textContent).toContain('Falta correo')
    expect(sinCorreo.textContent).toContain('Inactivo')
    expect(within(sinCorreo).getByRole('button', { name: 'Reactivar a Pedro' })).toBeTruthy()
    expect(screen.getByText(/no tiene correo/)).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Buscar por nombre o correo'), { target: { value: 'ANA@' } })
    expect(within(tabla).getAllByRole('row')).toHaveLength(2) // encabezado + Ana
    fireEvent.change(screen.getByLabelText('Buscar por nombre o correo'), { target: { value: 'jef' } })
    expect(screen.getByRole('row', { name: 'Usuario jefa@empresa.com' })).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Buscar por nombre o correo'), { target: { value: 'nadie' } })
    expect(screen.getByText('Ningún usuario coincide con la búsqueda.')).toBeTruthy()
  })

  it('Agregar usuario: el modal valida en pantalla, guarda, confirma y actualiza el tablero', async () => {
    api.crearUsuario.mockResolvedValue({ usuario: usuario({ id: '5', usuario: 'luis', correo: 'luis@empresa.com', rol: 'operador' }) })
    pintar()
    await fila('ana@empresa.com')
    fireEvent.click(screen.getByRole('button', { name: 'Agregar usuario' }))
    const modal = dialogo()
    expect(within(modal).getByRole('heading').textContent).toBe('Agregar usuario')
    expect(within(modal).getAllByRole('option').map((o) => o.textContent)).toEqual(['Operador', 'Administrador', 'Activo', 'Inactivo'])
    fireEvent.click(within(modal).getByRole('button', { name: 'Agregar usuario' }))
    for (const texto of ['El correo es obligatorio.', 'El nombre es obligatorio.', 'La contraseña es obligatoria.']) expect(within(modal).getByText(texto)).toBeTruthy()
    fireEvent.change(within(modal).getByLabelText('Correo (para iniciar sesión)'), { target: { value: 'luis@empresa' } })
    fireEvent.change(within(modal).getByLabelText('Nombre'), { target: { value: ' Luis ' } })
    fireEvent.change(within(modal).getByLabelText('Contraseña'), { target: { value: 'corta' } })
    expect(within(modal).getByText('Escribe un correo válido (nombre@empresa.com).')).toBeTruthy()
    expect(within(modal).getByText('La contraseña debe tener al menos 8 caracteres.')).toBeTruthy()
    fireEvent.click(within(modal).getByRole('button', { name: 'Agregar usuario' }))
    expect(api.crearUsuario).not.toHaveBeenCalled()
    fireEvent.change(within(modal).getByLabelText('Correo (para iniciar sesión)'), { target: { value: ' Luis@Empresa.com ' } })
    fireEvent.change(within(modal).getByLabelText('Contraseña'), { target: { value: 'clave-segura-1' } })
    fireEvent.click(within(modal).getByRole('button', { name: 'Agregar usuario' }))
    await waitFor(() => expect(api.crearUsuario).toHaveBeenCalledWith({ correo: 'luis@empresa.com', nombre: 'Luis', rol: 'operador', contrasena: 'clave-segura-1', activo: true,
      pestanas: PESTANAS_PREDETERMINADAS }))
    expect((await screen.findByRole('status')).textContent).toBe('Usuario creado.')
    expect(screen.queryByRole('dialog')).toBeNull()
    await waitFor(() => expect(api.usuarios).toHaveBeenCalledTimes(2))
  })

  it('flujo alterno: correo repetido o error al guardar se muestra en el modal, que sigue abierto', async () => {
    api.crearUsuario.mockRejectedValue(new ErrorApi('Ya existe un usuario con ese correo.', 409, 'correo_duplicado', null))
    pintar()
    await fila('ana@empresa.com')
    fireEvent.click(screen.getByRole('button', { name: 'Agregar usuario' }))
    const modal = dialogo()
    fireEvent.change(within(modal).getByLabelText('Correo (para iniciar sesión)'), { target: { value: 'ANA@empresa.com' } })
    fireEvent.change(within(modal).getByLabelText('Nombre'), { target: { value: 'Otra Ana' } })
    fireEvent.change(within(modal).getByLabelText('Contraseña'), { target: { value: 'clave-segura-1' } })
    fireEvent.click(within(modal).getByRole('button', { name: 'Agregar usuario' }))
    expect((await within(modal).findByRole('alert')).textContent).toBe('Ya existe un usuario con ese correo.')
    expect(screen.getByRole('dialog')).toBeTruthy()
    expect((within(modal).getByLabelText('Correo (para iniciar sesión)') as HTMLInputElement).value).toBe('ANA@empresa.com')
    expect((within(modal).getByLabelText('Contraseña') as HTMLInputElement).value).toBe('')
    expect(screen.queryByRole('status')).toBeNull()
  })

  it('Editar (contraseña opcional), dar de baja, reactivar y eliminar con confirmación', async () => {
    api.editarUsuario.mockResolvedValue({ usuario: ana })
    api.eliminarUsuario.mockResolvedValue({ usuario: ana })
    pintar()
    const renglon = await fila('ana@empresa.com')
    fireEvent.click(within(renglon).getByRole('button', { name: 'Editar Ana' }))
    const modal = dialogo()
    expect((within(modal).getByLabelText('Correo (para iniciar sesión)') as HTMLInputElement).value).toBe('ana@empresa.com')
    expect(within(modal).getByText('Déjala vacía para no cambiarla. Si la cambias, se cierran sus sesiones.')).toBeTruthy()
    fireEvent.change(within(modal).getByLabelText('Nombre'), { target: { value: 'Ana María' } })
    fireEvent.click(within(modal).getByRole('checkbox', { name: 'Extracción' }))
    fireEvent.click(within(modal).getByRole('button', { name: 'Guardar cambios' }))
    await waitFor(() => expect(api.editarUsuario).toHaveBeenCalledWith('2', { correo: 'ana@empresa.com', nombre: 'Ana María', rol: 'operador', activo: true, pestanas: ['correos'] }))
    expect((await screen.findByRole('status')).textContent).toBe('Usuario actualizado.')

    fireEvent.click(within(await fila('ana@empresa.com')).getByRole('button', { name: 'Dar de baja a Ana' }))
    await waitFor(() => expect(api.editarUsuario).toHaveBeenLastCalledWith('2', { activo: false }))
    expect((await screen.findByRole('status')).textContent).toContain('dado de baja')
    fireEvent.click(within(await fila('pedro')).getByRole('button', { name: 'Reactivar a Pedro' }))
    await waitFor(() => expect(api.editarUsuario).toHaveBeenLastCalledWith('4', { activo: true }))

    fireEvent.click(within(await fila('ana@empresa.com')).getByRole('button', { name: 'Eliminar a Ana' }))
    const confirmar = screen.getByRole('alertdialog', { name: '¿Eliminar a Ana?' })
    fireEvent.click(within(confirmar).getByRole('button', { name: 'Cancelar' }))
    expect(api.eliminarUsuario).not.toHaveBeenCalled()
    fireEvent.click(within(await fila('ana@empresa.com')).getByRole('button', { name: 'Eliminar a Ana' }))
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Sí, eliminar' }))
    await waitFor(() => expect(api.eliminarUsuario).toHaveBeenCalledWith('2'))
    expect((await screen.findByRole('status')).textContent).toBe('Usuario eliminado.')
    expect(screen.queryByRole('alertdialog')).toBeNull()
  })

  it('fila del SuperAdmin: solo «Editar»; su modal bloquea rol y estatus con el aviso, y manda la contraseña nueva', async () => {
    api.editarUsuario.mockResolvedValue({ usuario: dueno })
    pintar()
    const renglon = await fila('dueno@empresa.com')
    expect(within(renglon).getAllByRole('button').map((boton) => boton.textContent)).toEqual(['Editar'])
    expect(within(renglon).queryByRole('button', { name: /Dar de baja|Reactivar|Eliminar/ })).toBeNull()
    // Los demás sí tienen las tres acciones.
    expect(within(await fila('ana@empresa.com')).getAllByRole('button').map((boton) => boton.textContent)).toEqual(['Editar', 'Dar de baja', 'Eliminar'])
    fireEvent.click(within(renglon).getByRole('button', { name: 'Editar Dueño' }))
    const modal = dialogo()
    expect(within(modal).getByRole('note').textContent).toBe('El SuperAdmin no se puede dar de baja, eliminar ni cambiar de rol')
    expect((within(modal).getByLabelText('Rol') as HTMLSelectElement).disabled).toBe(true)
    expect((within(modal).getByLabelText('Estatus') as HTMLSelectElement).disabled).toBe(true)
    for (const campo of ['Correo (para iniciar sesión)', 'Nombre', 'Contraseña nueva (opcional)']) expect((within(modal).getByLabelText(campo) as HTMLInputElement).disabled).toBe(false)
    fireEvent.change(within(modal).getByLabelText('Contraseña nueva (opcional)'), { target: { value: 'nueva-clave-99' } })
    fireEvent.click(within(modal).getByRole('button', { name: 'Guardar cambios' }))
    await waitFor(() => expect(api.editarUsuario).toHaveBeenCalledWith('1', { correo: 'dueno@empresa.com', nombre: 'Dueño', contrasena: 'nueva-clave-99' }))
  })

  it('un administrador que no es el SuperAdmin solo administra operadores', async () => {
    pintar(estadoDe('admin', IDS_PESTANAS, false))
    expect((within(await fila('dueno@empresa.com')).getByRole('button', { name: 'Editar Dueño' }) as HTMLButtonElement).disabled).toBe(true)
    const otraAdmin = await fila('jefa@empresa.com')
    for (const accion of ['Editar Jefa', 'Dar de baja a Jefa', 'Eliminar a Jefa']) {
      expect((within(otraAdmin).getByRole('button', { name: accion }) as HTMLButtonElement).disabled).toBe(true)
    }
    const renglon = await fila('ana@empresa.com')
    expect((within(renglon).getByRole('button', { name: 'Editar Ana' }) as HTMLButtonElement).disabled).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Agregar usuario' }))
    expect((within(dialogo()).getByRole('option', { name: 'Administrador' }) as HTMLOptionElement).disabled).toBe(true)
    expect(within(dialogo()).getByText('Solo el SuperAdmin crea administradores.')).toBeTruthy()
  })

  it('asigna cuentas de correo a un usuario', async () => {
    api.asignarCuenta.mockResolvedValue({ cuentas })
    pintar()
    await fila('ana@empresa.com')
    fireEvent.change(screen.getByLabelText('Usuario de cuenta@example.com'), { target: { value: '2' } })
    await waitFor(() => expect(api.asignarCuenta).toHaveBeenCalledWith('cuenta@example.com', '2'))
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

  it('en el modal de Usuarios el admin marca las pestañas de un operador; Usuarios y Acceso no se pueden marcar', async () => {
    const ana = usuario({ id: '2', usuario: 'ana', nombre: 'Ana', correo: 'ana@empresa.com', rol: 'operador', pestanas: ['correos', 'extraccion'] })
    api.usuarios.mockResolvedValue({ usuarios: [usuario({ correo: 'admin@empresa.com', pestanas: IDS_PESTANAS, superadmin: true }), ana] })
    api.cuentas.mockResolvedValue({ cuentas: [] })
    api.editarUsuario.mockResolvedValue({ usuario: ana })
    render(<MemoryRouter><ProveedorAccesoFijo estado={estadoDe('admin')}><UsuariosPage /></ProveedorAccesoFijo></MemoryRouter>)
    const fila = await screen.findByRole('row', { name: 'Usuario ana@empresa.com' })
    fireEvent.click(within(fila).getByRole('button', { name: 'Editar Ana' }))
    const grupo = within(screen.getByRole('dialog')).getByRole('group', { name: 'Pestañas que ve' })
    expect((within(grupo).getByRole('checkbox', { name: 'Correos' }) as HTMLInputElement).checked).toBe(true)
    expect((within(grupo).getByRole('checkbox', { name: 'Usuarios (solo administradores)' }) as HTMLInputElement).disabled).toBe(true)
    expect((within(grupo).getByRole('checkbox', { name: 'Acceso (login) (solo administradores)' }) as HTMLInputElement).disabled).toBe(true)
    fireEvent.click(within(grupo).getByRole('checkbox', { name: 'Extracción' }))
    fireEvent.click(within(grupo).getByRole('checkbox', { name: 'SaveData' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Guardar cambios' }))
    await waitFor(() => expect(api.editarUsuario).toHaveBeenCalledWith('2', expect.objectContaining({ pestanas: ['correos', 'config.savedata'] })))
    // Para un administrador no hay casillas: ve todo.
    fireEvent.click(within(await screen.findByRole('row', { name: 'Usuario admin@empresa.com' })).getByRole('button', { name: 'Editar Admin' }))
    expect(within(screen.getByRole('dialog')).queryAllByRole('checkbox')).toHaveLength(0)
    expect(screen.getByRole('dialog').textContent).toContain('ve todas las pestañas')
  })
})
