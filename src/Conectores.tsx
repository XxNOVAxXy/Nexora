import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Check, Eye, EyeOff, Loader2, Pencil, Plug, Plus, RefreshCw, Send, Trash2, X, Zap, ZapOff } from 'lucide-react'
import { conectoresApi, ejemploCuerpo, entradaDe, erroresConector, ETIQUETA_FORMATO, type Conector, type ConectorEntrada, type ResultadoPrueba } from './services/conectoresApi'
import { ConfirmarSiNo } from './Usuarios'
import { NOMBRE_PRODUCTO } from './compartido/marca'

const mensaje = (error: unknown, otro: string) => (error instanceof Error ? error.message : otro)

function Campo({ etiqueta, id, error, ayuda, children }: { etiqueta: string; id: string; error?: string; ayuda?: ReactNode; children: ReactNode }) {
  return <div>
    <label htmlFor={id} className="mb-1 block text-[11px] font-bold text-slate-500">{etiqueta}</label>
    {children}
    {error ? <p className="mt-1 text-[11px] font-semibold text-red-600">{error}</p> : ayuda ? <p className="mt-1 text-[11px] text-slate-400">{ayuda}</p> : null}
  </div>
}

const ESTILO_RESULTADO: Record<ResultadoPrueba['resultado'], { texto: string; clase: string }> = {
  exito: { texto: 'Respondió correctamente', clase: 'border-emerald-200 bg-emerald-50 text-emerald-800' },
  error: { texto: 'El servicio respondió con error', clase: 'border-red-200 bg-red-50 text-red-700' },
  incierto: { texto: 'Resultado incierto', clase: 'border-amber-300 bg-amber-50 text-amber-900' },
  no_existe: { texto: 'El servicio dice que el registro no existe', clase: 'border-amber-300 bg-amber-50 text-amber-900' },
}

/** Respuesta de «Probar conector»: estado, lo que se mandó (sensibles ocultos) y lo que respondió el servicio. */
export function ResultadoPruebaConector({ prueba }: { prueba: ResultadoPrueba }) {
  const estilo = ESTILO_RESULTADO[prueba.resultado]
  return <div role="status" aria-label="Resultado de la prueba" className={`rounded-xl border px-3.5 py-3 text-xs ${estilo.clase}`}>
    <div className="font-bold">{estilo.texto}{prueba.http_status ? ` · HTTP ${prueba.http_status}` : ''}{prueba.duracion_ms !== null ? ` · ${prueba.duracion_ms} ms` : ''}</div>
    <div className="mt-0.5">{prueba.mensaje}</div>
    <details className="mt-2"><summary className="cursor-pointer font-semibold">Petición enviada</summary>
      <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-all rounded bg-white/80 p-2 text-[10px] text-slate-700">{`${prueba.peticion.metodo} ${prueba.peticion.url}\n${Object.entries(prueba.peticion.headers).map(([clave, valor]) => `${clave}: ${valor}`).join('\n')}${prueba.peticion.cuerpo !== null ? `\n\n${prueba.peticion.cuerpo}` : ''}`}</pre></details>
    <div className="mt-2 font-semibold">Respuesta</div>
    <pre aria-label="Respuesta del servicio" className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-all rounded bg-white/80 p-2 text-[10px] text-slate-700">{prueba.respuesta || '(sin cuerpo)'}</pre>
  </div>
}

