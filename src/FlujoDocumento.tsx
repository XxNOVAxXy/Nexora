import { Fragment, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ArrowLeft, Bot, CheckCircle2, CircleAlert, CircleDashed, Copy, ExternalLink, FileText, GitCompare, ListChecks, Loader2, Send, Package } from 'lucide-react'
import { ESTADO_COMPARACION } from './services/compararResultados'
import { flujoApi, type FlujoDocumento } from './services/flujoApi'
import { formatoMexico } from './services/fechas'

const fecha = (valor: string | null | undefined) => (valor ? formatoMexico({ dateStyle: 'medium', timeStyle: 'short' }).format(new Date(valor)) : '—')

type Tono = 'ok' | 'aviso' | 'na'
const ICONO_TONO: Record<Tono, React.ReactNode> = {
  ok: <CheckCircle2 size={15} className="text-emerald-600" />,
  aviso: <CircleAlert size={15} className="text-amber-600" />,
  na: <CircleDashed size={15} className="text-slate-400" />,
}

/** Tono de cada paso para la barra superior (verde: hecho; ámbar: requiere atención; gris: no aplica o pendiente). */
export function tonosDelFlujo(pasos: FlujoDocumento['pasos']): Record<keyof FlujoDocumento['pasos'], Tono> {
  const { mapeo, ia, comparacion, objeto, envio } = pasos
  return {
    documento: 'ok',
    mapeo: !mapeo.disponible ? 'na' : mapeo.faltantes.length > 0 ? 'aviso' : 'ok',
    ia: ia.disponible ? 'ok' : 'na',
    comparacion: !comparacion.disponible ? 'na' : comparacion.diferencias.length > 0 ? 'aviso' : 'ok',
    objeto: !objeto.disponible ? 'na' : objeto.fuente === 'envio' ? 'ok' : 'na',
    envio: envio.estado === 'enviado' ? 'ok'
      : ['error', 'incierto', 'pendiente'].includes(envio.estado) || ['requiere_revision', 'error', 'incierto'].includes(envio.automatico?.estado ?? '') ? 'aviso' : 'na',
  }
}

const PASOS: { id: keyof FlujoDocumento['pasos']; numero: number; titulo: string; icono: React.ReactNode }[] = [
  { id: 'documento', numero: 1, titulo: 'Documento', icono: <FileText size={16} /> },
  { id: 'mapeo', numero: 2, titulo: 'Campos mapeados', icono: <ListChecks size={16} /> },
  { id: 'ia', numero: 3, titulo: 'Lo que extrajo la IA', icono: <Bot size={16} /> },
  { id: 'comparacion', numero: 4, titulo: 'Comparación', icono: <GitCompare size={16} /> },
  { id: 'objeto', numero: 5, titulo: 'Objeto enviado', icono: <Package size={16} /> },
  { id: 'envio', numero: 6, titulo: 'Estado del envío', icono: <Send size={16} /> },
]

function Tarjeta({ id, tono, children, subtitulo }: { id: keyof FlujoDocumento['pasos']; tono: Tono; children: React.ReactNode; subtitulo?: string | null }) {
  const paso = PASOS.find((p) => p.id === id)!
  return <section className="panel p-4 sm:p-5" aria-labelledby={`paso-${id}`} data-testid={`paso-${id}`}>
    <div className="mb-3 flex items-start justify-between gap-3">
      <h3 id={`paso-${id}`} className="flex items-center gap-2 font-display text-sm font-bold text-ink"><span className="flex h-6 w-6 items-center justify-center rounded-full bg-slate-100 text-[11px] text-slate-600">{paso.numero}</span>{paso.titulo}</h3>
      {ICONO_TONO[tono]}
    </div>
    {subtitulo && <p className="-mt-2 mb-3 text-[11px] text-slate-500">{subtitulo}</p>}
    {children}
  </section>
}

const NoAplica = ({ texto }: { texto: string }) => <p className="rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-500">{texto}</p>

