// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { CuentaCorreo, EstadoAcceso, UsuarioAcceso } from './services/accesoApi'
import { ErrorApi } from './services/extraccionesApi'
import { IDS_PESTANAS, PESTANAS_PREDETERMINADAS } from './compartido/pestanas'
import { NOMBRE_PRODUCTO } from './compartido/marca'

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
    cachedAutomatico: () => null, cachedEstados: () => null, cachedVistos: () => null, loadVistos: vi.fn(async () => ({ cuentaId: '', corte: null, ids: new Set<string>() })), fijarUsuario: vi.fn(),
    subscribe: () => () => undefined, version: () => 0, loadStatus: vi.fn(async () => ({ connected: false, email: null })), cachedStatus: () => ({ connected: false, email: null }),
    cachedListado: () => null, loadListado: vi.fn(async () => null), loadEstados: vi.fn(async () => null), loadMore: vi.fn(async () => null), lastFiltro: () => 'estados',
    lastFolder: () => 'INBOX', setLastFolder: vi.fn(), clear: vi.fn(), invalidarEstados: vi.fn(), cachedCarpetas: () => null, loadCarpetas: vi.fn(async () => []),
  },
}))
vi.mock('./services/cuentaCorreoApi', async (importOriginal) => {
  const real = await importOriginal<typeof import('./services/cuentaCorreoApi')>()
  return { ...real, cuentaCorreoApi: { obtener: vi.fn(async () => ({ cuenta: null, ayuda: null })), guardar: vi.fn() } }
})

