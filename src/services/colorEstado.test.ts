import { describe, expect, it } from 'vitest'
import { CLASE_TONO, claseEstado, tonoEstado } from './colorEstado'
import { MOTIVO_BANDEJA } from '../BandejaCaptura'
import { etiquetaEnvioAutomatico } from '../HistorialEnvios'

describe('Mapa único estado → color', () => {
  it('gris sin extraer, verde ya extraído o enviado, rojo si no se pudo extraer', () => {
    for (const estado of ['sin_extraer', 'en_cola', 'no_enviado', 'sin_savedata']) expect(tonoEstado(estado)).toBe('gris')
    for (const estado of ['extraido', 'automatico', 'borrador', 'revisado', 'enviado', 'enviado_auto', 'exito']) expect(tonoEstado(estado)).toBe('verde')
    for (const estado of ['error', 'error_auto', 'error_envio', 'error_extraccion', 'ia_no_disponible', 'pdf_protegido', 'pdf_danado', 'pdf_escaneado', 'formato_no_soportado', 'no_existe']) expect(tonoEstado(estado)).toBe('rojo')
  })

  it('intermedios: requiere revisión / incierto en ámbar, en curso / pendiente en azul; lo desconocido en gris', () => {
    expect(tonoEstado('requiere_revision')).toBe('ambar')
    expect(tonoEstado('incierto')).toBe('ambar')
    expect(tonoEstado('pendiente')).toBe('azul')
    expect(tonoEstado('estado_nuevo')).toBe('gris')
  })

  it('Captura manual y Envíos usan el mismo mapa', () => {
    for (const motivo of Object.values(MOTIVO_BANDEJA)) expect(motivo.clase).toBe(CLASE_TONO.rojo)
    expect(etiquetaEnvioAutomatico.enviado?.clase).toBe(claseEstado('enviado'))
    expect(etiquetaEnvioAutomatico.error?.clase).toBe(CLASE_TONO.rojo)
  })
})
