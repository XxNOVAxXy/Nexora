import { useEffect, useState } from 'react'
import { Check, Plus } from 'lucide-react'
import { siniestrosApi, type TipoSiniestro } from './services/tiposDocumentoApi'
import { EditorCuerpo } from './EditorCuerpo'

type Avisos = { onNotice: (texto: string) => void; onError: (texto: string) => void }

const mensaje = (error: unknown, otro: string) => (error instanceof Error ? error.message : otro)
const lineas = (texto: string) => [...new Set(texto.split(/[\n,]/).map((linea) => linea.trim()).filter(Boolean))]
const renglones = (texto: string) => [...new Set(texto.split('\n').map((linea) => linea.trim()).filter(Boolean))]

/**
 * Catálogo de tipos de siniestro del «Aviso de siniestro» (solo administradores): la estructura es por TIPO DE
 * SINIESTRO, no por aseguradora. Cada tipo tiene palabras clave (asunto o cuerpo del correo), activo/inactivo y su
 * plantilla versionada. Sin plantilla, el primer aviso de ese tipo la crea como v1 con las etiquetas del correo.
 */
/** ``tipo``: el tipo de documento «Aviso de siniestro»; con él, cada tipo de siniestro muestra su propio envío (conector y estructura). */
export function CatalogoSiniestros({ onNotice, onError, tipo }: Avisos & { tipo?: { id: string; nombre: string; codigo: string } }) {
  const [lista, setLista] = useState<TipoSiniestro[] | null>(null)
  const [elegido, setElegido] = useState<string | null>(null)
  const [nuevo, setNuevo] = useState(false)

  useEffect(() => {
    let vivo = true
    siniestrosApi.listar().then((respuesta) => { if (vivo) { setLista(respuesta.tipos_siniestro); setElegido((actual) => actual ?? respuesta.tipos_siniestro[0]?.id ?? null) } })
      .catch((error) => { if (vivo) { setLista([]); onError(mensaje(error, 'No se pudo leer el catálogo de tipos de siniestro.')) } })
    return () => { vivo = false }
  }, [onError])

  const actual = lista?.find((item) => item.id === elegido) ?? null
  const recibir = (respuesta: { tipos_siniestro: TipoSiniestro[]; tipo_siniestro?: TipoSiniestro }, aviso: string) => {
    setLista(respuesta.tipos_siniestro)
    if (respuesta.tipo_siniestro) setElegido(respuesta.tipo_siniestro.id)
    setNuevo(false)
    onNotice(aviso)
  }

  return <section className="panel p-5" aria-label="Tipos de siniestro">
    <div className="mb-1 flex items-center justify-between gap-2">
      <div className="text-xs font-bold text-ink">Tipos de siniestro</div>
      <button type="button" onClick={() => setNuevo(true)} className="btn-secondary py-1 text-xs"><Plus size={13} />Nuevo tipo de siniestro</button>
    </div>
    <p className="mb-3 text-[11px] text-slate-500">La plantilla de cada aviso depende del tipo de siniestro, no de la aseguradora. Se detecta por las palabras clave en el asunto y luego en el cuerpo; si ninguna coincide, va a «Sin clasificar». Gemini llena los campos de la plantilla por su significado y deja vacío lo que no encuentra.</p>
    {lista === null ? <p className="text-xs text-slate-400">Cargando…</p> : <>
      <div role="group" aria-label="Catálogo" className="mb-3 flex flex-wrap gap-2">
        {lista.map((item) => <button key={item.id} type="button" aria-pressed={item.id === elegido && !nuevo} onClick={() => { setElegido(item.id); setNuevo(false) }}
          className={`rounded-lg border px-3 py-1.5 text-left text-xs ${item.id === elegido && !nuevo ? 'border-coral bg-coral/5' : 'border-slate-200'}`}>
          <span className="font-bold text-ink">{item.nombre}</span>
          <span className="ml-1 text-[10px] text-slate-500">{item.version_activa ? `v${item.version_activa} · ${item.campos.length} campos` : 'sin plantilla'}{item.activo ? '' : ' · inactivo'}</span>
        </button>)}
      </div>
      {nuevo ? <DatosSiniestro key="nuevo" onCancelar={() => setNuevo(false)} onGuardar={async (datos) => {
        try { recibir(await siniestrosApi.crear(datos), `Tipo de siniestro «${datos.nombre}» creado.`) } catch (error) { onError(mensaje(error, 'No se pudo crear el tipo de siniestro.')) }
      }} />
        : actual && <div className="space-y-4">
          <DatosSiniestro key={`datos-${actual.id}`} tipo={actual} onGuardar={async (datos) => {
            try { recibir(await siniestrosApi.editar(actual.id, datos), `Tipo de siniestro «${datos.nombre}» guardado.`) } catch (error) { onError(mensaje(error, 'No se pudo guardar el tipo de siniestro.')) }
          }} />
          <PlantillaSiniestro key={`plantilla-${actual.id}-${actual.version_activa ?? 0}-${actual.versiones.length}`} tipo={actual}
            onGuardar={async (campos, nota) => {
              try { recibir(await siniestrosApi.nuevaVersion(actual.id, campos, nota), `Plantilla de «${actual.nombre}» guardada como versión nueva.`) } catch (error) { onError(mensaje(error, 'No se pudo guardar la plantilla.')) }
            }}
            onActivar={async (numero) => {
              try { recibir(await siniestrosApi.activarVersion(actual.id, numero), `«${actual.nombre}» usa la v${numero}.`) } catch (error) { onError(mensaje(error, 'No se pudo cambiar la versión.')) }
            }} />
          {/* Se vuelve a montar al cambiar la plantilla: «Campo del documento» ofrece los campos de la versión activa. */}
          {tipo && <EditorCuerpo key={`cuerpo-${tipo.id}-${actual.id}-${actual.version_activa ?? 0}`} tipo={tipo} siniestro={{ id: actual.id, nombre: actual.nombre }} onNotice={onNotice} onError={onError} />}
        </div>}
    </>}
  </section>
}

