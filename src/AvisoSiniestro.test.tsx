// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ExtraccionGuardada } from './services/extraccionesApi'
import type { ArchivoExtraccion } from './services/pestanasExtraccion'
import type { TipoDocumento } from './services/tiposDocumentoApi'

// Aviso de siniestro (AS): no tiene movimientos ni totales; su estructura y su conector son los de su tipo de siniestro
// (GMM, Daños, Colisión), que decide la detección automática: no hay selector, solo el texto informativo. Los campos
// nuevos los agrega el backend a la plantilla y a la estructura de ese tipo al guardar o extraer. Datos ficticios.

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
const { extraccionesApi } = await import('./services/extraccionesApi')
const { textoConfiguracionAviso, textoTipoSiniestro } = await import('./services/avisoSiniestro')

/** Los tres tipos de siniestro de Mike, como los detecta el backend (palabras clave del correo). */
const TIPOS = [
  { id: 'sin-gmm', nombre: 'GMM', metodo: 'palabras' as const, regla: 'gastos medicos (asunto)', version: 1, conector: 'SaveData GMM', nuevos: ['Hospital', 'Diagnóstico', 'Médico tratante'] },
  { id: 'sin-danos', nombre: 'Daños', metodo: 'ia' as const, regla: null, version: 2, conector: 'SaveData Daños', nuevos: ['Tipo de daño', 'Monto estimado', 'Ajustador'] },
  { id: 'sin-colision', nombre: 'Colisión', metodo: 'palabras' as const, regla: 'choque (cuerpo)', version: 3, conector: 'SaveData Colisión', nuevos: ['Color del vehículo', 'Taller', '1er contacto'] },
]
const siniestroDe = ({ id, nombre, metodo, regla, version }: typeof TIPOS[number]) => ({ id, nombre, metodo, regla, version })
const json = (cuerpo: unknown) => Promise.resolve(new Response(JSON.stringify(cuerpo), { status: 200, headers: { 'Content-Type': 'application/json' } }))
/** fetch de prueba: vista previa (con ``vista``); nada pide las plantillas del catálogo (ya no hay selector). */
const servidor = (vista: Record<string, unknown> = {}) => vi.fn((url: string) => {
  if (String(url).includes('/siniestros')) throw new Error(`No se deben pedir los tipos de siniestro: ${url}`)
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

describe('Tipo de siniestro: solo informativo, sin selector', () => {
  it.each(TIPOS)('$nombre: muestra «Tipo de siniestro: $nombre, detectado» y la línea Tipo · Estructura · Conector de su tipo', async (tipo) => {
    guardado = avisoGuardado({ tipo_documento: { ...avisoGuardado().tipo_documento!, siniestro: siniestroDe(tipo) } })
    vi.stubGlobal('fetch', servidor({ siniestro: { id: tipo.id, nombre: tipo.nombre }, estructura: { estructura: 'propia', conector: 'propio', version: tipo.version },
      conector: { id: `con-${tipo.id}`, nombre: tipo.conector, metodo: 'POST', formato: 'json', url: 'https://servicio.example/api', version_cuerpo: tipo.version } }))
    pintarAviso()
    expect((await screen.findByTestId('tipo-siniestro')).textContent).toBe(`Tipo de siniestro: ${tipo.nombre}, detectado`)
    expect(screen.queryByLabelText('Tipo de siniestro')).toBeNull()
    expect(screen.queryByRole('combobox', { name: /siniestro/i })).toBeNull()
    const linea = await screen.findByTestId('envio-aviso')
    expect(linea.textContent).toContain(`Tipo de siniestro: ${tipo.nombre} · Estructura: propia de ${tipo.nombre} v${tipo.version} · Conector: ${tipo.conector} (propio)`)
  })

  it('sin coincidencia: «Sin clasificar», con el respaldo', async () => {
    guardado = avisoGuardado({ tipo_documento: { ...avisoGuardado().tipo_documento!, siniestro: { id: 'sin-sin-clasificar', nombre: 'Sin clasificar', metodo: 'sin_coincidencia', regla: null, version: null } } })
    vi.stubGlobal('fetch', servidor({ siniestro: { id: 'sin-sin-clasificar', nombre: 'Sin clasificar' }, estructura: { estructura: 'respaldo', conector: 'respaldo', version: 3 } }))
    pintarAviso()
    expect((await screen.findByTestId('tipo-siniestro')).textContent).toBe('Tipo de siniestro: Sin clasificar')
    expect((await screen.findByTestId('envio-aviso')).textContent).toContain('Sin clasificar todavía no tiene estructura propia: se envía con el respaldo compartido.')
  })

  it('sin tipo de siniestro todavía: se detecta al guardar', async () => {
    vi.stubGlobal('fetch', servidor({ siniestro: null, estructura: { estructura: 'respaldo', conector: 'respaldo', version: 3 } }))
    pintarAviso()
    expect((await screen.findByTestId('tipo-siniestro')).textContent).toBe('Tipo de siniestro: se detecta al guardar')
    const linea = await screen.findByTestId('envio-aviso')
    expect(linea.textContent).toContain('Tipo de siniestro: sin elegir · Estructura: respaldo compartido del Aviso de siniestro v3')
    expect(linea.textContent).toContain('El tipo de siniestro se detecta al guardar el documento.')
    expect(screen.queryByTestId('agregados-auto')).toBeNull()
  })
})

describe('Guardar un aviso con campos nuevos', () => {
  it.each(TIPOS)('$nombre: avisa que se agregaron a la plantilla y a la estructura, y toma el tipo detectado', async (tipo) => {
    guardado = avisoGuardado({ estado: 'borrador', campos_extra: [
      ...(avisoGuardado().campos_extra ?? []),
      ...tipo.nuevos.map((nombre, indice) => ({ id: `c-nuevo-${indice}`, nombre, origen: 'manual' as const, alcance: 'documento' as const, valor: `valor ${indice}` })),
    ] })
    const respuesta = avisoGuardado({ estado: 'revisado', version: 3, tipo_documento: { ...avisoGuardado().tipo_documento!, siniestro: siniestroDe(tipo) },
      configuracion_aviso: { siniestro: { id: tipo.id, nombre: tipo.nombre }, campos: tipo.nuevos, plantilla_version: tipo.version + 1, estructura_version: 2, advertencias: [] } })
    vi.mocked(extraccionesApi.guardar).mockResolvedValue(respuesta)
    vi.stubGlobal('fetch', servidor({ siniestro: null, estructura: { estructura: 'respaldo', conector: 'respaldo', version: 1 } }))
    pintarAviso()
    expect((await screen.findByTestId('tipo-siniestro')).textContent).toBe('Tipo de siniestro: se detecta al guardar')
    fireEvent.click(await screen.findByRole('button', { name: /Marcar como revisado/ }))
    await waitFor(() => expect(extraccionesApi.guardar).toHaveBeenCalled())
    const enviado = vi.mocked(extraccionesApi.guardar).mock.calls[0][2]
    expect(enviado.campos_extra?.map((campo) => campo.nombre)).toEqual(['Número de siniestro', ...tipo.nuevos])
    expect(await screen.findByText(new RegExp(`Campos nuevos agregados a la plantilla de ${tipo.nombre} \\(v${tipo.version + 1}\\) y a su estructura del cuerpo \\(v2\\): ${tipo.nuevos.join(', ')}\\.`))).toBeTruthy()
    expect((await screen.findByTestId('tipo-siniestro')).textContent).toBe(`Tipo de siniestro: ${tipo.nombre}, detectado`)
  })
})

describe('Textos del aviso', () => {
  it('textoTipoSiniestro', () => {
    expect(textoTipoSiniestro({ id: 'sin-gmm', nombre: 'GMM', metodo: 'palabras' })).toBe('Tipo de siniestro: GMM, detectado')
    expect(textoTipoSiniestro({ id: 'sin-danos', nombre: 'Daños', metodo: 'ia' })).toBe('Tipo de siniestro: Daños, detectado')
    expect(textoTipoSiniestro({ id: 'sin-sin-clasificar', nombre: 'Sin clasificar', metodo: 'sin_coincidencia' })).toBe('Tipo de siniestro: Sin clasificar')
    expect(textoTipoSiniestro(null)).toBe('Tipo de siniestro: se detecta al guardar')
  })

  it('textoConfiguracionAviso: un campo, sin estructura y con advertencias de llave repetida', () => {
    expect(textoConfiguracionAviso({ siniestro: { id: 'sin-colision', nombre: 'Colisión' }, campos: ['Taller'], plantilla_version: 4, estructura_version: null,
      advertencias: ['El tipo de siniestro no tiene estructura del cuerpo: se envía con el formato de siempre (los campos nuevos van incluidos).'] }))
      .toBe('Campo nuevo agregado a la plantilla de Colisión (v4): Taller. El tipo de siniestro no tiene estructura del cuerpo: se envía con el formato de siempre (los campos nuevos van incluidos).')
    expect(textoConfiguracionAviso({ siniestro: { id: 'sin-gmm', nombre: 'GMM' }, campos: ['Hospital'], plantilla_version: 2, estructura_version: 5,
      advertencias: ['«Hospital» se agregó a la estructura como «hospital_2» porque «hospital» ya existe.'] }))
      .toContain('a su estructura del cuerpo (v5): Hospital. «Hospital» se agregó a la estructura como «hospital_2»')
  })
})
