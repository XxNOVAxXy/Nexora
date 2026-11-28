import { useEffect, useState } from 'react'
import { Check, Clock } from 'lucide-react'
import { automaticoApi, type EstadoAutomatico } from './services/automaticoApi'
import { formatoMexico } from './services/fechas'

export type UnidadIntervalo = 'minutos' | 'horas'
export const MINIMO_MINUTOS = 1
export const MAXIMO_MINUTOS = 24 * 60

/** Minutos guardados → lo que muestra el editor: horas si es un múltiplo exacto de 60, si no minutos. */
export function separarIntervalo(minutos: number): { valor: number; unidad: UnidadIntervalo } {
  return minutos >= 60 && minutos % 60 === 0 ? { valor: minutos / 60, unidad: 'horas' } : { valor: minutos, unidad: 'minutos' }
}

/** "1 minuto", "20 minutos", "1 hora", "2 horas", "1 h 30 min". */
export function textoIntervalo(minutos: number): string {
  if (minutos < 60) return `${minutos} ${minutos === 1 ? 'minuto' : 'minutos'}`
  const horas = Math.floor(minutos / 60)
  const resto = Math.round(minutos % 60)
  if (resto === 0) return `${horas} ${horas === 1 ? 'hora' : 'horas'}`
  return `${horas} h ${resto} min`
}

/** Error de validación del editor, o null si el valor sirve (de 1 minuto a 24 horas). */
export function errorIntervalo(texto: string, unidad: UnidadIntervalo): string | null {
  const valor = Number(texto.replace(',', '.'))
  if (!texto.trim() || !Number.isFinite(valor) || valor <= 0) return 'Escribe un número mayor que cero.'
  const minutos = valor * (unidad === 'horas' ? 60 : 1)
  if (minutos < MINIMO_MINUTOS || minutos > MAXIMO_MINUTOS) return 'El intervalo debe estar entre 1 minuto y 24 horas.'
  return null
}

/** "en 19 min", "en 2 h 5 min", "ahora". */
export function textoFaltante(destino: string, ahora: number = Date.now()): string {
  const minutos = Math.round((new Date(destino).getTime() - ahora) / 60000)
  if (minutos <= 0) return 'ahora'
  return minutos < 60 ? `en ${minutos} min` : `en ${textoIntervalo(minutos)}`
}

const fecha = (valor: string) => formatoMexico({ dateStyle: 'medium', timeStyle: 'short' }).format(new Date(valor))

type Props = {
  estado: EstadoAutomatico | null
  deshabilitado: boolean
  onEstado: (estado: EstadoAutomatico) => void
  onNotice: (texto: string) => void
  onError: (texto: string) => void
}

/** Configuración > Automatización: cada cuánto corre el ciclo (de 1 minuto a 24 horas) y la última y próxima revisión. */
export function EditorIntervalo({ estado, deshabilitado, onEstado, onNotice, onError }: Props) {
  const guardado = estado?.intervalo_minutos ?? 20
  const [valor, setValor] = useState(String(separarIntervalo(guardado).valor))
  const [unidad, setUnidad] = useState<UnidadIntervalo>(separarIntervalo(guardado).unidad)
  const [guardando, setGuardando] = useState(false)
  useEffect(() => {
    const separado = separarIntervalo(guardado)
    setValor(String(separado.valor))
    setUnidad(separado.unidad)
  }, [guardado])
  const error = errorIntervalo(valor, unidad)
  const sinCambios = !error && Number(valor.replace(',', '.')) * (unidad === 'horas' ? 60 : 1) === guardado
  const guardar = async () => {
    if (error) { onError(error); return }
    setGuardando(true)
    try {
      const nuevo = await automaticoApi.configurarIntervalo(Number(valor.replace(',', '.')), unidad)
      onEstado(nuevo)
      onNotice(`La extracción automática revisará cada ${textoIntervalo(nuevo.intervalo_minutos)}; se aplica desde la siguiente revisión, sin reiniciar.`)
    } catch (motivo) { onError(motivo instanceof Error ? motivo.message : 'No se pudo guardar el intervalo.') } finally { setGuardando(false) }
  }
  const ciclo = estado?.ultimo_ciclo
  return <div className="mb-5 rounded-xl border border-slate-200 bg-slate-50/60 p-4" data-testid="editor-intervalo">
    <div className="flex flex-wrap items-end gap-2">
      <label className="flex flex-col"><span className="mb-1.5 flex items-center gap-1 text-[11px] font-bold text-slate-500"><Clock size={12} />Revisar cada</span>
        <input type="number" min={1} step="any" value={valor} onChange={(evento) => setValor(evento.target.value)} className="input w-24" aria-label="Valor del intervalo" aria-invalid={Boolean(error)} /></label>
      <select value={unidad} onChange={(evento) => setUnidad(evento.target.value as UnidadIntervalo)} className="input w-32" aria-label="Unidad del intervalo">
        <option value="minutos">minutos</option><option value="horas">horas</option>
      </select>
      <button type="button" className="btn-primary" onClick={() => void guardar()} disabled={deshabilitado || guardando || Boolean(error) || sinCambios}><Check size={14} />Guardar</button>
    </div>
    <p className={`mt-1.5 text-[11px] ${error ? 'text-red-700' : 'text-slate-500'}`}>{error ?? 'De 1 minuto a 24 horas; se aplica desde la siguiente revisión, sin reiniciar el servidor.'}</p>
    <dl className="mt-3 grid gap-2 text-xs sm:grid-cols-2">
      <div><dt className="font-semibold text-slate-500">Última revisión</dt><dd data-testid="ultima-revision" className="text-ink">{estado?.ultima_revision ? `${fecha(estado.ultima_revision)}${ciclo?.resultado ? ` · ${ciclo.resultado}` : ''}${typeof ciclo?.extraidos === 'number' ? ` · ${ciclo.extraidos} extraídos` : ''}` : 'Todavía no ha revisado'}</dd></div>
      <div><dt className="font-semibold text-slate-500">Próxima revisión</dt><dd data-testid="proxima-revision" className="text-ink">{estado?.proxima_revision ? `${fecha(estado.proxima_revision)} (${textoFaltante(estado.proxima_revision)})` : estado?.activo ? 'Calculando…' : 'En pausa: no hay revisiones programadas'}</dd></div>
    </dl>
  </div>
}
