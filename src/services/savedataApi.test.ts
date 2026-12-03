import { afterEach, describe, expect, it, vi } from 'vitest'
import { ejecutarEliminacion, ejecutarEnvio, estadoEnServicio, LIMITE_ELIMINAR_MS, MENSAJE_ELIMINAR_CANCELADO, MENSAJE_ELIMINAR_SIN_RESPUESTA, motivoNoEliminar, savedataApi, textoResultadoIntento } from './savedataApi'

const respuesta = (status: number, cuerpo: unknown) => new Response(JSON.stringify(cuerpo), { status, headers: { 'Content-Type': 'application/json' } })
const datos = { version_base: 2, sucursal: 3102, articulo: '10000453', carga_inicial: false, confirmar_reenvio: false }
const enviar = () => ejecutarEnvio(() => savedataApi.enviar('m1', '1', datos))
const extraccion = { version: 2, estado: 'revisado', envios: [] }
const intento = { id: 'i1', resultado: 'error', http_status: 200, respuesta: '{"code": 500}' }

afterEach(() => vi.unstubAllGlobals())

describe('envío a SaveData desde el navegador', () => {
  it('siempre llama al backend propio, nunca a SaveData', async () => {
    const fetch = vi.fn().mockResolvedValue(respuesta(200, { resultado: 'exito', mensaje: 'SaveData confirmo el envio: Exito.', intento: { ...intento, resultado: 'exito' }, extraccion: { ...extraccion, estado: 'enviado' } }))
    vi.stubGlobal('fetch', fetch)
    const resultado = await enviar()
    expect(resultado.ok).toBe(true)
    expect(fetch.mock.calls[0][0]).toBe('/api/extracciones/m1/1/enviar')
    expect(JSON.parse(fetch.mock.calls[0][1].body as string)).toEqual(datos)
  })

  it('HTTP 200 de SaveData con code distinto de 200 llega como error con el mensaje real y la extracción auditada', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respuesta(502, { detail: { code: 'savedata_error', message: "SaveData respondio HTTP 200 con code=500: Articulo inexistente.", intento, extraccion } })))
    const resultado = await enviar()
    expect(resultado).toMatchObject({ ok: false, tipo: 'error', mensaje: 'SaveData respondio HTTP 200 con code=500: Articulo inexistente.' })
    expect(resultado.ok === false && resultado.extraccion).toEqual(extraccion)
  })

  it('timeout: resultado incierto, no éxito', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respuesta(502, { detail: { code: 'savedata_incierto', message: 'SaveData no respondio en 30 s; no se sabe si recibio el envio.', intento: { ...intento, resultado: 'incierto' }, extraccion } })))
    expect(await enviar()).toMatchObject({ ok: false, tipo: 'incierto' })
  })

  it('reenvío sin confirmar: pide confirmación', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respuesta(409, { detail: { code: 'requiere_confirmar_reenvio', message: 'Confirma', envio_previo: intento } })))
    expect(await enviar()).toMatchObject({ ok: false, tipo: 'requiere_confirmar_reenvio' })
  })

  it('registro borrado en SaveData: pide confirmar si se agrega de nuevo, con la extracción auditada', async () => {
    const borrado = { ...intento, resultado: 'no_existe' }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respuesta(409, { detail: { code: 'savedata_no_existe', message: 'SaveData indica que el registro ya no existe (lo borraron).', intento: borrado, extraccion } })))
    const resultado = await enviar()
    expect(resultado).toMatchObject({ ok: false, tipo: 'no_existe', intento: borrado, extraccion })
  })

  it('agregar de nuevo manda agregar_de_nuevo al backend', async () => {
    const fetch = vi.fn().mockResolvedValue(respuesta(200, { resultado: 'exito', mensaje: 'ok', intento: { ...intento, resultado: 'exito' }, extraccion }))
    vi.stubGlobal('fetch', fetch)
    await ejecutarEnvio(() => savedataApi.enviar('m1', '1', { ...datos, confirmar_reenvio: true, agregar_de_nuevo: true }))
    expect(JSON.parse(fetch.mock.calls[0][1].body as string)).toMatchObject({ agregar_de_nuevo: true })
  })

  it('eliminar de SaveData: llama al backend con confirmación y distingue éxito, error e incierto', async () => {
    const fetch = vi.fn().mockResolvedValue(respuesta(200, { resultado: 'eliminado', mensaje: 'SaveData elimino el registro.', intento, extraccion }))
    vi.stubGlobal('fetch', fetch)
    expect(await ejecutarEliminacion('m1', '1')).toEqual({ ok: true, mensaje: 'SaveData elimino el registro.', extraccion })
    expect(fetch.mock.calls[0][0]).toBe('/api/extracciones/m1/1/eliminar')
    expect(JSON.parse(fetch.mock.calls[0][1].body as string)).toEqual({ confirmar: true })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respuesta(502, { detail: { code: 'savedata_error', message: 'Fallo', intento, extraccion } })))
    expect(await ejecutarEliminacion('m1', '1')).toEqual({ ok: false, mensaje: 'Fallo', incierto: false, extraccion })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respuesta(502, { detail: { code: 'savedata_incierto', message: 'Sin respuesta', intento, extraccion } })))
    expect(await ejecutarEliminacion('m1', '1')).toMatchObject({ ok: false, incierto: true })
  })

  it('error de red con el backend o respuesta sin confirmar: no es éxito', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    expect(await enviar()).toMatchObject({ ok: false, tipo: 'error', mensaje: 'No se pudo contactar el backend FastAPI.' })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respuesta(200, { mensaje: 'ok' })))
    expect((await enviar()).ok).toBe(false)
  })

  it('no revisado o versión vieja: mensajes del backend', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respuesta(409, { detail: { code: 'no_revisado', message: 'Solo se pueden enviar extracciones en estado revisado.' } })))
    expect(await enviar()).toMatchObject({ ok: false, tipo: 'error', mensaje: 'Solo se pueden enviar extracciones en estado revisado.' })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respuesta(409, { detail: { code: 'conflicto_version', message: 'La extraccion guardada cambio.' } })))
    expect(await enviar()).toMatchObject({ ok: false, tipo: 'conflicto' })
  })
})

