// @vitest-environment jsdom
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { GeminiStatus } from './services/geminiApi'

const { statusMock } = vi.hoisted(() => ({ statusMock: vi.fn() }))
vi.mock('./services/geminiApi', () => ({ geminiApi: { status: statusMock } }))

const { AvisoLlaveIa, avisarEstadoIa, INTERVALO_ESTADO_IA_MS } = await import('./AvisoLlaveIa')

const base: GeminiStatus = { proveedor: 'gemini', configured: true, enabled: true, model: 'gemini-3.5-flash-lite', maskedKey: '....wxyz', estado: 'ok' }
const invalida: GeminiStatus = { ...base, estado: 'llave_invalida', estadoMensaje: 'Llave inválida: 401' }
const pintar = () => render(<MemoryRouter><AvisoLlaveIa /></MemoryRouter>)

beforeEach(() => statusMock.mockReset())
afterEach(() => { cleanup(); vi.useRealTimers() })

describe('Aviso de llave inválida', () => {
  it('se muestra en cualquier pantalla con liga a Configuración de IA y sin botón para cerrarlo', async () => {
    statusMock.mockResolvedValue(invalida)
    pintar()
    const aviso = await screen.findByTestId('aviso-llave-ia')
    expect(aviso.textContent).toContain('Llave inválida')
    expect(aviso.textContent).toContain('....wxyz')
    expect(screen.getByRole('link', { name: 'Ir a Configuración de IA' }).getAttribute('href')).toBe('/configuracion/ia')
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('no aparece con la llave correcta ni si el usuario no puede ver el estado de la IA', async () => {
    statusMock.mockResolvedValueOnce(base)
    pintar()
    await waitFor(() => expect(statusMock).toHaveBeenCalledTimes(1))
    expect(screen.queryByTestId('aviso-llave-ia')).toBeNull()
    cleanup()
    statusMock.mockRejectedValueOnce(new Error('403'))
    pintar()
    await waitFor(() => expect(statusMock).toHaveBeenCalledTimes(2))
    expect(screen.queryByTestId('aviso-llave-ia')).toBeNull()
  })

  it('aparece cuando el ciclo marca la llave (consulta periódica) y se quita al guardar otra key', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    statusMock.mockResolvedValueOnce(base).mockResolvedValue(invalida)
    pintar()
    await waitFor(() => expect(statusMock).toHaveBeenCalledTimes(1))
    expect(screen.queryByTestId('aviso-llave-ia')).toBeNull()
    await act(async () => { vi.advanceTimersByTime(INTERVALO_ESTADO_IA_MS) })
    await screen.findByTestId('aviso-llave-ia')
    // Configuración de IA guarda otra key: el aviso se quita sin esperar la siguiente consulta.
    act(() => { avisarEstadoIa({ ...base, estado: 'sin_probar' }) })
    expect(screen.queryByTestId('aviso-llave-ia')).toBeNull()
  })
})
