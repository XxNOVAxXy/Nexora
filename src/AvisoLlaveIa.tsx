import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { KeyRound } from 'lucide-react'
import { geminiApi, type GeminiStatus } from './services/geminiApi'

/** Cada cuánto se vuelve a consultar el estado de la llave (el ciclo automático puede marcarla en cualquier momento). */
export const INTERVALO_ESTADO_IA_MS = 60_000
/** Configuración de IA avisa con este evento cuando guarda: el aviso se actualiza sin esperar la siguiente consulta. */
export const EVENTO_ESTADO_IA = 'nexora:estado-ia'

export const avisarEstadoIa = (estado: GeminiStatus) => window.dispatchEvent(new CustomEvent<GeminiStatus>(EVENTO_ESTADO_IA, { detail: estado }))

/**
 * Aviso persistente en todas las pantallas cuando el proveedor de IA rechazó la API key (401/403): no se puede cerrar;
 * se quita solo cuando se guarda otra key o una llamada vuelve a funcionar. Si el usuario no puede ver el estado de la
 * IA (403 del backend) no se muestra nada.
 */
export function AvisoLlaveIa() {
  const [estado, setEstado] = useState<GeminiStatus | null>(null)

  useEffect(() => {
    let activo = true
    const consultar = () => {
      Promise.resolve().then(() => geminiApi.status()).then((valor) => { if (activo && valor) setEstado(valor) }).catch(() => undefined)
    }
    const alGuardar = (evento: Event) => { const valor = (evento as CustomEvent<GeminiStatus>).detail; if (valor) setEstado(valor) }
    consultar()
    const intervalo = window.setInterval(consultar, INTERVALO_ESTADO_IA_MS)
    window.addEventListener(EVENTO_ESTADO_IA, alGuardar)
    return () => { activo = false; window.clearInterval(intervalo); window.removeEventListener(EVENTO_ESTADO_IA, alGuardar) }
  }, [])

  if (estado?.estado !== 'llave_invalida') return null
  return <div role="alert" data-testid="aviso-llave-ia" className="mb-5 flex flex-wrap items-start justify-between gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
    <span className="flex items-start gap-2"><KeyRound size={17} className="mt-0.5 shrink-0" /><span><strong>Llave inválida:</strong> el proveedor de IA rechazó la API key (401/403). La extracción con IA no funcionará hasta corregirla.{estado.maskedKey ? <> Key guardada: {estado.maskedKey}.</> : null}</span></span>
    <Link to="/configuracion/ia" className="text-xs font-semibold text-red-700 hover:underline">Ir a Configuración de IA</Link>
  </div>
}
