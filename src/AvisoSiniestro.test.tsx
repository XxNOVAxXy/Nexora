// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ExtraccionGuardada } from './services/extraccionesApi'
import type { ArchivoExtraccion } from './services/pestanasExtraccion'
import type { TipoDocumento } from './services/tiposDocumentoApi'

// Aviso de siniestro (AS): no tiene movimientos ni totales; su estructura es la de cada tipo de siniestro.
// Datos de prueba ficticios.

vi.mock('./services/plantillaCamposApi', () => ({
  plantillaCamposApi: { obtener: vi.fn(async () => ({ configurada: true, campos: [], actualizado: null })), guardar: vi.fn(), sugerir: vi.fn(async () => []) },
  plantillaVigente: { actual: () => [], cargar: async () => [], fijar: vi.fn() },
}))
vi.mock('./services/geminiApi', () => ({ geminiApi: { status: vi.fn(async () => ({ configured: true, enabled: true, model: 'modelo-prueba', maskedKey: null })), extract: vi.fn() } }))
vi.mock('./services/automaticoApi', () => ({ automaticoApi: { estado: vi.fn(async () => null) } }))
let guardado: ExtraccionGuardada | null = null
vi.mock('./services/extraccionesApi', async (importOriginal) => {
  const real = await importOriginal<typeof import('./services/extraccionesApi')>()
  return { ...real, extraccionesApi: { ...real.extraccionesApi, obtener: vi.fn(async () => guardado), guardar: vi.fn(), listar: vi.fn() } }
})
vi.mock('./services/inboxStore', async (importOriginal) => {
  const real = await importOriginal<typeof import('./services/inboxStore')>()
  return { ...real, inboxStore: { ...real.inboxStore, loadStatus: vi.fn(async () => ({ connected: true, email: 'a@example.com', cuentaId: 'cuenta-1' })), cachedStatus: () => null, invalidarEstados: vi.fn() } }
})

const { ExtractionTabsWorkspace } = await import('./App')
const { ErrorBoundary } = await import('./ErrorBoundary')
const { tiposVigentes } = await import('./services/tiposDocumentoApi')

const AS: TipoDocumento = { id: 'tipo-as', nombre: 'Aviso de siniestro', codigo: 'AS', color: '#dc2626', seccion: null, campos: [], contable: false, configurado: true,
  estructuras: [], catalogo_siniestros: true, plantilla: { codigo: 'AS', version: 1 } }
const EC: TipoDocumento = { id: 'tipo-ec', nombre: 'Estado de cuenta', codigo: 'EC', color: '#2563eb', seccion: { nombre: 'Movimientos' }, campos: [], contable: true, configurado: true, estructuras: [] }

const avisoGuardado = (cambios: Partial<ExtraccionGuardada> = {}): ExtraccionGuardada => ({
  schema: 1, messageId: 'm-as', partId: '1', attachmentId: 'att-as', filename: 'aviso_prueba.pdf', estado: 'revisado', version: 2, creado: '2026-12-17T10:00:00Z', actualizado: '2026-12-17T10:05:00Z',
  revisado_en: '2026-12-17T10:05:00Z', revisado_con_problemas: false, enviado_en: null, envios: [], modelo: null, prompt_version: null, formato_numerico: null,
  resumen: null, transacciones: [],
  campos_extra: [{ id: 'c-manual-1', nombre: 'Número de siniestro', origen: 'manual', alcance: 'documento', valor: 'SIN-0001' }],
  sugerencias_campos: [], validacion: { cuadra: null } as ExtraccionGuardada['validacion'], problemas: { total: 0 } as ExtraccionGuardada['problemas'],
  tipo_documento: { tipo_id: 'tipo-as', codigo: 'AS', nombre: 'Aviso de siniestro', color: '#dc2626', contable: false, metodo: 'manual', confianza: null, requiere_revision: false, motivo: null },
  ...cambios,
} as ExtraccionGuardada)

const vistaPrevia = (cambios: Record<string, unknown> = {}) => ({
  cuerpo: '{"numero_siniestro":"SIN-0001"}', interno: { numero_siniestro: 'SIN-0001' }, totales: null, version: 2, estado: 'revisado', url_configurada: true, puede_enviar: true,
  motivos: [], requiere_confirmar_reenvio: false, envio_previo: null, borrado_en_savedata: false, eliminado_de_savedata: false, puede_eliminar: false,
  conector: { id: 'con-1', nombre: 'Servicio de prueba', metodo: 'POST', formato: 'json', url: 'https://servicio.example/api', version_cuerpo: 1 }, ...cambios,
})

const pintarAviso = () => {
  const archivo: ArchivoExtraccion = { clave: 'm-as:1', messageId: 'm-as', attachmentId: 'att-as', partId: '1', filename: 'aviso_prueba.pdf' }
  const router = createMemoryRouter([{ path: '*', element: <ExtractionTabsWorkspace archivos={[archivo]} lote={false} mode="gemini" onModeChange={() => undefined} /> }], { initialEntries: ['/extraction'] })
  render(<RouterProvider router={router} />)
}

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => 'blob:prueba')
  URL.revokeObjectURL = vi.fn()
  tiposVigentes.fijar([EC, AS])
  guardado = avisoGuardado()
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

describe('Aviso de siniestro sin movimientos', () => {
  it('al reabrir un AS guardado (sin movimientos ni totales) la revisión y la vista previa se muestran sin fallar', async () => {
    vi.stubGlobal('fetch', vi.fn((url: string) => (String(url).includes('/vista-previa')
      ? Promise.resolve(new Response(JSON.stringify(vistaPrevia()), { status: 200, headers: { 'Content-Type': 'application/json' } }))
      : new Promise(() => undefined))))
    const errores = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    pintarAviso()
    expect(await screen.findByText('{"numero_siniestro":"SIN-0001"}')).toBeTruthy()
    expect(screen.getByDisplayValue('SIN-0001')).toBeTruthy()
    expect(screen.queryByText('H · Total de abonos')).toBeNull()
    expect(screen.queryByText(/No se pudo mostrar/)).toBeNull()
    errores.mockRestore()
  })
})

describe('ErrorBoundary', () => {
  it('un fallo al pintar muestra el aviso con «Volver a cargar» en lugar de dejar la pantalla en blanco', () => {
    let falla = true
    const Fragil = () => {
      if (falla) throw new Error('fallo de prueba')
      return <div>contenido recuperado</div>
    }
    const errores = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    render(<div><span>resto de la página</span><ErrorBoundary zona="el envío del documento"><Fragil /></ErrorBoundary></div>)
    expect(screen.getByRole('alert').textContent).toContain('No se pudo mostrar el envío del documento.')
    expect(screen.getByText('resto de la página')).toBeTruthy()
    falla = false
    fireEvent.click(screen.getByRole('button', { name: /Volver a cargar/ }))
    expect(screen.getByText('contenido recuperado')).toBeTruthy()
    errores.mockRestore()
  })
})
