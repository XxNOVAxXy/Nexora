// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { EstadoAutomatico } from './services/automaticoApi'

const { configurarIntervaloMock } = vi.hoisted(() => ({ configurarIntervaloMock: vi.fn() }))
vi.mock('./services/automaticoApi', () => ({ automaticoApi: { configurarIntervalo: configurarIntervaloMock } }))

const { EditorIntervalo, errorIntervalo, separarIntervalo, textoFaltante, textoIntervalo } = await import('./IntervaloAutomatico')

const estado = (cambios: Partial<EstadoAutomatico> = {}): EstadoAutomatico => ({
  activo: true, activado_en: '2026-11-13T09:00:00Z', ultima_revision: '2026-11-28T18:44:00Z', proxima_revision: '2026-11-28T19:04:00Z', en_curso: false,
  intervalo_minutos: 20, ultimo_resultado: 'ok', ultimo_error: null, gemini_configurado: true, campos: [], adjuntos: {},
  ultimo_ciclo: { inicio: '2026-11-28T18:44:00Z', fin: '2026-11-28T18:44:05Z', origen: 'programado', resultado: 'ok', error: null, extraidos: 2 } as EstadoAutomatico['ultimo_ciclo'],
  ...cambios,
})
const pintar = (valor = estado(), props: { onEstado?: (e: EstadoAutomatico) => void; onNotice?: (t: string) => void; onError?: (t: string) => void } = {}) =>
  render(<EditorIntervalo estado={valor} deshabilitado={false} onEstado={props.onEstado ?? vi.fn()} onNotice={props.onNotice ?? vi.fn()} onError={props.onError ?? vi.fn()} />)

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Intervalo del ciclo automático', () => {
  it('textos y conversiones', () => {
    expect([textoIntervalo(1), textoIntervalo(20), textoIntervalo(60), textoIntervalo(120), textoIntervalo(90)]).toEqual(['1 minuto', '20 minutos', '1 hora', '2 horas', '1 h 30 min'])
    expect(separarIntervalo(120)).toEqual({ valor: 2, unidad: 'horas' })
    expect(separarIntervalo(90)).toEqual({ valor: 90, unidad: 'minutos' })
    expect(textoFaltante('2026-11-28T19:04:00Z', Date.parse('2026-11-28T18:45:00Z'))).toBe('en 19 min')
    expect(textoFaltante('2026-11-28T21:00:00Z', Date.parse('2026-11-28T18:45:00Z'))).toBe('en 2 h 15 min')
  })

  it('valida de 1 minuto a 24 horas', () => {
    expect(errorIntervalo('1', 'minutos')).toBeNull()
    expect(errorIntervalo('24', 'horas')).toBeNull()
    expect(errorIntervalo('0.5', 'minutos')).toBe('El intervalo debe estar entre 1 minuto y 24 horas.')
    expect(errorIntervalo('25', 'horas')).toBe('El intervalo debe estar entre 1 minuto y 24 horas.')
    expect(errorIntervalo('', 'minutos')).toBe('Escribe un número mayor que cero.')
    expect(errorIntervalo('abc', 'horas')).toBe('Escribe un número mayor que cero.')
  })

  it('muestra la última y la próxima revisión', () => {
    pintar()
    expect(screen.getByTestId('ultima-revision').textContent).toContain('ok · 2 extraídos')
    expect(screen.getByTestId('proxima-revision').textContent).toMatch(/\(en .*|ahora\)/)
    cleanup()
    pintar(estado({ activo: false, proxima_revision: null, ultima_revision: null }))
    expect(screen.getByTestId('ultima-revision').textContent).toBe('Todavía no ha revisado')
    expect(screen.getByTestId('proxima-revision').textContent).toBe('En pausa: no hay revisiones programadas')
  })

  it('guarda 2 horas y avisa que aplica sin reiniciar', async () => {
    configurarIntervaloMock.mockResolvedValue(estado({ intervalo_minutos: 120 }))
    const onEstado = vi.fn()
    const onNotice = vi.fn()
    pintar(estado(), { onEstado, onNotice })
    const boton = screen.getByRole('button', { name: 'Guardar' }) as HTMLButtonElement
    expect(boton.disabled).toBe(true) // sin cambios
    fireEvent.change(screen.getByLabelText('Valor del intervalo'), { target: { value: '2' } })
    fireEvent.change(screen.getByLabelText('Unidad del intervalo'), { target: { value: 'horas' } })
    fireEvent.click(boton)
    await waitFor(() => expect(onEstado).toHaveBeenCalled())
    expect(configurarIntervaloMock).toHaveBeenCalledWith(2, 'horas')
    expect(onNotice).toHaveBeenCalledWith('La extracción automática revisará cada 2 horas; se aplica desde la siguiente revisión, sin reiniciar.')
  })

  it('un valor fuera de rango deshabilita Guardar y explica el motivo', () => {
    pintar()
    fireEvent.change(screen.getByLabelText('Valor del intervalo'), { target: { value: '30' } })
    fireEvent.change(screen.getByLabelText('Unidad del intervalo'), { target: { value: 'horas' } })
    expect((screen.getByRole('button', { name: 'Guardar' }) as HTMLButtonElement).disabled).toBe(true)
    expect(screen.getByText('El intervalo debe estar entre 1 minuto y 24 horas.')).toBeTruthy()
    expect(configurarIntervaloMock).not.toHaveBeenCalled()
  })
})
