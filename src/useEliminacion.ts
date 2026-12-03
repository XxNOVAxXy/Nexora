import { useCallback, useEffect, useRef, useState } from 'react'
import { ejecutarEliminacion, LIMITE_ELIMINAR_MS, type ResultadoEliminacion } from './services/savedataApi'

/**
 * Una eliminación a la vez, cancelable y con tiempo máximo. El bloqueo es síncrono (ref): dos clics seguidos, antes de
 * que React vuelva a pintar, mandan una sola petición. No bloquea nada más de la pantalla.
 */
export function useEliminacion() {
  const [eliminando, setEliminando] = useState<string | null>(null)
  const bloqueo = useRef<string | null>(null)
  const control = useRef<AbortController | null>(null)
  useEffect(() => () => control.current?.abort('cancelado'), [])

  const eliminar = useCallback(async (clave: string, messageId: string, partId: string): Promise<ResultadoEliminacion | null> => {
    if (bloqueo.current !== null) return null
    bloqueo.current = clave
    setEliminando(clave)
    const controller = new AbortController()
    control.current = controller
    const temporizador = window.setTimeout(() => controller.abort('tiempo'), LIMITE_ELIMINAR_MS)
    try {
      return await ejecutarEliminacion(messageId, partId, controller.signal)
    } finally {
      window.clearTimeout(temporizador)
      bloqueo.current = null
      control.current = null
      setEliminando(null)
    }
  }, [])
  const cancelar = useCallback(() => control.current?.abort('cancelado'), [])
  return { eliminando, eliminar, cancelar }
}
