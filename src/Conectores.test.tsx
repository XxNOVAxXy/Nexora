// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Conector } from './services/conectoresApi'

const api = vi.hoisted(() => ({ listar: vi.fn(), crear: vi.fn(), editar: vi.fn(), activar: vi.fn(), porDefecto: vi.fn(), eliminar: vi.fn(), probar: vi.fn() }))
vi.mock('./services/conectoresApi', async (importOriginal) => {
  const real = await importOriginal<typeof import('./services/conectoresApi')>()
  return { ...real, conectoresApi: api }
})

const { ConectoresSeccion } = await import('./Conectores')
const { erroresConector, entradaDe } = await import('./services/conectoresApi')

const savedata: Conector = { id: 'conector-savedata', nombre: 'SaveData', url: '', usa_savedata_url: true, url_efectiva: 'https://savedata.example/api', configurado: true, metodo: 'POST', headers: [], formato: 'json', envolver: true, campo_envoltura: 'data', validar_code: true, activo: true, predeterminado: true }
const erp: Conector = { id: 'conector-erp', nombre: 'ERP', url: 'https://erp.example/api', usa_savedata_url: false, url_efectiva: 'https://erp.example/api', configurado: true, metodo: 'PUT',
  headers: [{ clave: 'Authorization', valor: null, sensible: true, tiene_valor: true }, { clave: 'X-Cliente', valor: 'nexora', sensible: false, tiene_valor: true }], formato: 'xml', envolver: false, campo_envoltura: 'data', validar_code: false, activo: false }

