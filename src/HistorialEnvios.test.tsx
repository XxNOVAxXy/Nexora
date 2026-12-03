// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { DocumentoEnviado, IntentoHistorial } from './services/savedataApi'

const { historialMock, mensajeMock, eliminarMock } = vi.hoisted(() => ({ historialMock: vi.fn(), mensajeMock: vi.fn(), eliminarMock: vi.fn() }))
vi.mock('./services/savedataApi', async (importOriginal) => ({ ...(await importOriginal<typeof import('./services/savedataApi')>()), savedataApi: { historial: historialMock }, ejecutarEliminacion: eliminarMock }))
vi.mock('./services/gmailApi', () => ({ gmailApi: { message: mensajeMock } }))

const { HistorialEnviosPage } = await import('./HistorialEnvios')

const intento = (cambios: Partial<IntentoHistorial>): IntentoHistorial => ({
  id: 'i1', iniciado_en: '2026-11-13T10:00:00Z', terminado_en: '2026-11-13T10:00:01Z', resultado: 'exito', sucursal: 3102, articulo: '10000453',
  error: null, accion: 'enviar', reenvio: false, agregado_de_nuevo: false, version_extraccion: 2, faltantes: [], ...cambios,
})
const documento = (cambios: Partial<DocumentoEnviado> = {}): DocumentoEnviado => {
  const primero = intento({ faltantes: ['RFC'] })
  return { id: 'm1__1', messageId: 'm1', partId: '1', filename: 'estado.pdf', estado: 'enviado', version: 2, enviado_en: primero.terminado_en, modificado_tras_envio: false, en_savedata: 'presente', ultimo: primero, intentos: [primero], ...cambios }
}

function Ubicacion() {
  const location = useLocation()
  return <div data-testid="ubicacion">{location.pathname}{location.search}</div>
}

