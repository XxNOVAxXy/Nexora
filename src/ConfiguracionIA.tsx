import { useEffect, useState } from 'react'
import { Check, CheckCircle2, CircleAlert, Gem, ListChecks, Loader2, PlugZap, ShieldCheck, X } from 'lucide-react'
import { geminiApi, type GeminiStatus, type ModelosIa, type PruebaConexionIa } from './services/geminiApi'

/** Proveedores de IA. Solo Gemini está implementado; la lista deja la pantalla lista para agregar otros. */
export const PROVEEDORES_IA = [
  { id: 'gemini', nombre: 'Gemini (Google)', disponible: true },
  { id: 'otros', nombre: 'Otros proveedores (próximamente)', disponible: false },
] as const

export const MODELOS_GEMINI = [
  { id: 'gemini-3.5-flash-lite', nombre: 'Gemini 3.5 Flash Lite' },
  { id: 'gemini-3.1-flash-lite', nombre: 'Gemini 3.1 Flash Lite · respaldo' },
  { id: 'gemini-3.8-flash', nombre: 'Gemini 3.8 Flash · documentos complejos' },
]

/** Opciones del selector: las de siempre, el modelo actual y, tras «Consultar modelos», los que la API ofrece de verdad. */
function opcionesModelo(actual: string, modelos: ModelosIa | null) {
  const lista: { id: string; nombre: string }[] = [...MODELOS_GEMINI]
  for (const m of [{ id: actual, nombre: actual }, ...(modelos?.disponibles ?? []).filter((d) => d.id.startsWith('gemini'))]) {
    if (!lista.some((otro) => otro.id === m.id)) lista.push(m)
  }
  const noExisten = new Set((modelos?.modelos ?? []).filter((m) => !m.existe).map((m) => m.id))
  return lista.map((m) => (noExisten.has(m.id) ? { ...m, nombre: `${m.nombre} (no existe)` } : m))
}

const mensaje = (error: unknown, otro: string) => (error instanceof Error ? error.message : otro)

type Props = {
  onNotice: (texto: string) => void
  onError: (texto: string) => void
  /** Avisa a Configuración del estado nuevo (para el punto del menú). */
  onEstado?: (estado: GeminiStatus) => void
}

/**
 * Configuración > Configuración de IA (solo administradores): proveedor, API key (nunca se muestra completa), modelo y
 * «Probar conexión» con la key escrita o la guardada.
 */
