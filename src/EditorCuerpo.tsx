import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { AlertTriangle, ArrowDown, ArrowUp, Braces, Check, ClipboardPaste, Eye, List, ListPlus, Loader2, Plug, Plus, RefreshCw, Trash2, Type, X } from 'lucide-react'
import { conectoresApi, type Conector } from './services/conectoresApi'
import { cuerposApi, type CuerpoTipo, type VistaPreviaReal } from './services/cuerposApi'
import {
  agregarCamposNuevos,
  agregarNodo,
  aXml,
  cambiarNodo,
  conMarcadores,
  desdeJsonEjemplo,
  ESTRUCTURA_VACIA,
  moverNodo,
  nuevoNodo,
  quitarNodo,
  revisar,
  type CampoDisponible,
  type DatoSistema,
  type Estructura,
  type Nodo,
  type OpcionSistema,
  type Origen,
  type Problema,
  type TipoNodo,
  type TipoValorFijo,
} from './services/cuerpoEstructura'

const mensaje = (error: unknown, defecto: string) => (error instanceof Error ? error.message : defecto)
type TipoBasico = { id: string; nombre: string; codigo: string }

const ICONO: Record<TipoNodo, ReactNode> = { valor: <Type size={12} />, objeto: <Braces size={12} />, lista: <List size={12} /> }
const ETIQUETA_TIPO: Record<TipoNodo, string> = { valor: 'Propiedad', objeto: 'Objeto', lista: 'Lista' }

type Contexto = {
  campos: CampoDisponible[]
  sistema: OpcionSistema[]
  seccion: string | null
  problemas: Map<string, Problema[]>
  cambiar: (id: string, cambio: Partial<Nodo>) => void
  agregar: (padreId: string | null, tipo: TipoNodo) => void
  quitar: (id: string) => void
  mover: (id: string, direccion: -1 | 1) => void
}

function BotonesAgregar({ padreId, ctx, soloElemento = false, deshabilitado = false, etiqueta }: { padreId: string | null; ctx: Contexto; soloElemento?: boolean; deshabilitado?: boolean; etiqueta: string }) {
  const tipos: TipoNodo[] = soloElemento ? ['valor', 'objeto'] : ['valor', 'objeto', 'lista']
  return <div className="flex flex-wrap gap-1.5" role="group" aria-label={etiqueta}>
    {tipos.map((tipo) => <button key={tipo} type="button" disabled={deshabilitado} onClick={() => ctx.agregar(padreId, tipo)} className="btn-soft px-2 py-1 text-[11px]"><Plus size={11} />{soloElemento ? (tipo === 'valor' ? 'Elemento valor' : 'Elemento objeto') : ETIQUETA_TIPO[tipo]}</button>)}
  </div>
}

