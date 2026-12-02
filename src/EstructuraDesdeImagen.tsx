import { useEffect, useRef, useState, type DragEvent } from 'react'
import { ImagePlus, Loader2, PencilRuler, Sparkles, X } from 'lucide-react'
import { EditorCuerpo } from './EditorCuerpo'
import { ErrorApi } from './services/extraccionesApi'
import { conectoresApi, LIMITE_ESTRUCTURA_MS, MAX_IMAGEN_ESTRUCTURA, MIMES_IMAGEN_ESTRUCTURA, type Conector } from './services/conectoresApi'
import { desdeJsonEjemplo, ESTRUCTURA_VACIA, type Estructura } from './services/cuerpoEstructura'
import { tiposDocumentoApi } from './services/tiposDocumentoApi'

type TipoBasico = { id: string; nombre: string; codigo: string }
type Aviso = { ok: boolean; texto: string; iaNoDisponible?: boolean }

const mensaje = (error: unknown, defecto: string) => (error instanceof Error ? error.message : defecto)

/** Motivo por el que la imagen no se acepta (o null si sirve): PNG, JPG o WEBP de hasta 5 MB. */
export function revisarImagen(archivo: File): string | null {
  if (!MIMES_IMAGEN_ESTRUCTURA.includes(archivo.type)) return 'Elige una imagen PNG, JPG o WEBP.'
  if (archivo.size > MAX_IMAGEN_ESTRUCTURA) return 'La imagen admite hasta 5 MB.'
  if (archivo.size === 0) return 'La imagen está vacía.'
  return null
}

/**
 * Conectores → «Cargar imagen»: el usuario sube una captura o foto de un cuerpo de ejemplo (JSON o XML) y la IA arma la
 * estructura. La propuesta se abre en el mismo editor del mapeo manual, siempre editable y NUNCA guardada sola: se guarda
 * como versión nueva del tipo de documento con «Usar esta estructura».
 */
