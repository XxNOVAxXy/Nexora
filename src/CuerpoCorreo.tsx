/**
 * "Cuerpo del correo" (Fase 3): cuando los datos vienen en el HTML del correo, el backend lo expone como un adjunto
 * más (``cuerpo-html``) ya limpio (sin scripts, estilos remotos, enlaces ni imágenes remotas).
 *
 * El visor lo muestra en un iframe con ``sandbox=""`` (sin scripts, sin formularios, sin el origen de Nexora) y el
 * documento trae su propia CSP (``default-src 'none'; img-src data:``): nada se ejecuta ni se carga de fuera.
 */
import { useEffect, useState } from 'react'
import { Loader2 } from 'lucide-react'

export const ID_CUERPO = 'cuerpo-html'
export const NOMBRE_CUERPO = 'Cuerpo del correo.html'
const MARCA = '<!-- nexora:cuerpo-del-correo'

type ConId = { id?: string; partId?: string; cuerpo?: boolean }

export const esCuerpoCorreo = (adjunto: ConId) => Boolean(adjunto.cuerpo) || adjunto.id === ID_CUERPO || adjunto.partId === ID_CUERPO

export function VisorCuerpoCorreo({ url, className = 'h-full min-h-[520px] w-full' }: { url: string; className?: string }) {
  const [html, setHtml] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    setHtml(null)
    setError(null)
    void fetch(url, { signal: controller.signal }).then(async (response) => {
      if (!response.ok) throw new Error(`No se pudo cargar el cuerpo del correo (${response.status}).`)
      const texto = await response.text()
      if (controller.signal.aborted) return
      // Solo se muestra el documento que armó el backend (limpio); cualquier otra cosa no se pinta.
      if (!texto.startsWith(MARCA)) throw new Error('El cuerpo del correo no tiene el formato esperado.')
      setHtml(texto)
    }).catch((motivo: unknown) => {
      if (controller.signal.aborted) return
      setError(motivo instanceof Error ? motivo.message : 'No se pudo mostrar el cuerpo del correo.')
    })
    return () => controller.abort()
  }, [url])
  if (error) return <div role="alert" className="m-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>
  if (html === null) return <div className="flex items-center justify-center gap-2 p-8 text-sm text-slate-400"><Loader2 size={16} className="animate-spin" />Cargando el cuerpo del correo…</div>
  return <iframe title="Cuerpo del correo" sandbox="" referrerPolicy="no-referrer" srcDoc={html} className={`border-0 bg-white ${className}`} />
}
