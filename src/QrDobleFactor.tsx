import { useEffect, useState, type CSSProperties } from 'react'
import { Maximize2, X } from 'lucide-react'

/**
 * Ancho en píxeles CSS para que cada píxel del PNG ocupe un número ENTERO de píxeles físicos de la pantalla.
 *
 * Con escala de Windows al 125 % o 150 % (devicePixelRatio 1.25 / 1.5), mostrar el PNG a su tamaño "natural" en píxeles
 * CSS lo reescala por 1.25 o 1.5: los módulos quedan de anchos distintos y los escáneres fallan. Aquí cada píxel del PNG
 * ocupa `veces` píxeles físicos exactos.
 */
export function anchoCss(anchoPng: number, dpr: number, veces: number): number {
  return (anchoPng * Math.max(1, Math.floor(veces))) / (dpr > 0 ? dpr : 1)
}

/** En línea: el mayor múltiplo entero que no pase del tamaño natural (1 a 100 %, 1 a 125 % y 150 %, 2 a 200 %). */
export function vecesEnLinea(dpr: number): number {
  return Math.max(1, Math.floor(dpr))
}

/** Ampliado: el mayor múltiplo entero que quepa en el 85 % del lado corto de la ventana. */
export function vecesAmpliado(anchoPng: number, dpr: number, anchoVentana: number, altoVentana: number): number {
  return Math.max(1, Math.floor((Math.min(anchoVentana, altoVentana) * 0.85 * dpr) / anchoPng))
}

// Sin nada que cambie los píxeles: ni filtros, opacidad, transformaciones, animaciones, modo oscuro ni alto contraste.
const ESTILO_QR: CSSProperties = {
  imageRendering: 'pixelated', filter: 'none', opacity: 1, transform: 'none', animation: 'none', transition: 'none',
  colorScheme: 'light', forcedColorAdjust: 'none', backgroundColor: '#ffffff', display: 'block', maxWidth: 'none', maxHeight: 'none',
}
const FONDO_BLANCO: CSSProperties = { backgroundColor: '#ffffff', colorScheme: 'light', forcedColorAdjust: 'none', overflow: 'visible' }

function useDpr(): number {
  const [dpr, setDpr] = useState(() => (typeof window === 'undefined' ? 1 : window.devicePixelRatio || 1))
  useEffect(() => {
    // El zoom del navegador y mover la ventana a otro monitor cambian el devicePixelRatio.
    const actualizar = () => setDpr(window.devicePixelRatio || 1)
    window.addEventListener('resize', actualizar)
    const consulta = window.matchMedia?.(`(resolution: ${window.devicePixelRatio || 1}dppx)`)
    consulta?.addEventListener?.('change', actualizar)
    return () => { window.removeEventListener('resize', actualizar); consulta?.removeEventListener?.('change', actualizar) }
  }, [dpr])
  return dpr
}

/** QR del doble factor: nítido a cualquier escala, sobre fondo blanco propio, con «Ampliar» para escanear desde el monitor. */
export function QrDobleFactor({ src }: { src: string }) {
  const dpr = useDpr()
  const [anchoPng, setAnchoPng] = useState<number | null>(null)
  const [ampliado, setAmpliado] = useState(false)
  const [ventana, setVentana] = useState(() => ({ ancho: window.innerWidth, alto: window.innerHeight }))

  useEffect(() => {
    if (!ampliado) return
    const cerrarConEsc = (evento: KeyboardEvent) => { if (evento.key === 'Escape') setAmpliado(false) }
    const medir = () => setVentana({ ancho: window.innerWidth, alto: window.innerHeight })
    window.addEventListener('keydown', cerrarConEsc)
    window.addEventListener('resize', medir)
    medir()
    return () => { window.removeEventListener('keydown', cerrarConEsc); window.removeEventListener('resize', medir) }
  }, [ampliado])

  // Hasta conocer el tamaño del PNG se pinta a su tamaño natural.
  const ancho = anchoPng ? anchoCss(anchoPng, dpr, vecesEnLinea(dpr)) : undefined
  const anchoGrande = anchoPng ? anchoCss(anchoPng, dpr, vecesAmpliado(anchoPng, dpr, ventana.ancho, ventana.alto)) : undefined

  return <div className="space-y-2">
    <div className="inline-block rounded-lg border border-slate-200" style={FONDO_BLANCO}>
      <img src={src} alt="Código QR para la app autenticadora" data-testid="qr-doble-factor" draggable={false}
        onLoad={(evento) => setAnchoPng(evento.currentTarget.naturalWidth || null)}
        style={{ ...ESTILO_QR, ...(ancho ? { width: `${ancho}px`, height: `${ancho}px` } : {}) }} />
    </div>
    <div><button type="button" className="btn-soft py-1.5 text-xs" onClick={() => setAmpliado(true)}><Maximize2 size={13} />Ampliar</button></div>
    {ampliado && <div role="dialog" aria-modal="true" aria-label="Código QR ampliado" data-testid="qr-ampliado"
      className="fixed inset-0 z-[100] flex flex-col items-center justify-center gap-4" style={FONDO_BLANCO} onClick={() => setAmpliado(false)}>
      <img src={src} alt="Código QR ampliado para la app autenticadora" data-testid="qr-doble-factor-ampliado" draggable={false}
        onClick={(evento) => evento.stopPropagation()}
        style={{ ...ESTILO_QR, ...(anchoGrande ? { width: `${anchoGrande}px`, height: `${anchoGrande}px` } : {}) }} />
      <button type="button" className="btn-soft py-1.5 text-xs" onClick={() => setAmpliado(false)}><X size={13} />Cerrar</button>
    </div>}
  </div>
}