function DatosSiniestro({ tipo, onGuardar, onCancelar }: { tipo?: TipoSiniestro; onGuardar: (datos: { nombre: string; palabras_clave: string[]; activo: boolean }) => Promise<void>; onCancelar?: () => void }) {
  const [nombre, setNombre] = useState(tipo?.nombre ?? '')
  const [palabras, setPalabras] = useState((tipo?.palabras_clave ?? []).join('\n'))
  const [activo, setActivo] = useState(tipo?.activo ?? true)
  const [guardando, setGuardando] = useState(false)
  const lista = lineas(palabras)
  const cambio = !tipo || nombre.trim() !== tipo.nombre || lista.join('\n') !== tipo.palabras_clave.join('\n') || activo !== tipo.activo
  const guardar = async () => { setGuardando(true); try { await onGuardar({ nombre: nombre.trim(), palabras_clave: lista, activo }) } finally { setGuardando(false) } }
  return <div className="grid gap-3 sm:grid-cols-2" aria-label={tipo ? `Datos de ${tipo.nombre}` : 'Nuevo tipo de siniestro'}>
    <label className="text-[11px] font-bold text-slate-500">Nombre del tipo de siniestro<input aria-label="Nombre del tipo de siniestro" value={nombre} maxLength={80} onChange={(event) => setNombre(event.target.value)} placeholder="Robo total" className="input mt-1 py-1.5 text-xs" /></label>
    <label className="flex items-center gap-2 self-end text-[11px] font-bold text-slate-500"><input type="checkbox" aria-label="Activo" checked={activo} disabled={tipo?.sistema} onChange={(event) => setActivo(event.target.checked)} />Activo{tipo?.sistema ? ' (recibe los avisos sin tipo; no se desactiva)' : ''}</label>
    {tipo?.sistema ? <p className="text-[11px] text-slate-400 sm:col-span-2">«Sin clasificar» no tiene palabras clave: recibe los avisos en los que no coincide ningún otro tipo.</p>
      : <label className="text-[11px] font-bold text-slate-500 sm:col-span-2">Palabras clave de detección (una por renglón)<textarea aria-label="Palabras clave del tipo de siniestro" value={palabras} rows={3} onChange={(event) => setPalabras(event.target.value)} placeholder={'colisión\nchoque'} className="input mt-1 py-1.5 text-xs" /><span className="mt-0.5 block font-normal text-slate-400">Se buscan en el asunto y luego en el cuerpo del correo, sin distinguir mayúsculas ni acentos.</span></label>}
    <div className="flex gap-2 sm:col-span-2">
      <button type="button" onClick={() => void guardar()} disabled={guardando || !nombre.trim() || !cambio} className="btn-primary"><Check size={14} />{tipo ? 'Guardar tipo de siniestro' : 'Crear tipo de siniestro'}</button>
      {onCancelar && <button type="button" onClick={onCancelar} className="btn-secondary">Cancelar</button>}
    </div>
  </div>
}

