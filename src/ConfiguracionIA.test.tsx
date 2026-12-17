// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { GeminiStatus, ModelosEncontrados, PruebaConexionIa } from './services/geminiApi'

const { statusMock, saveMock, disableMock, probarMock, compararAutoMock, buscarMock, llamadasMock } = vi.hoisted(() => ({
  statusMock: vi.fn(), saveMock: vi.fn(), disableMock: vi.fn(), probarMock: vi.fn(), compararAutoMock: vi.fn(), buscarMock: vi.fn(), llamadasMock: vi.fn(),
}))
vi.mock('./services/geminiApi', () => ({ geminiApi: { status: statusMock, save: saveMock, disable: disableMock, probar: probarMock, compararAuto: compararAutoMock, buscarModelos: buscarMock, llamadas: llamadasMock } }))

const { SeccionConfiguracionIA, PROVEEDORES_IA } = await import('./ConfiguracionIA')

const guardado: GeminiStatus = { proveedor: 'gemini', configured: true, enabled: true, model: 'gemini-3.5-flash-lite', maskedKey: '....wxyz', respaldos: ['gemini-flash-lite-latest'], pruebas: {} }
const lista: ModelosEncontrados = {
  proveedor: 'gemini', clave: 'guardada', modelos: [
    { id: 'gemini-2.5-flash-lite', nombre: 'Gemini 2.5 Flash Lite', descartado: true, motivo: '404' },
    { id: 'gemini-3.5-flash-lite', nombre: 'Gemini 3.5 Flash Lite', descartado: false, motivo: null },
    { id: 'gemini-3.8-flash', nombre: 'Gemini 3.8 Flash', descartado: false, motivo: null },
    { id: 'gemini-flash-lite-latest', nombre: 'Flash Lite Latest', descartado: false, motivo: null },
  ],
}
const exito = (modelo: string, latencia = 640): PruebaConexionIa => ({ ok: true, proveedor: 'gemini', modelo, latencia_ms: latencia, codigo: null, mensaje: 'Conexion correcta', clave: 'guardada' })
const pintar = (onError = vi.fn(), onNotice = vi.fn()) => { render(<SeccionConfiguracionIA onError={onError} onNotice={onNotice} />); return { onError, onNotice } }
const selector = (nombre: string) => screen.getByLabelText(nombre) as HTMLSelectElement

