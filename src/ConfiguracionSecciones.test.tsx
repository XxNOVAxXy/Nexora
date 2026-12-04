// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, useLocation, useNavigate } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { EstadoAutomatico } from './services/automaticoApi'
import type { GmailStatus } from './services/gmailApi'
import type { GeminiStatus } from './services/geminiApi'
import type { Conector } from './services/conectoresApi'

let gmail: GmailStatus
let gemini: GeminiStatus
let conectores: Conector[]
let estadoAuto: EstadoAutomatico
const { estadoMock, configurarMock } = vi.hoisted(() => ({ estadoMock: vi.fn(), configurarMock: vi.fn() }))
vi.mock('./services/automaticoApi', () => ({ automaticoApi: { estado: estadoMock, configurar: configurarMock, configurarEnvio: vi.fn(), revisarAhora: vi.fn(), marcarAvisosLeidos: vi.fn(async () => undefined) } }))
vi.mock('./services/geminiApi', () => ({ geminiApi: { status: vi.fn(async () => gemini), save: vi.fn(), disable: vi.fn(), probar: vi.fn(), llamadas: vi.fn(async () => ({ dias: 7, resumen: [] })) } }))
vi.mock('./services/conectoresApi', async (importOriginal) => {
  const real = await importOriginal<typeof import('./services/conectoresApi')>()
  return { ...real, conectoresApi: { ...real.conectoresApi, listar: vi.fn(async () => ({ conectores })) } }
})
vi.mock('./services/gmailApi', () => ({ gmailApi: {} }))
vi.mock('./services/cuentaCorreoApi', async (importOriginal) => {
  const real = await importOriginal<typeof import('./services/cuentaCorreoApi')>()
  return { ...real, cuentaCorreoApi: { obtener: vi.fn(async () => ({ cuenta: null, ayuda: { gmail: { servidor: 'imap.gmail.com', seguridad: 'ssl', puerto: 993, texto: 'Para Gmail: imap.gmail.com' }, puertos: { ssl: 993, starttls: 143 } } })), guardar: vi.fn() } }
})
vi.mock('./services/inboxStore', () => ({
  claveEstado: (messageId: string, partId: string) => `${messageId}:${partId}`,
  inboxStore: { cachedAutomatico: () => null, cachedEstados: () => null, cachedVistos: () => null, loadVistos: vi.fn(async () => ({ cuentaId: '', corte: null, ids: new Set<string>() })), loadEstados: vi.fn(async () => ({})), fijarUsuario: vi.fn(),
    cachedCarpetas: () => null, loadCarpetas: vi.fn(async () => []),
    subscribe: () => () => undefined, version: () => 0, loadStatus: vi.fn(async () => gmail), cachedStatus: () => gmail, cachedListado: () => null,
    lastFiltro: () => 'estados', lastFolder: () => 'INBOX', clear: vi.fn(),
  },
}))
vi.mock('./services/plantillaCamposApi', () => ({
  plantillaCamposApi: { obtener: vi.fn(async () => ({ configurada: true, campos: [], actualizado: null })), guardar: vi.fn(), sugerir: vi.fn() },
  plantillaVigente: { actual: () => [], cargar: async () => [], fijar: vi.fn() },
}))

vi.mock('./services/tiposDocumentoApi', async (importOriginal) => {
  const real = await importOriginal<typeof import('./services/tiposDocumentoApi')>()
  const ec = { id: 'tipo-ec', nombre: 'Estado de cuenta', codigo: 'EC', color: '#2563eb', seccion: { nombre: 'Movimientos' }, campos: [], estructuras: [], contable: true, configurado: true, documentos: 0 }
  return { ...real, tiposDocumentoApi: { ...real.tiposDocumentoApi, listar: vi.fn(async () => ({ tipos: [ec], umbral_confianza: 0.7 })), documentos: vi.fn(async () => ({ documentos: [], umbral_confianza: 0.7 })) } }
})