function PlantillaSiniestro({ tipo, onGuardar, onActivar }: { tipo: TipoSiniestro; onGuardar: (campos: string[], nota: string | null) => Promise<void>; onActivar: (numero: number) => Promise<void> }) {
  const [texto, setTexto] = useState(tipo.campos.map((campo) => campo.nombre).join('\n'))
  const [nota, setNota] = useState('')
  const [guardando, setGuardando] = useState(false)
  const campos = renglones(texto)
  const cambio = campos.length > 0 && campos.join('\n') !== tipo.campos.map((campo) => campo.nombre).join('\n')
  const guardar = async () => { setGuardando(true); try { await onGuardar(campos, nota.trim() || null) } finally { setGuardando(false) } }
  return <div aria-label={`Plantilla de ${tipo.nombre}`}>
    <div className="mb-1 text-[11px] font-bold text-slate-500">Plantilla {tipo.version_activa ? `(v${tipo.version_activa} activa)` : '(sin plantilla)'}</div>
    {!tipo.version_activa && <p className="mb-2 text-[11px] text-amber-700">Sin plantilla: el primer aviso de este tipo la crea como v1 con las etiquetas del correo. También puedes escribirla aquí.</p>}
    <textarea aria-label="Campos de la plantilla" value={texto} rows={Math.min(12, Math.max(4, campos.length + 1))} onChange={(event) => setTexto(event.target.value)} placeholder={'Número de siniestro\nPóliza\nConductor'} className="input py-1.5 text-xs" />
    <span className="mt-0.5 block text-[11px] text-slate-400">Un campo por renglón. Guardar crea la versión siguiente y la deja activa; las anteriores no se borran.</span>
    <div className="mt-2 flex flex-wrap items-center gap-2">
      <input aria-label="Nota de la versión" value={nota} maxLength={300} onChange={(event) => setNota(event.target.value)} placeholder="Qué cambió (opcional)" className="input w-64 py-1.5 text-xs" />
      <button type="button" onClick={() => void guardar()} disabled={guardando || !cambio} className="btn-primary"><Check size={14} />Guardar como versión nueva</button>
    </div>
    {tipo.versiones.length > 0 && <ul className="mt-3 space-y-1" aria-label={`Versiones de ${tipo.nombre}`}>
      {tipo.versiones.map((version) => <li key={version.numero} className="flex flex-wrap items-center gap-2 text-[11px] text-slate-600">
        <span className="font-bold">v{version.numero}</span>
        <span>{version.campos.length} campos · {version.origen === 'ia' ? 'creada por la IA' : 'manual'}{version.nota ? ` · ${version.nota}` : ''}</span>
        {version.numero === tipo.version_activa ? <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-bold text-emerald-700">Activa</span>
          : <button type="button" onClick={() => void onActivar(version.numero)} className="font-bold text-coral hover:underline">Usar v{version.numero}</button>}
      </li>)}
    </ul>}
  </div>
}
