// @vitest-environment jsdom
/**
 * Insignia de Correos y puntos rojos = correos PENDIENTES de revisar (no abiertos por el usuario o «Sin extraer»).
 * La app completa con el store real; el backend (correo, extracciones, proceso automático y «vistos» por usuario) es simulado.
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { EstadoAcceso, UsuarioAcceso } from './services/accesoApi'
import type { AdjuntoAutomatico, EstadoAutomatico } from './services/automaticoApi'
import type { EntradaListado } from './services/extraccionesApi'
import type { GmailMessage } from './services/gmailApi'
import type { CorreosVistos } from './services/preferenciasApi'
import { IDS_PESTANAS } from './compartido/pestanas'

const CUENTA = 'cuenta-1'
const CORTE = '2026-12-01T00:00:00+00:00'

let mensajes: GmailMessage[] = []
let extracciones: EntradaListado[] = []
let estadoAuto: EstadoAutomatico
let usuarioActual = '1'
/** «Backend» de vistos: por usuario, como la tabla correos_vistos. */
let vistosPorUsuario: Record<string, { corte: string; vistos: string[] }> = {}

const { api, vistosApi, estadoMock, listarMock } = vi.hoisted(() => ({
  api: { estado: vi.fn(), salir: vi.fn(), perfil: vi.fn(), cuentas: vi.fn(), usuarios: vi.fn() },
  vistosApi: { leer: vi.fn(), marcar: vi.fn(), marcarTodos: vi.fn() },
  estadoMock: vi.fn(),
  listarMock: vi.fn(),
}))
vi.mock('./services/accesoApi', async (importOriginal) => ({ ...(await importOriginal<typeof import('./services/accesoApi')>()), accesoApi: api }))
vi.mock('./services/cuentaCorreoApi', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./services/cuentaCorreoApi')>()), cuentaCorreoApi: { obtener: vi.fn(async () => ({ cuenta: null, ayuda: null })), guardar: vi.fn() },
}))
vi.mock('./services/automaticoApi', () => ({ automaticoApi: { estado: estadoMock, configurar: vi.fn(), configurarEnvio: vi.fn(), revisarAhora: vi.fn(), marcarAvisosLeidos: vi.fn() } }))
vi.mock('./services/gmailApi', async (importOriginal) => {
  const real = await importOriginal<typeof import('./services/gmailApi')>()
  return {
    ...real,
    gmailApi: {
      ...real.gmailApi,
      status: vi.fn(async () => ({ connected: true, provider: 'imap', email: 'estados@empresa.com', cuentaId: CUENTA })),
      carpetas: vi.fn(async () => ({ carpetas: [] })),
      listar: listarMock,
    },
  }
})
vi.mock('./services/extraccionesApi', async (importOriginal) => {
  const real = await importOriginal<typeof import('./services/extraccionesApi')>()
  return { ...real, extraccionesApi: { ...real.extraccionesApi, listar: vi.fn(async () => ({ cuentaId: CUENTA, extracciones })) } }
})
vi.mock('./services/preferenciasApi', async (importOriginal) => ({ ...(await importOriginal<typeof import('./services/preferenciasApi')>()), vistosApi }))

const { ProveedorAccesoFijo } = await import('./Acceso')
const { default: App } = await import('./App')
const { inboxStore } = await import('./services/inboxStore')
const { publicarEstadoAutomatico } = await import('./services/eventosAutomatico')

const usuario = (id: string): UsuarioAcceso => ({ id, usuario: `u${id}`, nombre: `Usuario ${id}`, correo: null, rol: 'admin', sistema: false, doble_factor: false, activo: true,
  ultimo_acceso: null, creado: null, bloqueado_hasta: null, superadmin: true })
const estadoDe = (id: string): EstadoAcceso => ({ habilitado: true, autenticado: true, estado_sesion: 'activa', exigir_doble_factor: false, pestanas: IDS_PESTANAS, usuario: usuario(id) })