beforeEach(() => {
  statusMock.mockResolvedValue(guardado)
  buscarMock.mockResolvedValue(lista)
  probarMock.mockImplementation((_k: string, modelo: string) => Promise.resolve(exito(modelo)))
  llamadasMock.mockResolvedValue({ dias: 7, resumen: [] })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Configuración de IA', () => {
  it('muestra la key enmascarada y el modelo guardado; Gemini y Claude se pueden elegir', async () => {
    pintar()
    expect(await screen.findByTestId('key-guardada')).toHaveProperty('textContent', '....wxyz')
    expect(screen.getByTestId('modelo-guardado').textContent).toBe('gemini-3.5-flash-lite')
    expect((screen.getByLabelText('API key') as HTMLInputElement).value).toBe('')
    const opciones = Array.from(selector('Proveedor').options)
    expect(opciones.map((o) => o.textContent)).toEqual(['Google Gemini', 'Claude (Anthropic)', 'OpenAI'])
    expect(opciones.map((o) => o.disabled)).toEqual([false, false, false])
    expect(PROVEEDORES_IA.every((p) => p.disponible)).toBe(true)
    expect(screen.queryByTestId('sin-verificar')).toBeNull()
    expect(screen.getByTestId('estado-ia').textContent).toBe('Activa')
  })

  it('el selector de modelo está bloqueado hasta que «Buscar modelos» funciona', async () => {
    pintar()
    await screen.findByTestId('key-guardada')
    expect(selector('Modelo').disabled).toBe(true)
    expect(selector('Respaldo 1').disabled).toBe(true)
    expect((screen.getByRole('button', { name: 'Guardar y activar' }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Buscar modelos' }))
    await waitFor(() => expect(selector('Modelo').disabled).toBe(false))
    expect(buscarMock).toHaveBeenCalledWith('', 'gemini')
    // Lo guardado queda elegido; el descartado (404) aparece pero no se puede elegir.
    expect(selector('Modelo').value).toBe('gemini-3.5-flash-lite')
    expect(selector('Respaldo 1').value).toBe('gemini-flash-lite-latest')
    const descartado = Array.from(selector('Modelo').options).find((o) => o.value === 'gemini-2.5-flash-lite')
    expect(descartado?.disabled).toBe(true)
    expect(descartado?.textContent).toBe('gemini-2.5-flash-lite · no disponible')
  })

  it('si la búsqueda falla (llave inválida) muestra el motivo y el modelo sigue bloqueado', async () => {
    buscarMock.mockRejectedValue(new Error('La API key de Gemini no es valida o no tiene permisos.'))
    pintar()
    await screen.findByTestId('key-guardada')
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'AIzaMala-1234567890' } })
    fireEvent.click(screen.getByRole('button', { name: 'Buscar modelos' }))
    expect((await screen.findByTestId('error-busqueda')).textContent).toBe('La API key de Gemini no es valida o no tiene permisos.')
    expect(buscarMock).toHaveBeenCalledWith('AIzaMala-1234567890', 'gemini')
    expect(selector('Modelo').disabled).toBe(true)
  })

  it('al elegir un modelo hace la llamada mínima de prueba y muestra la latencia', async () => {
    probarMock.mockResolvedValue(exito('gemini-3.8-flash', 912))
    pintar()
    await screen.findByTestId('key-guardada')
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'AIzaNueva-1234567890' } })
    fireEvent.click(screen.getByRole('button', { name: 'Buscar modelos' }))
    await waitFor(() => expect(selector('Modelo').disabled).toBe(false))
    fireEvent.change(selector('Modelo'), { target: { value: 'gemini-3.8-flash' } })
    expect((await screen.findByTestId('prueba-gemini-3.8-flash')).textContent).toBe('Conectado · 912 ms')
    expect(probarMock).toHaveBeenCalledWith('AIzaNueva-1234567890', 'gemini-3.8-flash', 'gemini')
  })

  it('guarda key, modelo y hasta 2 respaldos (cada uno probado) y limpia el campo de la key', async () => {
    saveMock.mockResolvedValue({ ...guardado, maskedKey: '....7890', model: 'gemini-3.8-flash', respaldos: ['gemini-3.5-flash-lite', 'gemini-flash-lite-latest'] })
    const { onNotice } = pintar()
    await screen.findByTestId('key-guardada')
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'AIzaNueva-1234567890' } })
    fireEvent.click(screen.getByRole('button', { name: 'Buscar modelos' }))
    await waitFor(() => expect(selector('Modelo').disabled).toBe(false))
    fireEvent.change(selector('Modelo'), { target: { value: 'gemini-3.8-flash' } })
    fireEvent.change(selector('Respaldo 2'), { target: { value: 'gemini-3.5-flash-lite' } })
    // El principal no se ofrece como respaldo.
    expect(Array.from(selector('Respaldo 1').options).map((o) => o.value)).not.toContain('gemini-3.8-flash')
    await screen.findByTestId('prueba-gemini-3.5-flash-lite')
    const guardar = screen.getByRole('button', { name: 'Guardar y activar' }) as HTMLButtonElement
    await waitFor(() => expect(guardar.disabled).toBe(false))
    fireEvent.click(guardar)
    await waitFor(() => expect(onNotice).toHaveBeenCalledWith('La IA quedó configurada y activada con Google Gemini.'))
    expect(saveMock).toHaveBeenCalledWith('AIzaNueva-1234567890', 'gemini-3.8-flash', ['gemini-flash-lite-latest', 'gemini-3.5-flash-lite'], 'gemini')
    expect(probarMock.mock.calls.map((c) => c[1])).toEqual(['gemini-3.8-flash', 'gemini-3.5-flash-lite'])
    expect((screen.getByLabelText('API key') as HTMLInputElement).value).toBe('')
    expect(screen.getByTestId('key-guardada').textContent).toBe('....7890')
    // Tras guardar hay que volver a buscar para cambiar el modelo.
    expect(selector('Modelo').disabled).toBe(true)
  })

  it('no deja guardar un modelo que no pasó la prueba (404 o llave inválida)', async () => {
    probarMock.mockResolvedValue({ ...exito('gemini-3.8-flash'), ok: false, latencia_ms: null, codigo: 'model_unavailable', mensaje: 'El modelo de Gemini no esta disponible: gemini-3.8-flash.' })
    pintar()
    await screen.findByTestId('key-guardada')
    fireEvent.click(screen.getByRole('button', { name: 'Buscar modelos' }))
    await waitFor(() => expect(selector('Modelo').disabled).toBe(false))
    fireEvent.change(selector('Modelo'), { target: { value: 'gemini-3.8-flash' } })
    expect((await screen.findByTestId('prueba-gemini-3.8-flash')).textContent).toBe('El modelo de Gemini no esta disponible: gemini-3.8-flash.')
    expect(screen.getByTestId('bloqueo-guardar').textContent).toContain('gemini-3.8-flash no pasó la prueba')
    expect((screen.getByRole('button', { name: 'Guardar y activar' }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('cambiar la key obliga a buscar de nuevo', async () => {
    pintar()
    await screen.findByTestId('key-guardada')
    fireEvent.click(screen.getByRole('button', { name: 'Buscar modelos' }))
    await waitFor(() => expect(selector('Modelo').disabled).toBe(false))
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'AIzaOtra-1234567890' } })
    expect(selector('Modelo').disabled).toBe(true)
  })

  it('sin key guardada ni escrita no busca', async () => {
    statusMock.mockResolvedValue({ ...guardado, configured: false, enabled: false, maskedKey: null })
    const { onError } = pintar()
    await waitFor(() => expect(screen.getByTestId('estado-ia').textContent).toBe('Desactivada'))
    fireEvent.click(screen.getByRole('button', { name: 'Buscar modelos' }))
    expect(onError).toHaveBeenCalledWith('Escribe una API key para buscar los modelos.')
    expect(buscarMock).not.toHaveBeenCalled()
  })

  it('muestra la confiabilidad por modelo del registro de llamadas', async () => {
    llamadasMock.mockResolvedValue({ dias: 7, resumen: [{ proveedor: 'gemini', modelo: 'gemini-3.1-flash-lite', llamadas: 15, exitos: 1, tasa_exito: 0.067, ms_promedio: 900, ms_promedio_ok: 4200, errores: { unavailable: 14 } }] })
    pintar()
    const tabla = await screen.findByRole('table', { name: 'Confiabilidad por modelo' })
    expect(tabla.textContent).toContain('gemini-3.1-flash-lite')
    expect(tabla.textContent).toContain('7 %')
    expect(tabla.textContent).toContain('4.2 s')
    expect(tabla.textContent).toContain('saturado ×14')
  })

  it('«Comparar automáticamente con IA» está encendido por defecto y se puede apagar', async () => {
    compararAutoMock.mockResolvedValue({ ...guardado, compararAuto: false })
    const { onNotice } = pintar()
    const interruptor = await screen.findByRole('switch', { name: 'Comparar automáticamente con IA' })
    await waitFor(() => expect(interruptor.getAttribute('aria-checked')).toBe('true'))
    fireEvent.click(interruptor)
    await waitFor(() => expect(interruptor.getAttribute('aria-checked')).toBe('false'))
    expect(compararAutoMock).toHaveBeenCalledWith(false)
    expect(onNotice).toHaveBeenCalledWith('La comparación automática con IA quedó apagada: el ciclo usará solo las reglas.')
  })
})

