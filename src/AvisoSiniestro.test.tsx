// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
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
const { olvidarPlantillasSiniestro } = await import('./SelectorSiniestro')
const { elegirSiniestro, fueraDePlantilla, plantillaConNuevos } = await import('./services/avisoSiniestro')

const campoPlantilla = (nombre: string, id: string) => ({ id, nombre, origen: 'manual' as const, alcance: 'documento' as const })
const PLANTILLAS = [
  { id: 'sin-gmm', nombre: 'GMM', sistema: false, version: 1, campos: [campoPlantilla('Número de siniestro', 'sc-numero-de-siniestro'), campoPlantilla('Póliza', 'sc-poliza')] },
  { id: 'sin-danos', nombre: 'Daños', sistema: false, version: 2, campos: [campoPlantilla('Número de siniestro', 'sc-numero-de-siniestro'), campoPlantilla('Ubicación', 'sc-ubicacion')] },
  { id: 'sin-sin-clasificar', nombre: 'Sin clasificar', sistema: true, version: null, campos: [] },
]
const GMM = { id: 'sin-gmm', nombre: 'GMM', metodo: 'palabras' as const, regla: 'gastos medicos', version: 1 }
const json = (cuerpo: unknown) => Promise.resolve(new Response(JSON.stringify(cuerpo), { status: 200, headers: { 'Content-Type': 'application/json' } }))
/** fetch de prueba: plantillas del selector, vista previa (con ``vista``) y lo demás sin respuesta. */
const servidor = (vista: Record<string, unknown> = {}) => vi.fn((url: string) => {
  if (String(url).includes('/siniestros/plantillas')) return json({ tipos_siniestro: PLANTILLAS })
  if (String(url).includes('/vista-previa')) return json(vistaPrevia(vista))
  return new Promise(() => undefined)
})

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
  olvidarPlantillasSiniestro()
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

describe('Selector de tipo de siniestro', () => {
  it('aparece con el tipo detectado en el correo elegido y la vista previa dice su estructura y su conector', async () => {
    guardado = avisoGuardado({ tipo_documento: { ...avisoGuardado().tipo_documento!, siniestro: GMM } })
    vi.stubGlobal('fetch', servidor({ siniestro: { id: 'sin-gmm', nombre: 'GMM' }, estructura: { estructura: 'propia', conector: 'propio', version: 1 } }))
    pintarAviso()
    const selector = await screen.findByLabelText('Tipo de siniestro') as HTMLSelectElement
    await waitFor(() => expect(selector.disabled).toBe(false))
    expect(selector.value).toBe('sin-gmm')
    expect(screen.getByText('detectado en el correo')).toBeTruthy()
    const linea = await screen.findByTestId('envio-aviso')
    expect(linea.textContent).toContain('Tipo de siniestro: GMM · Estructura: propia de GMM v1 · Conector: Servicio de prueba (propio)')
  })

  it('cambiarlo carga los campos de su plantilla sin perder lo capturado y marca lo que no está en ella', async () => {
    guardado = avisoGuardado({ campos_extra: [...(avisoGuardado().campos_extra ?? []), { id: 'c-manual-2', nombre: 'Color del vehículo', origen: 'manual', alcance: 'documento', valor: 'Rojo' }] })
    vi.stubGlobal('fetch', servidor())
    pintarAviso()
    const selector = await screen.findByLabelText('Tipo de siniestro') as HTMLSelectElement
    await waitFor(() => expect(selector.disabled).toBe(false))
    expect(selector.value).toBe('')
    expect(screen.getByText(/Al elegirlo se cargan los campos de su plantilla/)).toBeTruthy()
    fireEvent.change(selector, { target: { value: 'sin-danos' } })
    expect(await screen.findByLabelText('Ubicación del documento')).toBeTruthy()
    expect(screen.getByDisplayValue('SIN-0001')).toBeTruthy()
    expect(screen.getByDisplayValue('Rojo')).toBeTruthy()
    expect(screen.getByTestId('fuera-plantilla-c-manual-2')).toBeTruthy()
    expect(screen.queryByTestId('fuera-plantilla-c-manual-1')).toBeNull()
    expect(screen.getByText(/1 dato no está en la plantilla de Daños/)).toBeTruthy()
    expect(screen.getByText('elegido a mano')).toBeTruthy()
  })

  it('sin tipo de siniestro, la vista previa avisa que se manda con el respaldo', async () => {
    vi.stubGlobal('fetch', servidor({ siniestro: null, estructura: { estructura: 'respaldo', conector: 'respaldo', version: 3 } }))
    pintarAviso()
    const linea = await screen.findByTestId('envio-aviso')
    expect(linea.textContent).toContain('Tipo de siniestro: sin elegir · Estructura: respaldo compartido del Aviso de siniestro v3')
    expect(linea.textContent).toContain('Elige el tipo de siniestro')
  })
})

