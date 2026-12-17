import { useEffect, useState } from 'react'
import { ListPlus, Loader2 } from 'lucide-react'
import { plantillaConNuevos } from './services/avisoSiniestro'
import { plantillasSiniestroApi, siniestrosApi, type PlantillaSiniestro } from './services/tiposDocumentoApi'

type EstadoPlantillas = { lista: PlantillaSiniestro[] | null; error: string | null }

let cache: Promise<PlantillaSiniestro[]> | null = null

/** Las plantillas de los tipos de siniestro (una sola lectura por sesión; ``recargar`` la repite). */
export function usePlantillasSiniestro(activo: boolean): EstadoPlantillas & { recargar: () => Promise<PlantillaSiniestro[]> } {
  const [estado, setEstado] = useState<EstadoPlantillas>({ lista: null, error: null })
  const cargar = (forzar: boolean) => {
    if (forzar || !cache) cache = plantillasSiniestroApi.listar().catch((error: unknown) => { cache = null; throw error })
    return cache
  }
  useEffect(() => {
    if (!activo) return
    let vivo = true
    cargar(false).then((lista) => { if (vivo) setEstado({ lista, error: null }) })
      .catch((error: unknown) => { if (vivo) setEstado({ lista: null, error: error instanceof Error ? error.message : 'No se pudieron leer los tipos de siniestro.' }) })
    return () => { vivo = false }
  }, [activo])
  const recargar = async () => {
    const lista = await cargar(true)
    setEstado({ lista, error: null })
    return lista
  }
  return { ...estado, recargar }
}

/** Solo para las pruebas: olvida las plantillas leídas. */
export function olvidarPlantillasSiniestro() { cache = null }

type Props = {
  plantillas: PlantillaSiniestro[] | null
  error: string | null
  /** Tipo de siniestro del documento (detectado o elegido), o null. */
  actual: { id: string; nombre: string; metodo?: string } | null
  habilitado: boolean
  onElegir: (plantilla: PlantillaSiniestro) => void
  /** Nombres de los datos del documento que la plantilla no tiene. */
  fuera: string[]
  /** Tras agregar campos a la plantilla: recarga las plantillas y vuelve a aplicar la del documento. */
  onPlantillaActualizada: () => Promise<void>
}

/**
 * «Tipo de siniestro» del Aviso de siniestro: elegirlo carga los campos de su plantilla en «Datos del documento» y es
 * la estructura y el conector con que se envía. Si se detectó en el correo, aparece elegido y se puede cambiar.
 */
export function SelectorSiniestro({ plantillas, error, actual, habilitado, onElegir, fuera, onPlantillaActualizada }: Props) {
  const [agregando, setAgregando] = useState(false)
  const [aviso, setAviso] = useState<{ tipo: 'ok' | 'error'; texto: string } | null>(null)
  const plantilla = plantillas?.find((item) => item.id === actual?.id) ?? null
  const elegir = (id: string) => {
    const elegida = plantillas?.find((item) => item.id === id)
    if (elegida) onElegir(elegida)
    setAviso(null)
  }
  const agregarAPlantilla = async () => {
    if (!plantilla || fuera.length === 0) return
    setAgregando(true)
    setAviso(null)
    try {
      await siniestrosApi.nuevaVersion(plantilla.id, plantillaConNuevos(plantilla, fuera), `Campos agregados desde la captura de un aviso: ${fuera.join(', ')}.`)
      await onPlantillaActualizada()
      setAviso({ tipo: 'ok', texto: `Se agregaron a la plantilla de ${plantilla.nombre} (nueva versión). Para que la estructura del cuerpo los use, ábrela y pulsa «Agregar campos nuevos de la plantilla».` })
    } catch (fallo) {
      const texto = fallo instanceof Error ? fallo.message : ''
      setAviso({ tipo: 'error', texto: /403|permiso|administrador/i.test(texto) ? 'Solo un administrador puede cambiar la plantilla del tipo de siniestro.' : texto || 'No se pudo agregar a la plantilla.' })
    } finally {
      setAgregando(false)
    }
  }
  const metodo = actual?.metodo === 'palabras' ? 'detectado en el correo' : actual?.metodo === 'ia' ? 'detectado por la IA' : actual?.metodo === 'sin_coincidencia' ? 'sin palabras clave en el correo' : actual ? 'elegido a mano' : null

  return <div className="mb-3 rounded-lg border border-slate-200 bg-slate-50/60 p-2.5" data-testid="selector-siniestro">
    <label className="flex flex-wrap items-center gap-2">
      <span className="text-[11px] font-bold text-slate-600">Tipo de siniestro</span>
      <select aria-label="Tipo de siniestro" className="input max-w-[16rem] py-1 text-xs" value={actual?.id ?? ''} disabled={!habilitado || !plantillas} onChange={(evento) => elegir(evento.target.value)}>
        {!actual && <option value="">Elige el tipo de siniestro…</option>}
        {actual && !plantilla && <option value={actual.id}>{actual.nombre} (ya no está en el catálogo)</option>}
        {(plantillas ?? []).map((item) => <option key={item.id} value={item.id}>{item.nombre}{item.campos.length ? ` · ${item.campos.length} campos` : ' · sin plantilla'}</option>)}
      </select>
      {metodo && <span className="text-[10px] text-slate-400">{metodo}</span>}
      {!plantillas && !error && <Loader2 size={12} className="animate-spin text-slate-400" />}
    </label>
    {error && <p role="alert" className="mt-1 text-[11px] text-red-700">{error}</p>}
    {!actual && plantillas && <p className="mt-1 text-[11px] text-slate-500">Al elegirlo se cargan los campos de su plantilla y el envío usa su estructura y su conector.</p>}
    {fuera.length > 0 && plantilla && <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-amber-800">
      <span>{fuera.length === 1 ? '1 dato no está' : `${fuera.length} datos no están`} en la plantilla de {plantilla.nombre}: se envían al final del cuerpo, marcados «agregado automáticamente».</span>
      <button type="button" onClick={() => void agregarAPlantilla()} disabled={agregando || !habilitado} className="btn-soft px-2 py-1 text-[11px]">{agregando ? <Loader2 size={11} className="animate-spin" /> : <ListPlus size={11} />}Agregar a la plantilla</button>
    </div>}
    {aviso && <p role={aviso.tipo === 'error' ? 'alert' : 'status'} className={`mt-1 text-[11px] ${aviso.tipo === 'error' ? 'text-red-700' : 'text-emerald-700'}`}>{aviso.texto}</p>}
  </div>
}