describe('Configuración de IA con Claude (Anthropic)', () => {
  const claude: GeminiStatus = { proveedor: 'anthropic', activo: false, configured: false, enabled: false, model: '', maskedKey: null, respaldos: null, pruebas: {}, verificado: false }
  const listaClaude: ModelosEncontrados = { proveedor: 'anthropic', clave: 'escrita', modelos: [
    { id: 'claude-opus-5-5', nombre: 'Claude Opus 5.5', descartado: false, motivo: null },
    { id: 'claude-sonnet-5-5', nombre: 'Claude Sonnet 5.5', descartado: false, motivo: null },
  ] }

  it('al elegir Claude lee su configuración, muestra «Sin verificar con una llave real» y guarda con ese proveedor', async () => {
    statusMock.mockImplementation((p?: string) => Promise.resolve(p === 'anthropic' ? claude : guardado))
    buscarMock.mockResolvedValue(listaClaude)
    saveMock.mockResolvedValue({ ...claude, activo: true, configured: true, enabled: true, model: 'claude-opus-5-5', maskedKey: '....cdef' })
    const { onNotice } = pintar()
    await screen.findByTestId('key-guardada')
    fireEvent.change(selector('Proveedor'), { target: { value: 'anthropic' } })
    expect(await screen.findByTestId('sin-verificar')).toHaveProperty('textContent', 'Sin verificar con una llave real')
    expect(statusMock).toHaveBeenCalledWith('anthropic')
    expect(screen.getByTestId('proveedor-activo').textContent).toContain('Google Gemini')
    expect(screen.queryByTestId('key-guardada')).toBeNull()
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'sk-ant-api03-Nueva-1234567890' } })
    fireEvent.click(screen.getByRole('button', { name: /Buscar modelos/ }))
    await waitFor(() => expect(buscarMock).toHaveBeenCalledWith('sk-ant-api03-Nueva-1234567890', 'anthropic'))
    await waitFor(() => expect(selector('Modelo').disabled).toBe(false))
    fireEvent.change(selector('Modelo'), { target: { value: 'claude-opus-5-5' } })
    await waitFor(() => expect(probarMock).toHaveBeenCalledWith('sk-ant-api03-Nueva-1234567890', 'claude-opus-5-5', 'anthropic'))
    await screen.findByText(/Conectado/)
    fireEvent.click(screen.getByRole('button', { name: /Guardar y activar/ }))
    await waitFor(() => expect(onNotice).toHaveBeenCalledWith('La IA quedó configurada y activada con Claude (Anthropic).'))
    expect(saveMock).toHaveBeenCalledWith('sk-ant-api03-Nueva-1234567890', 'claude-opus-5-5', [], 'anthropic')
    expect(screen.queryByTestId('proveedor-activo')).toBeNull()
  })

  it('una prueba que falla por la versión de la API muestra el motivo y no deja guardar', async () => {
    statusMock.mockImplementation((p?: string) => Promise.resolve(p === 'anthropic' ? claude : guardado))
    buscarMock.mockResolvedValue(listaClaude)
    probarMock.mockResolvedValue({ ok: false, proveedor: 'anthropic', modelo: 'claude-opus-5-5', latencia_ms: null, codigo: 'version_api',
      mensaje: 'Anthropic no aceptó la versión de la API «2099-01-01» (cabecera anthropic-version).', clave: 'escrita' })
    pintar()
    await screen.findByTestId('key-guardada')
    fireEvent.change(selector('Proveedor'), { target: { value: 'anthropic' } })
    await screen.findByTestId('sin-verificar')
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'sk-ant-api03-Nueva-1234567890' } })
    fireEvent.click(screen.getByRole('button', { name: /Buscar modelos/ }))
    await waitFor(() => expect(selector('Modelo').disabled).toBe(false))
    fireEvent.change(selector('Modelo'), { target: { value: 'claude-opus-5-5' } })
    expect((await screen.findByTestId('prueba-claude-opus-5-5')).textContent).toContain('anthropic-version')
    expect(screen.getByTestId('bloqueo-guardar')).toBeTruthy()
    expect((screen.getByRole('button', { name: /Guardar y activar/ }) as HTMLButtonElement).disabled).toBe(true)
  })

  it('sin la etiqueta cuando Claude ya se verificó con una llave real', async () => {
    statusMock.mockResolvedValue({ ...claude, activo: true, configured: true, enabled: true, model: 'claude-opus-5-5', maskedKey: '....cdef', verificado: true })
    pintar()
    expect(await screen.findByTestId('key-guardada')).toHaveProperty('textContent', '....cdef')
    expect(selector('Proveedor').value).toBe('anthropic')
    expect(screen.queryByTestId('sin-verificar')).toBeNull()
  })
})