function EditorOrigen({ nodo, etiqueta, ctx }: { nodo: Nodo; etiqueta: string; ctx: Contexto }) {
  const origen: Origen = nodo.origen ?? { tipo: 'ninguno' }
  const grupos = [...new Set(ctx.campos.map((campo) => campo.grupo))]
  const cambiar = (nuevo: Origen) => ctx.cambiar(nodo.id, { origen: nuevo })
  return <div className="flex flex-wrap items-center gap-1.5">
    <select aria-label={`Origen de ${etiqueta}`} value={origen.tipo} className="rounded-md border border-slate-200 bg-white px-1.5 py-1 text-[11px]"
      onChange={(evento) => {
        const tipo = evento.target.value as Origen['tipo']
        cambiar(tipo === 'campo' ? { tipo, campo: ctx.campos[0]?.id ?? '' } : tipo === 'fijo' ? { tipo, valor: '', tipo_valor: 'texto' } : tipo === 'sistema' ? { tipo, dato: ctx.sistema[0]?.id ?? 'fecha_envio' } : { tipo: 'ninguno' })
      }}>
      <option value="ninguno">Sin asignar</option>
      <option value="campo" disabled={!ctx.campos.length}>Campo del documento</option>
      <option value="fijo">Valor fijo</option>
      <option value="sistema">Dato del sistema</option>
    </select>
    {origen.tipo === 'campo' && <select aria-label={`Campo de ${etiqueta}`} value={origen.campo} onChange={(evento) => cambiar({ tipo: 'campo', campo: evento.target.value })} className="max-w-[220px] rounded-md border border-slate-200 bg-white px-1.5 py-1 text-[11px]">
      {!ctx.campos.some((campo) => campo.id === origen.campo) && <option value={origen.campo}>(campo que ya no existe)</option>}
      {grupos.map((grupo) => <optgroup key={grupo} label={grupo}>{ctx.campos.filter((campo) => campo.grupo === grupo).map((campo) => <option key={campo.id} value={campo.id}>{campo.nombre}</option>)}</optgroup>)}
    </select>}
    {origen.tipo === 'fijo' && <>
      <select aria-label={`Tipo de valor de ${etiqueta}`} value={origen.tipo_valor} onChange={(evento) => { const tipo_valor = evento.target.value as TipoValorFijo; cambiar({ ...origen, tipo_valor, valor: tipo_valor === 'booleano' ? 'true' : tipo_valor === 'nulo' ? '' : origen.valor }) }} className="rounded-md border border-slate-200 bg-white px-1.5 py-1 text-[11px]">
        <option value="texto">Texto</option><option value="numero">Número</option><option value="booleano">Verdadero/falso</option><option value="nulo">null</option>
      </select>
      {origen.tipo_valor === 'booleano'
        ? <select aria-label={`Valor fijo de ${etiqueta}`} value={origen.valor} onChange={(evento) => cambiar({ ...origen, valor: evento.target.value })} className="rounded-md border border-slate-200 bg-white px-1.5 py-1 text-[11px]"><option value="true">true</option><option value="false">false</option></select>
        : origen.tipo_valor !== 'nulo' && <input aria-label={`Valor fijo de ${etiqueta}`} value={origen.valor} maxLength={2000} onChange={(evento) => cambiar({ ...origen, valor: evento.target.value })} inputMode={origen.tipo_valor === 'numero' ? 'decimal' : undefined} className="w-36 rounded-md border border-slate-200 px-1.5 py-1 text-[11px]" placeholder={origen.tipo_valor === 'numero' ? '0' : 'Texto'} />}
    </>}
    {origen.tipo === 'sistema' && <select aria-label={`Dato del sistema de ${etiqueta}`} value={origen.dato} onChange={(evento) => cambiar({ tipo: 'sistema', dato: evento.target.value as DatoSistema })} className="rounded-md border border-slate-200 bg-white px-1.5 py-1 text-[11px]">
      {ctx.sistema.map((dato) => <option key={dato.id} value={dato.id}>{dato.nombre}</option>)}
    </select>}
    <label className="flex items-center gap-1 text-[11px] text-slate-600"><input type="checkbox" checked={Boolean(nodo.obligatorio)} onChange={(evento) => ctx.cambiar(nodo.id, { obligatorio: evento.target.checked })} aria-label={`${etiqueta} obligatorio`} />Obligatorio</label>
  </div>
}

