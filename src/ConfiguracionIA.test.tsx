// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { GeminiStatus, PruebaConexionIa } from './services/geminiApi'

const { statusMock, saveMock, disableMock, probarMock, compararAutoMock, modelosMock } = vi.hoisted(() => ({ statusMock: vi.fn(), saveMock: vi.fn(), disableMock: vi.fn(), probarMock: vi.fn(), compararAutoMock: vi.fn(), modelosMock: vi.fn() }))
vi.mock('./services/geminiApi', () => ({ geminiApi: { status: statusMock, save: saveMock, disable: disableMock, probar: probarMock, compararAuto: compararAutoMock, modelos: modelosMock } }))

const { SeccionConfiguracionIA, PROVEEDORES_IA } = await import('./ConfiguracionIA')

const guardado: GeminiStatus = { proveedor: 'gemini', configured: true, enabled: true, model: 'gemini-3.5-flash-lite', maskedKey: '....wxyz' }
const exito: PruebaConexionIa = { ok: true, proveedor: 'gemini', modelo: 'gemini-3.5-flash-lite', latencia_ms: 820, codigo: null, mensaje: 'Conexion correcta', clave: 'guardada' }
const pintar = (onError = vi.fn(), onNotice = vi.fn()) => { render(<SeccionConfiguracionIA onError={onError} onNotice={onNotice} />); return { onError, onNotice } }

beforeEach(() => { statusMock.mockResolvedValue(guardado) })
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Configuración de IA', () => {
  it('muestra la key enmascarada, el modelo guardado y el proveedor; los demás proveedores están deshabilitados', async () => {
    pintar()
    expect(await screen.findByTestId('key-guardada')).toHaveProperty('textContent', '....wxyz')
    expect((screen.getByLabelText('Modelo') as HTMLSelectElement).value).toBe('gemini-3.5-flash-lite')
    expect((screen.getByLabelText('API key') as HTMLInputElement).value).toBe('')
    const opciones = Array.from((screen.getByLabelText('Proveedor') as HTMLSelectElement).options)
    expect(opciones.map((o) => o.disabled)).toEqual(PROVEEDORES_IA.map((p) => !p.disponible))
    expect(screen.getByTestId('estado-ia').textContent).toBe('Activa')
  })

  it('«Probar conexión» sin escribir key prueba la guardada y muestra latencia', async () => {
    probarMock.mockResolvedValue(exito)
    pintar()
    await screen.findByTestId('key-guardada')
    fireEvent.click(screen.getByRole('button', { name: 'Probar conexión' }))
    expect(await screen.findByTestId('resultado-prueba')).toHaveProperty('textContent', 'Conectado · gemini-3.5-flash-lite · 820 ms (key guardada)')
    expect(probarMock).toHaveBeenCalledWith('', 'gemini-3.5-flash-lite')
    expect(saveMock).not.toHaveBeenCalled()
  })

  it('prueba la key escrita con el modelo elegido y muestra el motivo si falla', async () => {
    probarMock.mockResolvedValue({ ...exito, ok: false, latencia_ms: null, codigo: 'authentication', mensaje: 'La API key de Gemini no es valida o no tiene permisos.', clave: 'escrita' })
    pintar()
    await screen.findByTestId('key-guardada')
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'AIzaNueva-1234567890' } })
    fireEvent.change(screen.getByLabelText('Modelo'), { target: { value: 'gemini-3.8-flash' } })
    fireEvent.click(screen.getByRole('button', { name: 'Probar conexión' }))
    expect(await screen.findByTestId('resultado-prueba')).toHaveProperty('textContent', 'Sin conexión: La API key de Gemini no es valida o no tiene permisos.')
    expect(probarMock).toHaveBeenCalledWith('AIzaNueva-1234567890', 'gemini-3.8-flash')
  })

  it('sin key guardada ni escrita no llama al backend', async () => {
    statusMock.mockResolvedValue({ ...guardado, configured: false, enabled: false, maskedKey: null })
    const { onError } = pintar()
    await waitFor(() => expect(screen.getByTestId('estado-ia').textContent).toBe('Desactivada'))
    fireEvent.click(screen.getByRole('button', { name: 'Probar conexión' }))
    expect(onError).toHaveBeenCalledWith('Escribe una API key para probar la conexión.')
    expect(probarMock).not.toHaveBeenCalled()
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

  it('guardar envía la key y el modelo y limpia el campo', async () => {
    saveMock.mockResolvedValue({ ...guardado, maskedKey: '....7890' })
    const { onNotice } = pintar()
    await screen.findByTestId('key-guardada')
    fireEvent.change(screen.getByLabelText('API key'), { target: { value: 'AIzaNueva-1234567890' } })
    fireEvent.click(screen.getByRole('button', { name: 'Guardar y activar' }))
    await waitFor(() => expect(onNotice).toHaveBeenCalledWith('La IA quedó configurada y activada.'))
    expect(saveMock).toHaveBeenCalledWith('AIzaNueva-1234567890', 'gemini-3.5-flash-lite')
    expect((screen.getByLabelText('API key') as HTMLInputElement).value).toBe('')
    expect(screen.getByTestId('key-guardada').textContent).toBe('....7890')
  })

  it('«Consultar modelos» muestra los disponibles de la API y marca los que no existen', async () => {
    modelosMock.mockResolvedValue({
      disponibles: [{ id: 'gemini-3.5-flash-lite', nombre: 'Gemini 3.5 Flash Lite' }, { id: 'gemini-4.0-flash', nombre: 'Gemini 4.0 Flash' }],
      modelos: [{ id: 'gemini-3.5-flash-lite', rol: 'configurado', existe: true }, { id: 'gemini-2.5-flash-lite', rol: 'alternativa', existe: false }],
      descartados: { 'gemini-2.5-flash-lite': 'El modelo de Gemini no existe para esta API key.' },
      timeout_segundos: 30,
    })
    pintar()
    await screen.findByTestId('key-guardada')
    fireEvent.click(screen.getByRole('button', { name: 'Consultar modelos' }))
    expect((await screen.findByTestId('modelo-gemini-3.5-flash-lite')).textContent).toBe('Disponible')
    expect(screen.getByTestId('modelo-gemini-2.5-flash-lite').textContent).toBe('No existe · no se intentará')
    expect(screen.getByText(/Espera máxima por intento: 30 s/)).toBeTruthy()
    // El selector ofrece también los modelos reales de la API.
    const opciones = Array.from((screen.getByLabelText('Modelo') as HTMLSelectElement).options).map((o) => o.value)
    expect(opciones).toContain('gemini-4.0-flash')
  })

  it('sin key guardada no se pueden consultar los modelos', async () => {
    statusMock.mockResolvedValue({ ...guardado, configured: false, enabled: false, maskedKey: null })
    pintar()
    await waitFor(() => expect(screen.getByTestId('estado-ia').textContent).toBe('Desactivada'))
    expect((screen.getByRole('button', { name: 'Consultar modelos' }) as HTMLButtonElement).disabled).toBe(true)
  })
})
