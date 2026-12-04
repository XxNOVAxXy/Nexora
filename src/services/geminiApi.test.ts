import { afterEach, describe, expect, it, vi } from 'vitest'
import { geminiApi } from './geminiApi'

const estado = { configured: true, enabled: true, model: 'gemini-3.8-flash', maskedKey: '....7890' }
const respuesta = (status: number, cuerpo: unknown) => new Response(JSON.stringify(cuerpo), { status, headers: { 'Content-Type': 'application/json' } })

afterEach(() => vi.unstubAllGlobals())

describe('configuración de Gemini', () => {
  it('cambiar solo el modelo no envía apiKey (antes enviaba "" y el backend respondía 422)', async () => {
    for (const vacia of ['', '   ']) {
      const fetch = vi.fn().mockResolvedValue(respuesta(200, estado))
      vi.stubGlobal('fetch', fetch)
      await geminiApi.save(vacia, 'gemini-3.8-flash')
      const cuerpo = JSON.parse(fetch.mock.calls[0][1].body as string)
      expect(cuerpo).toEqual({ proveedor: 'gemini', model: 'gemini-3.8-flash' })
      expect('apiKey' in cuerpo).toBe(false)
    }
  })

  it('una key nueva se envía recortada', async () => {
    const fetch = vi.fn().mockResolvedValue(respuesta(200, estado))
    vi.stubGlobal('fetch', fetch)
    await geminiApi.save('  AIzaClaveNueva1234567890  ', 'gemini-3.5-flash-lite')
    expect(JSON.parse(fetch.mock.calls[0][1].body as string)).toEqual({ proveedor: 'gemini', apiKey: 'AIzaClaveNueva1234567890', model: 'gemini-3.5-flash-lite' })
  })

  it('el error del backend llega como mensaje legible', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respuesta(422, { detail: 'La API key de Gemini es demasiado corta; revisa que este completa.' })))
    await expect(geminiApi.save('corta', 'm')).rejects.toThrow('demasiado corta')
  })

  it('una extracción truncada se rechaza con el mensaje del backend, nunca como resultado', async () => {
    const detail = { code: 'respuesta_truncada', message: 'El estado de cuenta es demasiado largo: la respuesta de Gemini se corto por el limite de salida (65536 tokens) y no se uso.', retryable: false }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respuesta(422, { detail })))
    await expect(geminiApi.extract('m1', 'a1')).rejects.toThrow('demasiado largo')
  })
})

describe('fallo de red: solo se dice «No se pudo contactar FastAPI» si el backend de verdad no responde', () => {
  const sinRed = () => Promise.reject(new TypeError('Failed to fetch'))

  it('la extracción se corta pero /api/health responde: mensaje de conexión cortada, sin el aviso falso y sin repetir la extracción', async () => {
    const fetch = vi.fn((url: string) => (String(url).endsWith('/health') ? Promise.resolve(respuesta(200, { status: 'ok' })) : sinRed()))
    vi.stubGlobal('fetch', fetch)
    const error = await geminiApi.extract('m1', 'a1').then(() => new Error('no debía resolver'), (motivo: unknown) => motivo as Error)
    expect(error.message).toContain('el servidor sí responde')
    expect(error.message).not.toContain('No se pudo contactar FastAPI')
    expect(fetch.mock.calls.filter(([url]) => String(url).endsWith('/gemini/extract'))).toHaveLength(1)
  })

  it('una consulta (GET) cortada se repite una vez si el backend responde', async () => {
    let intentos = 0
    vi.stubGlobal('fetch', vi.fn((url: string) => {
      if (String(url).endsWith('/health')) return Promise.resolve(respuesta(200, { status: 'ok' }))
      intentos += 1
      return intentos === 1 ? sinRed() : Promise.resolve(respuesta(200, estado))
    }))
    await expect(geminiApi.status()).resolves.toEqual(estado)
    expect(intentos).toBe(2)
  })

  it('si /api/health tampoco responde, sí dice que no se pudo contactar', async () => {
    vi.stubGlobal('fetch', vi.fn(sinRed))
    await expect(geminiApi.extract('m1', 'a1')).rejects.toThrow('No se pudo contactar FastAPI para la extracción con Gemini.')
  })

  it('una cancelación (cambio de documento) no se convierte en aviso', async () => {
    const controller = new AbortController()
    controller.abort()
    const fetch = vi.fn(() => Promise.reject(new DOMException('abortado', 'AbortError')))
    vi.stubGlobal('fetch', fetch)
    await expect(geminiApi.extract('m1', 'a1', { signal: controller.signal })).rejects.toThrow('abortado')
    expect(fetch).toHaveBeenCalledTimes(1)
  })
})
