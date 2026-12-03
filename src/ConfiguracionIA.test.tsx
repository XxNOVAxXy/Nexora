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
  it('muestra la key enmascarada y el modelo guardado; Claude aparece pero no se puede elegir todavía', async () => {
    pintar()
    expect(await screen.findByTestId('key-guardada')).toHaveProperty('textContent', '....wxyz')
    expect(screen.getByTestId('modelo-guardado').textContent).toBe('gemini-3.5-flash-lite')
    expect((screen.getByLabelText('API key') as HTMLInputElement).value).toBe('')
    const opciones = Array.from(selector('Proveedor').options)
    expect(opciones.map((o) => o.textContent)).toEqual(['Google Gemini', 'Claude (Anthropic) · próximamente'])
    expect(opciones.map((o) => o.disabled)).toEqual(PROVEEDORES_IA.map((p) => !p.disponible))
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
    await waitFor(() => expect(onNotice).toHaveBeenCalledWith('La IA quedó configurada y activada.'))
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
