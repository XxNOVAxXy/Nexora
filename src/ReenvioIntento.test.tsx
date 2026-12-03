// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { IntentoEnvio } from './services/extraccionesApi'
import type { VistaReenvio } from './services/savedataApi'

const api = vi.hoisted(() => ({ vistaReenvio: vi.fn(), reenviar: vi.fn() }))
vi.mock('./services/savedataApi', async (importOriginal) => ({ ...(await importOriginal<typeof import('./services/savedataApi')>()), savedataApi: api }))

const { ReenvioIntento } = await import('./ReenvioIntento')

const intento = { id: 'i1', accion: 'enviar', resultado: 'error', conector: { id: 'c1', nombre: 'Portal', formato: 'json' } } as unknown as IntentoEnvio
const llamada = { metodo: 'PUT', url: 'http://portal/api', headers: { Authorization: '••••••', 'X-App': 'nexora' }, cuerpo: '{"Id": "m1__1"}' }
const vista = (cambios: string[] = []): VistaReenvio => ({
  intento_id: 'i1', conector: { id: 'c1', nombre: 'Portal' }, llamada, motivo_tal_cual: null, conector_cambio: cambios.length > 0, cambios,
  regenerada: { ...llamada, metodo: 'POST' }, motivo_regenerar: null, modo_predeterminado: 'tal_cual', resultado_original: 'error',
})
const exito = { resultado: 'exito', mensaje: 'Portal respondio HTTP 200.', intento: { id: 'i2' }, extraccion: { version: 4 } }

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Reenviar un intento', () => {
  it('sin cambios en el conector: muestra la llamada guardada y la repite tal cual', async () => {
    api.vistaReenvio.mockResolvedValue(vista())
    api.reenviar.mockResolvedValue(exito)
    const onResultado = vi.fn()
    render(<ReenvioIntento messageId="m1" partId="1" intento={intento} onResultado={onResultado} />)
    fireEvent.click(screen.getByRole('button', { name: 'Reenviar' }))
    const dialogo = await screen.findByRole('alertdialog', { name: 'Reenviar llamada' })
    expect(dialogo.textContent).toContain('¿Reenviar esta llamada a Portal?')
    expect(dialogo.textContent).not.toContain('SaveData')
    expect(screen.queryByText('El conector cambió desde este envío')).toBeNull()
    expect(dialogo.textContent).toContain('PUT http://portal/api')
    fireEvent.click(screen.getByRole('button', { name: 'Reenviar' }))
    await waitFor(() => expect(onResultado).toHaveBeenCalledWith(expect.objectContaining({ ok: true })))
    expect(api.reenviar).toHaveBeenCalledWith('m1', '1', 'i1', 'tal_cual')
  })

  it('con el conector modificado: avisa qué cambió, por defecto tal cual y deja regenerar', async () => {
    api.vistaReenvio.mockResolvedValue(vista(['Método: PUT → POST', 'Header X-App: cambió']))
    api.reenviar.mockResolvedValue(exito)
    render(<ReenvioIntento messageId="m1" partId="1" intento={intento} onResultado={vi.fn()} />)
    fireEvent.click(screen.getByRole('button', { name: 'Reenviar' }))
    await screen.findByText('El conector cambió desde este envío')
    expect(screen.getByText('Método: PUT → POST')).toBeTruthy()
    const talCual = screen.getByRole('radio', { name: /Repetir tal como fue creada/ }) as HTMLInputElement
    const regenerar = screen.getByRole('radio', { name: /Regenerar con la configuración actual/ }) as HTMLInputElement
    expect(talCual.checked).toBe(true)
    fireEvent.click(regenerar)
    expect(screen.getByText(/POST http:\/\/portal\/api/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Reenviar' }))
    await waitFor(() => expect(api.reenviar).toHaveBeenCalledWith('m1', '1', 'i1', 'regenerar'))
  })

  it('si ya no se puede repetir tal cual, lo explica y solo deja regenerar', async () => {
    api.vistaReenvio.mockResolvedValue({ ...vista(['Header Authorization: se quitó']), llamada: null, motivo_tal_cual: 'El conector ya no tiene el header sensible Authorization.' })
    render(<ReenvioIntento messageId="m1" partId="1" intento={intento} onResultado={vi.fn()} />)
    fireEvent.click(screen.getByRole('button', { name: 'Reenviar' }))
    await screen.findByText('El conector ya no tiene el header sensible Authorization.')
    expect((screen.getByRole('radio', { name: /Repetir tal como fue creada/ }) as HTMLInputElement).disabled).toBe(true)
    expect((screen.getByRole('radio', { name: /Regenerar/ }) as HTMLInputElement).checked).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByRole('alertdialog')).toBeNull()
    expect(api.reenviar).not.toHaveBeenCalled()
  })
})