function FilaNodo({ nodo, ruta, esElemento, ctx, primero, ultimo }: { nodo: Nodo; ruta: string; esElemento: boolean; ctx: Contexto; primero: boolean; ultimo: boolean }) {
  const etiqueta = ruta || '(sin nombre)'
  const problemas = ctx.problemas.get(nodo.id) ?? []
  const hijos = nodo.tipo === 'objeto' ? nodo.propiedades ?? [] : nodo.tipo === 'lista' ? nodo.elementos ?? [] : []
  return <li className="rounded-lg border border-slate-200 bg-white" aria-label={`${ETIQUETA_TIPO[nodo.tipo]} ${etiqueta}`}>
    <div className="flex flex-wrap items-center gap-1.5 px-2 py-1.5">
      <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded bg-slate-100 text-slate-500" title={ETIQUETA_TIPO[nodo.tipo]}>{ICONO[nodo.tipo]}</span>
      {esElemento
        ? <span className="text-[11px] font-semibold text-slate-500">Elemento</span>
        : <input aria-label={`Nombre de ${etiqueta}`} value={nodo.nombre} maxLength={100} onChange={(evento) => ctx.cambiar(nodo.id, { nombre: evento.target.value })} placeholder="Nombre" className="w-36 rounded-md border border-slate-200 px-1.5 py-1 font-mono text-[11px]" />}
      <select aria-label={`Tipo de ${etiqueta}`} value={nodo.tipo} onChange={(evento) => ctx.cambiar(nodo.id, { tipo: evento.target.value as TipoNodo })} className="rounded-md border border-slate-200 bg-white px-1.5 py-1 text-[11px]">
        <option value="valor">Valor</option><option value="objeto">Objeto</option>{!esElemento && <option value="lista">Lista</option>}
      </select>
      {nodo.tipo === 'valor' && <EditorOrigen nodo={nodo} etiqueta={etiqueta} ctx={ctx} />}
      {nodo.tipo === 'lista' && ctx.seccion && <label className="flex items-center gap-1 text-[11px] text-slate-600"><input type="checkbox" checked={Boolean(nodo.recorre_seccion)} aria-label={`${etiqueta} recorre ${ctx.seccion}`}
        onChange={(evento) => ctx.cambiar(nodo.id, { recorre_seccion: evento.target.checked, elementos: evento.target.checked && !(nodo.elementos ?? []).length ? [nuevoNodo('objeto')] : nodo.elementos })} />Un elemento por cada fila de «{ctx.seccion}»</label>}
      <div className="ml-auto flex items-center gap-0.5">
        <button type="button" aria-label={`Subir ${etiqueta}`} disabled={primero} onClick={() => ctx.mover(nodo.id, -1)} className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-ink disabled:opacity-30"><ArrowUp size={12} /></button>
        <button type="button" aria-label={`Bajar ${etiqueta}`} disabled={ultimo} onClick={() => ctx.mover(nodo.id, 1)} className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-ink disabled:opacity-30"><ArrowDown size={12} /></button>
        <button type="button" aria-label={`Eliminar ${etiqueta}`} onClick={() => ctx.quitar(nodo.id)} className="rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"><Trash2 size={12} /></button>
      </div>
    </div>
    {problemas.map((problema, indice) => <div key={indice} className={`px-2 pb-1 text-[10px] font-semibold ${problema.grave ? 'text-red-600' : 'text-amber-700'}`}>{problema.texto}</div>)}
    {nodo.tipo !== 'valor' && <div className="border-t border-slate-100 py-1.5 pl-5 pr-2">
      {hijos.length > 0 && <ul className="mb-1.5 space-y-1.5 border-l-2 border-slate-100 pl-2">{hijos.map((hijo, indice) =>
        <FilaNodo key={hijo.id} nodo={hijo} ctx={ctx} esElemento={nodo.tipo === 'lista'} primero={indice === 0} ultimo={indice === hijos.length - 1}
          ruta={nodo.tipo === 'lista' ? `${etiqueta}[${indice + 1}]` : `${etiqueta}.${hijo.nombre || '(sin nombre)'}`} />)}</ul>}
      {nodo.tipo === 'objeto'
        ? <BotonesAgregar padreId={nodo.id} ctx={ctx} etiqueta={`Agregar dentro de ${etiqueta}`} />
        : <BotonesAgregar padreId={nodo.id} ctx={ctx} soloElemento deshabilitado={Boolean(nodo.recorre_seccion) && hijos.length >= 1} etiqueta={`Agregar elemento a ${etiqueta}`} />}
    </div>}
  </li>
}