/** Vista de flujo de un documento: lo que pasó con él, paso a paso, para documentos manuales y automáticos. */
export function FlujoDocumentoPage() {
  const { messageId = '', partId = '' } = useParams()
  const [flujo, setFlujo] = useState<FlujoDocumento | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [verJson, setVerJson] = useState(false)
  const [copiado, setCopiado] = useState(false)

  useEffect(() => {
    let vivo = true
    setFlujo(null)
    setError(null)
    flujoApi.obtener(messageId, partId).then((valor) => { if (vivo) setFlujo(valor) }).catch((motivo: unknown) => { if (vivo) setError(motivo instanceof Error ? motivo.message : 'No se pudo cargar el flujo del documento.') })
    return () => { vivo = false }
  }, [messageId, partId])

  if (error) return <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>
  if (!flujo) return <div className="panel flex items-center justify-center gap-2 p-10 text-sm text-slate-400"><Loader2 size={16} className="animate-spin" />Cargando el flujo del documento…</div>

  const { documento, mapeo, ia, comparacion, objeto, envio } = flujo.pasos
  const tonos = tonosDelFlujo(flujo.pasos)
  const copiar = async () => {
    if (!objeto.disponible) return
    try { await navigator.clipboard.writeText(JSON.stringify(objeto.interno, null, 2)); setCopiado(true) } catch { setCopiado(false) }
  }

  return <div className="space-y-5">
    <div>
      <Link to="/envios" className="mb-2 inline-flex items-center gap-1 text-xs font-semibold text-slate-500 hover:text-coral"><ArrowLeft size={13} />Envíos</Link>
      <h2 className="font-display text-xl font-bold tracking-tight text-ink">Flujo del documento</h2>
      <p data-testid="encabezado-flujo" className="mt-1 text-sm text-slate-500">{documento.nombre || 'Documento'}{mapeo.disponible && mapeo.tipo.nombre ? ` · ${mapeo.tipo.nombre}` : ''} · {documento.origen === 'automatico' ? 'procesado por el ciclo automático' : 'procesado a mano'}</p>
    </div>

    <ol aria-label="Pasos del flujo" className="flex flex-wrap items-center gap-x-2 gap-y-2 text-xs">
      {PASOS.map((paso, indice) => <li key={paso.id} className="flex items-center gap-2">
        <a href={`#paso-${paso.id}`} data-tono={tonos[paso.id]} className="flex items-center gap-1.5 rounded-full border border-slate-200 bg-white px-2.5 py-1 font-semibold text-slate-600 hover:border-coral/40">{ICONO_TONO[tonos[paso.id]]}{paso.numero} {paso.titulo}</a>
        {indice < PASOS.length - 1 && <span aria-hidden className="text-slate-300">→</span>}
      </li>)}
    </ol>

    <div className="grid gap-5 xl:grid-cols-2">
      <Tarjeta id="documento" tono={tonos.documento}>
        <dl className="grid grid-cols-[auto,1fr] gap-x-3 gap-y-1 text-xs">
          <dt className="text-slate-500">Archivo</dt><dd className="break-all text-ink">{documento.nombre || '—'}{documento.mime ? ` (${documento.mime})` : ''}</dd>
          <dt className="text-slate-500">Recibido</dt><dd className="text-ink">{fecha(documento.recibido_en)}</dd>
          <dt className="text-slate-500">De</dt><dd className="break-all text-ink">{documento.remitente || '—'}</dd>
          {documento.asunto && <><dt className="text-slate-500">Asunto</dt><dd className="text-ink">{documento.asunto}</dd></>}
          <dt className="text-slate-500">Procesado</dt><dd className="text-ink">{documento.origen === 'automatico' ? 'Ciclo automático' : 'A mano (Extracción)'}</dd>
        </dl>
        {documento.original_disponible && <a href={flujoApi.urlOriginal(flujo.message_id, flujo.part_id)} target="_blank" rel="noreferrer" className="btn-soft mt-3 inline-flex"><ExternalLink size={14} />Ver el documento original</a>}
      </Tarjeta>

      <Tarjeta id="mapeo" tono={tonos.mapeo} subtitulo={mapeo.disponible ? `${mapeo.modo === 'ia' ? 'Modo IA' : 'Modo manual (reglas)'}${mapeo.version_campos ? ` · v${mapeo.version_campos}` : ''}${mapeo.total_campos ? ` · ${mapeo.encontrados ?? 0} de ${mapeo.total_campos} campos encontrados` : ''}` : null}>
        {!mapeo.disponible ? <NoAplica texto={mapeo.motivo} /> : <>
          <table className="w-full text-xs"><tbody>{mapeo.campos.map((campo) => <tr key={campo.nombre} className="border-b border-slate-100 last:border-0">
            <th scope="row" className="py-1 pr-3 text-left font-medium text-slate-500">{campo.nombre}</th>
            <td className="py-1 text-ink">{campo.alcance === 'documento' ? (campo.valor || <span className="text-slate-400">vacío</span>) : <span className="text-slate-500">por fila · {campo.filas_con_valor ?? 0} con valor</span>}</td>
          </tr>)}</tbody></table>
          {mapeo.faltantes.length > 0 && <p className="mt-2 text-[11px] text-amber-800">Faltan campos obligatorios: {mapeo.faltantes.join(', ')}</p>}
        </>}
      </Tarjeta>

      <Tarjeta id="ia" tono={tonos.ia} subtitulo={ia.disponible ? `${ia.modelo ?? 'IA'} · ${fecha(ia.fecha)}${ia.encontrados !== null ? ` · ${ia.encontrados} encontrados` : ''}` : null}>
        {!ia.disponible ? <NoAplica texto={ia.motivo} /> : <>
          {ia.nota && <p className="mb-2 text-[11px] text-slate-500">{ia.nota}</p>}
          <table className="w-full text-xs"><tbody>{ia.valores.map((valor) => <tr key={valor.nombre} className="border-b border-slate-100 last:border-0"><th scope="row" className="py-1 pr-3 text-left font-medium text-slate-500">{valor.nombre}</th><td className="py-1 text-ink">{valor.valor || <span className="text-slate-400">no lo encontró</span>}</td></tr>)}</tbody></table>
          {ia.sugerencias.length > 0 && <p className="mt-2 text-[11px] text-slate-500">Además sugirió (no mapeados, no cuentan como diferencia): {ia.sugerencias.map((s) => s.ejemplo ? `${s.nombre}: ${s.ejemplo}` : s.nombre).join(' · ')}</p>}
        </>}
      </Tarjeta>

      <Tarjeta id="comparacion" tono={tonos.comparacion} subtitulo={comparacion.disponible ? `${comparacion.filas.length} campos: ${comparacion.resumen.coincide ?? 0} coinciden, ${comparacion.diferencias.length} con diferencia · ${comparacion.origen === 'manual' ? 'a mano' : 'automática'}` : null}>
        {!comparacion.disponible ? <NoAplica texto={comparacion.motivo} /> : <>
          <table className="w-full text-xs">
            <thead><tr className="text-left text-[10px] uppercase tracking-wide text-slate-400"><th className="pb-1">Campo</th><th className="pb-1">Manual</th><th className="pb-1">IA</th><th className="pb-1">Estado</th></tr></thead>
            <tbody>{comparacion.filas.map((fila) => <tr key={fila.campo} data-estado={fila.estado} className={`border-t border-slate-100 ${fila.cuenta ? 'bg-rose-50/40' : ''}`}>
              <th scope="row" className="py-1 pr-2 text-left font-medium text-slate-600">{fila.campo}</th><td className="py-1 pr-2 text-ink">{fila.manual || '—'}</td><td className="py-1 pr-2 text-ink">{fila.ia || '—'}</td>
              <td className="py-1"><span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${ESTADO_COMPARACION[fila.estado].clase}`}>{fila.estado === 'coincide' ? '✓ ' : fila.cuenta ? '≠ ' : ''}{ESTADO_COMPARACION[fila.estado].texto}</span></td>
            </tr>)}</tbody>
          </table>
          {comparacion.texto_decision && <p data-testid="decision" className={`mt-3 rounded-lg px-3 py-2 text-xs font-medium ${comparacion.decision === 'detener' ? 'bg-amber-50 text-amber-800' : 'bg-slate-50 text-slate-700'}`}>Decisión: {comparacion.texto_decision}</p>}
        </>}
      </Tarjeta>

      <Tarjeta id="objeto" tono={tonos.objeto} subtitulo={objeto.disponible ? (objeto.fuente === 'envio' ? `Enviado ${fecha(objeto.fecha)}${objeto.conector ? ` a ${objeto.conector}` : ''}${objeto.version_cuerpo ? ` (estructura v${objeto.version_cuerpo})` : ''}` : objeto.nota ?? null) : null}>
        {!objeto.disponible ? <NoAplica texto={objeto.motivo} /> : <>
          {objeto.interno && <dl className="grid grid-cols-[auto,1fr] gap-x-3 gap-y-1 text-xs">{['Id', 'Tipo', 'Aseguradora', 'Archivo'].filter((clave) => clave in (objeto.interno ?? {})).map((clave) => <Fragment key={clave}><dt className="text-slate-500">{clave}</dt><dd className="break-all text-ink">{String(objeto.interno?.[clave] ?? '—')}</dd></Fragment>)}</dl>}
          {objeto.fuente === 'vista_previa' && objeto.motivos && objeto.motivos.length > 0 && <p className="mt-2 text-[11px] text-amber-800">{objeto.motivos.join(' ')}</p>}
          <div className="mt-3 flex gap-2">
            <button type="button" className="btn-soft" onClick={() => setVerJson((valor) => !valor)}>{verJson ? 'Ocultar JSON' : 'Ver JSON'}</button>
            <button type="button" className="btn-soft" onClick={() => void copiar()}><Copy size={14} />{copiado ? 'Copiado' : 'Copiar'}</button>
          </div>
          {verJson && <pre data-testid="json-objeto" className="mt-3 max-h-80 overflow-auto rounded-lg bg-slate-900 p-3 text-[11px] leading-5 text-slate-100">{JSON.stringify(objeto.interno, null, 2)}</pre>}
        </>}
      </Tarjeta>

      <Tarjeta id="envio" tono={tonos.envio} subtitulo={envio.fecha ? fecha(envio.fecha) : null}>
        <p data-testid="estado-envio" className="text-sm font-semibold text-ink">{envio.etiqueta}</p>
        {envio.motivo && <p className="mt-1 text-xs text-slate-500">{envio.motivo}</p>}
        {envio.automatico && envio.automatico.motivos.length > 0 && <p className="mt-2 text-xs text-amber-800">Envío automático: {envio.automatico.motivos.join(' · ')}</p>}
        {envio.intentos.length > 0 ? <ul className="mt-3 space-y-1.5 text-xs">{envio.intentos.map((intento, indice) => <li key={intento.id} className="rounded-lg border border-slate-100 px-3 py-2">
          <span className="font-semibold text-slate-700">Intento {indice + 1}</span> · {fecha(intento.fecha)} · <span className={intento.resultado === 'exito' ? 'text-emerald-700' : 'text-red-700'}>{intento.resultado === 'exito' ? 'éxito' : intento.resultado}</span>{intento.origen === 'automatico' ? ' · automático' : ''}{intento.conector ? ` · ${intento.conector}` : ''}
          {(intento.error || intento.respuesta) && <div className="mt-0.5 break-all text-slate-500">{intento.error ?? intento.respuesta}</div>}
        </li>)}</ul> : <p className="mt-2 text-xs text-slate-500">Sin intentos de envío.</p>}
      </Tarjeta>
    </div>
  </div>
}