/** Modal «Agregar conector» / «Editar conector». «Probar conector» usa lo que está escrito, aunque no se haya guardado. */
function ModalConector({ conector, onCerrar, onGuardado }: { conector: Conector | null; onCerrar: () => void; onGuardado: (texto: string) => void }) {
  const editando = conector !== null
  const esSaveData = Boolean(conector?.predeterminado)
  const [forma, setForma] = useState<ConectorEntrada>(() => entradaDe(conector))
  const [intentado, setIntentado] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [ocupado, setOcupado] = useState<'guardar' | 'probar' | null>(null)
  const [verValor, setVerValor] = useState<Record<number, boolean>>({})
  const [cuerpoEjemplo, setCuerpoEjemplo] = useState(() => ejemploCuerpo(entradaDe(conector).formato))
  const [ejemploEditado, setEjemploEditado] = useState(false)
  const [prueba, setPrueba] = useState<ResultadoPrueba | null>(null)
  const primerCampo = useRef<HTMLInputElement>(null)
  useEffect(() => { primerCampo.current?.focus() }, [])
  useEffect(() => {
    const alPresionar = (evento: KeyboardEvent) => { if (evento.key === 'Escape' && !ocupado) onCerrar() }
    window.addEventListener('keydown', alPresionar)
    return () => window.removeEventListener('keydown', alPresionar)
  }, [ocupado, onCerrar])

  const guardados = conector?.headers ?? []
  const errores = erroresConector(forma, guardados, esSaveData)
  const visibles = intentado ? errores : {}
  const cambiar = (cambios: Partial<ConectorEntrada>) => {
    setForma((actual) => ({ ...actual, ...cambios }))
    setError(null)
    if (cambios.formato && !ejemploEditado) setCuerpoEjemplo(ejemploCuerpo(cambios.formato))
  }
  const cambiarHeader = (indice: number, cambios: Partial<ConectorEntrada['headers'][number]>) => cambiar({ headers: forma.headers.map((header, i) => (i === indice ? { ...header, ...cambios } : header)) })
  const limpia = (): ConectorEntrada => ({ ...forma, nombre: forma.nombre.trim(), url: forma.url.trim(), campo_envoltura: forma.campo_envoltura.trim() || 'data', headers: forma.headers.map((header) => ({ ...header, clave: header.clave.trim() })) })

  const guardar = async (evento: FormEvent) => {
    evento.preventDefault()
    setIntentado(true)
    if (Object.keys(errores).length) return
    setOcupado('guardar')
    try {
      if (conector) await conectoresApi.editar(conector.id, limpia())
      else await conectoresApi.crear(limpia())
      onGuardado(editando ? 'Conector actualizado.' : 'Conector creado.')
    } catch (motivo) { setError(mensaje(motivo, 'No se pudo guardar el conector.')) } finally { setOcupado(null) }
  }

  const probar = async () => {
    setIntentado(true)
    if (Object.keys(errores).length) return
    setOcupado('probar')
    setPrueba(null)
    setError(null)
    try { setPrueba(await conectoresApi.probar(limpia(), conector?.id ?? null, cuerpoEjemplo.trim() || null)) } catch (motivo) { setError(mensaje(motivo, 'No se pudo probar el conector.')) } finally { setOcupado(null) }
  }

  const titulo = editando ? 'Editar conector' : 'Agregar conector'
  const urlSaveData = esSaveData && forma.usa_savedata_url && !forma.url.trim()
  return <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/60 p-4" onMouseDown={() => { if (!ocupado) onCerrar() }}>
    <div role="dialog" aria-modal="true" aria-labelledby="titulo-modal-conector" className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white p-5 shadow-2xl sm:p-6" onMouseDown={(evento) => evento.stopPropagation()}>
      <div className="mb-4 flex items-start justify-between gap-3">
        <div><div className="eyebrow mb-1">Conectores</div><h2 id="titulo-modal-conector" className="font-display text-xl font-extrabold tracking-tight text-ink">{titulo}</h2></div>
        <button type="button" aria-label="Cerrar" className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-ink" disabled={ocupado !== null} onClick={onCerrar}><X size={18} /></button>
      </div>
      <form onSubmit={(evento) => void guardar(evento)} noValidate aria-label={titulo} className="space-y-3.5">
        <div className="grid gap-3.5 sm:grid-cols-[minmax(0,1fr)_140px]">
          <Campo etiqueta="Nombre" id="conector-nombre" error={visibles.nombre}>
            <input ref={primerCampo} id="conector-nombre" value={forma.nombre} maxLength={80} onChange={(e) => cambiar({ nombre: e.target.value })} className="input py-1.5 text-sm" placeholder="Ej. SaveData, ERP, Portal de pólizas" />
          </Campo>
          <Campo etiqueta="Método" id="conector-metodo">
            <select id="conector-metodo" value={forma.metodo} onChange={(e) => cambiar({ metodo: e.target.value as ConectorEntrada['metodo'] })} className="input py-1.5 text-sm">
              <option value="POST">POST</option><option value="GET">GET</option><option value="PUT">PUT</option>
            </select>
          </Campo>
        </div>
        <Campo etiqueta="URL" id="conector-url" error={visibles.url}
          ayuda={urlSaveData ? <>Se usa la de SAVEDATA_URL del backend{conector?.url_efectiva ? <>: <span className="font-mono">{conector.url_efectiva}</span></> : ' (está vacía)'}. Escribe otra para reemplazarla.</> : forma.metodo === 'GET' ? 'Con GET el cuerpo viaja en la URL como parámetros.' : undefined}>
          <input id="conector-url" type="url" spellCheck={false} value={forma.url} maxLength={2000} onChange={(e) => cambiar({ url: e.target.value })} className="input py-1.5 font-mono text-xs" placeholder={urlSaveData ? (conector?.url_efectiva ?? 'SAVEDATA_URL') : 'https://servicio.empresa.com/api'} />
        </Campo>

        <fieldset className="rounded-xl border border-slate-200 p-3.5">
          <legend className="px-1 text-[11px] font-bold text-slate-500">Headers</legend>
          {forma.headers.length === 0 && <p className="text-[11px] text-slate-400">Sin headers adicionales. {NOMBRE_PRODUCTO} pone Content-Type y Accept según el formato.</p>}
          <ul className="space-y-2">{forma.headers.map((header, indice) => {
            const previo = guardados.find((item) => item.clave.toLowerCase() === header.clave.trim().toLowerCase())
            const conservado = header.sensible && !header.valor && previo?.tiene_valor
            return <li key={indice} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)_auto_auto] items-center gap-2">
              <input aria-label={`Clave del header ${indice + 1}`} value={header.clave} maxLength={100} onChange={(e) => cambiarHeader(indice, { clave: e.target.value })} className="input py-1.5 font-mono text-xs" placeholder="Authorization" />
              <div className="relative">
                <input aria-label={`Valor del header ${indice + 1}`} type={header.sensible && !verValor[indice] ? 'password' : 'text'} autoComplete="off" value={header.valor} maxLength={4000}
                  onChange={(e) => cambiarHeader(indice, { valor: e.target.value })} className="input py-1.5 pr-8 font-mono text-xs" placeholder={conservado ? '•••••• (guardado; escribe para cambiarlo)' : 'Valor'} />
                {header.sensible && <button type="button" aria-label={verValor[indice] ? 'Ocultar valor' : 'Mostrar lo escrito'} onClick={() => setVerValor({ ...verValor, [indice]: !verValor[indice] })} className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-ink">{verValor[indice] ? <EyeOff size={13} /> : <Eye size={13} />}</button>}
              </div>
              <label className="flex items-center gap-1 text-[11px] text-slate-600" title="Se guarda cifrado y nunca se vuelve a mostrar"><input type="checkbox" checked={header.sensible} onChange={(e) => cambiarHeader(indice, { sensible: e.target.checked })} aria-label={`Header ${indice + 1} sensible`} />Sensible</label>
              <button type="button" aria-label={`Quitar header ${indice + 1}`} onClick={() => cambiar({ headers: forma.headers.filter((_, i) => i !== indice) })} className="rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"><Trash2 size={14} /></button>
            </li>
          })}</ul>
          {visibles.headers && <p className="mt-1.5 text-[11px] font-semibold text-red-600">{visibles.headers}</p>}
          <button type="button" onClick={() => cambiar({ headers: [...forma.headers, { clave: '', valor: '', sensible: false }] })} disabled={forma.headers.length >= 30} className="btn-soft mt-2 py-1.5 text-xs"><Plus size={13} />Agregar header</button>
          <p className="mt-1.5 text-[11px] text-slate-400">Los sensibles (tokens, contraseñas) se guardan cifrados y no se vuelven a mostrar; para cambiarlos escribe el valor nuevo.</p>
        </fieldset>

        <div className="grid gap-3.5 sm:grid-cols-2">
          <Campo etiqueta="Formato del cuerpo" id="conector-formato">
            <select id="conector-formato" value={forma.formato} onChange={(e) => cambiar({ formato: e.target.value as ConectorEntrada['formato'] })} className="input py-1.5 text-sm">
              <option value="json">JSON</option><option value="xml">XML</option>
            </select>
          </Campo>
          <Campo etiqueta="Estatus" id="conector-estatus">
            <select id="conector-estatus" value={forma.activo ? 'activo' : 'inactivo'} onChange={(e) => cambiar({ activo: e.target.value === 'activo' })} className="input py-1.5 text-sm">
              <option value="activo">Activo</option><option value="inactivo">Inactivo</option>
            </select>
          </Campo>
        </div>
        <div className="space-y-2 rounded-xl border border-slate-200 p-3.5">
          <label className="flex items-start gap-2 text-xs text-slate-700"><input type="checkbox" className="mt-0.5" checked={forma.envolver} onChange={(e) => cambiar({ envolver: e.target.checked })} />
            <span><span className="font-semibold">Enviar el cuerpo como texto dentro de un campo</span><span className="block text-[11px] text-slate-400">Ej. {'{"data": "<json como string>"}'}, como funciona SaveData.</span></span></label>
          {forma.envolver && <Campo etiqueta="Nombre del campo" id="conector-campo" error={visibles.campo_envoltura}>
            <input id="conector-campo" value={forma.campo_envoltura} maxLength={60} onChange={(e) => cambiar({ campo_envoltura: e.target.value })} className="input w-48 py-1.5 font-mono text-xs" />
          </Campo>}
          <label className="flex items-start gap-2 text-xs text-slate-700"><input type="checkbox" className="mt-0.5" checked={forma.validar_code} onChange={(e) => cambiar({ validar_code: e.target.checked })} />
            <span><span className="font-semibold">La respuesta trae "code" (200 = éxito, 404 = ya no existe)</span><span className="block text-[11px] text-slate-400">Como SaveData. Sin esta opción, cualquier HTTP 2xx cuenta como éxito.</span></span></label>
        </div>

        <details className="rounded-xl border border-slate-200 p-3.5" open={Boolean(prueba)}>
          <summary className="cursor-pointer text-[11px] font-bold text-slate-500">Cuerpo de ejemplo para «Probar conector»</summary>
          <textarea aria-label="Cuerpo de ejemplo" value={cuerpoEjemplo} onChange={(e) => { setCuerpoEjemplo(e.target.value); setEjemploEditado(true) }} rows={7} spellCheck={false} className="input mt-2 font-mono text-[11px]" />
          <p className="mt-1 text-[11px] text-slate-400">Se manda tal cual{forma.envolver ? `, como texto dentro de "${forma.campo_envoltura || 'data'}"` : ''}. No corresponde a ningún documento.</p>
        </details>
        {prueba && <ResultadoPruebaConector prueba={prueba} />}
        {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-700">{error}</div>}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <button type="button" className="btn-soft py-2 text-xs" disabled={ocupado !== null} onClick={() => void probar()}>{ocupado === 'probar' ? <Loader2 size={14} className="animate-spin" /> : <Send size={14} />}Probar conector</button>
          <div className="flex gap-2">
            <button type="button" className="btn-soft py-2 text-xs" disabled={ocupado !== null} onClick={onCerrar}>Cancelar</button>
            <button type="submit" className="btn-primary py-2 text-xs" disabled={ocupado !== null}>{ocupado === 'guardar' ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}{editando ? 'Guardar cambios' : 'Agregar conector'}</button>
          </div>
        </div>
      </form>
    </div>
  </div>
}

