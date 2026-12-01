// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { FlujoDocumento } from './services/flujoApi'

const { obtenerMock } = vi.hoisted(() => ({ obtenerMock: vi.fn() }))
vi.mock('./services/flujoApi', async (original) => ({ ...(await original<typeof import('./services/flujoApi')>()), flujoApi: { obtener: obtenerMock, urlOriginal: () => '/api/documentos/m1/1/original' } }))

const { FlujoDocumentoPage, tonosDelFlujo } = await import('./FlujoDocumento')
const { urlFlujo } = await import('./services/flujoApi')

const automatico: FlujoDocumento = {
  message_id: 'm1', part_id: '1',
  pasos: {
    documento: { nombre: 'poliza.pdf', mime: 'application/pdf', recibido_en: '2026-11-28T18:44:00Z', remitente: 'seguros@aseguradora.test', asunto: 'Envio de poliza', origen: 'automatico', diagnostico: 'ok', original_disponible: true },
    mapeo: { disponible: true, tipo: { id: 't', nombre: 'Autos individuales', codigo: 'A' }, modo: 'manual', version_campos: 1, metodo_deteccion: 'asunto', encontrados: 7, total_campos: 7, faltantes: [],
      campos: [{ nombre: 'Número de póliza', alcance: 'documento', valor: 'AUT-123456' }, { nombre: 'Placas', alcance: 'documento', valor: 'XYZ-123-A' }, { nombre: 'Cobertura', alcance: 'movimiento', valor: null, filas_con_valor: 3 }], movimientos: 3, estado: 'enviado', version: 2 },
    ia: { disponible: true, fuente: 'comparacion', modelo: 'gemini-3.5-flash-lite', fecha: '2026-11-28T18:44:05Z', origen: 'automatico', valores: [{ nombre: 'Número de póliza', valor: 'AUT-123456' }, { nombre: 'Placas', valor: 'XYZ-123-B' }], encontrados: 2, sugerencias: [{ nombre: 'Color', ejemplo: 'ROJO' }] },
    comparacion: { disponible: true, filas: [{ campo: 'Número de póliza', manual: 'AUT-123456', ia: 'AUT-123456', estado: 'coincide', cuenta: false }, { campo: 'Placas', manual: 'XYZ-123-A', ia: 'XYZ-123-B', estado: 'diferente', cuenta: true }],
      resumen: { coincide: 1, diferente: 1 }, diferencias: ['Placas'], sugerencias: [{ nombre: 'Color', ejemplo: 'ROJO' }], decision: 'enviar_con_manual',
      texto_decision: 'Hay diferencias: se envía con el valor manual (la diferencia queda registrada).', si_difiere: 'enviar_manual', origen: 'automatico', fecha: '2026-11-28T18:44:05Z' },
    objeto: { disponible: true, fuente: 'envio', fecha: '2026-11-28T18:44:06Z', resultado: 'exito', interno: { Id: 'm1__1', Tipo: 'A', Archivo: 'poliza.pdf', Datos: { Placas: 'XYZ-123-A' } } },
    envio: { estado: 'enviado', etiqueta: 'Enviado automáticamente', motivo: null, fecha: '2026-11-28T18:44:06Z', intentos: [{ id: 'i1', fecha: '2026-11-28T18:44:06Z', resultado: 'exito', http_status: 200, respuesta: '{"code": 200}', error: null, origen: 'automatico' }], automatico: { estado: 'enviado', motivos: [], error: null } },
  },
}