const correo = (id: string, recibido: string): GmailMessage => ({
  id, threadId: id, sender: `Banco ${id}`, senderEmail: `${id}@banco.com`, to: '', subject: `Estado de cuenta ${id}`, snippet: '', body: '', receivedAt: recibido,
  unread: true, labels: [], rfcMessageId: `<${id}@banco>`, attachments: [{ id: `att-${id}`, filename: `${id}.pdf`, mimeType: 'application/pdf', size: 2000, partId: '1' }],
})
const extraido = (id: string): EntradaListado => ({ messageId: id, partId: '1', filename: `${id}.pdf`, estado: 'revisado', version: 1, actualizado: '2026-12-03T00:00:00Z', cuadra: true, problemas: 0 })
const estadoBase = (adjuntos: Record<string, AdjuntoAutomatico> = {}, fin = '2026-12-03T10:00:00Z'): EstadoAutomatico => ({
  activo: true, activado_en: null, ultima_revision: fin, proxima_revision: null, en_curso: false, intervalo_minutos: 20, ultimo_resultado: 'ok', ultimo_error: null,
  gemini_configurado: true, campos: [], adjuntos, ultimo_ciclo: { fin } as EstadoAutomatico['ultimo_ciclo'],
})
const respuesta = (): CorreosVistos => ({ cuentaId: CUENTA, corte: vistosPorUsuario[usuarioActual]?.corte ?? CORTE, vistos: vistosPorUsuario[usuarioActual]?.vistos ?? [] })
const delUsuario = () => (vistosPorUsuario[usuarioActual] ??= { corte: CORTE, vistos: [] })

const pintar = (id = '1') => {
  usuarioActual = id
  return render(<MemoryRouter initialEntries={['/emails']}><ProveedorAccesoFijo estado={estadoDe(id)}><App /></ProveedorAccesoFijo></MemoryRouter>)
}
const insignia = () => screen.queryByTestId('insignia-correos')?.textContent ?? null
const abrir = (id: string) => fireEvent.click(within(screen.getByTestId('lista-correos')).getByText(`Banco ${id}`))

beforeEach(() => {
  inboxStore.clear()
  vi.stubGlobal('fetch', vi.fn(() => new Promise(() => undefined)))
  api.perfil.mockResolvedValue({ usuario: usuario('1') })
  vistosPorUsuario = {}
  // Nuevos (después del corte): extraído, sin extraer y con error. Viejos (antes del corte): extraído y sin extraer.
  mensajes = [correo('extraido', '2026-12-03T09:00:00Z'), correo('sinext', '2026-12-03T08:00:00Z'), correo('error', '2026-12-03T07:00:00Z'),
    correo('viejo', '2026-11-20T10:00:00Z'), correo('viejosin', '2026-11-19T10:00:00Z')]
  extracciones = [extraido('extraido'), extraido('viejo')]
  estadoAuto = estadoBase({ error__1: { estado: 'error', intentos: 3, error: 'falló', version: null, actualizado: null } })
  estadoMock.mockImplementation(async () => estadoAuto)
  listarMock.mockImplementation(async (folder: string) => ({ folder, filtro: 'estados', firmaFiltro: '', remitentes: 0, sinRemitentes: false, messages: mensajes, nextPageToken: null, descartados: 0 }))
  vistosApi.leer.mockImplementation(async () => respuesta())
  vistosApi.marcar.mockImplementation(async (ids: string[]) => { delUsuario().vistos.push(...ids); return respuesta() })
  vistosApi.marcarTodos.mockImplementation(async () => { delUsuario().corte = '2026-12-03T12:00:00+00:00'; delUsuario().vistos = []; return respuesta() })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks() })