beforeEach(() => {
  api.listar.mockResolvedValue({ conectores: [savedata, erp] })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Conectores', () => {
  it('check «Por defecto»: uno solo; al marcar otro se desmarca el anterior y un inactivo no se puede marcar', async () => {
    const tercero: Conector = { ...erp, id: 'conector-crm', nombre: 'CRM', activo: true, headers: [] }
    api.listar.mockResolvedValue({ conectores: [{ ...savedata, por_defecto: true }, erp, tercero] })
    render(<ConectoresSeccion />)
    const check = (nombre: string) => screen.getByRole('checkbox', { name: `Por defecto: ${nombre}` }) as HTMLInputElement
    await screen.findByRole('row', { name: 'Conector CRM' })
    expect(screen.getByRole('columnheader', { name: 'Por defecto' })).toBeTruthy()
    expect(check('SaveData').checked).toBe(true)
    expect(check('CRM').checked).toBe(false)
    expect(check('ERP').disabled).toBe(true)
    api.porDefecto.mockResolvedValue({ conectores: [savedata, erp, { ...tercero, por_defecto: true }] })
    fireEvent.click(check('CRM'))
    await waitFor(() => expect(api.porDefecto).toHaveBeenCalledWith('conector-crm', true))
    await waitFor(() => expect(check('CRM').checked).toBe(true))
    expect(check('SaveData').checked).toBe(false)
    expect(screen.getByRole('status').textContent).toBe('«CRM» es ahora el conector por defecto.')
  })

  it('el tablero muestra SaveData con su configuración de siempre y las acciones según el estatus', async () => {
    render(<ConectoresSeccion />)
    const fila = await screen.findByRole('row', { name: 'Conector SaveData' })
    expect(fila.textContent).toContain('https://savedata.example/api')
    expect(fila.textContent).toContain('De SAVEDATA_URL')
    expect(fila.textContent).toContain('JSON dentro de "data"')
    expect(within(fila).getByRole('button', { name: 'Desactivar SaveData' })).toBeTruthy()
    expect(within(fila).queryByRole('button', { name: 'Eliminar SaveData' })).toBeNull()
    const otra = screen.getByRole('row', { name: 'Conector ERP' })
    expect(otra.textContent).toContain('2 headers (con sensibles)')
    expect(within(otra).getByRole('button', { name: 'Activar ERP' })).toBeTruthy()
    fireEvent.click(within(otra).getByRole('button', { name: 'Eliminar ERP' }))
    api.eliminar.mockResolvedValue({ eliminado: true })
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Sí' }))
    await waitFor(() => expect(api.eliminar).toHaveBeenCalledWith('conector-erp'))
    expect((await screen.findByRole('status')).textContent).toBe('Conector eliminado.')
  })

  it('editar: el header sensible no se muestra y, vacío, conserva el guardado; «Probar conector» usa lo escrito', async () => {
    api.probar.mockResolvedValue({ resultado: 'exito', http_status: 200, respuesta: '{"ok":true}', mensaje: 'ERP respondio HTTP 200.', duracion_ms: 12,
      peticion: { metodo: 'PUT', url: 'https://erp.example/api', headers: { Authorization: '••••••' }, cuerpo: '<Documento/>' } })
    api.editar.mockResolvedValue({ conector: erp })
    render(<ConectoresSeccion />)
    fireEvent.click(within(await screen.findByRole('row', { name: 'Conector ERP' })).getByRole('button', { name: 'Editar ERP' }))
    const dialogo = screen.getByRole('dialog')
    const valor = within(dialogo).getByLabelText('Valor del header 1') as HTMLInputElement
    expect(valor.value).toBe('')
    expect(valor.type).toBe('password')
    expect(valor.placeholder).toContain('guardado')
    expect((within(dialogo).getByLabelText('Valor del header 2') as HTMLInputElement).value).toBe('nexora')
    expect((within(dialogo).getByLabelText('Cuerpo de ejemplo') as HTMLTextAreaElement).value).toContain('<Id>prueba-conector</Id>')
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Probar conector' }))
    await waitFor(() => expect(api.probar).toHaveBeenCalled())
    const [datos, id] = api.probar.mock.calls[0]
    expect(id).toBe('conector-erp')
    expect(datos.headers[0]).toEqual({ clave: 'Authorization', valor: '', sensible: true })
    const resultado = await within(dialogo).findByRole('status', { name: 'Resultado de la prueba' })
    expect(resultado.textContent).toContain('HTTP 200')
    expect(within(resultado).getByLabelText('Respuesta del servicio').textContent).toBe('{"ok":true}')
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Guardar cambios' }))
    await waitFor(() => expect(api.editar).toHaveBeenCalledWith('conector-erp', expect.objectContaining({ metodo: 'PUT', formato: 'xml' })))
    expect((await screen.findByRole('status')).textContent).toBe('Conector actualizado.')
  })

  it('agregar: valida antes de mandar y muestra el error del backend sin cerrar el modal', async () => {
    api.crear.mockRejectedValue(new Error('Ya hay un conector llamado «ERP».'))
    render(<ConectoresSeccion />)
    await screen.findByRole('row', { name: 'Conector SaveData' })
    fireEvent.click(screen.getByRole('button', { name: 'Agregar conector' }))
    const dialogo = screen.getByRole('dialog')
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Agregar conector' }))
    expect(dialogo.textContent).toContain('El nombre es obligatorio.')
    expect(dialogo.textContent).toContain('Escribe la URL del servicio.')
    expect(api.crear).not.toHaveBeenCalled()
    fireEvent.change(within(dialogo).getByLabelText('Nombre'), { target: { value: 'ERP' } })
    fireEvent.change(within(dialogo).getByLabelText('URL'), { target: { value: 'https://erp.example/api' } })
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Agregar header' }))
    fireEvent.change(within(dialogo).getByLabelText('Clave del header 1'), { target: { value: 'Token' } })
    fireEvent.click(within(dialogo).getByLabelText('Header 1 sensible'))
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Agregar conector' }))
    expect(dialogo.textContent).toContain('Escribe el valor del header sensible Token.')
    fireEvent.change(within(dialogo).getByLabelText('Valor del header 1'), { target: { value: 'secreto' } })
    fireEvent.click(within(dialogo).getByLabelText(/Enviar el cuerpo como texto/))
    fireEvent.click(within(dialogo).getByRole('button', { name: 'Agregar conector' }))
    await waitFor(() => expect(api.crear).toHaveBeenCalledWith(expect.objectContaining({ nombre: 'ERP', envolver: true, campo_envoltura: 'data', headers: [{ clave: 'Token', valor: 'secreto', sensible: true }] })))
    expect((await within(dialogo).findByRole('alert')).textContent).toContain('Ya hay un conector')
  })

  it('validación: SaveData puede quedarse sin URL (usa SAVEDATA_URL); otros no', () => {
    expect(erroresConector(entradaDe(savedata), [], true).url).toBeUndefined()
    expect(erroresConector({ ...entradaDe(savedata), usa_savedata_url: false }, [], true).url).toBe('Escribe la URL del servicio.')
    expect(erroresConector({ ...entradaDe(erp), url: 'ftp://x' }, erp.headers, false).url).toContain('http://')
    expect(erroresConector({ ...entradaDe(erp), headers: [{ clave: 'A', valor: '1', sensible: false }, { clave: 'a', valor: '2', sensible: false }] }, [], false).headers).toBe('Hay headers repetidos.')
  })
})
