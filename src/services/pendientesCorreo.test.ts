import { describe, expect, it } from 'vitest'
import type { GmailMessage } from './gmailApi'
import type { EstadoAutomatico } from './automaticoApi'
import { aVistos, claveVisto, contarPendientes, esPendiente, estaVisto, firmaCiclo } from './pendientesCorreo'

const correo = (id: string, recibido: string, rfc: string | null = `<${id}@banco>`): GmailMessage => ({
  id, threadId: id, sender: 'Banco', senderEmail: 'b@banco.com', to: '', subject: 'Estado de cuenta', snippet: '', body: '', receivedAt: recibido, unread: true,
  labels: [], attachments: [], rfcMessageId: rfc,
})
const CORTE = '2026-12-01T00:00:00+00:00'

describe('Pendientes: no abierto o «Sin extraer»; los de error no cuentan', () => {
  it('abrir uno extraído lo quita; abrir uno sin extraer no; extraerlo sí', () => {
    expect(esPendiente('revisado', false)).toBe(true)
    expect(esPendiente('revisado', true)).toBe(false)
    expect(esPendiente('automatico', true)).toBe(false)
    expect(esPendiente('sin_extraer', false)).toBe(true)
    expect(esPendiente('sin_extraer', true)).toBe(true)
    expect(esPendiente('borrador', true)).toBe(false)
  })

  it('error al extraer, error al enviar o nada que extraer no cuentan, aunque no se haya abierto', () => {
    expect(esPendiente('error_auto', false)).toBe(false)
    expect(esPendiente('error_envio', false)).toBe(false)
    expect(esPendiente(null, false)).toBe(false)
  })

  it('visto: abierto por su Message-ID (o su id), o recibido hasta el corte', () => {
    const vistos = aVistos({ cuentaId: 'c', corte: CORTE, vistos: ['<abierto@banco>', 'imap1.2.3'] })
    expect(estaVisto(correo('abierto', '2026-12-03T10:00:00Z'), vistos)).toBe(true)
    expect(estaVisto(correo('imap1.2.3', '2026-12-03T10:00:00Z', null), vistos)).toBe(true)
    expect(estaVisto(correo('viejo', '2026-11-30T23:59:00Z'), vistos)).toBe(true)
    expect(estaVisto(correo('nuevo', '2026-12-03T10:00:00Z'), vistos)).toBe(false)
    expect(estaVisto(correo('sin-fecha', ''), vistos)).toBe(false)
    expect(estaVisto(correo('cualquiera', '2026-12-03T10:00:00Z'), null)).toBe(true)
  })

  it('el mismo recorte a 255 caracteres que el backend', () => {
    const largo = `<${'x'.repeat(300)}@banco>`
    expect(claveVisto(correo('a', CORTE, largo))).toHaveLength(255)
    expect(estaVisto(correo('a', '2026-12-03T10:00:00Z', largo), aVistos({ cuentaId: 'c', corte: null, vistos: [largo.slice(0, 255)] }))).toBe(true)
  })

  it('cuenta con el estado de cada correo y lo visto', () => {
    const correos = [correo('a', '2026-12-03T10:00:00Z'), correo('b', '2026-12-03T10:00:00Z'), correo('c', '2026-11-01T10:00:00Z'), correo('d', '2026-11-01T10:00:00Z')]
    const estado = { a: 'revisado', b: 'sin_extraer', c: 'sin_extraer', d: 'revisado' } as const
    const vistos = aVistos({ cuentaId: 'c', corte: CORTE, vistos: [] })
    expect(contarPendientes(correos, (mail) => estado[mail.id as keyof typeof estado], vistos)).toBe(3)
  })

  it('la firma del ciclo cambia al terminar un ciclo o al cambiar lo extraído', () => {
    const base = { ultima_revision: '2026-12-03T10:00:00Z', ultimo_ciclo: null, adjuntos: {} } as unknown as EstadoAutomatico
    const otroCiclo = { ...base, ultimo_ciclo: { fin: '2026-12-03T10:20:00Z' } } as unknown as EstadoAutomatico
    const extrajo = { ...base, adjuntos: { 'a__1': { estado: 'extraido' } } } as unknown as EstadoAutomatico
    expect(firmaCiclo(null)).toBeNull()
    expect(new Set([firmaCiclo(base), firmaCiclo(otroCiclo), firmaCiclo(extrajo)]).size).toBe(3)
  })
})
