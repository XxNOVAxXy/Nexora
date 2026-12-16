// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { TipoSiniestro } from './services/tiposDocumentoApi'

const { listarMock, crearMock, editarMock, versionMock, activarMock } = vi.hoisted(() => ({
  listarMock: vi.fn(), crearMock: vi.fn(), editarMock: vi.fn(), versionMock: vi.fn(), activarMock: vi.fn(),
}))
vi.mock('./services/tiposDocumentoApi', async (importOriginal) => {
  const real = await importOriginal<typeof import('./services/tiposDocumentoApi')>()
  return { ...real, siniestrosApi: { listar: listarMock, crear: crearMock, editar: editarMock, nuevaVersion: versionMock, activarVersion: activarMock } }
})

// El bloque de envío de cada tipo de siniestro (EditorCuerpo tiene sus propias pruebas).
vi.mock('./EditorCuerpo', () => ({ EditorCuerpo: (props: { tipo: { id: string }; siniestro?: { id: string; nombre: string } }) => <div data-testid="envio-siniestro">{props.tipo.id}|{props.siniestro?.id}|{props.siniestro?.nombre}</div> }))

const { CatalogoSiniestros } = await import('./CatalogoSiniestros')

const campo = (nombre: string) => ({ id: `sc-${nombre}`, nombre, origen: 'ia' as const, alcance: 'documento' as const })
const COLISION: TipoSiniestro = { id: 'sin-colision', nombre: 'Colisión', palabras_clave: ['colisión', 'choque'], activo: true, sistema: false, orden: 1, version_activa: 1,
  campos: [campo('Número de reporte'), campo('Póliza')], versiones: [{ numero: 1, origen: 'ia', nota: 'Estructura v1 del primer aviso', creado: null, campos: [campo('Número de reporte'), campo('Póliza')] }] }
const SIN_CLASIFICAR: TipoSiniestro = { id: 'sin-sin-clasificar', nombre: 'Sin clasificar', palabras_clave: [], activo: true, sistema: true, orden: 999, version_activa: null, campos: [], versiones: [] }

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Catálogo de tipos de siniestro', () => {
  it('muestra el catálogo, edita palabras clave y guarda la plantilla como versión nueva', async () => {
    listarMock.mockResolvedValue({ tipos_siniestro: [COLISION, SIN_CLASIFICAR] })
    const v2 = { ...COLISION, version_activa: 2, campos: [...COLISION.campos, campo('Conductor')], versiones: [...COLISION.versiones, { numero: 2, origen: 'manual', nota: null, creado: null, campos: [] }] }
    versionMock.mockResolvedValue({ tipos_siniestro: [v2, SIN_CLASIFICAR], tipo_siniestro: v2 })
    editarMock.mockResolvedValue({ tipos_siniestro: [COLISION, SIN_CLASIFICAR], tipo_siniestro: COLISION })
    const onNotice = vi.fn()
    render(<CatalogoSiniestros onNotice={onNotice} onError={vi.fn()} />)
    expect(await screen.findByText('v1 · 2 campos')).toBeTruthy()
    expect(screen.getByText('sin plantilla')).toBeTruthy()

    fireEvent.change(screen.getByLabelText('Palabras clave del tipo de siniestro'), { target: { value: 'colisión\nchoque\nalcance' } })
    fireEvent.click(screen.getByRole('button', { name: /Guardar tipo de siniestro/ }))
    await waitFor(() => expect(editarMock).toHaveBeenCalledWith('sin-colision', { nombre: 'Colisión', palabras_clave: ['colisión', 'choque', 'alcance'], activo: true }))

    fireEvent.change(screen.getByLabelText('Campos de la plantilla'), { target: { value: 'Número de reporte\nPóliza\nConductor' } })
    fireEvent.click(screen.getByRole('button', { name: /Guardar como versión nueva/ }))
    await waitFor(() => expect(versionMock).toHaveBeenCalledWith('sin-colision', ['Número de reporte', 'Póliza', 'Conductor'], null))
    expect(await screen.findByRole('button', { name: 'Usar v1' })).toBeTruthy()
  })

  it('«Sin clasificar» no se desactiva ni tiene palabras clave', async () => {
    listarMock.mockResolvedValue({ tipos_siniestro: [COLISION, SIN_CLASIFICAR] })
    render(<CatalogoSiniestros onNotice={vi.fn()} onError={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: /Sin clasificar/ }))
    expect((screen.getByLabelText('Activo') as HTMLInputElement).disabled).toBe(true)
    expect(screen.queryByLabelText('Palabras clave del tipo de siniestro')).toBeNull()
    expect(screen.getByText(/el primer aviso de este tipo la crea como v1/)).toBeTruthy()
  })

  it('con el tipo «Aviso de siniestro», cada tipo de siniestro muestra SU bloque de envío', async () => {
    listarMock.mockResolvedValue({ tipos_siniestro: [COLISION, SIN_CLASIFICAR] })
    render(<CatalogoSiniestros tipo={{ id: 'tipo-aviso', nombre: 'Aviso de siniestro', codigo: 'AS' }} onNotice={vi.fn()} onError={vi.fn()} />)
    expect((await screen.findByTestId('envio-siniestro')).textContent).toBe('tipo-aviso|sin-colision|Colisión')
    fireEvent.click(screen.getByRole('button', { name: /Sin clasificar/ }))
    await waitFor(() => expect(screen.getByTestId('envio-siniestro').textContent).toBe('tipo-aviso|sin-sin-clasificar|Sin clasificar'))
  })

  it('sin el tipo de documento no muestra bloque de envío', async () => {
    listarMock.mockResolvedValue({ tipos_siniestro: [COLISION] })
    render(<CatalogoSiniestros onNotice={vi.fn()} onError={vi.fn()} />)
    await screen.findByText('v1 · 2 campos')
    expect(screen.queryByTestId('envio-siniestro')).toBeNull()
  })
})