const { default: App } = await import('./App')

const estadoBase = (cambios: Partial<EstadoAutomatico> = {}): EstadoAutomatico => ({
  activo: false, activado_en: null, ultima_revision: null, proxima_revision: null, en_curso: false, intervalo_minutos: 20, ultimo_resultado: null, ultimo_error: null,
  gemini_configurado: true, campos: [], adjuntos: {}, envio_activo: false, solo_si_cuadra: true, envio_activado_en: null, savedata_configurada: true,
  ultimo_ciclo: null, descartados: [], avisos: [], avisos_sin_leer: 0, revision_pendiente: false, ...cambios,
})

function Controles() {
  const ubicacion = useLocation()
  const navegar = useNavigate()
  return <><div data-testid="ruta">{ubicacion.pathname}</div><button type="button" onClick={() => navegar(-1)}>Atrás del navegador</button></>
}
const pintar = (ruta: string) => render(<MemoryRouter initialEntries={[ruta]}><App /><Controles /></MemoryRouter>)
const menu = () => screen.getByRole('navigation', { name: 'Secciones de configuración' })
const enlace = (nombre: string) => within(menu()).getByRole('link', { name: new RegExp(`^${nombre}`) })
const indicador = (id: string) => screen.getByTestId(`indicador-${id}`).getAttribute('data-estado')
const seccion = (id: string) => document.getElementById(`titulo-seccion-${id}`)?.closest('section') as HTMLElement
const visible = (id: string) => !seccion(id).hidden

