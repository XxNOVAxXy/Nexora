import { useEffect, useState } from 'react'
import { Activity, Check, CheckCircle2, CircleAlert, Gem, Loader2, RefreshCw, Search, ShieldCheck, X } from 'lucide-react'
import { avisarEstadoIa } from './AvisoLlaveIa'
import { geminiApi, type GeminiStatus, type ModelosEncontrados, type PruebaConexionIa, type PruebaModelo, type ResumenLlamadasIa } from './services/geminiApi'

/** Proveedores de IA: uno solo activo a la vez (el último que se guarda). */
export const PROVEEDORES_IA = [
  { id: 'gemini', nombre: 'Google Gemini', disponible: true },
  { id: 'anthropic', nombre: 'Claude (Anthropic)', disponible: true },
  { id: 'openai', nombre: 'OpenAI', disponible: true },
] as const
const nombreProveedor = (id: string | undefined) => PROVEEDORES_IA.find((p) => p.id === id)?.nombre ?? id ?? ''

export const MAX_RESPALDOS = 2
/** Una prueba que falla con estos códigos no se puede guardar: la key o el modelo no sirven (no es algo pasajero). */
const BLOQUEAN = new Set(['llave_invalida', 'authentication', 'model_unavailable', 'parametros_no_soportados', 'version_api', 'region_no_soportada', 'sin_llave'])

const mensaje = (error: unknown, otro: string) => (error instanceof Error ? error.message : otro)

type Prueba = PruebaConexionIa | PruebaModelo | 'probando'

/** «Conectado · 640 ms», «Probando…» o el motivo del error. */
function EstadoPrueba({ modelo, prueba }: { modelo: string; prueba: Prueba | undefined }) {
  if (!modelo || prueba === undefined) return null
  if (prueba === 'probando') return <span data-testid={`prueba-${modelo}`} className="flex items-center gap-1 text-[11px] font-semibold text-slate-500"><Loader2 size={12} className="animate-spin" />Probando…</span>
  return prueba.ok
    ? <span data-testid={`prueba-${modelo}`} className="flex items-center gap-1 text-[11px] font-semibold text-emerald-700"><CheckCircle2 size={12} />Conectado · {prueba.latencia_ms} ms</span>
    : <span data-testid={`prueba-${modelo}`} className="flex items-center gap-1 text-[11px] font-semibold text-red-700"><CircleAlert size={12} />{prueba.mensaje}</span>
}

type Props = {
  onNotice: (texto: string) => void
  onError: (texto: string) => void
  /** Avisa a Configuración del estado nuevo (para el punto del menú). */
  onEstado?: (estado: GeminiStatus) => void
}

/**
 * Configuración > Configuración de IA (solo administradores): proveedor, API key (nunca se muestra completa), «Buscar
 * modelos» (la lista real de la API con esa key) y el modelo con hasta 2 de respaldo. El selector de modelo queda
 * bloqueado hasta que la búsqueda funcione; al elegir un modelo se hace una llamada mínima de prueba y se guarda su
 * estado y latencia.
 */