const pintar = () => render(<MemoryRouter initialEntries={[urlFlujo('m1', '1')]}><Routes><Route path="/flujo/:messageId/:partId" element={<FlujoDocumentoPage />} /></Routes></MemoryRouter>)

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Flujo del documento', () => {
  it('muestra los seis pasos en orden con lo mapeado, lo de la IA, la comparación, el objeto y el envío', async () => {
    obtenerMock.mockResolvedValue(automatico)
    pintar()
    expect((await screen.findByTestId('encabezado-flujo')).textContent).toBe('poliza.pdf · Autos individuales · procesado por el ciclo automático')
    expect(obtenerMock).toHaveBeenCalledWith('m1', '1')
    expect(within(screen.getByRole('list', { name: 'Pasos del flujo' })).getAllByRole('listitem').map((li) => li.textContent?.replace(/→/g, '').trim()))
      .toEqual(['1 Documento', '2 Campos mapeados', '3 Lo que extrajo la IA', '4 Comparación', '5 Objeto enviado', '6 Estado del envío'])
    expect(within(screen.getByTestId('paso-mapeo')).getByText('XYZ-123-A')).toBeTruthy()
    expect(within(screen.getByTestId('paso-mapeo')).getByText('por fila · 3 con valor')).toBeTruthy()
    expect(within(screen.getByTestId('paso-ia')).getByText('XYZ-123-B')).toBeTruthy()
    expect(within(screen.getByTestId('paso-ia')).getByText(/Color: ROJO/)).toBeTruthy()
    const placas = within(screen.getByTestId('paso-comparacion')).getByText('Placas').closest('tr') as HTMLElement
    expect(placas.getAttribute('data-estado')).toBe('diferente')
    expect(screen.getByTestId('decision').textContent).toContain('se envía con el valor manual')
    expect(within(screen.getByTestId('paso-objeto')).getByText('m1__1')).toBeTruthy()
    expect(screen.getByTestId('estado-envio').textContent).toBe('Enviado automáticamente')
    expect(within(screen.getByTestId('paso-envio')).getByText(/Intento 1/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Ver JSON' }))
    expect(JSON.parse(screen.getByTestId('json-objeto').textContent ?? '{}')).toEqual(automatico.pasos.objeto.disponible ? automatico.pasos.objeto.interno : null)
    expect(screen.getByRole('link', { name: /Ver el documento original/ }).getAttribute('href')).toBe('/api/documentos/m1/1/original')
  })

  it('un documento a mano sin comparación explica por qué cada paso no aplica', async () => {
    obtenerMock.mockResolvedValue({ ...automatico, pasos: { ...automatico.pasos,
      documento: { ...automatico.pasos.documento, origen: 'manual' },
      ia: { disponible: false, motivo: 'No se comparó con la IA: usa «Comparar con IA» en la revisión.' },
      comparacion: { disponible: false, motivo: 'No se comparó con la IA: usa «Comparar con IA» en la revisión.' },
      objeto: { disponible: true, fuente: 'vista_previa', interno: { Id: 'm1__1' }, puede_enviar: false, motivos: ['Marca el documento como revisado.'], nota: 'Aún no se envía: así se vería el objeto con los datos guardados.' },
      envio: { estado: 'no_enviado', etiqueta: 'No enviado', motivo: null, intentos: [], automatico: null } } })
    pintar()
    expect((await screen.findByTestId('encabezado-flujo')).textContent).toContain('procesado a mano')
    expect(within(screen.getByTestId('paso-ia')).getByText(/Comparar con IA/)).toBeTruthy()
    expect(within(screen.getByTestId('paso-objeto')).getByText('Aún no se envía: así se vería el objeto con los datos guardados.')).toBeTruthy()
    expect(within(screen.getByTestId('paso-objeto')).getByText('Marca el documento como revisado.')).toBeTruthy()
    expect(within(screen.getByTestId('paso-envio')).getByText('Sin intentos de envío.')).toBeTruthy()
  })

  it('tonos: verde lo hecho, ámbar lo que pide atención, gris lo que no aplica', () => {
    expect(tonosDelFlujo(automatico.pasos)).toEqual({ documento: 'ok', mapeo: 'ok', ia: 'ok', comparacion: 'aviso', objeto: 'ok', envio: 'ok' })
    const detenido = { ...automatico.pasos, objeto: { ...automatico.pasos.objeto, fuente: 'vista_previa' as const }, envio: { ...automatico.pasos.envio, estado: 'no_enviado', automatico: { estado: 'requiere_revision', motivos: ['La IA difiere en: Placas'], error: null } } }
    expect(tonosDelFlujo(detenido)).toMatchObject({ objeto: 'na', envio: 'aviso' })
  })

  it('si el backend responde con error lo muestra', async () => {
    obtenerMock.mockRejectedValue(new Error('No hay registro de este documento.'))
    pintar()
    expect((await screen.findByRole('alert')).textContent).toBe('No hay registro de este documento.')
  })
})

describe('Flujo del documento con conectores', () => {
  it('dice a qué conector se mandó y con qué versión de la estructura del cuerpo', async () => {
    const conConector: FlujoDocumento = { ...automatico, pasos: { ...automatico.pasos,
      objeto: { disponible: true, fuente: 'envio', fecha: '2026-11-28T18:44:06Z', resultado: 'exito', interno: { Poliza: 'AUT-123456' }, conector: 'Portal', version_cuerpo: 2 },
      envio: { ...automatico.pasos.envio, intentos: [{ ...automatico.pasos.envio.intentos[0], conector: 'Portal' }] } } }
    obtenerMock.mockResolvedValue(conConector)
    pintar()
    expect((await screen.findByTestId('paso-objeto')).textContent).toContain('a Portal (estructura v2)')
    expect(within(screen.getByTestId('paso-envio')).getByText(/Intento 1/).closest('li')?.textContent).toContain('· Portal')
  })
})
