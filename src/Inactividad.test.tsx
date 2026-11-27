// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { EstadoAcceso } from './services/accesoApi'
import { AvisoInactividad, MS_ENTRE_RENOVACIONES } from './Inactividad'
import { automatica, CABECERA_AUTOMATICA, CABECERA_SESION, CABECERA_VENCE, EVENTO_GUARDAR_BORRADORES, EVENTO_SESION, EVENTO_VENCE_EN, instalarSesionEnFetch } from './services/sesionFetch'

const { api } = vi.hoisted(() => ({ api: { estado: vi.fn(), salir: vi.fn(), seguir: vi.fn(), entrar: vi.fn() } }))
vi.mock('./services/accesoApi', async (importOriginal) => {
  const real = await importOriginal<typeof import('./services/accesoApi')>()
  return { ...real, accesoApi: api }
})
const { ProveedorAcceso, MENSAJE_SESION_VENCIDA } = await import('./Acceso')

const admin = { id: '1', usuario: 'admin', nombre: 'Administración', correo: null, rol: 'admin' as const, sistema: false, doble_factor: false }
const conSesion: EstadoAcceso = { habilitado: true, autenticado: true, estado_sesion: 'activa', usuario: admin, exigir_doble_factor: false }
const sinSesion: EstadoAcceso = { habilitado: true, autenticado: false, estado_sesion: null, usuario: null, exigir_doble_factor: false }

/** Lo que haría sesionFetch al recibir ``X-Nexora-Vence-En``. */
const backendDice = (segundos: number) => act(() => { window.dispatchEvent(new CustomEvent(EVENTO_VENCE_EN, { detail: segundos })) })
const avanzar = async (ms: number) => { await act(async () => { await vi.advanceTimersByTimeAsync(ms) }) }

beforeEach(() => {
  vi.useFakeTimers()
  Object.values(api).forEach((simulado) => simulado.mockReset())
  api.seguir.mockResolvedValue({ vence_en: 15 * 60 })
})
afterEach(() => { cleanup(); vi.useRealTimers() })

