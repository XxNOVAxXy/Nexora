// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { CuerpoTipo } from './services/cuerposApi'
import { ErrorApi } from './services/extraccionesApi'

const cuerpos = vi.hoisted(() => ({ obtener: vi.fn(), guardar: vi.fn(), version: vi.fn(), activar: vi.fn(), vistaPrevia: vi.fn() }))
const conectores = vi.hoisted(() => ({ listar: vi.fn(), estructuraDesdeImagen: vi.fn() }))
const tipos = vi.hoisted(() => ({ listar: vi.fn() }))
vi.mock('./services/cuerposApi', () => ({ cuerposApi: cuerpos }))
vi.mock('./services/conectoresApi', async (importOriginal) => ({ ...(await importOriginal<typeof import('./services/conectoresApi')>()), conectoresApi: conectores }))
vi.mock('./services/tiposDocumentoApi', async (importOriginal) => ({ ...(await importOriginal<typeof import('./services/tiposDocumentoApi')>()), tiposDocumentoApi: tipos }))

const { EstructuraDesdeImagen } = await import('./EstructuraDesdeImagen')

const base: CuerpoTipo = {
  conector_id: null, raiz_xml: 'Documento', version_activa: 2, estructura: { propiedades: [] }, versiones: [{ numero: 1, nota: null, creado: null }, { numero: 2, nota: null, creado: null }],
  seccion: 'Coberturas', contable: false, campos: [{ id: 'c-nombre', nombre: 'Nombre', alcance: 'documento', grupo: 'Datos del documento' }],
  datos_sistema: [{ id: 'fecha_envio', nombre: 'Fecha de envío' }], documentos: [],
}
const portal = { id: 'conector-portal', nombre: 'Portal', url: 'https://p', usa_savedata_url: false, url_efectiva: 'https://p', configurado: true, metodo: 'POST' as const, headers: [], formato: 'json' as const, envolver: false, campo_envoltura: 'data', validar_code: false, activo: true }
const savedata = { ...portal, id: 'conector-savedata', nombre: 'SaveData', envolver: true }
const inactivo = { ...portal, id: 'conector-viejo', nombre: 'Viejo', activo: false }
const imagen = (nombre = 'captura.png', tipo = 'image/png', bytes = 64) => new File([new Uint8Array(bytes)], nombre, { type: tipo })
const subir = (archivo: File) => fireEvent.change(screen.getByLabelText('Elegir imagen'), { target: { files: [archivo] } })
const pintar = () => render(<EstructuraDesdeImagen conectores={[savedata, portal, inactivo]} />)

