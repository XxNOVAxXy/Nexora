import { useState } from 'react'
import { AlertTriangle, Loader2, RotateCcw } from 'lucide-react'
import { ejecutarEnvio, savedataApi, type ModoReenvio, type PeticionPublica, type ResultadoEnvio, type VistaReenvio } from './services/savedataApi'
import type { IntentoEnvio } from './services/extraccionesApi'

function textoPeticion(peticion: PeticionPublica): string {
  const headers = Object.entries(peticion.headers).map(([clave, valor]) => `${clave}: ${valor}`).join('\n')
  return `${peticion.metodo} ${peticion.url}\n${headers}${peticion.cuerpo !== null ? `\n\n${peticion.cuerpo}` : ''}`
}

/**
 * «Reenviar» un intento: repite la llamada guardada (mismo método, URL, formato y cuerpo). Si el conector cambió desde
 * entonces, avisa qué cambió y deja elegir entre repetirla tal como fue creada (predeterminado) o regenerarla con la
 * configuración actual.
 */
export function ReenvioIntento({ messageId, partId, intento, deshabilitado = false, onResultado }: {
  messageId: string
  partId: string
  intento: IntentoEnvio
  deshabilitado?: boolean
  onResultado: (resultado: ResultadoEnvio) => void
}) {
  const [vista, setVista] = useState<VistaReenvio | null>(null)
  const [modo, setModo] = useState<ModoReenvio>('tal_cual')
  const [cargando, setCargando] = useState(false)
  const [enviando, setEnviando] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const abrir = async () => {
    setCargando(true)
    setError(null)
    try {
      const valor = await savedataApi.vistaReenvio(messageId, partId, intento.id)
      setVista(valor)
      setModo(valor.llamada ? valor.modo_predeterminado : 'regenerar')
    } catch (motivo) {
      setError(motivo instanceof Error ? motivo.message : 'No se pudo preparar el reenvío.')
    } finally {
      setCargando(false)
    }
  }
  const reenviar = async () => {
    setEnviando(true)
    const resultado = await ejecutarEnvio(() => savedataApi.reenviar(messageId, partId, intento.id, modo))
    setEnviando(false)
    setVista(null)
    onResultado(resultado)
  }

  const nombre = vista?.conector.nombre ?? intento.conector?.nombre ?? 'el servicio'
  const peticion = vista ? (modo === 'tal_cual' ? vista.llamada : vista.regenerada) : null
  const puede = peticion !== null && !enviando

  if (!vista) return <div className="mt-2">
    <button type="button" onClick={() => void abrir()} disabled={deshabilitado || cargando} className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 px-2 py-1 text-[11px] font-semibold text-slate-600 hover:border-coral/40 hover:text-ink disabled:opacity-50">
      {cargando ? <Loader2 size={12} className="animate-spin" /> : <RotateCcw size={12} />}Reenviar
    </button>
    {error && <div role="alert" className="mt-1 text-red-700">{error}</div>}
  </div>

  return <div role="alertdialog" aria-label="Reenviar llamada" className="mt-2 rounded-lg border border-amber-300 bg-amber-50 px-3 py-3 text-xs text-amber-900">
    <div className="font-bold">¿Reenviar esta llamada a {nombre}?</div>
    <div className="mt-1 leading-5">Se repite la llamada guardada: mismo método, URL, formato y cuerpo. Si {nombre} ya la había recibido, puede quedar duplicada.</div>
    {vista.conector_cambio && <div className="mt-2 rounded-md border border-amber-400 bg-white/70 px-2.5 py-2">
      <div className="flex items-center gap-1.5 font-bold"><AlertTriangle size={13} />El conector cambió desde este envío</div>
      <ul className="mt-1 list-disc space-y-0.5 pl-5">{vista.cambios.map((cambio) => <li key={cambio}>{cambio}</li>)}</ul>
    </div>}
    {vista.motivo_tal_cual && <div className="mt-2 text-red-700">{vista.motivo_tal_cual}</div>}
    {(vista.conector_cambio || !vista.llamada) && <fieldset className="mt-2 space-y-1.5">
      <legend className="sr-only">Cómo reenviar</legend>
      <label className="flex items-start gap-2"><input type="radio" name={`modo-${intento.id}`} checked={modo === 'tal_cual'} disabled={!vista.llamada} onChange={() => setModo('tal_cual')} className="mt-0.5" /><span><b>Repetir tal como fue creada</b> (recomendado): la misma llamada de este envío.</span></label>
      <label className="flex items-start gap-2"><input type="radio" name={`modo-${intento.id}`} checked={modo === 'regenerar'} disabled={!vista.regenerada} onChange={() => setModo('regenerar')} className="mt-0.5" /><span><b>Regenerar con la configuración actual</b> del conector: los mismos datos con el método, URL, formato y headers de ahora.{vista.motivo_regenerar && <span className="block text-slate-500">{vista.motivo_regenerar}</span>}</span></label>
    </fieldset>}
    {peticion && <details className="mt-2"><summary className="cursor-pointer font-semibold">Llamada que se enviará</summary><pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-all rounded bg-white p-2 text-[10px] text-slate-700">{textoPeticion(peticion)}</pre></details>}
    <div className="mt-3 flex flex-wrap gap-2">
      <button type="button" onClick={() => void reenviar()} disabled={!puede} className="btn-primary py-1.5 text-xs">{enviando ? <><Loader2 size={13} className="animate-spin" />Reenviando…</> : 'Reenviar'}</button>
      <button type="button" onClick={() => setVista(null)} disabled={enviando} className="btn-soft py-1.5 text-xs">Cancelar</button>
    </div>
  </div>
}