describe('Agregados automáticamente', () => {
  it('la vista previa marca los datos sin propiedad que van al final del cuerpo y las llaves con sufijo', async () => {
    vi.stubGlobal('fetch', servidor({
      cuerpo: '{"numero_siniestro":"SIN-0001","color_del_vehiculo":"Rojo"}', siniestro: { id: 'sin-gmm', nombre: 'GMM' },
      estructura: { estructura: 'propia', conector: 'propio', version: 1 },
      agregados_auto: [{ llave: 'color_del_vehiculo', campo: 'c-manual-2', nombre: 'Color del vehículo' }],
      advertencias: ['«Color» se agregó como «color_2» porque «color» ya existe en el cuerpo.'],
    }))
    pintarAviso()
    const caja = await screen.findByTestId('agregados-auto')
    expect(caja.textContent).toContain('color_del_vehiculo ← Color del vehículo')
    expect(caja.textContent).toContain('agregado automáticamente')
    expect(screen.getByTestId('advertencias-cuerpo').textContent).toContain('color_2')
  })

  it('sin datos agregados no aparece la marca y el historial cuenta los agregados', async () => {
    guardado = avisoGuardado({ envios: [{ id: 'i-1', iniciado_en: '2026-12-17T10:06:00Z', terminado_en: '2026-12-17T10:06:01Z', resultado: 'exito', url: 'https://servicio.example/api', cuerpo: '{}',
      http_status: 200, respuesta: null, error: null, conector: { id: 'con-1', nombre: 'Servicio de prueba', formato: 'json' }, siniestro: { id: 'sin-gmm', nombre: 'GMM' },
      estructura: { estructura: 'propia', conector: 'propio', version: 1 }, agregados_auto: [{ llave: 'a', campo: 'c-1', nombre: 'A' }, { llave: 'b', campo: 'c-2', nombre: 'B' }] } as never] })
    vi.stubGlobal('fetch', servidor({ siniestro: { id: 'sin-gmm', nombre: 'GMM' }, estructura: { estructura: 'propia', conector: 'propio', version: 1 }, agregados_auto: [] }))
    pintarAviso()
    expect(await screen.findByText(/2 datos agregados automáticamente/)).toBeTruthy()
    await screen.findByTestId('envio-aviso')
    expect(screen.queryByTestId('agregados-auto')).toBeNull()
  })
})

describe('elegirSiniestro', () => {
  const tipo_documento = avisoGuardado().tipo_documento!
  it('liga el campo manual al de la plantilla (id sc-…), agrega los que faltan y deja el tipo de siniestro elegido a mano', () => {
    const resultado = elegirSiniestro({ campos_extra: (avisoGuardado().campos_extra ?? []), tipo_documento }, PLANTILLAS[0])
    const numero = resultado.campos_extra.find((campo) => campo.nombre === 'Número de siniestro')!
    expect(numero.plantilla_id).toBe('sc-numero-de-siniestro')
    expect(numero.valor).toBe('SIN-0001')
    expect(resultado.campos_extra.map((campo) => campo.nombre)).toEqual(['Número de siniestro', 'Póliza'])
    expect(resultado.tipo_documento?.siniestro).toEqual({ id: 'sin-gmm', nombre: 'GMM', metodo: 'manual', regla: null, version: 1 })
    expect(resultado.tipo_documento?.requiere_revision).toBe(false)
  })

  it('«Sin clasificar» (sin plantilla) no borra nada y pide capturar a mano', () => {
    const resultado = elegirSiniestro({ campos_extra: (avisoGuardado().campos_extra ?? []), tipo_documento }, PLANTILLAS[2])
    expect(resultado.campos_extra.map((campo) => campo.valor)).toEqual(['SIN-0001'])
    expect(resultado.tipo_documento?.siniestro?.id).toBe('sin-sin-clasificar')
    expect(resultado.tipo_documento?.motivo).toMatch(/no tiene plantilla/)
  })

  it('fueraDePlantilla y plantillaConNuevos', () => {
    const campos = [...(avisoGuardado().campos_extra ?? []), { id: 'c-2', nombre: 'Color', origen: 'manual' as const, alcance: 'documento' as const, valor: 'Rojo' }]
    expect([...fueraDePlantilla(campos, PLANTILLAS[0])]).toEqual(['c-2'])
    expect(fueraDePlantilla(campos, null).size).toBe(0)
    expect(plantillaConNuevos(PLANTILLAS[0], ['color', 'Poliza', 'Color'])).toEqual(['Número de siniestro', 'Póliza', 'color'])
  })
})