export function SeccionConfiguracionIA({ onNotice, onError, onEstado }: Props) {
  /** Estado del proveedor ACTIVO (aviso de llave, punto del menú). */
  const [estado, setEstado] = useState<GeminiStatus | null>(null)
  /** Configuración guardada del proveedor elegido en el selector (puede no ser el activo). */
  const [config, setConfig] = useState<GeminiStatus | null>(null)
  const [proveedor, setProveedor] = useState<string>('gemini')
  const [apiKey, setApiKey] = useState('')
  const [lista, setLista] = useState<ModelosEncontrados | null>(null)
  const [errorBusqueda, setErrorBusqueda] = useState<string | null>(null)
  const [modelo, setModelo] = useState('')
  const [respaldos, setRespaldos] = useState<string[]>(['', ''])
  const [pruebas, setPruebas] = useState<Record<string, Prueba>>({})
  const [ocupado, setOcupado] = useState<'buscar' | 'guardar' | 'desactivar' | null>(null)

  const aplicar = (valor: GeminiStatus) => {
    setEstado(valor)
    setConfig(valor)
    if (valor.proveedor) setProveedor(valor.proveedor)
    onEstado?.(valor)
    avisarEstadoIa(valor)
  }

  /** Falló la llave GUARDADA: se vuelve a leer el estado para que el aviso permanente «Llave inválida» aparezca ya.
   *  Una llave escrita en el campo que falla nunca pasa por aquí (la guardada no se tocó). */
  const refrescarAvisoLlave = () => {
    geminiApi.status().then((valor) => { setEstado(valor); onEstado?.(valor); avisarEstadoIa(valor) }).catch(() => undefined)
  }

  useEffect(() => {
    geminiApi.status().then(aplicar).catch((error: unknown) => onError(mensaje(error, 'No se pudo leer la configuración de IA.')))
  }, [])

  /** Elegir otro proveedor muestra lo que tiene guardado (key enmascarada, modelo, si ya se verificó). */
  const cambiarProveedor = (id: string) => {
    setProveedor(id)
    olvidarLista()
    setModelo('')
    setRespaldos(['', ''])
    if (id === estado?.proveedor) { setConfig(estado); return }
    setConfig(null)
    geminiApi.status(id).then(setConfig).catch((error: unknown) => onError(mensaje(error, 'No se pudo leer la configuración del proveedor.')))
  }

  /** Cambiar la key o el proveedor invalida la lista: hay que volver a buscar. */
  const olvidarLista = () => {
    setLista(null)
    setErrorBusqueda(null)
    setPruebas({})
  }

  const buscar = async () => {
    if (!apiKey.trim() && !config?.configured) { onError('Escribe una API key para buscar los modelos.'); return }
    setOcupado('buscar')
    olvidarLista()
    try {
      const encontrados = await geminiApi.buscarModelos(apiKey, proveedor)
      setLista(encontrados)
      const existe = (id: string) => encontrados.modelos.some((m) => m.id === id && !m.descartado)
      // Lo guardado queda elegido si sigue disponible; sus pruebas guardadas se muestran (si la key es la guardada).
      const guardados = encontrados.clave === 'guardada' ? (config?.pruebas ?? {}) : {}
      setPruebas(guardados)
      setModelo(config && existe(config.model) ? config.model : '')
      setRespaldos([0, 1].map((i) => { const id = config?.respaldos?.[i] ?? ''; return id && existe(id) ? id : '' }))
    } catch (error) {
      setErrorBusqueda(mensaje(error, 'No se pudo consultar la lista de modelos.'))
      if (!apiKey.trim()) refrescarAvisoLlave()
    } finally { setOcupado(null) }
  }

  /** Llamada mínima de prueba al elegir un modelo; el backend guarda su estado y latencia. */
  const probar = async (id: string) => {
    if (!id) return
    setPruebas((actual) => ({ ...actual, [id]: 'probando' }))
    try {
      const resultado = await geminiApi.probar(apiKey, id, proveedor)
      setPruebas((actual) => ({ ...actual, [id]: resultado }))
      if (!resultado.ok && resultado.codigo === 'llave_invalida' && resultado.clave === 'guardada') refrescarAvisoLlave()
      // Una prueba correcta contra la API real quita «Sin verificar con una llave real».
      if (resultado.ok && config?.verificado === false) geminiApi.status(proveedor).then((nuevo) => setConfig((actual) => (actual && actual.proveedor === nuevo.proveedor ? { ...actual, verificado: nuevo.verificado } : actual))).catch(() => undefined)
    } catch (error) {
      setPruebas((actual) => { const { [id]: _quitado, ...resto } = actual; return resto })
      onError(mensaje(error, 'No se pudo probar el modelo.'))
    }
  }

  const elegirModelo = (id: string) => {
    setModelo(id)
    setRespaldos((actual) => actual.map((r) => (r === id ? '' : r)))
    void probar(id)
  }
  const elegirRespaldo = (indice: number, id: string) => {
    setRespaldos((actual) => actual.map((r, i) => (i === indice ? id : r === id ? '' : r)))
    void probar(id)
  }

  const elegidos = [modelo, ...respaldos].filter(Boolean)
  const probando = elegidos.some((id) => pruebas[id] === 'probando')
  const bloqueado = elegidos.find((id) => { const p = pruebas[id]; return p !== undefined && p !== 'probando' && !p.ok && BLOQUEAN.has(p.codigo ?? '') })
  const puedeGuardar = lista !== null && Boolean(modelo) && !probando && !bloqueado && ocupado === null

  const guardar = async () => {
    if (!puedeGuardar) return
    setOcupado('guardar')
    try {
      aplicar(await geminiApi.save(apiKey, modelo, respaldos.filter(Boolean), proveedor))
      setApiKey('')
      olvidarLista()
      onNotice(`La IA quedó configurada y activada con ${nombreProveedor(proveedor)}.`)
    } catch (error) { onError(mensaje(error, 'No se pudo guardar la configuración de IA.')) } finally { setOcupado(null) }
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

  const disponibles = lista?.modelos ?? []
  const opciones = (excluir: string[]) => disponibles.filter((m) => !excluir.includes(m.id))
  const sinLista = lista === null

  return <div className="space-y-5">
    <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs text-slate-500"><div className="flex items-center gap-2"><ShieldCheck size={16} className="text-emerald-600" /><span>La API key se guarda cifrada en el servidor y nunca se muestra completa ni se almacena en el navegador. El texto de los documentos se envía al proveedor elegido.</span></div></div>
    <section className="panel p-5 sm:p-6" aria-labelledby="titulo-config-ia">
      <div className="mb-5 flex items-start justify-between gap-4">
        <div className="flex gap-3"><div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-violet-50 text-violet-600"><Gem size={19} /></div>
          <div><h3 id="titulo-config-ia" className="font-display text-base font-bold text-ink">Proveedor de IA</h3><p className="mt-1 text-xs text-slate-500">La IA extrae los campos de los documentos y los compara con el mapeo manual.</p></div></div>
        <span data-testid="estado-ia" className={`rounded-full px-3 py-1 text-xs font-semibold ${estado?.estado === 'llave_invalida' ? 'bg-red-50 text-red-700' : estado?.enabled ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'}`}>{estado === null ? 'Consultando…' : estado.estado === 'llave_invalida' ? 'Llave inválida' : estado.enabled ? 'Activa' : 'Desactivada'}</span>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <label><span className="mb-1.5 block text-[11px] font-bold text-slate-500">Proveedor</span>
          <select value={proveedor} onChange={(evento) => cambiarProveedor(evento.target.value)} className="input" aria-label="Proveedor" disabled={ocupado !== null}>{PROVEEDORES_IA.map((p) => <option key={p.id} value={p.id} disabled={!p.disponible}>{p.nombre}</option>)}</select>
          <div className="mt-1 flex min-h-4 flex-wrap items-center gap-2">
            {config?.verificado === false && <span data-testid="sin-verificar" title="Esta integración solo se ha probado con un servidor simulado. Se quita cuando una prueba de conexión con una API key real funciona." className="rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800">Sin verificar con una llave real</span>}
            {estado && estado.proveedor !== proveedor && <span data-testid="proveedor-activo" className="text-[11px] text-slate-500">Activo ahora: {nombreProveedor(estado.proveedor)}. Al guardar, este queda activo en su lugar.</span>}
          </div></label>
        <label><span className="mb-1.5 block text-[11px] font-bold text-slate-500">API key</span>
          <input type="password" value={apiKey} onChange={(evento) => { setApiKey(evento.target.value); olvidarLista() }} className="input" placeholder={config?.maskedKey ?? 'Pega aquí tu API key'} autoComplete="new-password" aria-label="API key" /></label>
      </div>
      {config?.configured && <p className="mt-3 text-xs text-slate-500">Key guardada: <span data-testid="key-guardada">{config.maskedKey}</span> · modelo <span className="font-semibold text-slate-600" data-testid="modelo-guardado">{config.model}</span>
        {config.respaldos?.length ? <> · respaldos {config.respaldos.join(', ')}</> : null}{apiKey.trim() ? ' · se usará la key escrita' : ''}</p>}
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <button type="button" onClick={() => void buscar()} className="btn-soft" disabled={ocupado !== null}>{ocupado === 'buscar' ? <Loader2 size={14} className="animate-spin" /> : <Search size={14} />}Buscar modelos</button>
        {lista && <span className="text-[11px] text-slate-500">{lista.modelos.length} modelos para esta key</span>}
      </div>
      {errorBusqueda && <p role="alert" data-testid="error-busqueda" className="mt-3 flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700"><CircleAlert size={15} />{errorBusqueda}</p>}
      <div className="mt-4 grid gap-4 sm:grid-cols-3">
        <label><span className="mb-1.5 block text-[11px] font-bold text-slate-500">Modelo</span>
          <select value={modelo} onChange={(evento) => elegirModelo(evento.target.value)} className="input" aria-label="Modelo" disabled={sinLista || ocupado !== null}>
            <option value="">{sinLista ? 'Primero «Buscar modelos»' : 'Elige un modelo'}</option>
            {disponibles.map((m) => <option key={m.id} value={m.id} disabled={m.descartado}>{m.descartado ? `${m.id} · no disponible` : m.id}</option>)}
          </select>
          <div className="mt-1 min-h-4"><EstadoPrueba modelo={modelo} prueba={pruebas[modelo]} /></div></label>
        {[0, 1].map((indice) => <label key={indice}><span className="mb-1.5 block text-[11px] font-bold text-slate-500">Respaldo {indice + 1} (opcional)</span>
          <select value={respaldos[indice]} onChange={(evento) => elegirRespaldo(indice, evento.target.value)} className="input" aria-label={`Respaldo ${indice + 1}`} disabled={sinLista || !modelo || ocupado !== null}>
            <option value="">Sin respaldo</option>
            {opciones([modelo, respaldos[1 - indice]]).map((m) => <option key={m.id} value={m.id} disabled={m.descartado}>{m.descartado ? `${m.id} · no disponible` : m.id}</option>)}
          </select>
          <div className="mt-1 min-h-4"><EstadoPrueba modelo={respaldos[indice]} prueba={pruebas[respaldos[indice]]} /></div></label>)}
      </div>
      <p className="mt-1 text-[11px] text-slate-500">Si el modelo no responde (saturado o retirado), se usan los respaldos en orden. Hasta {MAX_RESPALDOS}.</p>
      {bloqueado && <p role="alert" data-testid="bloqueo-guardar" className="mt-3 text-xs font-medium text-red-700">No se puede guardar: {bloqueado} no pasó la prueba. Elige otro modelo o revisa la API key.</p>}
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <button type="button" onClick={() => void guardar()} className="btn-primary" disabled={!puedeGuardar}><Check size={14} />Guardar y activar</button>
        <button type="button" onClick={() => void desactivar()} className="btn-soft" disabled={ocupado !== null || !estado?.configured}><X size={14} />Desactivar</button>
      </div>
    </section>
    <SeccionConfiabilidad />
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

const ERRORES: Record<string, string> = { unavailable: 'saturado', model_unavailable: 'no disponible', retirado: 'retirado', timeout: 'tiempo agotado', quota: 'cuota', llave_invalida: 'llave inválida', authentication: 'llave inválida', sin_red: 'sin red', parametros_no_soportados: 'parámetro rechazado', version_api: 'versión de API' }

/** Confiabilidad por modelo (registro de llamadas de los últimos 7 días): llamadas, éxito, tiempo promedio y errores. */
function SeccionConfiabilidad() {
  const [datos, setDatos] = useState<ResumenLlamadasIa | null>(null)
  const [error, setError] = useState<string | null>(null)
  const cargar = () => { setError(null); geminiApi.llamadas(7).then(setDatos).catch((falla: unknown) => setError(mensaje(falla, 'No se pudo leer el registro de llamadas.'))) }
  useEffect(cargar, [])
  return <section className="panel p-5 sm:p-6" aria-labelledby="titulo-confiabilidad-ia">
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div className="flex gap-3"><div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-slate-50 text-slate-600"><Activity size={19} /></div>
        <div><h3 id="titulo-confiabilidad-ia" className="font-display text-base font-bold text-ink">Confiabilidad por modelo</h3><p className="mt-1 text-xs text-slate-500">Cada intento a la IA en los últimos 7 días (sin contenido de documentos ni llaves).</p></div></div>
      <button type="button" onClick={cargar} className="btn-soft"><RefreshCw size={14} />Actualizar</button>
    </div>
    {error && <p className="mt-3 text-xs text-red-700">{error}</p>}
    {datos && (datos.resumen.length === 0
      ? <p className="mt-4 text-xs text-slate-500">Todavía no hay llamadas registradas.</p>
      : <table className="mt-4 w-full text-left text-xs" aria-label="Confiabilidad por modelo">
        <thead className="text-[11px] text-slate-500"><tr><th className="py-1.5 font-semibold">Modelo</th><th className="font-semibold">Llamadas</th><th className="font-semibold">Éxito</th><th className="font-semibold">Tiempo promedio</th><th className="font-semibold">Errores</th></tr></thead>
        <tbody className="divide-y divide-slate-100">{datos.resumen.map((fila) => <tr key={`${fila.proveedor}-${fila.modelo}`}>
          <td className="py-1.5 font-semibold text-ink">{fila.modelo}{fila.proveedor !== 'gemini' && <span className="ml-1 font-normal text-slate-400">· {nombreProveedor(fila.proveedor)}</span>}</td><td>{fila.llamadas}</td><td>{Math.round(fila.tasa_exito * 100)} %</td>
          <td>{fila.ms_promedio_ok === null ? '—' : `${(fila.ms_promedio_ok / 1000).toFixed(1)} s`}</td>
          <td>{Object.entries(fila.errores).map(([codigo, n]) => `${ERRORES[codigo] ?? codigo} ×${n}`).join(', ') || '—'}</td>
        </tr>)}</tbody>
      </table>)}
  </section>
}