beforeEach(() => {
  gmail = { connected: true, email: 'cuenta@example.com' } as GmailStatus
  gemini = { configured: true, enabled: true, model: 'gemini-3.5-flash-lite', maskedKey: 'AI…xyz' } as GeminiStatus
  conectores = [{ id: 'conector-savedata', nombre: 'SaveData', url: '', usa_savedata_url: true, url_efectiva: 'https://savedata.example/api', configurado: true, metodo: 'POST', headers: [], formato: 'json', envolver: true, campo_envoltura: 'data', validar_code: true, activo: true, predeterminado: true }]
  estadoAuto = estadoBase({ activo: true, activado_en: '2026-11-13T09:00:00Z' })
  estadoMock.mockImplementation(async () => estadoAuto)
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('Configuración por secciones', () => {
  it('/configuracion y /settings abren la primera sección (Tipos de documento); una sección desconocida también', async () => {
    for (const ruta of ['/configuracion', '/settings', '/configuracion/no-existe']) {
      pintar(ruta)
      await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/configuracion/tipos-documento'))
      expect(enlace('Tipos de documento').getAttribute('aria-current')).toBe('page')
      expect(visible('tipos-documento')).toBe(true)
      cleanup()
    }
  })

  it('SaveData ya no está en Configuración (todo sale del conector): su URL lleva a la primera sección', async () => {
    pintar('/configuracion/savedata')
    await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/configuracion/tipos-documento'))
    expect(within(menu()).queryByRole('link', { name: /^SaveData/ })).toBeNull()
    expect(screen.queryByText('Sucursal predeterminada')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Guardar sucursal' })).toBeNull()
  })

  it('«Acceso» ya no está en Configuración (login siempre encendido): su URL lleva a la primera sección', async () => {
    pintar('/configuracion/acceso')
    await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/configuracion/tipos-documento'))
    expect(within(menu()).queryByRole('link', { name: /^Acceso/ })).toBeNull()
    expect(screen.queryByRole('switch', { name: 'Habilitar login' })).toBeNull()
  })

  it('Conexiones (Gmail con OAuth) ya no existe: su URL lleva a Correos → Correo', async () => {
    pintar('/configuracion/conexiones')
    await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/correos/correo'))
    expect(await screen.findByRole('heading', { name: 'Configuración de cuenta de correo' })).toBeTruthy()
    cleanup()
    pintar('/configuracion/ia')
    expect(within(menu()).queryByRole('link', { name: /^Conexiones/ })).toBeNull()
    expect(screen.queryByText('Conectar Gmail')).toBeNull()
  })

  it('el menú lleva a cada sección por URL, resalta la activa y Atrás regresa a la anterior', async () => {
    pintar('/configuracion/tipos-documento')
    expect(await screen.findByRole('tab', { name: 'Tipos y reglas' })).toBeTruthy()
    fireEvent.click(enlace('Configuración de IA'))
    expect(screen.getByTestId('ruta').textContent).toBe('/configuracion/ia')
    expect(enlace('Configuración de IA').getAttribute('aria-current')).toBe('page')
    expect(enlace('Tipos de documento').getAttribute('aria-current')).toBeNull()
    expect(visible('ia')).toBe(true)
    expect(visible('tipos-documento')).toBe(false)
    expect(await within(seccion('ia')).findByRole('button', { name: 'Buscar modelos' })).toBeTruthy()
    fireEvent.click(enlace('Automatización'))
    expect(screen.getByTestId('ruta').textContent).toBe('/configuracion/automatizacion')
    expect(await screen.findByRole('switch', { name: 'Extracción automática' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Atrás del navegador' }))
    expect(screen.getByTestId('ruta').textContent).toBe('/configuracion/ia')
    expect(visible('ia')).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Atrás del navegador' }))
    expect(screen.getByTestId('ruta').textContent).toBe('/configuracion/tipos-documento')
  })

  it('cada tarjeta está en su sección; al cambiar de sección se conserva lo escrito', async () => {
    pintar('/configuracion/tipos-documento')
    // Los campos del estado de cuenta están en Tipos y reglas → Estado de cuenta.
    fireEvent.click(await screen.findByRole('tab', { name: 'Tipos y reglas' }))
    expect(await screen.findByText('Estás configurando el tipo Estado de cuenta · código EC')).toBeTruthy()
    expect(await screen.findByRole('list', { name: 'Campos que se capturan' })).toBeTruthy()
    fireEvent.click(enlace('Configuración de IA'))
    const clave = () => seccion('ia').querySelector('input[type="password"]') as HTMLInputElement
    await waitFor(() => expect(clave()).toBeTruthy())
    fireEvent.change(clave(), { target: { value: 'clave-escrita' } })
    fireEvent.click(enlace('Automatización'))
    fireEvent.click(enlace('Configuración de IA'))
    expect(clave().value).toBe('clave-escrita')
  })

  it('indicadores en verde: IA activa y automatización activa', async () => {
    pintar('/configuracion/ia')
    await waitFor(() => expect(indicador('ia')).toBe('ok'))
    expect(screen.queryByTestId('indicador-savedata')).toBeNull()
    await waitFor(() => expect(indicador('automatizacion')).toBe('ok'))
    expect(screen.queryByTestId('indicador-tipos-documento')).toBeNull()
    expect(screen.queryByTestId('indicador-conexiones')).toBeNull()
    expect(enlace('Automatización').textContent).toContain('Activa')
  })

  it('indicadores en rojo: IA desactivada y automatización en pausa', async () => {
    gemini = { ...gemini, enabled: false }
    estadoAuto = estadoBase({ activo: false })
    pintar('/configuracion/ia')
    await waitFor(() => expect(indicador('ia')).toBe('error'))
    await waitFor(() => expect(indicador('automatizacion')).toBe('error'))
    expect(enlace('Automatización').textContent).toContain('En pausa')
  })

  it('el punto de Automatización cambia al instante al pulsar el interruptor', async () => {
    estadoAuto = estadoBase({ activo: false })
    configurarMock.mockImplementation(async (activo: boolean) => ({ ...estadoAuto, activo, activado_en: '2026-11-19T09:00:00Z' }))
    pintar('/configuracion/automatizacion')
    await waitFor(() => expect(indicador('automatizacion')).toBe('error'))
    const interruptor = await screen.findByRole('switch', { name: 'Extracción automática' })
    await waitFor(() => expect((interruptor as HTMLButtonElement).disabled).toBe(false))
    fireEvent.click(interruptor)
    await waitFor(() => expect(indicador('automatizacion')).toBe('ok'))
    expect(configurarMock).toHaveBeenCalledWith(true)
    expect(estadoMock).toHaveBeenCalled()
  })

  it('sin cuenta de correo: Tipos de documento y Automatización llevan a Correos → Correo', async () => {
    gmail = { connected: false, email: null } as unknown as GmailStatus
    pintar('/configuracion/tipos-documento')
    await screen.findByRole('heading', { name: 'Tipos de documento' })
    expect(await within(seccion('tipos-documento')).findByText('Configura la cuenta de correo para ver esta sección')).toBeTruthy()
    expect(screen.queryByRole('list', { name: 'Campos que se capturan' })).toBeNull()
    fireEvent.click(enlace('Automatización'))
    const auto = seccion('automatizacion')
    expect(within(auto).getByText('Configura la cuenta de correo para ver esta sección')).toBeTruthy()
    expect(screen.queryByRole('switch', { name: 'Extracción automática' })).toBeNull()
    fireEvent.click(within(auto).getByRole('button', { name: 'Ir a Correos → Correo' }))
    expect(screen.getByTestId('ruta').textContent).toBe('/correos/correo')
    expect(await screen.findByRole('heading', { name: 'Configuración de cuenta de correo' })).toBeTruthy()
  })

  it('el menú principal lleva a Configuración y la barra superior muestra su título', async () => {
    pintar('/configuracion/ia')
    act(() => { fireEvent.click(screen.getByRole('link', { name: 'Configuración' })) })
    await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/configuracion/tipos-documento'))
    expect(screen.getByRole('heading', { level: 1, name: 'Configuración' })).toBeTruthy()
  })
})

describe('Conectores fuera de Configuración', () => {
  it('Configuración ya no lista conectores', async () => {
    pintar('/configuracion/ia')
    await screen.findByRole('navigation', { name: 'Secciones de configuración' })
    expect(within(menu()).queryByRole('link', { name: /^Conectores/ })).toBeNull()
    expect(screen.queryByRole('row', { name: 'Conector SaveData' })).toBeNull()
  })

  it('la barra lateral tiene Conectores debajo de Usuarios y abre su propia pantalla', async () => {
    pintar('/configuracion/ia')
    const lateral = screen.getAllByRole('navigation').find((nav) => within(nav).queryByRole('link', { name: 'Usuarios' }))!
    const nombres = within(lateral).getAllByRole('link').map((enlace) => enlace.textContent)
    expect(nombres.indexOf('Conectores')).toBe(nombres.indexOf('Usuarios') + 1)
    fireEvent.click(within(lateral).getByRole('link', { name: 'Conectores' }))
    expect(screen.getByTestId('ruta').textContent).toBe('/conectores')
    expect(await screen.findByRole('row', { name: 'Conector SaveData' })).toBeTruthy()
    expect(screen.getByRole('heading', { level: 1, name: 'Conectores' })).toBeTruthy()
    // Debajo de la lista: «Cargar imagen».
    const tablero = screen.getByRole('region', { name: 'Tablero de conectores' })
    const cargar = screen.getByRole('heading', { name: 'Cargar imagen' })
    expect(tablero.compareDocumentPosition(cargar) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Generar estructura con IA' })).toBeTruthy()
  })

  it('la URL vieja /configuracion/conectores lleva a /conectores', async () => {
    pintar('/configuracion/conectores')
    await waitFor(() => expect(screen.getByTestId('ruta').textContent).toBe('/conectores'))
    expect(await screen.findByRole('row', { name: 'Conector SaveData' })).toBeTruthy()
  })
})