describe('eliminar del servicio: tiempo máximo y cancelar', () => {
  const colgado = () => vi.fn((_url: string, init: RequestInit) => new Promise((_resolver, rechazar) => {
    init.signal?.addEventListener('abort', () => rechazar(new DOMException('abortado', 'AbortError')))
  }))

  it('el backend responde «No se pudo conectar»: lo muestra tal cual y no es incierto', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(respuesta(502, { detail: { code: 'savedata_error', message: 'No se pudo conectar con el servicio. No se eliminó nada.', extraccion } })))
    const resultado = await ejecutarEliminacion('m1', '1')
    expect(resultado).toMatchObject({ ok: false, incierto: false, mensaje: 'No se pudo conectar con el servicio. No se eliminó nada.' })
  })

  it('«Cancelar» deja de esperar sin tratarlo como error del backend', async () => {
    vi.stubGlobal('fetch', colgado())
    const controller = new AbortController()
    const promesa = ejecutarEliminacion('m1', '1', controller.signal)
    controller.abort('cancelado')
    expect(await promesa).toEqual({ ok: false, cancelado: true, incierto: false, mensaje: MENSAJE_ELIMINAR_CANCELADO })
  })

  it('a los 15 s la pantalla deja de esperar', async () => {
    vi.stubGlobal('fetch', colgado())
    const controller = new AbortController()
    const promesa = ejecutarEliminacion('m1', '1', controller.signal)
    controller.abort('tiempo')
    expect(await promesa).toMatchObject({ ok: false, cancelado: false, incierto: true, mensaje: MENSAJE_ELIMINAR_SIN_RESPUESTA })
    expect(LIMITE_ELIMINAR_MS).toBe(15_000)
  })

  it('motivos de «Eliminar» apagado', () => {
    expect(motivoNoEliminar(estadoEnServicio([{ resultado: 'error' }]))).toMatch(/no tiene un envío que haya llegado/)
    expect(motivoNoEliminar(estadoEnServicio([{ resultado: 'exito' }]))).toBeNull()
    expect(motivoNoEliminar(estadoEnServicio([{ resultado: 'exito' }, { accion: 'eliminar', resultado: 'error' }]))).toBeNull()
    expect(motivoNoEliminar(estadoEnServicio([{ resultado: 'exito' }, { accion: 'eliminar', resultado: 'exito' }]))).toMatch(/Ya se eliminó/)
    expect(motivoNoEliminar('presente', { esta: true })).toMatch(/Cancelar/)
    expect(motivoNoEliminar('presente', { enviando: true })).toMatch(/envío en curso/)
    expect(textoResultadoIntento({ accion: 'eliminar', resultado: 'error' }, { exito: { texto: '' }, error: { texto: 'Error' }, incierto: { texto: '' }, en_curso: { texto: '' }, no_existe: { texto: 'Borrado en SaveData' } })).toBe('No se eliminó')
  })
})