export function SeccionConfiguracionIA({ onNotice, onError, onEstado }: Props) {
  const [estado, setEstado] = useState<GeminiStatus | null>(null)
  const [apiKey, setApiKey] = useState('')
  const [modelo, setModelo] = useState(MODELOS_GEMINI[0].id)
  const [prueba, setPrueba] = useState<PruebaConexionIa | null>(null)
  const [ocupado, setOcupado] = useState<'probar' | 'guardar' | 'desactivar' | 'modelos' | null>(null)
  const [modelos, setModelos] = useState<ModelosIa | null>(null)

  const aplicar = (valor: GeminiStatus) => {
    setEstado(valor)
    onEstado?.(valor)
  }

  useEffect(() => {
    geminiApi.status().then((valor) => { aplicar(valor); setModelo(valor.model) }).catch((error: unknown) => onError(mensaje(error, 'No se pudo leer la configuración de IA.')))
  }, [])

  const probar = async () => {
    if (!apiKey.trim() && !estado?.configured) { onError('Escribe una API key para probar la conexión.'); return }
    setOcupado('probar')
    setPrueba(null)
    try { setPrueba(await geminiApi.probar(apiKey, modelo)) } catch (error) { onError(mensaje(error, 'No se pudo probar la conexión.')) } finally { setOcupado(null) }
  }
  const guardar = async () => {
    if (!apiKey.trim() && !estado?.configured) { onError('Escribe una API key de Gemini para activar la integración.'); return }
    setOcupado('guardar')
    try { aplicar(await geminiApi.save(apiKey, modelo)); setApiKey(''); onNotice('La IA quedó configurada y activada.') } catch (error) { onError(mensaje(error, 'No se pudo guardar la configuración de IA.')) } finally { setOcupado(null) }
  }
  /** «Consultar modelos»: la lista real de la API; marca los que no existen (y ya no se intentan en cada documento). */
  const consultarModelos = async () => {
    setOcupado('modelos')
    try { setModelos(await geminiApi.modelos()) } catch (error) { onError(mensaje(error, 'No se pudo consultar la lista de modelos.')) } finally { setOcupado(null) }
  }
  const alternarComparar = async () => {
    if (!estado) return
    const activo = estado.compararAuto === false
    try {
      aplicar(await geminiApi.compararAuto(activo))
      onNotice(activo ? 'La comparación automática con IA quedó encendida.' : 'La comparación automática con IA quedó apagada: el ciclo usará solo las reglas.')
    } catch (error) { onError(mensaje(error, 'No se pudo cambiar la comparación automática.')) }
  }
  const desactivar = async () => {
    setOcupado('desactivar')
    try { aplicar(await geminiApi.disable()); onNotice('La IA quedó desactivada.') } catch (error) { onError(mensaje(error, 'No se pudo desactivar la IA.')) } finally { setOcupado(null) }
  }

  return <div className="space-y-5">
    <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs text-slate-500"><div className="flex items-center gap-2"><ShieldCheck size={16} className="text-emerald-600" /><span>La API key se guarda en el servidor y nunca se muestra completa ni se almacena en el navegador.</span></div></div>
    <section className="panel p-5 sm:p-6" aria-labelledby="titulo-config-ia">
      <div className="mb-5 flex items-start justify-between gap-4">
        <div className="flex gap-3"><div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-violet-50 text-violet-600"><Gem size={19} /></div>
          <div><h3 id="titulo-config-ia" className="font-display text-base font-bold text-ink">Proveedor de IA</h3><p className="mt-1 text-xs text-slate-500">La IA extrae los campos de los documentos y los compara con el mapeo manual.</p></div></div>
        <span data-testid="estado-ia" className={`rounded-full px-3 py-1 text-xs font-semibold ${estado?.enabled ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'}`}>{estado === null ? 'Consultando…' : estado.enabled ? 'Activa' : 'Desactivada'}</span>
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        <label><span className="mb-1.5 block text-[11px] font-bold text-slate-500">Proveedor</span>
          <select value="gemini" onChange={() => undefined} className="input" aria-label="Proveedor">{PROVEEDORES_IA.map((p) => <option key={p.id} value={p.id} disabled={!p.disponible}>{p.nombre}</option>)}</select></label>
        <label><span className="mb-1.5 block text-[11px] font-bold text-slate-500">API key</span>
          <input type="password" value={apiKey} onChange={(evento) => { setApiKey(evento.target.value); setPrueba(null) }} className="input" placeholder={estado?.maskedKey ?? 'Pega aquí tu API key'} autoComplete="new-password" aria-label="API key" /></label>
        <label><span className="mb-1.5 block text-[11px] font-bold text-slate-500">Modelo</span>
          <select value={modelo} onChange={(evento) => { setModelo(evento.target.value); setPrueba(null) }} className="input" aria-label="Modelo">
            {opcionesModelo(modelo, modelos).map((m) => <option key={m.id} value={m.id}>{m.nombre}</option>)}
          </select></label>
      </div>
      {estado?.configured && <p className="mt-3 text-xs text-slate-500">Key guardada: <span data-testid="key-guardada">{estado.maskedKey}</span>{apiKey.trim() ? ' · se probará la key escrita' : ''}</p>}
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <button type="button" onClick={() => void probar()} className="btn-soft" disabled={ocupado !== null}>{ocupado === 'probar' ? <Loader2 size={14} className="animate-spin" /> : <PlugZap size={14} />}Probar conexión</button>
        <button type="button" onClick={() => void guardar()} className="btn-primary" disabled={ocupado !== null}><Check size={14} />Guardar y activar</button>
        <button type="button" onClick={() => void desactivar()} className="btn-soft" disabled={ocupado !== null || !estado?.configured}><X size={14} />Desactivar</button>
      </div>
      {prueba && <p role="status" data-testid="resultado-prueba" className={`mt-3 flex items-center gap-2 rounded-lg border px-3 py-2 text-xs font-medium ${prueba.ok ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : 'border-red-200 bg-red-50 text-red-700'}`}>
        {prueba.ok ? <CheckCircle2 size={15} /> : <CircleAlert size={15} />}
        {prueba.ok ? `Conectado · ${prueba.modelo} · ${prueba.latencia_ms} ms (key ${prueba.clave})` : `Sin conexión: ${prueba.mensaje}`}
      </p>}
    </section>
    <section className="panel p-5 sm:p-6" aria-labelledby="titulo-modelos-ia">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div><h3 id="titulo-modelos-ia" className="font-display text-base font-bold text-ink">Modelos disponibles</h3>
          <p className="mt-1 text-xs text-slate-500">Consulta a la API qué modelos puede usar la key guardada. Un modelo que no existe ya no se intenta en cada documento.</p></div>
        <button type="button" onClick={() => void consultarModelos()} className="btn-soft" disabled={ocupado !== null || !estado?.configured}>{ocupado === 'modelos' ? <Loader2 size={14} className="animate-spin" /> : <ListChecks size={14} />}Consultar modelos</button>
      </div>
      {modelos && <div className="mt-4 space-y-3">
        <ul aria-label="Modelo configurado y alternativas" className="divide-y divide-slate-100 rounded-xl border border-slate-200">
          {modelos.modelos.map((m) => <li key={m.id} className="flex items-center justify-between gap-3 px-3.5 py-2 text-xs">
            <span><span className="font-semibold text-ink">{m.id}</span> <span className="text-slate-400">· {m.rol === 'configurado' ? 'configurado' : 'alternativa'}</span></span>
            {m.existe
              ? <span data-testid={`modelo-${m.id}`} className="flex items-center gap-1 font-semibold text-emerald-700"><CheckCircle2 size={14} />Disponible</span>
              : <span data-testid={`modelo-${m.id}`} className="flex items-center gap-1 font-semibold text-red-700"><CircleAlert size={14} />No existe · no se intentará</span>}
          </li>)}
        </ul>
        <p className="text-[11px] text-slate-500">Espera máxima por intento: {modelos.timeout_segundos} s (GEMINI_TIMEOUT_SEGUNDOS en el .env).</p>
        <details className="text-xs text-slate-600"><summary className="cursor-pointer font-semibold">{modelos.disponibles.length} modelos disponibles para esta key</summary>
          <ul aria-label="Modelos disponibles para la key" className="mt-2 flex flex-wrap gap-1.5">{modelos.disponibles.map((m) => <li key={m.id} className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px]" title={m.nombre}>{m.id}</li>)}</ul>
        </details>
      </div>}
    </section>
    <section className="panel p-5 sm:p-6" aria-labelledby="titulo-comparar-auto">
      <div className="flex items-start justify-between gap-4">
        <div><h3 id="titulo-comparar-auto" className="font-display text-base font-bold text-ink">Comparar automáticamente con IA</h3>
          <p className="mt-1 text-xs text-slate-500">En los tipos con mapeo manual, el ciclo automático compara lo que extrajeron las reglas con lo que extrae la IA y guarda la comparación. Qué hacer si difieren se elige en cada tipo de documento (Tipos de documento › «Si hay diferencias con la IA»).</p>
          {estado && !estado.enabled && <p className="mt-2 text-[11px] text-amber-800">La IA está desactivada: no se comparará hasta activarla.</p>}</div>
        <button type="button" role="switch" aria-checked={estado?.compararAuto !== false} aria-label="Comparar automáticamente con IA" onClick={() => void alternarComparar()} disabled={!estado} className="flex shrink-0 items-center gap-2 text-xs font-semibold text-slate-500">
          <span className={`relative h-5 w-9 rounded-full transition ${estado?.compararAuto !== false ? 'bg-emerald-500' : 'bg-slate-200'}`}><span className={`absolute top-1 h-3 w-3 rounded-full bg-white shadow transition ${estado?.compararAuto !== false ? 'left-5' : 'left-1'}`} /></span>
          {estado?.compararAuto !== false ? 'Encendido' : 'Apagado'}
        </button>
      </div>
    </section>
  </div>
}