describe('Llave escrita vs. llave guardada', () => {
  const escritaInvalida = 'La llave que escribiste no es válida; la llave guardada no se tocó.'

  it('una llave escrita que falla al buscar modelos lo dice y no enciende el aviso rojo permanente', async () => {
    buscarMock.mockRejectedValue(new Error(escritaInvalida))
    pintar()
    await screen.findByTestId('key-guardada')
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'AIzaEscritaQueNoSirve-123456789012' } })
    fireEvent.click(screen.getByRole('button', { name: /Buscar modelos/ }))
    expect(await screen.findByText(escritaInvalida)).toBeTruthy()
    expect(statusMock).toHaveBeenCalledTimes(1)
    expect(screen.getByTestId('estado-ia').textContent).toBe('Activa')
  })

  it('una llave escrita que falla en la prueba del modelo lo dice y no enciende el aviso', async () => {
    probarMock.mockResolvedValue({ ok: false, proveedor: 'gemini', modelo: 'gemini-3.5-flash-lite', latencia_ms: null, codigo: 'llave_invalida', mensaje: escritaInvalida, clave: 'escrita' })
    pintar()
    await screen.findByTestId('key-guardada')
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'AIzaEscritaQueNoSirve-123456789012' } })
    fireEvent.click(screen.getByRole('button', { name: /Buscar modelos/ }))
    await waitFor(() => expect(selector('Modelo').disabled).toBe(false))
    fireEvent.change(selector('Modelo'), { target: { value: 'gemini-3.5-flash-lite' } })
    expect((await screen.findByTestId('prueba-gemini-3.5-flash-lite')).textContent).toContain('la llave guardada no se tocó')
    expect(statusMock).toHaveBeenCalledTimes(1)
    expect(screen.getByTestId('estado-ia').textContent).toBe('Activa')
  })

  it('si falla la llave GUARDADA, el aviso «Llave inválida» aparece en seguida', async () => {
    const invalida: GeminiStatus = { ...guardado, estado: 'llave_invalida', estadoMensaje: 'Llave inválida: la API key de Gemini no es válida.' }
    statusMock.mockResolvedValueOnce(guardado).mockResolvedValue(invalida)
    buscarMock.mockRejectedValue(new Error('Llave inválida: la API key de Gemini no es válida o no tiene permisos.'))
    pintar()
    await screen.findByTestId('key-guardada')
    expect(screen.getByTestId('estado-ia').textContent).toBe('Activa')
    fireEvent.click(screen.getByRole('button', { name: /Buscar modelos/ }))
    await waitFor(() => expect(screen.getByTestId('estado-ia').textContent).toBe('Llave inválida'))
    expect(statusMock).toHaveBeenCalledTimes(2)
  })
})