const pintar = () => render(<MemoryRouter initialEntries={['/envios']}><Routes><Route path="/envios" element={<HistorialEnviosPage />} /><Route path="/extraction" element={<Ubicacion />} /></Routes></MemoryRouter>)

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('Historial de envíos', () => {
  it('muestra lo que faltó y al hacer clic abre la extracción con el adjunto vigente del correo', async () => {
    historialMock.mockResolvedValue({ documentos: [documento()] })
    // El id del adjunto cambió desde que se guardó: se usa el actual, buscado por partId.
    mensajeMock.mockResolvedValue({ attachments: [{ id: 'otro', partId: '2' }, { id: 'adjunto-nuevo', partId: '1' }] })
    pintar()
    expect(await screen.findByText('estado.pdf')).toBeTruthy()
    expect(screen.getByText('RFC')).toBeTruthy()
    expect(screen.getByText(/Se envió sin:/)).toBeTruthy()
    // Cada documento enlaza a su vista de flujo.
    expect(screen.getByRole('link', { name: 'Ver el flujo de estado.pdf' }).getAttribute('href')).toMatch(/^\/flujo\/[^/]+\/1$/)

    fireEvent.click(screen.getByRole('button', { name: /Abrir y completar/ }))
    const ubicacion = await screen.findByTestId('ubicacion')
    const params = new URLSearchParams(ubicacion.textContent!.split('?')[1])
    expect(ubicacion.textContent!.startsWith('/extraction?')).toBe(true)
    expect(Object.fromEntries(params)).toEqual({ message: 'm1', attachment: 'adjunto-nuevo', part: '1', filename: 'estado.pdf' })
    expect(mensajeMock).toHaveBeenCalledWith('m1')
  })

  it('muestra los intentos y avisa si el correo ya no tiene el adjunto', async () => {
    const actualizacion = intento({ id: 'i2', reenvio: true, version_extraccion: 3 })
    historialMock.mockResolvedValue({ documentos: [documento({ ultimo: actualizacion, intentos: [intento({ faltantes: ['RFC'] }), actualizacion] })] })
    mensajeMock.mockResolvedValue({ attachments: [] })
    pintar()
    fireEvent.click(await screen.findByRole('button', { name: 'Ver intentos' }))
    expect(screen.getByText(/· actualización/)).toBeTruthy()
    expect(screen.getByText(/· primer envío/)).toBeTruthy()
    expect(screen.getByText('Sin: RFC')).toBeTruthy()
    expect(screen.getByText('Todos los campos con valor.')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: /^Abrir$/ }))
    expect(await screen.findByText('El correo ya no tiene este adjunto.')).toBeTruthy()
    await waitFor(() => expect(screen.queryByTestId('ubicacion')).toBeNull())
  })

  it('eliminar de SaveData pide confirmación, llama al backend y muestra el documento como eliminado', async () => {
    const eliminado = intento({ id: 'i2', accion: 'eliminar', sucursal: null, articulo: null })
    historialMock.mockResolvedValueOnce({ documentos: [documento()] }).mockResolvedValueOnce({ documentos: [documento({ en_savedata: 'eliminado', ultimo: eliminado, intentos: [intento({ faltantes: ['RFC'] }), eliminado] })] })
    eliminarMock.mockResolvedValue({ ok: true, mensaje: 'SaveData elimino el registro.' })
    pintar()
    fireEvent.click(await screen.findByRole('button', { name: /Eliminar de SaveData/ }))
    expect(eliminarMock).not.toHaveBeenCalled()
    expect(screen.getByRole('alertdialog').textContent).toContain('m1__1')
    fireEvent.click(screen.getByRole('button', { name: 'Sí, eliminar de SaveData' }))
    expect(await screen.findByText('SaveData elimino el registro.')).toBeTruthy()
    expect(eliminarMock).toHaveBeenCalledWith('m1', '1', expect.any(AbortSignal))
    expect(await screen.findByText('Eliminado de SaveData')).toBeTruthy()
    // Ya no se puede eliminar otra vez (el botón queda apagado y dice por qué) ni se marca lo que faltó.
    const boton = screen.getByRole('button', { name: /Eliminar de SaveData/ }) as HTMLButtonElement
    expect(boton.disabled).toBe(true)
    expect(boton.title).toBe('Ya se eliminó del servicio. Si lo envías de nuevo, se agrega como nuevo.')
    expect(screen.queryByText(/Se envió sin:/)).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Ver intentos' }))
    expect(screen.getByText(/· eliminación/)).toBeTruthy()
    expect(screen.getAllByText('Eliminado').length).toBeGreaterThan(0)
  })

  it('mientras elimina: «Cancelar» deja de esperar, el resto sigue usable y un segundo clic no manda otra petición', async () => {
    const otro = documento({ id: 'm2__1', messageId: 'm2', filename: 'otro.pdf' })
    historialMock.mockResolvedValue({ documentos: [documento(), otro] })
    let senal: AbortSignal | undefined
    eliminarMock.mockImplementation((_m: string, _p: string, signal: AbortSignal) => new Promise((resolver) => {
      senal = signal
      signal.addEventListener('abort', () => resolver({ ok: false, cancelado: true, incierto: false, mensaje: 'Dejaste de esperar.' }))
    }))
    pintar()
    await screen.findByText('estado.pdf')
    fireEvent.click(screen.getAllByRole('button', { name: /Eliminar de SaveData/ })[0])
    const confirmar = screen.getByRole('button', { name: 'Sí, eliminar de SaveData' })
    fireEvent.click(confirmar)
    fireEvent.click(confirmar)
    expect(eliminarMock).toHaveBeenCalledTimes(1)
    expect(await screen.findByText('Eliminando…')).toBeTruthy()
    // El otro documento: su «Eliminar» se apaga con el motivo; abrir y ver flujo siguen usables.
    const delOtro = screen.getByRole('button', { name: /Eliminar de SaveData/ }) as HTMLButtonElement
    expect(delOtro.disabled).toBe(true)
    expect(delOtro.title).toBe('Hay otra eliminación en curso («estado.pdf»): espera a que termine o cancélala.')
    expect((screen.getAllByRole('button', { name: /Abrir y completar|^Abrir$/ })[1] as HTMLButtonElement).disabled).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(senal?.aborted).toBe(true)
    expect(await screen.findByText('Dejaste de esperar.')).toBeTruthy()
    await waitFor(() => expect((screen.getAllByRole('button', { name: /Eliminar de SaveData/ })[0] as HTMLButtonElement).disabled).toBe(false))
  })

  it('sin un envío que haya llegado, «Eliminar» sale apagado y dice por qué', async () => {
    const fallido = intento({ resultado: 'error', error: 'HTTP 500' })
    historialMock.mockResolvedValue({ documentos: [documento({ en_savedata: 'nunca', ultimo: fallido, intentos: [fallido] })] })
    pintar()
    const boton = await screen.findByRole('button', { name: /Eliminar de SaveData/ }) as HTMLButtonElement
    expect(boton.disabled).toBe(true)
    expect(boton.title).toBe('No hay nada que eliminar: este documento no tiene un envío que haya llegado al servicio.')
  })

  it('cancelar no elimina nada', async () => {
    historialMock.mockResolvedValue({ documentos: [documento()] })
    pintar()
    fireEvent.click(await screen.findByRole('button', { name: /Eliminar de SaveData/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByRole('alertdialog')).toBeNull()
    expect(eliminarMock).not.toHaveBeenCalled()
  })

  it('sin envíos muestra el aviso vacío', async () => {
    historialMock.mockResolvedValue({ documentos: [] })
    pintar()
    expect(await screen.findByText('Aún no se ha enviado ningún documento a SaveData.')).toBeTruthy()
  })
})

describe('Historial de envíos con conectores', () => {
  it('muestra el conector de cada intento', async () => {
    const conConector = intento({ conector: 'Portal' })
    historialMock.mockResolvedValue({ documentos: [documento({ ultimo: conConector, intentos: [conConector] })] })
    pintar()
    expect(await screen.findByText('estado.pdf')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Ver intentos' }))
    await waitFor(() => expect(document.body.textContent).toContain('Conector Portal'))
  })
})
