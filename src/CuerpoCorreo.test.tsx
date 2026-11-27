// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { esCuerpoCorreo, ID_CUERPO, NOMBRE_CUERPO, VisorCuerpoCorreo } from './CuerpoCorreo'
import { esSeleccionable } from './services/seleccionAdjuntos'
import { detectStatementEmail } from './services/emailClassification'

const DOCUMENTO = '<!-- nexora:cuerpo-del-correo v1 -->\n<!doctype html><html><head><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:"></head><body><p>Póliza AUTO-123</p></body></html>'
const cuerpo = { id: ID_CUERPO, partId: ID_CUERPO, filename: NOMBRE_CUERPO, mimeType: 'text/html', size: 10, cuerpo: true, secundario: false }

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('Cuerpo del correo', () => {
  it('se muestra en un iframe con sandbox vacío (sin scripts ni el origen de Nexora)', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(DOCUMENTO, { status: 200, headers: { 'Content-Type': 'text/html' } })))
    render(<VisorCuerpoCorreo url="/api/gmail/messages/m1/attachments/cuerpo-html" />)
    const marco = await screen.findByTitle('Cuerpo del correo') as HTMLIFrameElement
    expect(marco.getAttribute('sandbox')).toBe('')
    expect(marco.getAttribute('srcdoc')).toBe(DOCUMENTO)
    expect(marco.getAttribute('referrerpolicy')).toBe('no-referrer')
    // El HTML nunca se inserta en la página de Nexora.
    expect(document.querySelector('p')).toBeNull()
  })

  it('un HTML que no armó el backend (sin la marca) no se pinta, aunque traiga scripts', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('<html><body><script>window.robado = true</script><img src=x onerror="window.robado=true"></body></html>', { status: 200 })))
    render(<VisorCuerpoCorreo url="/api/x" />)
    expect((await screen.findByRole('alert')).textContent).toContain('no tiene el formato esperado')
    expect(screen.queryByTitle('Cuerpo del correo')).toBeNull()
    expect((window as unknown as { robado?: boolean }).robado).toBeUndefined()
  })

  it('error del backend: lo dice', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 422 })))
    render(<VisorCuerpoCorreo url="/api/x" />)
    expect((await screen.findByRole('alert')).textContent).toContain('422')
  })

  it('se puede marcar para extraer y cuenta como documento del correo', () => {
    expect(esCuerpoCorreo(cuerpo)).toBe(true)
    expect(esSeleccionable(cuerpo)).toBe(true)
    expect(esSeleccionable({ ...cuerpo, cuerpo: undefined })).toBe(true) // por su id
    expect(esSeleccionable({ partId: '2', filename: 'pagina.html', mimeType: 'text/html' })).toBe(false) // un .html adjunto cualquiera no
    const deteccion = detectStatementEmail({ subject: 'Su póliza', sender: '', senderEmail: '', body: '', snippet: '', attachments: [cuerpo] } as never)
    expect(deteccion.hasDocumentAttachment).toBe(true)
  })
})