describe('AvisoInactividad', () => {
  it('avisa 1 minuto antes y "Seguir conectado" renueva la sesión', async () => {
    const onVencida = vi.fn()
    render(<AvisoInactividad onVencida={onVencida} onCerrarSesion={vi.fn()} seguir={api.seguir} />)
    backendDice(15 * 60)
    await avanzar(13 * 60 * 1000)
    expect(screen.queryByRole('alertdialog')).toBeNull()
    await avanzar(60 * 1000 + 500)
    expect(screen.getByRole('alertdialog', { name: 'Tu sesión está por cerrarse' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Seguir conectado' }))
    await avanzar(0)
    expect(api.seguir).toHaveBeenCalled()
    await avanzar(1000)
    expect(screen.queryByRole('alertdialog')).toBeNull()
    expect(onVencida).not.toHaveBeenCalled()
  })

  it('la actividad local (teclado, clics, scroll) renueva como máximo una vez por minuto', async () => {
    render(<AvisoInactividad onVencida={vi.fn()} onCerrarSesion={vi.fn()} seguir={api.seguir} />)
    backendDice(15 * 60)
    fireEvent.keyDown(window, { key: 'a' })
    fireEvent.pointerDown(window)
    fireEvent.scroll(window)
    await avanzar(0)
    expect(api.seguir).toHaveBeenCalledTimes(1)
    await avanzar(MS_ENTRE_RENOVACIONES - 1000)
    fireEvent.keyDown(window, { key: 'b' })
    await avanzar(0)
    expect(api.seguir).toHaveBeenCalledTimes(1)
    await avanzar(1000)
    fireEvent.wheel(window)
    await avanzar(0)
    expect(api.seguir).toHaveBeenCalledTimes(2)
  })

  it('capturar sin guardar durante más de 15 minutos no cierra la sesión', async () => {
    const onVencida = vi.fn()
    render(<AvisoInactividad onVencida={onVencida} onCerrarSesion={vi.fn()} seguir={api.seguir} />)
    backendDice(15 * 60)
    for (let minuto = 0; minuto < 40; minuto += 1) {
      fireEvent.keyDown(window, { key: 'x' })
      await avanzar(60 * 1000)
    }
    expect(onVencida).not.toHaveBeenCalled()
    expect(screen.queryByRole('alertdialog')).toBeNull()
  })

  it('las consultas automáticas no renuevan: sin actividad vence a tiempo', async () => {
    const onVencida = vi.fn()
    render(<AvisoInactividad onVencida={onVencida} onCerrarSesion={vi.fn()} seguir={api.seguir} />)
    backendDice(15 * 60)
    // Cada minuto llega una respuesta automática con lo que queda (el backend no renueva).
    for (let restante = 14 * 60; restante > 0; restante -= 60) {
      await avanzar(60 * 1000)
      backendDice(restante)
    }
    await avanzar(60 * 1000)
    expect(onVencida).toHaveBeenCalledTimes(1)
    expect(api.seguir).not.toHaveBeenCalled()
  })
})

describe('ProveedorAcceso: sesión vencida', () => {
  it('al vencer escribe los borradores, cierra la sesión y muestra el login con el motivo', async () => {
    api.estado.mockResolvedValueOnce(conSesion).mockResolvedValue(sinSesion)
    api.salir.mockResolvedValue({ ok: true })
    const guardarBorradores = vi.fn()
    window.addEventListener(EVENTO_GUARDAR_BORRADORES, guardarBorradores)
    render(<ProveedorAcceso><div>Pantalla de Nexora</div></ProveedorAcceso>)
    await avanzar(0)
    expect(screen.getByText('Pantalla de Nexora')).toBeTruthy()
    backendDice(60)
    await avanzar(61 * 1000)
    expect(guardarBorradores).toHaveBeenCalledTimes(1)
    expect(api.salir).toHaveBeenCalled()
    expect(screen.getByRole('form', { name: 'Iniciar sesión' })).toBeTruthy()
    expect(screen.getByRole('status').textContent).toBe(MENSAJE_SESION_VENCIDA)
    window.removeEventListener(EVENTO_GUARDAR_BORRADORES, guardarBorradores)
  })

  it('un 401 "vencida" del backend también guarda los borradores y explica el motivo', async () => {
    api.estado.mockResolvedValueOnce(conSesion).mockResolvedValue(sinSesion)
    const guardarBorradores = vi.fn()
    window.addEventListener(EVENTO_GUARDAR_BORRADORES, guardarBorradores)
    render(<ProveedorAcceso><div>Pantalla de Nexora</div></ProveedorAcceso>)
    await avanzar(0)
    act(() => { window.dispatchEvent(new CustomEvent(EVENTO_SESION, { detail: 'vencida' })) })
    await avanzar(0)
    expect(guardarBorradores).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('status').textContent).toBe(MENSAJE_SESION_VENCIDA)
    window.removeEventListener(EVENTO_GUARDAR_BORRADORES, guardarBorradores)
  })
})

describe('sesionFetch: cabeceras de inactividad', () => {
  it('publica los segundos que quedan y avisa de la sesión vencida', async () => {
    const eventos: Event[] = []
    const objetivo = {
      fetch: vi.fn(async () => new Response('{}', { status: 401, headers: { [CABECERA_VENCE]: '42', [CABECERA_SESION]: 'vencida' } })) as unknown as typeof fetch,
      dispatchEvent: (evento: Event) => { eventos.push(evento); return true },
    }
    instalarSesionEnFetch(objetivo, '/api')
    await objetivo.fetch('/api/savedata/config')
    expect(eventos.map((evento) => [evento.type, (evento as CustomEvent).detail])).toEqual([[EVENTO_VENCE_EN, 42], [EVENTO_SESION, 'vencida']])
  })

  it('automatica() agrega la cabecera sin perder las demás', () => {
    expect(automatica()).toEqual({ headers: { [CABECERA_AUTOMATICA]: '1' } })
    expect(automatica({ method: 'POST', headers: { 'X-Otra': 'a' } })).toEqual({ method: 'POST', headers: { 'X-Otra': 'a', [CABECERA_AUTOMATICA]: '1' } })
  })
})

describe('consultas automáticas marcadas', () => {
  const cabeceraDe = (llamada: unknown[]) => new Headers((llamada[1] as RequestInit | undefined)?.headers).get(CABECERA_AUTOMATICA)

  it('el estado del ciclo y la recarga silenciosa de la bandeja llevan la cabecera; las acciones no', async () => {
    const fetchSimulado = vi.fn(async () => new Response(JSON.stringify({ connected: false, cuentaId: 'c', extracciones: [] }), { status: 200 }))
    vi.stubGlobal('fetch', fetchSimulado)
    try {
      const { automaticoApi } = await import('./services/automaticoApi')
      const { gmailApi } = await import('./services/gmailApi')
      const { extraccionesApi } = await import('./services/extraccionesApi')
      await automaticoApi.estado()
      await gmailApi.status({ automatica: true })
      await gmailApi.listar('inbox', { filtro: 'todos' as never, automatica: true })
      await extraccionesApi.listar({ automatica: true })
      expect(fetchSimulado.mock.calls.map(cabeceraDe)).toEqual(['1', '1', '1', '1'])
      fetchSimulado.mockClear()
      await gmailApi.status()
      await gmailApi.listar('inbox', { filtro: 'todos' as never })
      await extraccionesApi.listar()
      expect(fetchSimulado.mock.calls.map(cabeceraDe)).toEqual([null, null, null])
    } finally { vi.unstubAllGlobals() }
  })
})