beforeEach(() => {
  cuerpos.obtener.mockResolvedValue(base)
  conectores.listar.mockResolvedValue({ conectores: [savedata, portal, inactivo] })
  tipos.listar.mockResolvedValue({ tipos: [{ id: 'tipo-poliza', nombre: 'Pólizas', codigo: 'A' }, { id: 'tipo-ec', nombre: 'Estado de cuenta', codigo: 'EC' }], umbral_confianza: 0.7 })
  URL.createObjectURL = vi.fn(() => 'blob:vista-previa')
  URL.revokeObjectURL = vi.fn()
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Conectores → Cargar imagen', () => {
  it('subir, ver la vista previa, generar con IA, editar y confirmar con «Usar esta estructura» (crea una versión nueva)', async () => {
    conectores.estructuraDesdeImagen.mockResolvedValue({ ejemplo: { Nombre: '', Poliza: '', RFC: '', Tipo: [''] }, modelo: 'gemini' })
    pintar()
    const generar = screen.getByRole('button', { name: 'Generar estructura con IA' }) as HTMLButtonElement
    expect(generar.disabled).toBe(true)
    const archivo = imagen()
    subir(archivo)
    expect((screen.getByAltText('Vista previa de la imagen') as HTMLImageElement).src).toBe('blob:vista-previa')
    expect(screen.getByTestId('imagen-elegida').textContent).toBe('captura.png')
    // Solo conectores activos; por omisión el primero.
    const selector = screen.getByLabelText('Conector de la estructura') as HTMLSelectElement
    expect([...selector.options].map((opcion) => opcion.value)).toEqual(['conector-savedata', 'conector-portal'])
    fireEvent.change(selector, { target: { value: 'conector-portal' } })

    fireEvent.click(generar)
    await waitFor(() => expect(conectores.estructuraDesdeImagen).toHaveBeenCalledWith(archivo, expect.any(AbortSignal)))
    expect((await screen.findByRole('status')).textContent).toContain('todavía no se guardó')
    // Sin tipo de documento todavía no hay dónde guardarla.
    expect(screen.getByText('Elige el tipo de documento para revisar y guardar la estructura.')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Tipo de documento de la estructura'), { target: { value: 'tipo-poliza' } })

    // El mismo editor del mapeo manual, con la propuesta cargada y sin guardar.
    const editor = await screen.findByRole('list', { name: 'Estructura del cuerpo' })
    expect(within(editor).getAllByRole('textbox').map((campo) => (campo as HTMLInputElement).value)).toEqual(['Nombre', 'Poliza', 'RFC', 'Tipo'])
    expect(screen.getByTestId('conector-elegido').textContent).toContain('Portal')
    expect(screen.getByText('Cambios sin guardar')).toBeTruthy()
    expect(cuerpos.guardar).not.toHaveBeenCalled()

    // Editable: se renombra una propiedad y se quita otra.
    fireEvent.change(screen.getByLabelText('Nombre de Poliza'), { target: { value: 'NumeroPoliza' } })
    fireEvent.click(screen.getByLabelText('Eliminar RFC'))
    cuerpos.guardar.mockImplementation(async (_id: string, datos: { estructura: CuerpoTipo['estructura']; conector_id: string }) => ({ ...base, conector_id: datos.conector_id, estructura: datos.estructura, version_activa: 3, version_nueva: 3 }))
    fireEvent.click(screen.getByRole('button', { name: 'Usar esta estructura' }))
    await waitFor(() => expect(cuerpos.guardar).toHaveBeenCalledTimes(1))
    const [tipoId, datos] = cuerpos.guardar.mock.calls[0]
    expect(tipoId).toBe('tipo-poliza')
    expect(datos.conector_id).toBe('conector-portal')
    expect(datos.estructura.propiedades.map((nodo: { nombre: string }) => nodo.nombre)).toEqual(['Nombre', 'NumeroPoliza', 'Tipo'])
    expect(datos.estructura.propiedades[2]).toMatchObject({ tipo: 'lista', elementos: [{ tipo: 'valor' }] })
    expect((await screen.findByRole('status')).textContent).toBe('Estructura del cuerpo de «Pólizas» guardada como v3.')
    expect(screen.queryByTestId('propuesta-estructura')).toBeNull()
  })

  it('arrastrar y soltar una imagen; rechaza formatos que no son imagen y archivos de más de 5 MB', async () => {
    pintar()
    fireEvent.drop(screen.getByTestId('zona-imagen'), { dataTransfer: { files: [imagen('doc.pdf', 'application/pdf')] } })
    expect(screen.getByRole('alert').textContent).toBe('Elige una imagen PNG, JPG o WEBP.')
    subir(imagen('grande.jpg', 'image/jpeg', 5 * 1024 * 1024 + 1))
    expect(screen.getByRole('alert').textContent).toBe('La imagen admite hasta 5 MB.')
    expect(screen.queryByAltText('Vista previa de la imagen')).toBeNull()
    fireEvent.drop(screen.getByTestId('zona-imagen'), { dataTransfer: { files: [imagen('foto.webp', 'image/webp')] } })
    expect(screen.getByTestId('imagen-elegida').textContent).toBe('foto.webp')
    expect(screen.queryByRole('alert')).toBeNull()
    fireEvent.click(screen.getByLabelText('Quitar imagen'))
    expect(screen.getByTestId('zona-imagen')).toBeTruthy()
    expect(conectores.estructuraDesdeImagen).not.toHaveBeenCalled()
  })

  it('sin IA: muestra el aviso y deja armar la estructura manualmente en el mismo editor', async () => {
    conectores.estructuraDesdeImagen.mockRejectedValue(new ErrorApi('La IA no está disponible. Puedes armar la estructura manualmente.', 503, 'ia_no_disponible', null))
    pintar()
    subir(imagen())
    fireEvent.click(screen.getByRole('button', { name: 'Generar estructura con IA' }))
    expect((await screen.findByRole('alert')).textContent).toContain('La IA no está disponible. Puedes armar la estructura manualmente.')
    fireEvent.change(screen.getByLabelText('Tipo de documento de la estructura'), { target: { value: 'tipo-ec' } })
    fireEvent.click(screen.getByRole('button', { name: 'Armar manualmente' }))
    expect(await screen.findByText('La estructura está vacía. Agrega propiedades o pega un JSON de ejemplo.')).toBeTruthy()
    fireEvent.click(within(screen.getByRole('group', { name: 'Agregar a la raíz' })).getByRole('button', { name: 'Propiedad' }))
    expect(screen.getByLabelText('Nombre de (sin nombre)')).toBeTruthy()
  })

  it('muestra el motivo real del backend («cuota agotada») y ofrece armar a mano', async () => {
    const texto = 'No se pudo generar la estructura (cuota agotada): Gemini rechazo la solicitud por cuota o limite de velocidad. Espera unos minutos o revisa el plan de Gemini. También puedes armarla manualmente.'
    conectores.estructuraDesdeImagen.mockRejectedValue(new ErrorApi(texto, 429, 'cuota_agotada', { code: 'cuota_agotada', message: texto, motivo: 'cuota agotada', armar_manual: true }))
    pintar()
    subir(imagen())
    fireEvent.click(screen.getByRole('button', { name: 'Generar estructura con IA' }))
    expect((await screen.findByRole('alert')).textContent).toContain('(cuota agotada)')
    expect(screen.getByRole('button', { name: 'Armar manualmente' })).toBeTruthy()
    expect(screen.queryByText('Generando estructura…')).toBeNull()
  })

  it('«Cancelar» corta la generación y el botón vuelve a estar listo', async () => {
    conectores.estructuraDesdeImagen.mockImplementation((_imagen: File, signal: AbortSignal) => new Promise((_resolver, rechazar) => {
      signal.addEventListener('abort', () => rechazar(new DOMException('abortado', 'AbortError')))
    }))
    pintar()
    subir(imagen())
    fireEvent.click(screen.getByRole('button', { name: 'Generar estructura con IA' }))
    expect(await screen.findByText('Generando estructura…')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect((await screen.findByRole('alert')).textContent).toContain('Generación cancelada')
    expect(screen.getByRole('button', { name: 'Generar estructura con IA' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Cancelar' })).toBeNull()
  })

  it('nunca se queda en «Generando…» más de 45 s', async () => {
    vi.useFakeTimers()
    try {
      let senal: AbortSignal | null = null
      conectores.estructuraDesdeImagen.mockImplementation((_imagen: File, signal: AbortSignal) => new Promise((_resolver, rechazar) => {
        senal = signal
        signal.addEventListener('abort', () => rechazar(new DOMException('abortado', 'AbortError')))
      }))
      pintar()
      subir(imagen())
      fireEvent.click(screen.getByRole('button', { name: 'Generar estructura con IA' }))
      await vi.advanceTimersByTimeAsync(44_000)
      expect(screen.getByText('Generando estructura…')).toBeTruthy()
      await vi.advanceTimersByTimeAsync(1_100)
      expect(senal!.aborted).toBe(true)
      expect(screen.getByRole('alert').textContent).toContain('no respondió en 45 s (tiempo agotado)')
      expect(screen.queryByText('Generando estructura…')).toBeNull()
    } finally { vi.useRealTimers() }
  })

  it('una respuesta no válida de la IA muestra su error y no abre el editor', async () => {
    conectores.estructuraDesdeImagen.mockRejectedValue(new ErrorApi('La IA no devolvió un JSON válido. Intenta con una imagen más clara o arma la estructura manualmente.', 422, 'estructura_invalida', null))
    pintar()
    subir(imagen())
    fireEvent.click(screen.getByRole('button', { name: 'Generar estructura con IA' }))
    expect((await screen.findByRole('alert')).textContent).toContain('no devolvió un JSON válido')
    expect(screen.queryByRole('button', { name: 'Armar manualmente' })).toBeNull()
    expect(screen.queryByTestId('propuesta-estructura')).toBeNull()
  })
})
