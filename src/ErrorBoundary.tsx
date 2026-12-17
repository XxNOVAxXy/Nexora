import { Component, type ErrorInfo, type ReactNode } from 'react'
import { CircleAlert, RefreshCw } from 'lucide-react'

type Props = {
  /** Qué parte de la pantalla protege («la revisión del documento», «el envío»…), para el mensaje. */
  zona: string
  children: ReactNode
}

type Estado = { error: Error | null }

/**
 * Si algo dentro falla al pintarse, muestra un aviso con «Volver a cargar» en lugar de dejar la pantalla en blanco.
 * El resto de la página sigue funcionando. El detalle va a la consola del navegador (nunca datos del documento en pantalla).
 */
export class ErrorBoundary extends Component<Props, Estado> {
  state: Estado = { error: null }

  static getDerivedStateFromError(error: Error): Estado {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error(`Error al mostrar ${this.props.zona}:`, error, info.componentStack)
  }

  private reintentar = () => this.setState({ error: null })

  render() {
    if (!this.state.error) return this.props.children
    return <div role="alert" className="panel border-red-200 bg-red-50 p-5 text-sm text-red-800">
      <div className="flex items-start gap-2"><CircleAlert size={18} className="mt-0.5 shrink-0" /><div>
        <div className="font-bold">No se pudo mostrar {this.props.zona}.</div>
        <p className="mt-1 text-xs leading-5">Lo que ya guardaste no se perdió. Vuelve a cargar esta sección; si el problema sigue, recarga la página.</p>
        <button type="button" onClick={this.reintentar} className="btn-soft mt-3"><RefreshCw size={14} />Volver a cargar</button>
      </div></div>
    </div>
  }
}