type Confirmacion = { conector: Conector; accion: 'desactivar' | 'activar' | 'eliminar' }
const PREGUNTAS: Record<Confirmacion['accion'], string> = { desactivar: '¿Deseas desactivar el conector?', activar: '¿Deseas activar el conector?', eliminar: '¿Deseas eliminar el conector?' }
const DETALLES: Record<Confirmacion['accion'], string> = {
  desactivar: 'No se le enviará nada mientras esté inactivo (si es el de por defecto, deja de serlo). Después lo puedes activar o eliminar.',
  activar: 'Volverá a recibir los envíos de los tipos de documento que lo usen.',
  eliminar: 'Se borra su configuración (incluidos los headers). Los envíos ya hechos se conservan en el historial.',
}
const EXITOS: Record<Confirmacion['accion'], string> = { desactivar: 'Conector desactivado.', activar: 'Conector activado.', eliminar: 'Conector eliminado.' }

/** Conectores (barra lateral, solo administradores): tablero y modal, con el mismo estilo que Usuarios. */
export function ConectoresSeccion({ onConectores }: { onConectores?: (conectores: Conector[]) => void }) {
  const [lista, setLista] = useState<Conector[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [aviso, setAviso] = useState<{ ok: boolean; texto: string } | null>(null)
  const [modal, setModal] = useState<{ conector: Conector | null } | null>(null)
  const [confirmacion, setConfirmacion] = useState<Confirmacion | null>(null)
  const [ocupado, setOcupado] = useState(false)
  const [version, setVersion] = useState(0)
  const recargar = useCallback(() => setVersion((valor) => valor + 1), [])

  useEffect(() => {
    let vigente = true
    conectoresApi.listar().then(({ conectores }) => { if (vigente) { setLista(conectores); setError(null); onConectores?.(conectores) } })
      .catch((motivo: unknown) => { if (vigente) setError(mensaje(motivo, 'No se pudieron cargar los conectores.')) })
    return () => { vigente = false }
  }, [version, onConectores])

  const confirmar = async () => {
    if (!confirmacion) return
    const { conector, accion } = confirmacion
    setOcupado(true)
    setAviso(null)
    try {
      if (accion === 'eliminar') await conectoresApi.eliminar(conector.id)
      else await conectoresApi.activar(conector.id, accion === 'activar')
      setAviso({ ok: true, texto: EXITOS[accion] })
      recargar()
    } catch (motivo) { setAviso({ ok: false, texto: mensaje(motivo, 'No se pudo completar la acción.') }) } finally { setOcupado(false); setConfirmacion(null) }
  }

  /** Check «Por defecto»: solo uno; al marcar otro, el backend desmarca el anterior. */
  const cambiarPorDefecto = async (conector: Conector, marcado: boolean) => {
    setOcupado(true)
    setAviso(null)
    try {
      const { conectores } = await conectoresApi.porDefecto(conector.id, marcado)
      setLista(conectores)
      onConectores?.(conectores)
      setAviso({ ok: true, texto: marcado ? `«${conector.nombre}» es ahora el conector por defecto.` : `«${conector.nombre}» ya no es el conector por defecto.` })
    } catch (motivo) { setAviso({ ok: false, texto: mensaje(motivo, 'No se pudo cambiar el conector por defecto.') }) } finally { setOcupado(false) }
  }

  const boton = (conector: Conector, accion: Confirmacion['accion'], etiqueta: string, icono: ReactNode, clase = '') =>
    <button type="button" className={`btn-soft py-1.5 text-xs ${clase}`} disabled={ocupado} aria-label={`${etiqueta} ${conector.nombre}`} onClick={() => { setAviso(null); setConfirmacion({ conector, accion }) }}>{icono}{etiqueta}</button>

  return <div className="space-y-4">
    {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>}
    {aviso && <div role={aviso.ok ? 'status' : 'alert'} className={`rounded-xl border px-4 py-3 text-sm ${aviso.ok ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : 'border-red-200 bg-red-50 text-red-700'}`}>{aviso.texto}</div>}
    <section className="panel overflow-hidden" aria-label="Tablero de conectores">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
        <div className="flex items-center gap-2 text-sm font-bold text-ink"><Plug size={16} />Conectores{lista ? <span className="text-xs font-semibold text-slate-400">({lista.length})</span> : null}</div>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={recargar} className="btn-soft py-1.5 text-xs"><RefreshCw size={14} />Actualizar</button>
          <button type="button" onClick={() => { setAviso(null); setModal({ conector: null }) }} className="btn-primary py-1.5 text-xs"><Plus size={14} />Agregar conector</button>
        </div>
      </div>
      {lista === null ? <div className="flex items-center gap-2 p-5 text-sm text-slate-400"><Loader2 size={16} className="animate-spin" />Cargando…</div>
        : lista.length === 0 ? <div className="p-5 text-sm text-slate-500">Todavía no hay conectores.</div>
        : <div className="overflow-x-auto"><table className="w-full min-w-[800px] text-left text-sm">
          <thead><tr className="border-b border-slate-100 text-[10px] font-bold uppercase tracking-[0.12em] text-slate-400">
            <th scope="col" className="px-5 py-2.5">Nombre</th><th scope="col" className="px-3 py-2.5">Destino</th><th scope="col" className="px-3 py-2.5">Cuerpo</th><th scope="col" className="px-3 py-2.5">Estatus</th><th scope="col" className="px-3 py-2.5 text-center">Por defecto</th><th scope="col" className="px-5 py-2.5 text-right">Acciones</th>
          </tr></thead>
          <tbody className="divide-y divide-slate-100">{lista.map((conector) => <tr key={conector.id} aria-label={`Conector ${conector.nombre}`} className="align-middle">
            <td className="px-5 py-3"><div className="font-semibold text-ink">{conector.nombre}</div>{conector.predeterminado && <span className="text-[10px] font-semibold text-slate-400">Configuración de siempre</span>}</td>
            <td className="max-w-[280px] px-3 py-3"><div className="flex items-center gap-1.5"><span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-bold text-slate-600">{conector.metodo}</span>
              {conector.url_efectiva ? <span className="truncate font-mono text-[11px] text-slate-600" title={conector.url_efectiva}>{conector.url_efectiva}</span> : <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-bold text-amber-800">Sin URL</span>}</div>
              {conector.usa_savedata_url && !conector.url && <div className="mt-0.5 text-[10px] text-slate-400">De SAVEDATA_URL</div>}
              {conector.headers.length > 0 && <div className="mt-0.5 text-[10px] text-slate-400">{conector.headers.length} header{conector.headers.length === 1 ? '' : 's'}{conector.headers.some((header) => header.sensible) ? ' (con sensibles)' : ''}</div>}</td>
            <td className="px-3 py-3 text-xs text-slate-600">{ETIQUETA_FORMATO[conector.formato]}{conector.envolver ? ` dentro de "${conector.campo_envoltura}"` : ''}</td>
            <td className="px-3 py-3"><span className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${conector.activo ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'}`}>{conector.activo ? 'Activo' : 'Inactivo'}</span></td>
            <td className="px-3 py-3 text-center"><input type="checkbox" className="h-4 w-4 accent-emerald-600" checked={Boolean(conector.por_defecto)} disabled={ocupado || (!conector.activo && !conector.por_defecto)}
              aria-label={`Por defecto: ${conector.nombre}`} title={conector.activo ? 'A este conector se envía cuando el tipo de documento no elige uno' : 'Activa el conector para marcarlo por defecto'}
              onChange={(evento) => void cambiarPorDefecto(conector, evento.target.checked)} /></td>
            <td className="px-5 py-3"><div className="flex flex-wrap justify-end gap-1.5">
              {/* Activo: Editar y Desactivar. Inactivo: Editar, Activar y Eliminar. */}
              <button type="button" className="btn-soft py-1.5 text-xs" disabled={ocupado} aria-label={`Editar ${conector.nombre}`} onClick={() => { setAviso(null); setModal({ conector }) }}><Pencil size={13} />Editar</button>
              {conector.activo ? boton(conector, 'desactivar', 'Desactivar', <ZapOff size={13} />) : <>{boton(conector, 'activar', 'Activar', <Zap size={13} />)}{boton(conector, 'eliminar', 'Eliminar', <Trash2 size={13} />, 'text-red-700')}</>}
            </div></td>
          </tr>)}</tbody>
        </table></div>}
    </section>
    {modal && <ModalConector conector={modal.conector} onCerrar={() => setModal(null)} onGuardado={(texto) => { setModal(null); setAviso({ ok: true, texto }); recargar() }} />}
    {confirmacion && <ConfirmarSiNo pregunta={PREGUNTAS[confirmacion.accion]} ocupado={ocupado} onSi={() => void confirmar()} onNo={() => setConfirmacion(null)}
      detalle={<><span className="font-semibold text-ink">{confirmacion.conector.nombre}</span>. {DETALLES[confirmacion.accion]}</>} />}
  </div>
}