const { ProveedorAccesoFijo } = await import('./Acceso')
const { PerfilPage, UsuariosPage } = await import('./Usuarios')
const { default: App } = await import('./App')
const { iniciales } = await import('./services/accesoApi')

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
  it('el operador no ve Configuración, Correos → Correo ni Usuarios', async () => {
    pintarApp('operador', '/perfil')
    const menu = await screen.findByRole('navigation')
    expect(within(menu).queryByRole('link', { name: /Configuración/ })).toBeNull()
    expect(within(menu).queryByRole('link', { name: /^Correo$/ })).toBeNull()
    expect(within(menu).queryByRole('link', { name: /Usuarios/ })).toBeNull()
    expect(within(menu).getByRole('link', { name: /Correos/ })).toBeTruthy()
  })

  it('el operador que escribe la dirección de una pantalla de admin vuelve a Correos', async () => {
    for (const ruta of ['/configuracion/acceso', '/correos/correo', '/imap', '/configuracion/conexiones', '/usuarios']) {
      pintarApp('operador', ruta)
      await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/emails'))
      cleanup()
    }
  })

  it('barra superior: las iniciales del usuario con sesión (no «JD») y sin «Workspace / …»', async () => {
    pintarApp('operador', '/perfil')
    await screen.findByRole('navigation')
    expect(screen.getByTestId('iniciales-usuario').textContent).toBe('AN')
    expect(screen.queryByText('JD')).toBeNull()
    expect(screen.queryByText(/^Workspace \//)).toBeNull()
    expect(screen.getByRole('link', { name: 'Mi perfil (Ana)' }).getAttribute('href')).toBe('/perfil')
    // Sin el buscador «Buscar en …» (⌘K): solo avisos y avatar.
    expect(screen.queryByText('Buscar en Nexora')).toBeNull()
    expect(screen.queryByText('⌘ K')).toBeNull()
  })

  it('Mi perfil: «← Volver» regresa a la pantalla anterior, o a Correos si se entró directo', async () => {
    api.usuarios.mockResolvedValue({ usuarios: [], total: 0, pagina: 1, por_pagina: 10 })
    api.cuentas.mockResolvedValue({ cuentas: [], usuarios: [] })
    const { unmount } = pintarApp('admin', '/usuarios')
    fireEvent.click(await screen.findByRole('link', { name: /^Mi perfil/ }))
    fireEvent.click(await screen.findByRole('button', { name: 'Volver' }))
    await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/usuarios'))
    unmount()
    pintarApp('admin', '/perfil')
    fireEvent.click(await screen.findByRole('button', { name: 'Volver' }))
    await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/emails'))
  })

  it('el contenido usa el ancho completo (sin el tope de 1440 px)', async () => {
    pintarApp('operador', '/perfil')
    await screen.findByRole('navigation')
    const principal = screen.getByTestId('contenido-principal')
    expect(principal.className).toContain('w-full')
    expect(principal.className).not.toMatch(/max-w-\[/)
  })

  it('iniciales: dos palabras, una palabra, acentos y sin nombre', () => {
    expect(iniciales('Rolando Euan')).toBe('RE')
    expect(iniciales('  ángel   de la Cruz ')).toBe('ÁD')
    expect(iniciales('Ana')).toBe('AN')
    expect(iniciales('', 'jesus.perez@empresa.com')).toBe('JE')
    expect(iniciales(null, null)).toBe('?')
  })

  it('marca: la barra lateral dice «Servicios» (sin subtítulo) y ninguna pantalla dice «Nexora»', async () => {
    api.usuarios.mockResolvedValue({ usuarios: [], total: 0, pagina: 1, por_pagina: 10 })
    api.cuentas.mockResolvedValue({ cuentas: [], usuarios: [] })
    pintarApp('admin', '/usuarios')
    const menu = await screen.findByRole('navigation')
    const barra = menu.closest('aside') as HTMLElement
    expect(NOMBRE_PRODUCTO).toBe('Servicios')
    expect(within(barra).getByText('Servicios')).toBeTruthy()
    expect(within(barra).queryByText(/transaction intelligence/i)).toBeNull()
    await screen.findByText(/Quién puede entrar a Servicios/)
    expect(document.body.textContent).not.toMatch(/nexora/i)
  })

  it('barra lateral: sin «Espacio de trabajo»; abajo solo nombre, rol y «Cerrar sesión»', async () => {
    api.usuarios.mockResolvedValue({ usuarios: [], total: 0, pagina: 1, por_pagina: 10 })
    api.cuentas.mockResolvedValue({ cuentas: [], usuarios: [] })
    pintarApp('admin', '/usuarios')
    const menu = await screen.findByRole('navigation')
    const barra = menu.closest('aside') as HTMLElement
    expect(within(barra).queryByText('Espacio de trabajo')).toBeNull()
    expect(within(barra).queryByText('Cuenta conectada')).toBeNull()
    const pie = within(barra).getByRole('button', { name: /Cerrar sesión/ }).parentElement as HTMLElement
    expect(within(pie).getByRole('link', { name: /Admin/ }).textContent).toBe('AdminAdministrador (SuperAdmin)')
    expect(pie.parentElement?.textContent).toBe('AdminAdministrador (SuperAdmin)Cerrar sesión')
  })

  it('el administrador sí ve las tres', async () => {
    api.usuarios.mockResolvedValue({ usuarios: [] })
    api.cuentas.mockResolvedValue({ cuentas: [] })
    pintarApp('admin', '/usuarios')
    const menu = await screen.findByRole('navigation')
    for (const nombre of [/Configuración/, /^Correo$/, /Usuarios/]) expect(within(menu).getByRole('link', { name: nombre })).toBeTruthy()
    expect(screen.getByTestId('ruta').textContent).toBe('/usuarios')
  })
})

describe('Usuarios (P-0)', () => {
  const cuentas: CuentaCorreo[] = [{ correo: 'cuenta@example.com', proveedor: 'imap', usuario_id: null }]
  const dueno = usuario({ correo: 'dueno@empresa.com', nombre: 'Dueño', superadmin: true })
  const ana = usuario({ id: '2', usuario: 'ana', nombre: 'Ana', correo: 'ana@empresa.com', rol: 'operador', pestanas: ['correos', 'extraccion'] })
  const jefa = usuario({ id: '3', usuario: 'jefa', nombre: 'Jefa', correo: 'jefa@empresa.com', rol: 'admin' })
  const pedro = usuario({ id: '4', usuario: 'pedro', nombre: 'Pedro', correo: null, rol: 'operador', activo: false })
  const paginaDe = (usuarios: UsuarioAcceso[], total = usuarios.length, pagina = 1) => ({ usuarios, total, pagina, por_pagina: 10 })
  const pintar = (estado = estadoDe('admin')) => render(<MemoryRouter><ProveedorAccesoFijo estado={estado}><UsuariosPage /></ProveedorAccesoFijo></MemoryRouter>)
  const fila = (nombre: string) => screen.findByRole('row', { name: `Usuario ${nombre}` })
  const dialogo = () => screen.getByRole('dialog', { name: /usuario/ })
  const acciones = (renglon: HTMLElement) => within(renglon).getAllByRole('button').map((boton) => boton.textContent)

  beforeEach(() => {
    api.usuarios.mockResolvedValue(paginaDe([dueno, ana, jefa, pedro]))
    api.cuentas.mockResolvedValue({ cuentas, usuarios: [dueno, ana, jefa, pedro].map((u) => ({ id: String(u.id), nombre: u.nombre, correo: u.correo, usuario: u.usuario })) })
  })

  it('tablero: Correo, Nombre, Rol, Estatus y Acciones; SuperAdmin y falta de correo', async () => {
    pintar()
    const tabla = await screen.findByRole('table')
    expect(api.usuarios).toHaveBeenCalledWith({ pagina: 1, por_pagina: 10, buscar: '' })
    expect(within(tabla).getAllByRole('columnheader').map((c) => c.textContent)).toEqual(['Correo', 'Nombre', 'Rol', 'Estatus', 'Acciones'])
    expect((await fila('dueno@empresa.com')).textContent).toContain('Administrador (SuperAdmin)')
    const sinCorreo = await fila('pedro')
    expect(sinCorreo.textContent).toContain('Falta correo')
    expect(sinCorreo.textContent).toContain('Inactivo')
  })

  it('acciones según el estatus: activo → Editar y Desactivar; inactivo → Activar y Eliminar; SuperAdmin → solo Editar', async () => {
    pintar()
    expect(acciones(await fila('dueno@empresa.com'))).toEqual(['Editar'])
    expect(acciones(await fila('ana@empresa.com'))).toEqual(['Editar', 'Desactivar'])
    expect(acciones(await fila('pedro'))).toEqual(['Activar', 'Eliminar'])
  })

  it('paginador y búsqueda en el backend (por correo o nombre)', async () => {
    api.usuarios.mockImplementation(async ({ pagina = 1, buscar = '' }: { pagina?: number; buscar?: string }) =>
      buscar ? paginaDe([ana], 1) : pagina === 1 ? paginaDe([dueno, ana], 12) : paginaDe([pedro], 12, 2))
    pintar()
    const paginador = await screen.findByRole('navigation', { name: 'Paginación de usuarios' })
    expect(paginador.textContent).toContain('Mostrando 1–10 de 12')
    expect(paginador.textContent).toContain('Página 1 de 2')
    expect((within(paginador).getByRole('button', { name: /Anterior/ }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(within(paginador).getByRole('button', { name: /Siguiente/ }))
    await fila('pedro')
    expect(api.usuarios).toHaveBeenLastCalledWith({ pagina: 2, por_pagina: 10, buscar: '' })
    expect(screen.getByRole('navigation', { name: 'Paginación de usuarios' }).textContent).toContain('Mostrando 11–12 de 12')
    fireEvent.change(screen.getByLabelText('Buscar por nombre o correo'), { target: { value: ' ana@ ' } })
    await waitFor(() => expect(api.usuarios).toHaveBeenLastCalledWith({ pagina: 1, por_pagina: 10, buscar: 'ana@' }))
    expect(await fila('ana@empresa.com')).toBeTruthy()
    expect(screen.queryByRole('row', { name: 'Usuario pedro' })).toBeNull()
  })

  it('Agregar usuario: el modal valida en pantalla, guarda, confirma y actualiza el tablero', async () => {
    api.crearUsuario.mockResolvedValue({ usuario: usuario({ id: '5', usuario: 'luis', correo: 'luis@empresa.com', rol: 'operador' }) })
    pintar()
    await fila('ana@empresa.com')
    fireEvent.click(screen.getByRole('button', { name: 'Agregar usuario' }))
    const modal = dialogo()
    expect(within(modal).getByRole('heading').textContent).toBe('Agregar usuario')
    // Modal amplio (max-w-3xl): correo y nombre lado a lado y las pestañas en tres columnas.
    expect(modal.className).toContain('max-w-3xl')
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
  })

  it('Editar abre el mismo modal con los datos precargados y se queda en la misma página', async () => {
    api.usuarios.mockImplementation(async ({ pagina = 1 }: { pagina?: number }) => (pagina === 1 ? paginaDe([dueno], 12) : paginaDe([ana], 12, 2)))
    api.editarUsuario.mockResolvedValue({ usuario: ana })
    pintar()
    fireEvent.click(within(await screen.findByRole('navigation', { name: 'Paginación de usuarios' })).getByRole('button', { name: /Siguiente/ }))
    fireEvent.click(within(await fila('ana@empresa.com')).getByRole('button', { name: 'Editar Ana' }))
    const modal = dialogo()
    expect(within(modal).getByRole('heading').textContent).toBe('Editar usuario')
    expect((within(modal).getByLabelText('Correo (para iniciar sesión)') as HTMLInputElement).value).toBe('ana@empresa.com')
    expect((within(modal).getByLabelText('Nombre') as HTMLInputElement).value).toBe('Ana')
    expect(within(modal).getByText('Déjala vacía para no cambiarla. Si la cambias, se cierran sus sesiones.')).toBeTruthy()
    fireEvent.change(within(modal).getByLabelText('Nombre'), { target: { value: 'Ana María' } })
    fireEvent.click(within(modal).getByRole('checkbox', { name: 'Extracción' }))
    fireEvent.click(within(modal).getByRole('button', { name: 'Guardar cambios' }))
    await waitFor(() => expect(api.editarUsuario).toHaveBeenCalledWith('2', { correo: 'ana@empresa.com', nombre: 'Ana María', rol: 'operador', activo: true, pestanas: ['correos'] }))
    expect((await screen.findByRole('status')).textContent).toBe('Usuario actualizado.')
    await waitFor(() => expect(api.usuarios).toHaveBeenLastCalledWith({ pagina: 2, por_pagina: 10, buscar: '' }))
  })

  it('Desactivar, Activar y Eliminar piden confirmación Sí / No en un modal de Nexora y avisan el resultado', async () => {
    const confirmarNavegador = vi.fn()
    vi.stubGlobal('confirm', confirmarNavegador)
    api.editarUsuario.mockResolvedValue({ usuario: ana })
    api.eliminarUsuario.mockResolvedValue({ usuario: pedro })
    pintar()
    fireEvent.click(within(await fila('ana@empresa.com')).getByRole('button', { name: 'Desactivar a Ana' }))
    let pregunta = screen.getByRole('alertdialog', { name: '¿Deseas desactivar el usuario?' })
    fireEvent.click(within(pregunta).getByRole('button', { name: 'No' }))
    expect(api.editarUsuario).not.toHaveBeenCalled()
    expect(screen.queryByRole('alertdialog')).toBeNull()
    fireEvent.click(within(await fila('ana@empresa.com')).getByRole('button', { name: 'Desactivar a Ana' }))
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Sí' }))
    await waitFor(() => expect(api.editarUsuario).toHaveBeenCalledWith('2', { activo: false }))
    expect((await screen.findByRole('status')).textContent).toBe('Usuario desactivado.')

    fireEvent.click(within(await fila('pedro')).getByRole('button', { name: 'Activar a Pedro' }))
    pregunta = screen.getByRole('alertdialog', { name: '¿Deseas activar el usuario?' })
    fireEvent.click(within(pregunta).getByRole('button', { name: 'Sí' }))
    await waitFor(() => expect(api.editarUsuario).toHaveBeenLastCalledWith('4', { activo: true }))
    expect((await screen.findByRole('status')).textContent).toBe('Usuario activado.')

    fireEvent.click(within(await fila('pedro')).getByRole('button', { name: 'Eliminar a Pedro' }))
    pregunta = screen.getByRole('alertdialog', { name: '¿Deseas eliminar el usuario?' })
    fireEvent.click(within(pregunta).getByRole('button', { name: 'Sí' }))
    await waitFor(() => expect(api.eliminarUsuario).toHaveBeenCalledWith('4'))
    expect((await screen.findByRole('status')).textContent).toBe('Usuario eliminado.')
    expect(confirmarNavegador).not.toHaveBeenCalled()
  })

  it('si la acción falla, aparece la alerta de falla con el mensaje del backend', async () => {
    api.eliminarUsuario.mockRejectedValue(new ErrorApi('Solo se puede eliminar un usuario inactivo: desactívalo primero.', 409, 'usuario_activo', null))
    pintar()
    fireEvent.click(within(await fila('pedro')).getByRole('button', { name: 'Eliminar a Pedro' }))
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Sí' }))
    expect((await screen.findByRole('alert')).textContent).toBe('Solo se puede eliminar un usuario inactivo: desactívalo primero.')
    expect(screen.queryByRole('alertdialog')).toBeNull()
  })

  it('modal del SuperAdmin: rol y estatus bloqueados con el aviso, y manda la contraseña nueva', async () => {
    api.editarUsuario.mockResolvedValue({ usuario: dueno })
    pintar()
    fireEvent.click(within(await fila('dueno@empresa.com')).getByRole('button', { name: 'Editar Dueño' }))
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
    for (const accion of ['Editar Jefa', 'Desactivar a Jefa']) expect((within(otraAdmin).getByRole('button', { name: accion }) as HTMLButtonElement).disabled).toBe(true)
    expect((within(await fila('ana@empresa.com')).getByRole('button', { name: 'Editar Ana' }) as HTMLButtonElement).disabled).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Agregar usuario' }))
    expect((within(dialogo()).getByRole('option', { name: 'Administrador' }) as HTMLOptionElement).disabled).toBe(true)
    expect(within(dialogo()).getByText('Solo el SuperAdmin crea administradores.')).toBeTruthy()
  })

  it('el doble factor se quita desde el modal de edición', async () => {
    api.usuarios.mockResolvedValue(paginaDe([{ ...ana, doble_factor: true }]))
    api.quitarDobleFactorDe.mockResolvedValue({ usuario: ana })
    pintar()
    fireEvent.click(within(await fila('ana@empresa.com')).getByRole('button', { name: 'Editar Ana' }))
    fireEvent.click(within(dialogo()).getByRole('button', { name: 'Quitar doble factor' }))
    await waitFor(() => expect(api.quitarDobleFactorDe).toHaveBeenCalledWith('2'))
    expect((await screen.findByRole('status')).textContent).toBe('Doble factor quitado: se cerraron sus sesiones.')
  })

  it('asigna cuentas de correo a cualquier usuario (la lista no depende de la página)', async () => {
    api.usuarios.mockResolvedValue(paginaDe([dueno], 4))
    api.asignarCuenta.mockResolvedValue({ cuentas })
    pintar()
    await fila('dueno@empresa.com')
    const selector = screen.getByLabelText('Usuario de cuenta@example.com')
    await waitFor(() => expect(within(selector).getAllByRole('option')).toHaveLength(5))
    fireEvent.change(selector, { target: { value: '4' } })
    await waitFor(() => expect(api.asignarCuenta).toHaveBeenCalledWith('cuenta@example.com', '4'))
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
    pintarApp('operador', '/perfil', ['envios', 'config.automatizacion'])
    const menu = await screen.findByRole('navigation')
    const enlaces = within(menu).getAllByRole('link').map((enlace) => enlace.textContent)
    expect(enlaces.some((texto) => texto?.includes('Envíos'))).toBe(true)
    expect(enlaces.some((texto) => texto?.includes('Configuración'))).toBe(true)
    // Conectores es solo de administradores: tener Configuración → Automatización no la muestra.
    for (const nombre of [/Correos/, /Extracción/, /Captura manual/, /^Correo$/, /Usuarios/, /Conectores/]) expect(within(menu).queryByRole('link', { name: nombre })).toBeNull()
  })

  it('un operador no entra a Conectores (solo administradores), ni por la URL vieja', async () => {
    for (const ruta of ['/conectores', '/configuracion/conectores']) {
      pintarApp('operador', ruta, ['envios', 'config.automatizacion'])
      await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/envios'))
      expect(screen.getByRole('alert').textContent).toContain('Conectores')
      cleanup()
    }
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
    pintarApp('operador', '/configuracion', ['config.automatizacion'])
    await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/configuracion/automatizacion'))
    cleanup()
    pintarApp('operador', '/configuracion/ia', ['config.automatizacion'])
    await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/configuracion/automatizacion'))
    expect(screen.getByRole('alert').textContent).toContain('Configuración de IA')
    cleanup()
    // La cuenta de correo (antes Configuración → Conexiones) es solo de administradores.
    pintarApp('operador', '/configuracion/conexiones', ['config.automatizacion'])
    await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/configuracion/automatizacion'))
    expect(screen.getByRole('alert').textContent).toContain('Correo')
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
    for (const nombre of [/Correos/, /Configuración/, /^Correo$/, /Usuarios/, /Conectores/]) expect(within(menu).getByRole('link', { name: nombre })).toBeTruthy()
    // La URL de las antiguas Cuentas IMAP lleva a Correos → Correo.
    await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/correos/correo'))
  })

  it('en el modal de Usuarios el admin marca las pestañas de un operador; Usuarios y Acceso no se pueden marcar', async () => {
    const ana = usuario({ id: '2', usuario: 'ana', nombre: 'Ana', correo: 'ana@empresa.com', rol: 'operador', pestanas: ['correos', 'extraccion'] })
    api.usuarios.mockResolvedValue({ usuarios: [usuario({ correo: 'admin@empresa.com', pestanas: IDS_PESTANAS, superadmin: true }), ana], total: 2, pagina: 1, por_pagina: 10 })
    api.cuentas.mockResolvedValue({ cuentas: [], usuarios: [] })
    api.editarUsuario.mockResolvedValue({ usuario: ana })
    render(<MemoryRouter><ProveedorAccesoFijo estado={estadoDe('admin')}><UsuariosPage /></ProveedorAccesoFijo></MemoryRouter>)
    const fila = await screen.findByRole('row', { name: 'Usuario ana@empresa.com' })
    fireEvent.click(within(fila).getByRole('button', { name: 'Editar Ana' }))
    const grupo = within(screen.getByRole('dialog')).getByRole('group', { name: 'Pestañas que ve' })
    expect((within(grupo).getByRole('checkbox', { name: 'Correos' }) as HTMLInputElement).checked).toBe(true)
    expect((within(grupo).getByRole('checkbox', { name: 'Usuarios (solo administradores)' }) as HTMLInputElement).disabled).toBe(true)
    expect((within(grupo).getByRole('checkbox', { name: 'Acceso (login) (solo administradores)' }) as HTMLInputElement).disabled).toBe(true)
    fireEvent.click(within(grupo).getByRole('checkbox', { name: 'Extracción' }))
    expect((within(grupo).getByRole('checkbox', { name: 'Conectores (solo administradores)' }) as HTMLInputElement).disabled).toBe(true)
    expect(within(grupo).queryByRole('checkbox', { name: 'SaveData' })).toBeNull()
    fireEvent.click(within(grupo).getByRole('checkbox', { name: 'Automatización' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Guardar cambios' }))
    await waitFor(() => expect(api.editarUsuario).toHaveBeenCalledWith('2', expect.objectContaining({ pestanas: ['correos', 'config.automatizacion'] })))
    // Para un administrador no hay casillas: ve todo.
    fireEvent.click(within(await screen.findByRole('row', { name: 'Usuario admin@empresa.com' })).getByRole('button', { name: 'Editar Admin' }))
    expect(within(screen.getByRole('dialog')).queryAllByRole('checkbox')).toHaveLength(0)
    expect(screen.getByRole('dialog').textContent).toContain('ve todas las pestañas')
  })
})