function PegarEjemplo({ onUsar, onCerrar }: { onUsar: (estructura: Estructura, reemplazar: boolean) => void; onCerrar: () => void }) {
  const [texto, setTexto] = useState('')
  const [error, setError] = useState<string | null>(null)
  const usar = (reemplazar: boolean) => { try { onUsar(desdeJsonEjemplo(texto), reemplazar) } catch (motivo) { setError(mensaje(motivo, 'No se pudo leer el ejemplo.')) } }
  return <div role="dialog" aria-label="Pegar JSON de ejemplo" className="rounded-xl border border-slate-200 bg-slate-50 p-3">
    <div className="mb-1.5 flex items-center justify-between"><span className="text-[11px] font-bold text-slate-600">Pega un JSON de ejemplo del servicio: se toman solo los nombres y la anidación; los valores los asignas después.</span><button type="button" aria-label="Cerrar ejemplo" onClick={onCerrar} className="text-slate-400 hover:text-ink"><X size={14} /></button></div>
    <textarea aria-label="JSON de ejemplo" value={texto} onChange={(evento) => { setTexto(evento.target.value); setError(null) }} rows={6} spellCheck={false} className="input font-mono text-[11px]" placeholder={'{"Nombre": "...", "Poliza": "...", "Coberturas": [{"Nombre": "...", "Suma": 0}]}'} />
    {error && <p role="alert" className="mt-1 text-[11px] font-semibold text-red-600">{error}</p>}
    <div className="mt-2 flex flex-wrap gap-2"><button type="button" disabled={!texto.trim()} onClick={() => usar(true)} className="btn-primary px-3 py-1.5 text-xs">Reemplazar la estructura</button><button type="button" disabled={!texto.trim()} onClick={() => usar(false)} className="btn-soft px-3 py-1.5 text-xs">Agregar al final</button></div>
  </div>
}

type PropsEditor = {
  tipo: TipoBasico
  onNotice: (texto: string) => void
  onError: (texto: string) => void
  /** Estructura propuesta (p. ej. Conectores → «Cargar imagen»): se carga en el editor SIN guardar; se guarda como versión nueva. */
  propuesta?: Estructura
  /** Conector elegido fuera del editor: se usa ese y no se muestra el selector del tipo. */
  conectorElegido?: string | null
  textoGuardar?: string
  onGuardado?: (versionNueva: number | null) => void
  /** Aviso de siniestro: conector, estructura y versiones de ESTE tipo de siniestro (``?siniestro=``). */
  siniestro?: { id: string; nombre: string }
  /** Aviso de siniestro: esta es la estructura compartida, de respaldo para los tipos de siniestro sin estructura propia. */
  compartida?: boolean
}

