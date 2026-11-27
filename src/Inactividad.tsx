/**
 * Cierre de sesión por inactividad (Fase 1), lado del navegador.
 *
 * - El backend manda en cada respuesta ``X-Nexora-Vence-En`` (segundos que le quedan a la sesión); ``sesionFetch`` lo
 *   publica con ``EVENTO_VENCE_EN`` y aquí se guarda la hora de vencimiento.
 * - La actividad local del usuario (teclado, clics, rueda, scroll, toques) cuenta aunque no haga peticiones: como
 *   mucho una vez por minuto se llama a ``POST /api/acceso/seguir``. Así nadie pierde la sesión mientras captura o
 *   corrige una tabla sin guardar. Las consultas automáticas no renuevan (las marca ``automatica()``).
 * - 1 minuto antes de vencer aparece el aviso con "Seguir conectado". Al vencer se llama a ``onVencida`` (que escribe
 *   los borradores locales y manda al login).
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { Clock } from 'lucide-react'
import { accesoApi } from './services/accesoApi'
import { EVENTO_VENCE_EN } from './services/sesionFetch'

export const SEGUNDOS_AVISO = 60
export const MS_ENTRE_RENOVACIONES = 60_000
export const EVENTOS_ACTIVIDAD = ['keydown', 'pointerdown', 'wheel', 'scroll', 'touchstart'] as const

type Props = {
  onVencida: () => void
  onCerrarSesion: () => void
  /** Para pruebas: la llamada que renueva la sesión. */
  seguir?: () => Promise<{ vence_en: number | null }>
}

export function AvisoInactividad({ onVencida, onCerrarSesion, seguir = accesoApi.seguir }: Props) {
  const [vence, setVence] = useState<number | null>(null)
  const [restante, setRestante] = useState<number | null>(null)
  const ultimaRenovacion = useRef(0)
  const vencida = useRef(false)
  const alVencer = useRef(onVencida)
  alVencer.current = onVencida

  const fijarVencimiento = useCallback((segundos: number) => {
    if (vencida.current || !Number.isFinite(segundos)) return
    setVence(Date.now() + segundos * 1000)
  }, [])

  // Lo que dice el backend en cada respuesta (también en las consultas automáticas, que no renuevan).
  useEffect(() => {
    const alRecibir = (evento: Event) => fijarVencimiento(Number((evento as CustomEvent<number>).detail))
    window.addEventListener(EVENTO_VENCE_EN, alRecibir)
    return () => window.removeEventListener(EVENTO_VENCE_EN, alRecibir)
  }, [fijarVencimiento])

  const renovar = useCallback(async (forzar: boolean) => {
    if (vencida.current) return
    const ahora = Date.now()
    if (!forzar && ahora - ultimaRenovacion.current < MS_ENTRE_RENOVACIONES) return
    ultimaRenovacion.current = ahora
    try {
      const respuesta = await seguir()
      if (typeof respuesta?.vence_en === 'number') fijarVencimiento(respuesta.vence_en)
    } catch {
      // Un 401 de sesión ya lo atiende sesionFetch (manda al login); otros errores (sin red) no cambian nada.
    }
  }, [seguir, fijarVencimiento])

  // Actividad local: cuenta aunque no haya peticiones (máximo una renovación por minuto).
  useEffect(() => {
    const alActuar = () => { void renovar(false) }
    for (const tipo of EVENTOS_ACTIVIDAD) window.addEventListener(tipo, alActuar, { capture: true, passive: true })
    return () => { for (const tipo of EVENTOS_ACTIVIDAD) window.removeEventListener(tipo, alActuar, { capture: true }) }
  }, [renovar])

  // Cuenta regresiva: con la hora de vencimiento (no con un contador) para no desfasarse si la pestaña duerme.
  useEffect(() => {
    if (vence === null) return
    const revisar = () => {
      const segundos = Math.ceil((vence - Date.now()) / 1000)
      setRestante(segundos)
      if (segundos <= 0 && !vencida.current) {
        vencida.current = true
        alVencer.current()
      }
    }
    revisar()
    const temporizador = window.setInterval(revisar, 1000)
    return () => window.clearInterval(temporizador)
  }, [vence])

  if (restante === null || restante > SEGUNDOS_AVISO || restante <= 0) return null
  return <div className="fixed inset-0 z-[60] flex items-center justify-center bg-ink/60 p-4">
    <div role="alertdialog" aria-modal="true" aria-labelledby="titulo-inactividad" aria-describedby="texto-inactividad" className="w-full max-w-sm rounded-2xl bg-white p-5 shadow-2xl">
      <div className="flex items-center gap-2"><Clock size={18} className="text-amber-600" /><div id="titulo-inactividad" className="font-display text-lg font-bold text-ink">Tu sesión está por cerrarse</div></div>
      <p id="texto-inactividad" className="mt-2 text-sm leading-6 text-slate-600">Por inactividad, la sesión se cerrará en <strong>{restante} s</strong>. Los cambios sin guardar se conservan como borrador en este navegador.</p>
      <div className="mt-4 flex flex-wrap justify-end gap-2">
        <button type="button" className="btn-soft px-3 py-2 text-sm" onClick={onCerrarSesion}>Cerrar sesión</button>
        <button type="button" autoFocus className="btn-primary px-3 py-2 text-sm" onClick={() => void renovar(true)}>Seguir conectado</button>
      </div>
    </div>
  </div>
}