describe('Correos pendientes de revisar', () => {
  it('cuenta los no abiertos y los «Sin extraer»; los de error no; los anteriores al corte empiezan vistos', async () => {
    pintar()
    // extraido (no abierto) + sinext + viejosin (Sin extraer) = 3. error no cuenta; viejo ya visto y extraído.
    await waitFor(() => expect(insignia()).toBe('3'))
    expect(screen.getByTestId('pendiente-extraido')).toBeTruthy()
    expect(screen.getByTestId('pendiente-sinext')).toBeTruthy()
    expect(screen.getByTestId('pendiente-viejosin')).toBeTruthy()
    expect(screen.queryByTestId('pendiente-error')).toBeNull()
    expect(screen.queryByTestId('pendiente-viejo')).toBeNull()
  })

  it('abrir uno extraído baja la insignia; abrir uno sin extraer no; extraerlo sí, sin recargar', async () => {
    pintar()
    await waitFor(() => expect(insignia()).toBe('3'))
    abrir('extraido')
    await waitFor(() => expect(insignia()).toBe('2'))
    expect(screen.queryByTestId('pendiente-extraido')).toBeNull()
    expect(vistosApi.marcar).toHaveBeenCalledWith(['<extraido@banco>'])
    abrir('sinext')
    await waitFor(() => expect(vistosApi.marcar).toHaveBeenCalledWith(['<sinext@banco>']))
    expect(insignia()).toBe('2')
    expect(screen.getByTestId('pendiente-sinext')).toBeTruthy()
    // Se extrae (a mano, en otra pantalla): al guardar se invalidan los estados y la insignia baja sola.
    extracciones = [...extracciones, extraido('sinext')]
    act(() => inboxStore.invalidarEstados())
    await waitFor(() => expect(insignia()).toBe('1'))
    expect(screen.queryByTestId('pendiente-sinext')).toBeNull()
  })

  it('la extracción automática de un correo ya abierto también lo quita', async () => {
    pintar()
    await waitFor(() => expect(insignia()).toBe('3'))
    abrir('sinext')
    await waitFor(() => expect(vistosApi.marcar).toHaveBeenCalled())
    // El ciclo automático lo extrae: la siguiente consulta del estado trae otra firma y se releen los estados.
    extracciones = [...extracciones, { ...extraido('sinext'), estado: 'borrador' }]
    estadoAuto = estadoBase({ ...estadoAuto.adjuntos, sinext__1: { estado: 'extraido', intentos: 1, error: null, version: 1, actualizado: null } }, '2026-12-03T10:20:00Z')
    // Desde otra pantalla: la barra lateral lo detecta sola (sin recargar ni volver a Correos).
    fireEvent.click(screen.getByRole('link', { name: /Mi perfil/ }))
    act(() => { publicarEstadoAutomatico(estadoAuto) })
    await waitFor(() => expect(insignia()).toBe('2'))
  })

  it('«Marcar todos como vistos» solo quita los no abiertos; los «Sin extraer» siguen; con 0 no hay insignia', async () => {
    pintar()
    await waitFor(() => expect(insignia()).toBe('3'))
    fireEvent.click(screen.getByRole('button', { name: /Marcar todos como vistos/ }))
    await waitFor(() => expect(insignia()).toBe('2'))
    expect(screen.getByTestId('pendiente-sinext')).toBeTruthy()
    expect(screen.getByTestId('pendiente-viejosin')).toBeTruthy()
    extracciones = [...extracciones, extraido('sinext'), extraido('viejosin')]
    act(() => inboxStore.invalidarEstados())
    await waitFor(() => expect(insignia()).toBeNull())
  })

  it('un correo nuevo del ciclo automático sube la insignia sin recargar', async () => {
    pintar()
    await waitFor(() => expect(insignia()).toBe('3'))
    mensajes = [correo('llego', '2026-12-03T11:00:00Z'), ...mensajes]
    estadoAuto = estadoBase(estadoAuto.adjuntos, '2026-12-03T11:05:00Z')
    fireEvent.click(screen.getByRole('link', { name: /Mi perfil/ }))
    const antes = listarMock.mock.calls.length
    act(() => { publicarEstadoAutomatico(estadoAuto) })
    await waitFor(() => expect(insignia()).toBe('4'))
    expect(listarMock.mock.calls.length).toBe(antes + 1)
  })

  it('cada usuario tiene su propio estado visto', async () => {
    const { unmount } = pintar('1')
    await waitFor(() => expect(insignia()).toBe('3'))
    abrir('extraido')
    await waitFor(() => expect(insignia()).toBe('2'))
    unmount()
    pintar('2')
    await waitFor(() => expect(vistosApi.leer).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(insignia()).toBe('3'))
    expect(screen.getByTestId('pendiente-extraido')).toBeTruthy()
  })
})
