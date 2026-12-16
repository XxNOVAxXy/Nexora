// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { CuerpoTipo } from './services/cuerposApi'

const cuerpos = vi.hoisted(() => ({ obtener: vi.fn(), guardar: vi.fn(), version: vi.fn(), activar: vi.fn(), vistaPrevia: vi.fn() }))
const conectores = vi.hoisted(() => ({ listar: vi.fn() }))
vi.mock('./services/cuerposApi', () => ({ cuerposApi: cuerpos }))
vi.mock('./services/conectoresApi', async (importOriginal) => ({ ...(await importOriginal<typeof import('./services/conectoresApi')>()), conectoresApi: conectores }))

const { EditorCuerpo } = await import('./EditorCuerpo')

const base: CuerpoTipo = {
  conector_id: null, raiz_xml: 'Documento', version_activa: null, estructura: { propiedades: [] }, versiones: [], seccion: 'Coberturas', contable: false,
  campos: [{ id: 'c-nombre', nombre: 'Nombre', alcance: 'documento', grupo: 'Datos del documento' }, { id: 'c-cob', nombre: 'Cobertura', alcance: 'movimiento', grupo: 'Coberturas' }],
  datos_sistema: [{ id: 'fecha_envio', nombre: 'Fecha de envío' }, { id: 'aseguradora', nombre: 'Aseguradora' }],
  documentos: [{ messageId: 'm1', partId: '1', filename: 'poliza.pdf', estado: 'revisado', actualizado: null }],
}
const conectorXml = { id: 'conector-portal', nombre: 'Portal', url: 'https://p', usa_savedata_url: false, url_efectiva: 'https://p', configurado: true, metodo: 'POST', headers: [], formato: 'xml', envolver: false, campo_envoltura: 'data', validar_code: false, activo: true }
const savedata = { ...conectorXml, id: 'conector-savedata', nombre: 'SaveData', formato: 'json', envolver: true }
const tipo = { id: 'tipo-poliza', nombre: 'Pólizas', codigo: 'A' }
const avisos = { onNotice: vi.fn(), onError: vi.fn() }
const vista = () => screen.getByLabelText('Vista previa del cuerpo').textContent ?? ''