/** Tipos de documento → «Envío»: el conector del tipo y la estructura del cuerpo que espera (mapeo manual), con versiones. */
export function EditorCuerpo({ tipo, onNotice, onError, propuesta, conectorElegido, textoGuardar = 'Guardar estructura', onGuardado, siniestro, compartida = false }: PropsEditor) {
  const claveSiniestro = siniestro?.id ?? null
  const nombreDestino = siniestro?.nombre ?? tipo.nombre
  const [datos, setDatos] = useState<CuerpoTipo | null>(null)
  const [conectores, setConectores] = useState<Conector[]>([])
  const [estructura, setEstructura] = useState<Estructura>(ESTRUCTURA_VACIA)
  const [conectorId, setConectorId] = useState<string | null>(null)
  const [raiz, setRaiz] = useState('Documento')
  const [nota, setNota] = useState('')
  const [pegando, setPegando] = useState(false)
  const [guardando, setGuardando] = useState(false)
  const [vista, setVista] = useState<'marcadores' | 'documento'>('marcadores')
  const [documento, setDocumento] = useState('')
  const [real, setReal] = useState<VistaPreviaReal | null>(null)
  const [cargandoReal, setCargandoReal] = useState(false)
  const [versionElegida, setVersionElegida] = useState<number | null>(null)
  const [recarga, setRecarga] = useState(0)

  useEffect(() => {
    let vigente = true
    setDatos(null)
    Promise.all([cuerposApi.obtener(tipo.id, claveSiniestro), conectoresApi.listar().catch(() => ({ conectores: [] as Conector[] }))]).then(([cuerpo, lista]) => {
      if (!vigente) return
      setDatos(cuerpo)
      setConectores(lista.conectores)
      setEstructura(propuesta ?? cuerpo.estructura ?? ESTRUCTURA_VACIA)
      setConectorId(conectorElegido !== undefined ? conectorElegido : cuerpo.conector_id)
      setRaiz(cuerpo.raiz_xml || 'Documento')
      setVersionElegida(cuerpo.version_activa)
      setDocumento(cuerpo.documentos[0] ? `${cuerpo.documentos[0].messageId}|${cuerpo.documentos[0].partId}` : '')
    }).catch((error: unknown) => { if (vigente) onError(mensaje(error, 'No se pudo cargar la estructura del cuerpo.')) })
    return () => { vigente = false }
  }, [tipo.id, claveSiniestro, recarga])
  // El conector elegido fuera del editor manda (sin perder lo editado en la estructura).
  useEffect(() => { if (conectorElegido !== undefined) { setConectorId(conectorElegido); setReal(null) } }, [conectorElegido])

  const conector = conectores.find((item) => item.id === conectorId) ?? null
  const formato = conector?.formato ?? 'json'
  const problemas = useMemo(() => revisar(estructura, datos?.campos ?? [], datos?.seccion ?? null), [estructura, datos])
  const porNodo = useMemo(() => { const mapa = new Map<string, Problema[]>(); problemas.forEach((problema) => mapa.set(problema.id, [...(mapa.get(problema.id) ?? []), problema])); return mapa }, [problemas])
  const graves = problemas.filter((problema) => problema.grave)
  const marcadores = useMemo(() => conMarcadores(estructura, datos?.campos ?? [], datos?.datos_sistema ?? []), [estructura, datos])
  const textoVivo = formato === 'xml' ? aXml(marcadores, raiz || 'Documento') : JSON.stringify(marcadores, null, 2)
  // Un tipo de siniestro sin configuración propia (respaldo) se puede guardar tal cual: así crea su v1.
  const sinGuardar = datos !== null && (Boolean(datos.respaldo) || JSON.stringify({ e: estructura, c: conectorId, r: raiz }) !== JSON.stringify({ e: datos.estructura, c: datos.conector_id, r: datos.raiz_xml }))

  const ctx: Contexto = {
    campos: datos?.campos ?? [], sistema: datos?.datos_sistema ?? [], seccion: datos?.seccion ?? null, problemas: porNodo,
    cambiar: (id, cambio) => { setEstructura((actual) => cambiarNodo(actual, id, cambio)); setReal(null) },
    agregar: (padreId, tipoNodo) => { setEstructura((actual) => agregarNodo(actual, padreId, nuevoNodo(tipoNodo))); setReal(null) },
    quitar: (id) => { setEstructura((actual) => quitarNodo(actual, id)); setReal(null) },
    mover: (id, direccion) => setEstructura((actual) => moverNodo(actual, id, direccion)),
  }

  const guardar = async () => {
    setGuardando(true)
    try {
      const respuesta = await cuerposApi.guardar(tipo.id, { conector_id: conectorId, raiz_xml: raiz.trim() || 'Documento', estructura, nota: nota.trim() || null }, claveSiniestro)
      setDatos({ ...datos!, ...respuesta })
      setEstructura(respuesta.estructura)
      setVersionElegida(respuesta.version_activa)
      setNota('')
      onNotice(respuesta.version_nueva ? `Estructura del cuerpo de «${nombreDestino}» guardada como v${respuesta.version_nueva}.` : `Conector de «${nombreDestino}» guardado (la estructura no cambió).`)
      onGuardado?.(respuesta.version_nueva)
    } catch (error) { onError(mensaje(error, 'No se pudo guardar la estructura del cuerpo.')) } finally { setGuardando(false) }
  }

  const cargarVersion = async (numero: number) => {
    try { const version = await cuerposApi.version(tipo.id, numero, claveSiniestro); setEstructura(version.estructura); setReal(null); onNotice(`v${numero} cargada en el editor. Si la guardas, queda como versión nueva.`) } catch (error) { onError(mensaje(error, 'No se pudo cargar la versión.')) }
  }
  const activarVersion = async (numero: number) => {
    try { const respuesta = await cuerposApi.activar(tipo.id, numero, claveSiniestro); setDatos({ ...datos!, ...respuesta }); setEstructura(respuesta.estructura); onNotice(`Ahora se usa la v${numero} de la estructura del cuerpo.`) } catch (error) { onError(mensaje(error, 'No se pudo cambiar la versión activa.')) }
  }

  const agregarDeLaPlantilla = () => {
    const { estructura: nueva, agregados } = agregarCamposNuevos(estructura, datos?.campos ?? [])
    if (!agregados.length) { onNotice('Todos los campos de la plantilla ya están en la estructura.'); return }
    setEstructura(nueva)
    setReal(null)
    onNotice(`Se agregaron ${agregados.length} campo${agregados.length === 1 ? '' : 's'} de la plantilla: ${agregados.join(', ')}. Guarda para crear la versión nueva.`)
  }

  const verConDocumento = async () => {
    const [messageId, partId] = documento.split('|')
    if (!messageId || !partId) return
    setCargandoReal(true)
    try { setReal(await cuerposApi.vistaPrevia(tipo.id, { conector_id: conectorId, raiz_xml: raiz.trim() || 'Documento', estructura, messageId, partId })) } catch (error) { onError(mensaje(error, 'No se pudo armar la vista previa con el documento.')) } finally { setCargandoReal(false) }
  }

  if (datos === null) return <section className="panel flex items-center gap-2 p-5 text-xs text-slate-400" aria-label={`Envío de ${nombreDestino}`}><Loader2 size={14} className="animate-spin" />Cargando estructura del cuerpo…</section>
  const opciones = conectores.filter((item) => item.activo || item.id === conectorId)
  return <section className={siniestro ? 'rounded-xl border border-slate-200 p-4' : 'panel p-5'} aria-label={`Envío de ${nombreDestino}`}>
    <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
      <div><div className="text-sm font-bold text-ink">{siniestro ? `Envío de «${siniestro.nombre}»: conector y estructura del cuerpo` : compartida ? 'Envío compartido (respaldo): conector y estructura del cuerpo' : 'Envío: conector y estructura del cuerpo'}</div><p className="mt-0.5 max-w-2xl text-[11px] text-slate-500">{siniestro
        ? `A dónde se mandan los avisos de «${siniestro.nombre}» y el cuerpo que espera ese servicio. Cada tipo de siniestro tiene los suyos; «Campo del documento» ofrece los campos de su plantilla.`
        : compartida
          ? 'Se usa para los tipos de siniestro que todavía no tienen conector o estructura propios (y para los avisos sin tipo de siniestro).'
          : 'A dónde se mandan los documentos de este tipo y el cuerpo (JSON o XML) que espera ese servicio. Cada propiedad toma su valor de un campo extraído, un valor fijo o un dato del sistema.'}</p></div>
      <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[11px] font-bold text-slate-600" data-testid="version-activa-cuerpo">{datos.version_activa ? `Versión activa: v${datos.version_activa}` : 'Sin estructura guardada'}</span>
    </div>
    <div className="mb-3 grid gap-3 sm:grid-cols-[minmax(0,1fr)_200px]">
      {conectorElegido !== undefined ? <div className="text-[11px] font-bold text-slate-500">Conector<div className="mt-1 text-xs font-semibold text-ink" data-testid="conector-elegido">{conector ? `${conector.nombre} · ${conector.metodo} · ${conector.formato.toUpperCase()}` : 'Sin conector (no se envía)'}</div></div> : <label className="text-[11px] font-bold text-slate-500">Conector
        <select aria-label="Conector del tipo" value={conectorId ?? ''} onChange={(evento) => { setConectorId(evento.target.value || null); setReal(null) }} className="input mt-1 py-1.5 text-xs">
          <option value="">Sin conector (no se envía)</option>
          {opciones.map((item) => <option key={item.id} value={item.id}>{item.nombre} · {item.metodo} · {item.formato.toUpperCase()}{item.envolver ? ` dentro de "${item.campo_envoltura}"` : ''}{item.activo ? '' : ' (inactivo)'}</option>)}
        </select>
      </label>}
      {formato === 'xml' && <label className="text-[11px] font-bold text-slate-500">Etiqueta raíz (XML)<input aria-label="Etiqueta raíz del XML" value={raiz} maxLength={60} onChange={(evento) => setRaiz(evento.target.value)} className="input mt-1 py-1.5 font-mono text-xs" /></label>}
    </div>
    {!conectores.length && <p className="mb-3 flex items-center gap-1.5 text-[11px] text-amber-700"><Plug size={12} />No hay conectores: créalos en Conectores (menú lateral).</p>}
    {datos.respaldo && <p role="note" className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-800">«{nombreDestino}» todavía no tiene conector ni estructura propios: se muestra la estructura compartida del Aviso de siniestro, que es la que se usa al enviar. Al guardar se crea la v1 de «{nombreDestino}».</p>}

    <div className="grid gap-4 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
      <div>
        <div className="mb-2 flex flex-wrap items-center gap-1.5">
          <BotonesAgregar padreId={null} ctx={ctx} etiqueta="Agregar a la raíz" />
          <button type="button" onClick={() => setPegando(true)} className="btn-soft px-2 py-1 text-[11px]"><ClipboardPaste size={11} />Pegar JSON de ejemplo</button>
          {siniestro && <button type="button" onClick={agregarDeLaPlantilla} disabled={!(datos.campos ?? []).length} className="btn-soft px-2 py-1 text-[11px]"><ListPlus size={11} />Agregar campos nuevos de la plantilla</button>}
        </div>
        {pegando && <div className="mb-2"><PegarEjemplo onCerrar={() => setPegando(false)} onUsar={(nueva, reemplazar) => { setEstructura((actual) => (reemplazar ? nueva : { propiedades: [...actual.propiedades, ...nueva.propiedades] })); setPegando(false); setReal(null) }} /></div>}
        {estructura.propiedades.length === 0
          ? <div className="rounded-lg border border-dashed border-slate-200 p-4 text-center text-[11px] text-slate-400">La estructura está vacía. Agrega propiedades o pega un JSON de ejemplo.</div>
          : <ul className="space-y-1.5" aria-label="Estructura del cuerpo">{estructura.propiedades.map((nodo, indice) =>
            <FilaNodo key={nodo.id} nodo={nodo} ruta={nodo.nombre || '(sin nombre)'} esElemento={false} ctx={ctx} primero={indice === 0} ultimo={indice === estructura.propiedades.length - 1} />)}</ul>}
      </div>

      <div className="min-w-0">
        <div className="mb-2 flex gap-1.5" role="tablist" aria-label="Vista previa">
          <button type="button" role="tab" aria-selected={vista === 'marcadores'} onClick={() => setVista('marcadores')} className={`rounded-lg px-2.5 py-1 text-[11px] font-bold ${vista === 'marcadores' ? 'bg-ink text-white' : 'text-slate-500 hover:bg-slate-100'}`}>Vista previa</button>
          <button type="button" role="tab" aria-selected={vista === 'documento'} onClick={() => setVista('documento')} className={`rounded-lg px-2.5 py-1 text-[11px] font-bold ${vista === 'documento' ? 'bg-ink text-white' : 'text-slate-500 hover:bg-slate-100'}`}>Con un documento real</button>
        </div>
        {vista === 'marcadores'
          ? <>
            <pre aria-label="Vista previa del cuerpo" className="scrollbar-thin max-h-[420px] min-h-[120px] overflow-auto whitespace-pre-wrap break-all rounded-xl bg-ink p-3 text-[11px] leading-5 text-slate-200">{textoVivo}</pre>
            <p className="mt-1 text-[10px] text-slate-400">{'<Nombre>'} = el valor del campo o del dato del sistema.{conector?.envolver ? ` Se manda como texto dentro de "${conector.campo_envoltura}".` : ''}{datos.seccion ? ` Las listas que recorren «${datos.seccion}» llevan un elemento por fila.` : ''}</p>
          </>
          : datos.documentos.length === 0
            ? <div className="rounded-lg border border-dashed border-slate-200 p-4 text-center text-[11px] text-slate-400">Todavía no hay documentos de este tipo con extracción guardada.</div>
            : <div className="space-y-2">
              <div className="flex flex-wrap gap-1.5">
                <select aria-label="Documento para la vista previa" value={documento} onChange={(evento) => { setDocumento(evento.target.value); setReal(null) }} className="min-w-0 flex-1 rounded-md border border-slate-200 bg-white px-1.5 py-1 text-[11px]">
                  {datos.documentos.map((item) => <option key={`${item.messageId}|${item.partId}`} value={`${item.messageId}|${item.partId}`}>{item.filename || item.messageId}{item.estado ? ` (${item.estado})` : ''}</option>)}
                </select>
                <button type="button" onClick={() => void verConDocumento()} disabled={cargandoReal || graves.length > 0} className="btn-soft px-2.5 py-1 text-[11px]">{cargandoReal ? <Loader2 size={11} className="animate-spin" /> : <Eye size={11} />}Ver con este documento</button>
              </div>
              {real && <>
                {real.advertencias.map((texto) => <div key={texto} className="flex items-start gap-1.5 text-[11px] text-amber-700"><AlertTriangle size={12} className="mt-0.5 shrink-0" />{texto}</div>)}
                <pre aria-label="Cuerpo con datos reales" className="scrollbar-thin max-h-[380px] overflow-auto whitespace-pre-wrap break-all rounded-xl bg-ink p-3 text-[11px] leading-5 text-slate-200">{real.formato === 'xml' ? real.texto : JSON.stringify(real.valor, null, 2)}</pre>
                {real.formato === 'json' && conector?.envolver && <details className="text-[11px] text-slate-500"><summary className="cursor-pointer">Cuerpo exacto que se mandaría</summary><pre className="mt-1 overflow-auto whitespace-pre-wrap break-all rounded bg-slate-50 p-2 text-[10px]">{real.texto}</pre></details>}
              </>}
            </div>}
      </div>
    </div>

    {graves.length > 0 && <div role="alert" className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-[11px] text-red-700">Corrige antes de guardar: {graves.map((problema) => `${problema.ruta ? `«${problema.ruta}»: ` : ''}${problema.texto}`).join(' · ')}</div>}

    <div className="mt-4 flex flex-wrap items-end justify-between gap-3 border-t border-slate-100 pt-3">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Versiones de la estructura del cuerpo">
        <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Versiones</span>
        {datos.versiones.length === 0 ? <span className="text-[11px] text-slate-400">Al guardar se crea la v1.</span> : <>
          <select aria-label="Versión de la estructura" value={versionElegida ?? ''} onChange={(evento) => setVersionElegida(Number(evento.target.value))} className="rounded-md border border-slate-200 bg-white px-1.5 py-1 text-[11px]">
            {datos.versiones.map((version) => <option key={version.numero} value={version.numero}>v{version.numero}{version.numero === datos.version_activa ? ' (activa)' : ''}{version.nota ? ` · ${version.nota}` : ''}</option>)}
          </select>
          {versionElegida !== null && <button type="button" onClick={() => void cargarVersion(versionElegida)} className="btn-soft px-2 py-1 text-[11px]">Cargar en el editor</button>}
          {versionElegida !== null && versionElegida !== datos.version_activa && <button type="button" onClick={() => void activarVersion(versionElegida)} className="btn-soft px-2 py-1 text-[11px]">Usar v{versionElegida}</button>}
        </>}
        <button type="button" aria-label="Recargar estructura" onClick={() => setRecarga((valor) => valor + 1)} className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-ink"><RefreshCw size={12} /></button>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <input aria-label="Nota de la versión" value={nota} maxLength={300} onChange={(evento) => setNota(evento.target.value)} placeholder="Nota de la versión (opcional)" className="w-56 rounded-md border border-slate-200 px-2 py-1.5 text-[11px]" />
        {sinGuardar && <span className="text-[11px] font-semibold text-amber-700">Cambios sin guardar</span>}
        <button type="button" onClick={() => void guardar()} disabled={guardando || !sinGuardar || graves.length > 0} className="btn-primary py-1.5 text-xs">{guardando ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}{textoGuardar}</button>
      </div>
    </div>
  </section>
}