describe('Configuración de IA con OpenAI', () => {
  // Llave DE MENTIRA: solo tiene la forma sk-proj-….
  const LLAVE_FALSA = 'sk-proj-LlaveDeMentira-0000000000abcd'
  const openai: GeminiStatus = { proveedor: 'openai', activo: false, configured: false, enabled: false, model: '', maskedKey: null, respaldos: null, pruebas: {}, verificado: false }
  const listaOpenai: ModelosEncontrados = { proveedor: 'openai', clave: 'escrita', modelos: [
    { id: 'gpt-6-luna', nombre: 'gpt-6-luna', descartado: false, motivo: null },
    { id: 'gpt-6.2-sol', nombre: 'gpt-6.2-sol', descartado: false, motivo: null },
  ] }

  it('el selector ofrece OpenAI y guarda con ese proveedor', async () => {
    statusMock.mockImplementation((p?: string) => Promise.resolve(p === 'openai' ? openai : guardado))
    buscarMock.mockResolvedValue(listaOpenai)
    saveMock.mockResolvedValue({ ...openai, activo: true, configured: true, enabled: true, model: 'gpt-6-luna', maskedKey: '....abcd' })
    const { onNotice } = pintar()
    await screen.findByTestId('key-guardada')
    fireEvent.change(selector('Proveedor'), { target: { value: 'openai' } })
    expect(await screen.findByTestId('sin-verificar')).toHaveProperty('textContent', 'Sin verificar con una llave real')
    expect(statusMock).toHaveBeenCalledWith('openai')
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: LLAVE_FALSA } })
    fireEvent.click(screen.getByRole('button', { name: /Buscar modelos/ }))
    await waitFor(() => expect(buscarMock).toHaveBeenCalledWith(LLAVE_FALSA, 'openai'))
    await waitFor(() => expect(selector('Modelo').disabled).toBe(false))
    fireEvent.change(selector('Modelo'), { target: { value: 'gpt-6-luna' } })
    await waitFor(() => expect(probarMock).toHaveBeenCalledWith(LLAVE_FALSA, 'gpt-6-luna', 'openai'))
    await screen.findByText(/Conectado/)
    fireEvent.click(screen.getByRole('button', { name: /Guardar y activar/ }))
    await waitFor(() => expect(onNotice).toHaveBeenCalledWith('La IA quedó configurada y activada con OpenAI.'))
    expect(saveMock).toHaveBeenCalledWith(LLAVE_FALSA, 'gpt-6-luna', [], 'openai')
  })

  it('una prueba que falla por región no soportada muestra el motivo y no deja guardar', async () => {
    statusMock.mockImplementation((p?: string) => Promise.resolve(p === 'openai' ? openai : guardado))
    buscarMock.mockResolvedValue(listaOpenai)
    probarMock.mockResolvedValue({ ok: false, proveedor: 'openai', modelo: 'gpt-6-luna', latencia_ms: null, codigo: 'region_no_soportada',
      mensaje: 'OpenAI no atiende solicitudes desde el país o región de este servidor (403). La API key no se marcó como inválida.', clave: 'escrita' })
    pintar()
    await screen.findByTestId('key-guardada')
    fireEvent.change(selector('Proveedor'), { target: { value: 'openai' } })
    await screen.findByTestId('sin-verificar')
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: LLAVE_FALSA } })
    fireEvent.click(screen.getByRole('button', { name: /Buscar modelos/ }))
    await waitFor(() => expect(selector('Modelo').disabled).toBe(false))
    fireEvent.change(selector('Modelo'), { target: { value: 'gpt-6-luna' } })
    expect((await screen.findByTestId('prueba-gpt-6-luna')).textContent).toContain('país o región')
    expect(screen.getByTestId('bloqueo-guardar')).toBeTruthy()
    expect((screen.getByRole('button', { name: /Guardar y activar/ }) as HTMLButtonElement).disabled).toBe(true)
  })
})