beforeEach(() => {
  cuerpos.obtener.mockResolvedValue(base)
  conectores.listar.mockResolvedValue({ conectores: [savedata, conectorXml] })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Editor de la estructura del cuerpo', () => {
  it('pegar un JSON de ejemplo, asignar valores y ver la vista previa en vivo; guardar crea la v1', async () => {
    render(<EditorCuerpo tipo={tipo} {...avisos} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Pegar JSON de ejemplo' }))
    fireEvent.change(screen.getByLabelText('JSON de ejemplo'), { target: { value: '{"Nombre": "", "Tipo": ["x"], "Coberturas": [{"Cob": ""}]}' } })
    fireEvent.click(screen.getByRole('button', { name: 'Reemplazar la estructura' }))
    expect(JSON.parse(vista())).toEqual({ Nombre: null, Tipo: [null], Coberturas: [{ Cob: null }] })
    // Nombre ← campo del documento; Tipo[1] ← fijo "Activo"; Coberturas recorre la sección.
    fireEvent.change(screen.getByLabelText('Origen de Nombre'), { target: { value: 'campo' } })
    fireEvent.change(screen.getByLabelText('Origen de Tipo[1]'), { target: { value: 'fijo' } })
    fireEvent.change(screen.getByLabelText('Valor fijo de Tipo[1]'), { target: { value: 'Activo' } })
    fireEvent.click(screen.getByLabelText('Coberturas recorre Coberturas'))
    fireEvent.change(screen.getByLabelText('Origen de Coberturas[1].Cob'), { target: { value: 'campo' } })
    fireEvent.change(screen.getByLabelText('Campo de Coberturas[1].Cob'), { target: { value: 'c-cob' } })
    expect(JSON.parse(vista())).toEqual({ Nombre: '<Nombre>', Tipo: ['Activo'], Coberturas: [{ Cob: '<Cobertura>' }] })
    fireEvent.change(screen.getByLabelText('Conector del tipo'), { target: { value: 'conector-savedata' } })
    cuerpos.guardar.mockImplementation(async (_id: string, datos: { estructura: unknown }) => ({ ...base, conector_id: 'conector-savedata', estructura: datos.estructura, version_activa: 1, versiones: [{ numero: 1, nota: null, creado: null }], version_nueva: 1 }))
    fireEvent.click(screen.getByRole('button', { name: 'Guardar estructura' }))
    await waitFor(() => expect(cuerpos.guardar).toHaveBeenCalled())
    const [tipoId, datos] = cuerpos.guardar.mock.calls[0]
    expect(tipoId).toBe('tipo-poliza')
    expect(datos.conector_id).toBe('conector-savedata')
    expect(datos.estructura.propiedades[2]).toMatchObject({ nombre: 'Coberturas', tipo: 'lista', recorre_seccion: true })
    await waitFor(() => expect(avisos.onNotice).toHaveBeenCalledWith('Estructura del cuerpo de «Pólizas» guardada como v1.'))
    expect(screen.getByTestId('version-activa-cuerpo').textContent).toBe('Versión activa: v1')
  })

  it('agregar, renombrar, reordenar y eliminar; con un conector XML la vista previa es XML con su raíz', async () => {
    render(<EditorCuerpo tipo={tipo} {...avisos} />)
    const raiz = await screen.findByRole('group', { name: 'Agregar a la raíz' })
    fireEvent.click(within(raiz).getByRole('button', { name: 'Propiedad' }))
    fireEvent.change(screen.getByLabelText('Nombre de (sin nombre)'), { target: { value: 'Poliza' } })
    fireEvent.click(within(raiz).getByRole('button', { name: 'Objeto' }))
    fireEvent.change(screen.getByLabelText('Nombre de (sin nombre)'), { target: { value: 'Datos' } })
    fireEvent.click(within(screen.getByRole('group', { name: 'Agregar dentro de Datos' })).getByRole('button', { name: 'Propiedad' }))
    fireEvent.change(screen.getByLabelText('Nombre de Datos.(sin nombre)'), { target: { value: 'Aseguradora' } })
    fireEvent.change(screen.getByLabelText('Origen de Datos.Aseguradora'), { target: { value: 'sistema' } })
    fireEvent.change(screen.getByLabelText('Dato del sistema de Datos.Aseguradora'), { target: { value: 'aseguradora' } })
    expect(Object.keys(JSON.parse(vista()))).toEqual(['Poliza', 'Datos'])
    fireEvent.click(screen.getByLabelText('Subir Datos'))
    expect(Object.keys(JSON.parse(vista()))).toEqual(['Datos', 'Poliza'])
    // Nombre repetido: no deja guardar.
    fireEvent.change(screen.getByLabelText('Nombre de Poliza'), { target: { value: 'Datos' } })
    expect(screen.getByRole('alert').textContent).toContain('repetido')
    expect((screen.getByRole('button', { name: 'Guardar estructura' }) as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getAllByLabelText('Eliminar Datos')[1])
    fireEvent.change(screen.getByLabelText('Conector del tipo'), { target: { value: 'conector-portal' } })
    fireEvent.change(screen.getByLabelText('Etiqueta raíz del XML'), { target: { value: 'Poliza' } })
    expect(vista()).toContain('<Poliza>')
    expect(vista()).toContain('<Aseguradora>&lt;Aseguradora&gt;</Aseguradora>')
  })

  it('vista previa con un documento real: muestra el cuerpo con null sin alerta de obligatorios vacíos', async () => {
    cuerpos.obtener.mockResolvedValue({ ...base, conector_id: 'conector-savedata', version_activa: 2, versiones: [{ numero: 1, nota: null, creado: null }, { numero: 2, nota: 'Con RFC', creado: null }],
      estructura: { propiedades: [{ id: 'r', nombre: 'RFC', tipo: 'valor', obligatorio: true, origen: { tipo: 'campo', campo: 'c-nombre' } }] } })
    cuerpos.vistaPrevia.mockResolvedValue({ valor: { RFC: null }, texto: '{"data": "{\\"RFC\\": null}"}', formato: 'json', faltantes: ['RFC'], advertencias: [], conector: 'SaveData', filename: 'poliza.pdf' })
    cuerpos.version.mockResolvedValue({ numero: 1, estructura: { propiedades: [] }, nota: null, creado: null })
    cuerpos.activar.mockResolvedValue({ ...base, version_activa: 1, versiones: [{ numero: 1, nota: null, creado: null }, { numero: 2, nota: 'Con RFC', creado: null }] })
    render(<EditorCuerpo tipo={tipo} {...avisos} />)
    fireEvent.click(await screen.findByRole('tab', { name: 'Con un documento real' }))
    fireEvent.click(screen.getByRole('button', { name: 'Ver con este documento' }))
    await waitFor(() => expect(cuerpos.vistaPrevia).toHaveBeenCalledWith('tipo-poliza', expect.objectContaining({ messageId: 'm1', partId: '1', conector_id: 'conector-savedata' })))
    expect(JSON.parse((await screen.findByLabelText('Cuerpo con datos reales')).textContent ?? '')).toEqual({ RFC: null })
    expect(screen.queryByText(/Obligatorios vacíos/)).toBeNull()
    // Versiones: cargar la v1 en el editor y usarla como activa.
    fireEvent.change(screen.getByLabelText('Versión de la estructura'), { target: { value: '1' } })
    fireEvent.click(screen.getByRole('button', { name: 'Usar v1' }))
    await waitFor(() => expect(cuerpos.activar).toHaveBeenCalledWith('tipo-poliza', 1, null))
    expect(screen.getByTestId('version-activa-cuerpo').textContent).toBe('Versión activa: v1')
  })

  it('por tipo de siniestro: muestra la compartida de respaldo, agrega los campos nuevos de la plantilla y guarda en ESE tipo', async () => {
    const aviso = { id: 'tipo-aviso', nombre: 'Aviso de siniestro', codigo: 'AS' }
    cuerpos.obtener.mockResolvedValue({ ...base, respaldo: true, siniestro: 'sin-gmm', conector_id: 'conector-savedata',
      estructura: { propiedades: [{ id: 'n1', nombre: 'nombre', tipo: 'valor', origen: { tipo: 'campo', campo: 'c-nombre' } }] },
      campos: [...base.campos, { id: 'sc-poliza', nombre: 'Póliza', alcance: 'documento', grupo: 'Datos del documento' }] })
    render(<EditorCuerpo tipo={aviso} siniestro={{ id: 'sin-gmm', nombre: 'GMM' }} {...avisos} />)
    expect(await screen.findByText('Envío de «GMM»: conector y estructura del cuerpo')).toBeTruthy()
    expect(cuerpos.obtener).toHaveBeenCalledWith('tipo-aviso', 'sin-gmm')
    expect(screen.getByRole('note').textContent).toContain('todavía no tiene conector ni estructura propios')
    // Respaldo: se puede guardar tal cual (crea la v1 del tipo de siniestro).
    expect((screen.getByRole('button', { name: 'Guardar estructura' }) as HTMLButtonElement).disabled).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Agregar campos nuevos de la plantilla' }))
    expect(JSON.parse(vista())).toEqual({ nombre: '<Nombre>', Póliza: '<Póliza>' })
    expect(avisos.onNotice).toHaveBeenCalledWith('Se agregaron 1 campo de la plantilla: Póliza. Guarda para crear la versión nueva.')
    fireEvent.click(screen.getByRole('button', { name: 'Agregar campos nuevos de la plantilla' }))
    expect(avisos.onNotice).toHaveBeenLastCalledWith('Todos los campos de la plantilla ya están en la estructura.')
    cuerpos.guardar.mockImplementation(async (_id: string, datos: { estructura: unknown }) => ({ ...base, respaldo: false, siniestro: 'sin-gmm', conector_id: 'conector-savedata', estructura: datos.estructura, version_activa: 1, versiones: [{ numero: 1, nota: null, creado: null }], version_nueva: 1 }))
    fireEvent.click(screen.getByRole('button', { name: 'Guardar estructura' }))
    await waitFor(() => expect(cuerpos.guardar).toHaveBeenCalled())
    const [tipoId, datos, siniestro] = cuerpos.guardar.mock.calls[0]
    expect([tipoId, siniestro, datos.conector_id, datos.estructura.propiedades.map((nodo: { nombre: string }) => nodo.nombre)]).toEqual(['tipo-aviso', 'sin-gmm', 'conector-savedata', ['nombre', 'Póliza']])
    await waitFor(() => expect(avisos.onNotice).toHaveBeenCalledWith('Estructura del cuerpo de «GMM» guardada como v1.'))
    expect(screen.queryByRole('note')).toBeNull()
  })

  it('el botón de campos nuevos solo aparece en un tipo de siniestro', async () => {
    render(<EditorCuerpo tipo={tipo} {...avisos} />)
    await screen.findByRole('button', { name: 'Pegar JSON de ejemplo' })
    expect(screen.queryByRole('button', { name: 'Agregar campos nuevos de la plantilla' })).toBeNull()
    expect(cuerpos.obtener).toHaveBeenCalledWith('tipo-poliza', null)
  })
})