export function EstructuraDesdeImagen({ conectores }: { conectores: Conector[] | null }) {
  const [archivo, setArchivo] = useState<File | null>(null)
  const [vistaUrl, setVistaUrl] = useState<string | null>(null)
  const [arrastrando, setArrastrando] = useState(false)
  const [generando, setGenerando] = useState(false)
  const [aviso, setAviso] = useState<Aviso | null>(null)
  const [propuesta, setPropuesta] = useState<Estructura | null>(null)
  // Cada propuesta nueva vuelve a abrir el editor desde cero (con la estructura recién generada).
  const [generacion, setGeneracion] = useState(0)
  const [tipos, setTipos] = useState<TipoBasico[] | null>(null)
  const [tipoId, setTipoId] = useState('')
  const [conectorId, setConectorId] = useState('')
  const entrada = useRef<HTMLInputElement>(null)
  // La generación en curso: «Cancelar» o los 45 s la abortan.
  const enCurso = useRef<{ controller: AbortController; motivo: 'cancelado' | 'tiempo' | null } | null>(null)
  useEffect(() => () => enCurso.current?.controller.abort(), [])

  useEffect(() => {
    let vigente = true
    tiposDocumentoApi.listar().then((lista) => { if (vigente) setTipos((lista.tipos ?? []).map(({ id, nombre, codigo }) => ({ id, nombre, codigo }))) })
      .catch(() => { if (vigente) setTipos([]) })
    return () => { vigente = false }
  }, [])
  const activos = (conectores ?? []).filter((conector) => conector.activo)
  // Por omisión, el primer conector activo.
  useEffect(() => { if (!conectorId && activos[0]) setConectorId(activos[0].id) }, [conectores])
  // La vista previa vive solo en el navegador; se libera al cambiar de imagen.
  useEffect(() => () => { if (vistaUrl) URL.revokeObjectURL?.(vistaUrl) }, [vistaUrl])

  const elegir = (nuevo: File | undefined) => {
    if (!nuevo) return
    const problema = revisarImagen(nuevo)
    if (problema) { setAviso({ ok: false, texto: problema }); return }
    setAviso(null)
    setArchivo(nuevo)
    setVistaUrl(typeof URL.createObjectURL === 'function' ? URL.createObjectURL(nuevo) : null)
  }
  const quitar = () => { setArchivo(null); setVistaUrl(null); if (entrada.current) entrada.current.value = '' }
  const soltar = (evento: DragEvent<HTMLElement>) => { evento.preventDefault(); setArrastrando(false); elegir(evento.dataTransfer.files?.[0]) }
  const abrirEditor = (estructura: Estructura) => { setPropuesta(estructura); setGeneracion((valor) => valor + 1) }

  const generar = async () => {
    if (!archivo) return
    const turno = { controller: new AbortController(), motivo: null as 'cancelado' | 'tiempo' | null }
    enCurso.current = turno
    const reloj = setTimeout(() => { turno.motivo = 'tiempo'; turno.controller.abort() }, LIMITE_ESTRUCTURA_MS)
    setGenerando(true)
    setAviso(null)
    try {
      const { ejemplo } = await conectoresApi.estructuraDesdeImagen(archivo, turno.controller.signal)
      if (turno.motivo) return
      abrirEditor(desdeJsonEjemplo(JSON.stringify(ejemplo)))
      setAviso({ ok: true, texto: 'Estructura generada. Revísala y corrígela antes de usarla: todavía no se guardó.' })
    } catch (error) {
      if (turno.motivo === 'cancelado') setAviso({ ok: false, texto: 'Generación cancelada. Puedes intentarlo de nuevo o armar la estructura manualmente.', iaNoDisponible: true })
      else if (turno.motivo === 'tiempo') setAviso({ ok: false, texto: `La IA no respondió en ${LIMITE_ESTRUCTURA_MS / 1000} s (tiempo agotado). Intenta de nuevo o arma la estructura manualmente.`, iaNoDisponible: true })
      else {
        // El backend manda el motivo real («cuota agotada», «modelo no disponible», «respuesta no válida»…).
        const detalle = error instanceof ErrorApi && error.detalle && typeof error.detalle === 'object' ? error.detalle as { armar_manual?: boolean } : null
        setAviso({ ok: false, texto: mensaje(error, 'No se pudo generar la estructura.'), iaNoDisponible: Boolean(detalle?.armar_manual) || (error instanceof ErrorApi && error.code === 'ia_no_disponible') })
      }
    } finally {
      clearTimeout(reloj)
      if (enCurso.current === turno) { enCurso.current = null; setGenerando(false) }
    }
  }
  const cancelar = () => { if (enCurso.current) { enCurso.current.motivo = 'cancelado'; enCurso.current.controller.abort() } }

  const tipo = tipos?.find((item) => item.id === tipoId) ?? null
  return <section className="panel p-5 sm:p-6" aria-labelledby="titulo-cargar-imagen">
    <div className="mb-4 flex items-start gap-3">
      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-violet-50 text-violet-600"><ImagePlus size={19} /></div>
      <div><h3 id="titulo-cargar-imagen" className="font-display text-base font-bold text-ink">Cargar imagen</h3>
        <p className="mt-1 max-w-2xl text-xs text-slate-500">Sube una captura o foto de un ejemplo del cuerpo (JSON o XML) que espera el servicio. La IA arma la estructura (solo nombres y anidación, sin valores) y la revisas en el editor antes de guardarla. La imagen no se guarda.</p></div>
    </div>

    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <div>
        {archivo
          ? <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <div className="mb-2 flex items-center justify-between gap-2 text-[11px] text-slate-600"><span className="truncate font-semibold" data-testid="imagen-elegida">{archivo.name}</span><span className="shrink-0">{(archivo.size / 1024).toFixed(0)} KB</span>
              <button type="button" aria-label="Quitar imagen" onClick={quitar} disabled={generando} className="rounded p-1 text-slate-400 hover:bg-white hover:text-ink"><X size={14} /></button></div>
            {vistaUrl && <img src={vistaUrl} alt="Vista previa de la imagen" className="max-h-64 w-full rounded-lg bg-white object-contain" />}
          </div>
          : <label onDragOver={(evento) => { evento.preventDefault(); setArrastrando(true) }} onDragLeave={() => setArrastrando(false)} onDrop={soltar} data-testid="zona-imagen"
            className={`flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed px-4 py-8 text-center text-xs transition ${arrastrando ? 'border-violet-400 bg-violet-50 text-violet-700' : 'border-slate-200 text-slate-500 hover:border-slate-300 hover:bg-slate-50'}`}>
            <ImagePlus size={22} />
            <span><span className="font-semibold text-ink">Arrastra una imagen aquí</span> o haz clic para elegirla</span>
            <span className="text-[11px] text-slate-400">PNG, JPG o WEBP · máx. 5 MB</span>
            <input ref={entrada} type="file" accept={MIMES_IMAGEN_ESTRUCTURA.join(',')} aria-label="Elegir imagen" className="sr-only" onChange={(evento) => elegir(evento.target.files?.[0])} />
          </label>}
        <button type="button" onClick={() => void generar()} disabled={!archivo || generando} className="btn-primary mt-3">{generando ? <Loader2 size={14} className="animate-spin" /> : <Sparkles size={14} />}{generando ? 'Generando estructura…' : 'Generar estructura con IA'}</button>
        {generando && <button type="button" onClick={cancelar} className="btn-soft ml-2 mt-3"><X size={14} />Cancelar</button>}
      </div>

      <div className="space-y-3">
        <label className="block text-[11px] font-bold text-slate-500">Conector al que pertenece la estructura
          <select aria-label="Conector de la estructura" value={conectorId} onChange={(evento) => setConectorId(evento.target.value)} className="input mt-1 py-1.5 text-xs">
            {activos.length === 0 && <option value="">Sin conectores activos</option>}
            {activos.map((conector) => <option key={conector.id} value={conector.id}>{conector.nombre} · {conector.metodo} · {conector.formato.toUpperCase()}</option>)}
          </select>
        </label>
        <label className="block text-[11px] font-bold text-slate-500">Tipo de documento
          <select aria-label="Tipo de documento de la estructura" value={tipoId} onChange={(evento) => setTipoId(evento.target.value)} className="input mt-1 py-1.5 text-xs">
            <option value="">{tipos === null ? 'Cargando…' : 'Elige el tipo de documento'}</option>
            {(tipos ?? []).map((item) => <option key={item.id} value={item.id}>{item.nombre} ({item.codigo})</option>)}
          </select>
        </label>
        <p className="text-[11px] text-slate-400">La estructura se guarda en el tipo de documento (igual que el mapeo manual en Tipos de documento) y se envía con el conector elegido. Cada guardado crea una versión nueva.</p>
      </div>
    </div>

    {aviso && <div role={aviso.ok ? 'status' : 'alert'} className={`mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border px-4 py-3 text-sm ${aviso.ok ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : aviso.iaNoDisponible ? 'border-amber-200 bg-amber-50 text-amber-900' : 'border-red-200 bg-red-50 text-red-700'}`}>
      <span>{aviso.texto}</span>
      {aviso.iaNoDisponible && <button type="button" onClick={() => { abrirEditor(ESTRUCTURA_VACIA); setAviso(null) }} className="btn-soft py-1.5 text-xs"><PencilRuler size={13} />Armar manualmente</button>}
    </div>}

    {propuesta && <div className="mt-5" data-testid="propuesta-estructura">
      {tipo
        ? <EditorCuerpo key={`${tipo.id}-${generacion}`} tipo={tipo} propuesta={propuesta} conectorElegido={conectorId || null} textoGuardar="Usar esta estructura"
          onNotice={(texto) => setAviso({ ok: true, texto })} onError={(texto) => setAviso({ ok: false, texto })} onGuardado={() => setPropuesta(null)} />
        : <div className="rounded-lg border border-dashed border-amber-300 bg-amber-50 p-4 text-center text-xs text-amber-800">Elige el tipo de documento para revisar y guardar la estructura.</div>}
    </div>}
  </section>
}
