import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type SetStateAction } from 'react'
import { Link, Navigate, NavLink, Route, Routes, useBlocker, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import type { AlcanceCampo, CampoExtra, CampoMonto, CampoMontoResumen, Resumen, SugerenciaCampo, Transaccion } from './types'
import { agregarCampoManual, aplicarSugerencia, cambiarAlcance, camposParaSolicitar, editarExtra, editarValorDocumento, eliminarCampo, errorNombreCampo, esBuscable, esCeldaDeIa, esDelDocumento, filasConValor, fuenteDeLlenado, llenarColumnaManual, MAX_CAMPOS_EXTRA, mensajeLlenado, nombreComparable, puedeSerDelDocumento, renombrarCampo, sugerenciasDisponibles, type ColumnasDocumento, type ResultadoLlenado } from './services/camposExtra'
import { contarCorrecciones, editarCampo, etiquetaOrigen, moverTransaccion, nuevaTransaccion, type CampoEditable } from './services/transacciones'
import { validarContabilidad, type ValidacionContable } from './services/contabilidad'
import { crearControladorExtraccion, ejecutarExtraccion } from './services/extraccion'
import { gmailApi, type CarpetaCorreo, type FiltroCorreo, type GmailAttachment, type GmailMessage, type GmailStatus } from './services/gmailApi'
import { geminiApi, type GeminiExtractionResponse, type GeminiStatus } from './services/geminiApi'
import { ejecutarEnvio, estadoEnServicio, motivoNoEliminar, savedataApi, textoOrigenAviso, textoResultadoIntento, type ResultadoEnvio, type VistaPreviaEnvio } from './services/savedataApi'
import { useEliminacion } from './useEliminacion'
import { ReenvioIntento } from './ReenvioIntento'
import { ErrorBoundary } from './ErrorBoundary'
import { SelectorSiniestro, usePlantillasSiniestro } from './SelectorSiniestro'
import { elegirSiniestro, fueraDePlantilla } from './services/avisoSiniestro'
import type { PlantillaSiniestro } from './services/tiposDocumentoApi'
import { claveEstado, inboxStore, type EstadosExtraccion, type Listado, type MailFolder } from './services/inboxStore'
import { automaticoApi, type AdjuntoAutomatico, type EstadoAutomatico } from './services/automaticoApi'
import { contarPendientes, esPendiente, estaVisto, firmaCiclo, type Vistos } from './services/pendientesCorreo'
import { EVENTO_ESTADO_AUTOMATICO, publicarEstadoAutomatico } from './services/eventosAutomatico'
import { AvisosAutomatico, CampanaAvisos, ListaDescartes, ResumenUltimoCiclo } from './DiagnosticoAutomatico'
import { plantillaCamposApi, plantillaVigente } from './services/plantillaCamposApi'
import { agregarAPlantilla, aplicarPlantilla, CAMPOS_FIJOS, cambiarTipoEnPlantilla, errorNombrePlantilla, etiquetaAlcance, nuevoIdPlantilla, quitarDePlantilla, renombrarEnPlantilla, sugerenciasNuevas, type CampoPlantilla, type SugerenciaPlantilla } from './services/plantillaCampos'
import { confirmacionExtraer, envioAutomaticoEncendido, envioAutomaticoSinEnviar, estadoDocumento, grupoEnvioAutomatico, intervaloConsulta, pendienteEnvioAutomatico, textoAvisoEnviadoAuto, textoAvisoEnvioAutomatico, ultimoEnvioAutomatico, type AdjuntoAExtraer, textoCamposAutomaticos, textoCamposPorTipo, textoIndicador, TEXTO_ENVIO_AUTOMATICO_CONFIG, type EstadoDocumento } from './services/estadoAutomatico'
import { extraccionesApi, type EstadoExtraccion, type ExtraccionGuardada, type IntentoEnvio, type ProblemasRevision } from './services/extraccionesApi'
import { crearColaExtraccion, type ColaExtraccion } from './services/colaExtraccion'
import { estadoPestana, leerArchivos, urlExtraccionLote, type ArchivoExtraccion, type EstadoCola, type EstadoPestana } from './services/pestanasExtraccion'
import { claveArchivo, esSeleccionable, LIMITE_LOTE, seleccionAdjuntos, type ArchivoSeleccionado } from './services/seleccionAdjuntos'
import { borradoresLocales, claveBorrador, contarProblemas, documentoDesdeExtraccion, documentoDesdeGuardado, documentoVacio, ejecutarGuardado, firmaContenido, hayCambios, type BorradorLocal, type DocumentoEditable } from './services/guardado'
import { detectarDatos } from './services/deteccionDocumento'
import { tieneCapaDeTexto, type PaginaTexto } from './services/textoPdf'
import { compatibles, ETIQUETA_CAMPO, movimientoDesdeFila, posicionParaInsertar, valorParaCaptura, verificar, type MarcaVerificacion } from './services/verificacion'
import { PanelVerificacion, VisorPdf, type EstadoTextoDocumento, type Resaltado } from './VisorPdf'
import { HistorialEnviosPage } from './HistorialEnvios'
import { BandejaCapturaPage } from './BandejaCaptura'
import { ComparacionIA } from './ComparacionIA'
import { CuentaCorreoPage } from './CuentaCorreo'
import { ConectoresSeccion } from './Conectores'
import { EstructuraDesdeImagen } from './EstructuraDesdeImagen'
import type { Conector } from './services/conectoresApi'
import { SeccionConfiguracionIA } from './ConfiguracionIA'
import { AvisoLlaveIa } from './AvisoLlaveIa'
import { EditorIntervalo, textoIntervalo } from './IntervaloAutomatico'
import { FlujoDocumentoPage } from './FlujoDocumento'
import { urlFlujo } from './services/flujoApi'
import { deteccionManual, esContable, solicitudDe, textoDeteccion, tiposDocumentoApi, tiposVigentes, type TipoDocumento, type TipoDocumentoDetectado } from './services/tiposDocumentoApi'
import { TiposDocumentoSeccion } from './TiposDocumento'
import { useAcceso, UsuarioEnSesion } from './Acceso'
import { iniciales } from './services/accesoApi'
import { EVENTO_GUARDAR_BORRADORES } from './services/sesionFetch'
import { esCuerpoCorreo, ID_CUERPO, NOMBRE_CUERPO, VisorCuerpoCorreo } from './CuerpoCorreo'
import { pestanaDeRuta, pestanaDeSeccionConfig, pestanaPorId, pestanasPermitidas, primeraRuta, puedeVer } from './compartido/pestanas'
import { PerfilPage, UsuariosPage } from './Usuarios'
import {
  ArrowDownToLine,
  ArrowLeft,
  ArrowRightLeft,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  CircleHelp,
  Code2,
  Copy,
  FileCheck2,
  FileImage,
  FileStack,
  FileSearch,
  FileText,
  Gem,
  Inbox,
  ClipboardPen,
  Server,
  Mail,
  Pencil,
  Plug,
  Workflow,
  Menu,
  Paperclip,
  Plus,
  RefreshCw,
  Send,
  Settings as SettingsIcon,
  ShieldCheck,
  Sparkles,
  Trash2,
  UserRound,
  Users,
  X,
  Zap,
  Loader2,
} from 'lucide-react'
import { formatoMexico } from './services/fechas'
import { claseEstado } from './services/colorEstado'
import { NOMBRE_PRODUCTO } from './compartido/marca'

type Icon = typeof Inbox
type ExtractionMode = 'manual' | 'gemini'

/** Menú: cada entrada es una pestaña del catálogo (``src/compartido/pestanas.json``). Configuración aparece si el
 * usuario tiene al menos una de sus secciones y lleva a la primera permitida. Correos → Correo (la cuenta de correo),
 * Usuarios y Conectores son solo de administradores (el backend también lo impide). */
const navSections: { label: string; items: { to: string; label: string; icon: Icon; pestanas: string[] }[] }[] = [
  { label: 'Operación', items: [{ to: '/emails', label: 'Correos', icon: Mail, pestanas: ['correos'] }, { to: '/extraction', label: 'Extracción', icon: FileSearch, pestanas: ['extraccion'] }, { to: '/bandeja', label: 'Captura manual', icon: ClipboardPen, pestanas: ['captura'] }, { to: '/envios', label: 'Envíos', icon: Send, pestanas: ['envios'] }] },
  { label: 'Correos', items: [{ to: '/correos/correo', label: 'Correo', icon: Server, pestanas: ['correo.cuenta'] }] },
  { label: 'Sistema', items: [{ to: '/configuracion', label: 'Configuración', icon: SettingsIcon, pestanas: ['config.tipos-documento', 'config.automatizacion', 'config.ia', 'config.acceso'] }, { to: '/usuarios', label: 'Usuarios', icon: Users, pestanas: ['usuarios'] }, { to: '/conectores', label: 'Conectores', icon: Plug, pestanas: ['conectores'] }] },
]

type EstadoSinPermiso = { sinPermiso?: string }

/** Pantalla de una pestaña: sin permiso (p. ej. escribiendo la dirección) vuelve a la primera permitida con un aviso.
 * El backend también lo revisa (403): esto solo evita mostrar una pantalla que no podría usar. */
function ConPestana({ id, children }: { id: string | string[]; children: React.ReactNode }) {
  const { estado } = useAcceso()
  const { pathname } = useLocation()
  // Con varias pestañas basta con tener una (p. ej. el flujo del documento: Correos, Extracción o Envíos).
  if ((Array.isArray(id) ? id : [id]).some((pestana) => puedeVer(estado, pestana))) return <>{children}</>
  const etiqueta = pestanaDeRuta(pathname)?.etiqueta ?? 'esa pantalla'
  return <Navigate to={primeraRuta(estado)} replace state={{ sinPermiso: etiqueta } satisfies EstadoSinPermiso} />
}

/** "/" y "/configuracion": a la primera pestaña (o sección) permitida. */
function Inicio() {
  const { estado } = useAcceso()
  const { state } = useLocation()
  return <Navigate to={primeraRuta(estado)} replace state={state} />
}
function InicioConfiguracion() {
  const { estado } = useAcceso()
  const seccion = pestanasPermitidas(estado).find((id) => id.startsWith('config.'))
  return seccion ? <Navigate to={pestanaPorId(seccion)!.ruta} replace /> : <ConPestana id="config.tipos-documento"><></></ConPestana>
}
function ConSeccionConfig({ children }: { children: React.ReactNode }) {
  const { seccion } = useParams()
  // Una sección que no existe vuelve a /configuracion (que lleva a la primera permitida), sin aviso de permisos.
  const pestana = pestanaDeRuta(`/configuracion/${seccion ?? ''}`)
  if (!pestana || !pestana.id.startsWith('config.')) return <Navigate to="/configuracion" replace />
  return <ConPestana id={pestana.id}>{children}</ConPestana>
}

function AvisoSinPermiso() {
  const location = useLocation()
  const navigate = useNavigate()
  const etiqueta = (location.state as EstadoSinPermiso | null)?.sinPermiso
  if (!etiqueta) return null
  return <div role="alert" className="mb-5 flex items-start justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
    <span>Tu usuario no tiene acceso a <strong>{etiqueta}</strong>. Pídele a un administrador que te dé esa pestaña.</span>
    <button type="button" className="text-xs font-semibold text-amber-800 hover:underline" onClick={() => navigate(location.pathname + location.search, { replace: true, state: null })}>Cerrar</button>
  </div>
}

function SinPestanas() {
  return <div className="panel p-6 text-sm text-slate-600"><div className="font-display text-lg font-bold text-ink">Sin pestañas asignadas</div><p className="mt-1">Tu usuario todavía no tiene ninguna pantalla asignada. Pídele a un administrador que te dé acceso; mientras tanto puedes revisar <Link to="/perfil" className="font-semibold text-coral hover:underline">Mi perfil</Link>.</p></div>
}

/** Campos de la configuración que se aplican a un resultado de Gemini: los de su tipo o, en un estado de cuenta, los de siempre. */
const camposConfiguradosDe = (resultado: GeminiExtractionResponse) => (Array.isArray(resultado.campos_tipo) ? resultado.campos_tipo : plantillaVigente.actual())

/** Validación vacía para los tipos que no son estado de cuenta: no hay validación contable. */
const VALIDACION_NO_APLICA: ValidacionContable = { cuadra: null, tolerancia: '0.00', suma_cargos: null, suma_abonos: null, comprobaciones: [], filas_discontinuas: [], filas_excluidas: [], importes_invalidos: [] }

function App() {
  const [sidebarOpen, setSidebarOpen] = useState(false)

  return (
    <div className="min-h-screen bg-paper text-ink">
      <Sidebar open={sidebarOpen} onClose={() => setSidebarOpen(false)} />
      <div className="lg:pl-[250px]">
        <Topbar onMenu={() => setSidebarOpen(true)} />
        {/* Ancho completo: en 1920 px el contenido ocupa todo lo que deja la barra lateral (antes se cortaba en 1440 px). */}
        <main data-testid="contenido-principal" className="w-full max-w-none px-5 pb-10 pt-6 sm:px-8 lg:px-10 2xl:px-12">
          <AvisoSinPermiso />
          <AvisoLlaveIa />
          <Routes>
            <Route path="/" element={<Inicio />} />
            <Route path="/emails" element={<ConPestana id="correos"><FilteredGmailInboxPage /></ConPestana>} />
            <Route path="/extraction" element={<ConPestana id="extraccion"><ExtractionWorkspace /></ConPestana>} />
            <Route path="/envios" element={<ConPestana id="envios"><HistorialEnviosPage /></ConPestana>} />
            <Route path="/bandeja" element={<ConPestana id="captura"><BandejaCapturaPage /></ConPestana>} />
            <Route path="/correos/correo" element={<ConPestana id="correo.cuenta"><CuentaCorreoPage /></ConPestana>} />
            {/* Pantallas que sustituye Correos → Correo: sus URLs llevan ahí. */}
            <Route path="/correos" element={<Navigate to="/correos/correo" replace />} />
            <Route path="/imap" element={<Navigate to="/correos/correo" replace />} />
            <Route path="/configuracion/conexiones" element={<Navigate to="/correos/correo" replace />} />
            <Route path="/usuarios" element={<ConPestana id="usuarios"><UsuariosPage /></ConPestana>} />
            <Route path="/conectores" element={<ConPestana id="conectores"><ConectoresPage /></ConPestana>} />
            {/* Conectores salió de Configuración: su dirección de antes lleva a la pantalla nueva. */}
            <Route path="/configuracion/conectores" element={<Navigate to="/conectores" replace />} />
            <Route path="/flujo/:messageId/:partId" element={<ConPestana id={['extraccion', 'envios', 'correos']}><FlujoDocumentoPage /></ConPestana>} />
            <Route path="/perfil" element={<PerfilPage />} />
            <Route path="/sin-pestanas" element={<SinPestanas />} />
            <Route path="/settings" element={<Navigate to="/configuracion" replace />} />
            <Route path="/configuracion" element={<InicioConfiguracion />} />
            <Route path="/configuracion/:seccion" element={<ConSeccionConfig><SettingsPageV3 /></ConSeccionConfig>} />
          </Routes>
        </main>
      </div>
    </div>
  )
}

function Sidebar({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { estado } = useAcceso()
  const permitidas = pestanasPermitidas(estado)
  useSyncExternalStore(inboxStore.subscribe, inboxStore.version)
  useEffect(() => { void inboxStore.loadStatus().catch(() => undefined) }, [])
  const gmailStatus = inboxStore.cachedStatus()
  // La insignia es de Correos: sin esa pestaña no se pide nada (el backend respondería 403).
  const connected = Boolean(gmailStatus?.connected) && permitidas.includes('correos')
  const location = useLocation()
  const usuarioId = estado.usuario?.id != null ? String(estado.usuario.id) : null
  // Correos PENDIENTES de revisar: no abiertos por este usuario o «Sin extraer» (ver services/pendientesCorreo.ts).
  useEffect(() => {
    inboxStore.fijarUsuario(usuarioId)
    if (!connected) return
    void inboxStore.loadVistos().catch(() => undefined)
    void inboxStore.loadEstados().catch(() => undefined)
  }, [connected, gmailStatus?.cuentaId, usuarioId])
  // Fuera de Correos: al terminar un ciclo automático (o cambiar lo que extrajo) se vuelven a leer la bandeja y los
  // estados, así la insignia sube con los correos nuevos sin recargar. En Correos lo hace la propia página.
  const firmaAnterior = useRef<string | null>(null)
  const firma = firmaCiclo(inboxStore.cachedAutomatico())
  const enCorreos = location.pathname === '/' || location.pathname === '/emails'
  useEffect(() => {
    if (firma === null) return
    const anterior = firmaAnterior.current
    firmaAnterior.current = firma
    if (anterior === null || anterior === firma || !connected || enCorreos) return
    void inboxStore.loadListado(BANDEJA_ENTRADA, inboxStore.lastFiltro(), { force: true, automatica: true }).catch(() => undefined)
    void inboxStore.loadEstados({ force: true, automatica: true }).catch(() => undefined)
  }, [firma, connected, enCorreos])
  const listadoBandeja = connected ? inboxStore.cachedListado(BANDEJA_ENTRADA, inboxStore.lastFiltro()) : null
  const estadosGuardados = inboxStore.cachedEstados()
  const adjuntosAuto = inboxStore.cachedAutomatico()?.adjuntos
  const pendientes = listadoBandeja && estadosGuardados
    ? contarPendientes(listadoBandeja.messages, (mail) => resumenCorreo(mail, estadosGuardados, adjuntosAuto)?.estado ?? null, inboxStore.cachedVistos())
    : 0
  return (
    <>
      {open && <button aria-label="Cerrar menú" className="fixed inset-0 z-30 bg-ink/50 lg:hidden" onClick={onClose} />}
      <aside className={`fixed inset-y-0 left-0 z-40 flex w-[250px] flex-col bg-ink px-4 py-5 text-slate-300 transition-transform lg:translate-x-0 ${open ? 'translate-x-0' : '-translate-x-full'}`}>
        <div className="flex items-center justify-between px-3">
          <Link to="/emails" className="flex items-center gap-2.5" onClick={onClose}>
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-coral text-white shadow-lg shadow-coral/20"><Zap size={19} fill="currentColor" /></div>
            <div className="font-display text-[19px] font-extrabold tracking-tight text-white">{NOMBRE_PRODUCTO}</div>
          </Link>
          <button className="rounded-md p-1 text-slate-500 hover:bg-white/10 hover:text-white lg:hidden" onClick={onClose}><X size={17} /></button>
        </div>
        <nav className="mt-8 flex-1">
          {navSections.map((section) => ({ ...section, items: section.items.filter((item) => item.pestanas.some((id) => permitidas.includes(id))) })).filter((section) => section.items.length > 0).map((section) => <div key={section.label} className="mb-7"><div className="mb-2 px-3 text-[10px] font-bold uppercase tracking-[0.17em] text-slate-600">{section.label}</div>{section.items.map(({ to, label, icon: NavIcon }) => <NavLink key={to} to={to} onClick={onClose} className={({ isActive }) => `group mb-1 flex items-center gap-3 rounded-lg px-3 py-2.5 text-[13px] font-medium transition ${isActive ? 'bg-white/10 text-white' : 'text-slate-400 hover:bg-white/[.05] hover:text-slate-200'}`}><NavIcon size={17} strokeWidth={1.8} /><span>{label}</span>{label === 'Correos' && pendientes > 0 && <span data-testid="insignia-correos" className="ml-auto rounded-full bg-coral px-1.5 py-0.5 text-[10px] font-bold text-white" title="Correos pendientes de revisar: sin abrir o sin extraer">{pendientes}</span>}</NavLink>)}</div>)}
        </nav>
        {/* Abajo solo quién está en la sesión: nombre, rol y «Cerrar sesión». */}
        <div className="border-t border-white/10 pt-4 empty:hidden"><UsuarioEnSesion onClose={onClose} /></div>
      </aside>
    </>
  )
}

function Topbar({ onMenu }: { onMenu: () => void }) {
  const location = useLocation()
  const { estado } = useAcceso()
  const usuario = estado.usuario
  const titles: Record<string, string> = { '/': 'Correos', '/emails': 'Correos', '/extraction': 'Extracción', '/usuarios': 'Usuarios', '/conectores': 'Conectores', '/perfil': 'Mi perfil' }
  return <header className="flex h-[76px] items-center justify-between border-b border-slate-200/70 bg-paper px-5 sm:px-8 lg:px-10"><div className="flex items-center gap-3"><button onClick={onMenu} className="rounded-lg p-2 text-slate-500 hover:bg-white lg:hidden"><Menu size={21} /></button><div><h1 className="font-display text-xl font-extrabold tracking-tight text-ink sm:text-[22px]">{titles[location.pathname] ?? (location.pathname.startsWith('/configuracion') ? 'Configuración' : NOMBRE_PRODUCTO)}</h1></div></div><div className="flex items-center gap-2 sm:gap-4"><CampanaAvisos /><div className="hidden h-7 w-px bg-slate-200 sm:block" />{usuario && <Link to="/perfil" title={`${usuario.nombre} · Mi perfil`} aria-label={`Mi perfil (${usuario.nombre})`} className="flex items-center gap-2 text-sm font-semibold text-slate-600"><span data-testid="iniciales-usuario" className="flex h-8 w-8 items-center justify-center rounded-full bg-coral/10 text-xs font-bold text-coral">{iniciales(usuario.nombre, usuario.correo)}</span></Link>}</div></header>
}

function PageHeading({ eyebrow, title, description, children }: { eyebrow: string; title: string; description: string; children?: React.ReactNode }) {
  return <div className="mb-7 flex flex-col justify-between gap-4 sm:flex-row sm:items-end"><div><div className="eyebrow mb-2">{eyebrow}</div><h2 className="font-display text-[28px] font-extrabold tracking-[-0.04em] text-ink sm:text-[32px]">{title}</h2><p className="mt-1.5 max-w-2xl text-sm text-slate-500">{description}</p></div>{children && <div className="flex shrink-0 gap-2">{children}</div>}</div>
}

/** Carpetas que se muestran: los estados de cuenta llegan a la bandeja de entrada; "Enviados" sirve para reenvíos propios. */
/** La Bandeja de entrada (su nombre en IMAP). */
const BANDEJA_ENTRADA: MailFolder = 'INBOX'
/** Icono de cada carpeta según su uso especial (RFC 6154); las demás, una carpeta genérica. */
const ICONOS_CARPETA: Record<string, Icon> = { inbox: Inbox, sent: Send, trash: Trash2, junk: CircleHelp, all: FileStack, drafts: Pencil, flagged: Sparkles, important: Zap }
const CARPETA_INICIAL: CarpetaCorreo = { id: BANDEJA_ENTRADA, nombre: 'Bandeja de entrada', especial: 'inbox' }

export function FilteredGmailInboxPage() {
  const navigate = useNavigate()
  const [folder, setFolderState] = useState<MailFolder>(() => inboxStore.lastFolder())
  const [carpetas, setCarpetas] = useState<CarpetaCorreo[]>(() => inboxStore.cachedCarpetas() ?? [CARPETA_INICIAL])
  const [sincronizando, setSincronizando] = useState(false)
  // Filtro automático y fijo: solo estados de cuenta (asunto + PDF o imagen), sin configuración del usuario.
  const filtroCorreo: FiltroCorreo = 'estados'
  const [listado, setListado] = useState<Listado | null>(() => inboxStore.cachedListado(folder, filtroCorreo))
  const [selected, setSelected] = useState<GmailMessage | null>(null)
  const [status, setStatus] = useState<GmailStatus | null>(inboxStore.cachedStatus)
  const [estadosExtraccion, setEstadosExtraccion] = useState<EstadosExtraccion>({})
  const [loading, setLoading] = useState(() => listado === null)
  const [cargandoMas, setCargandoMas] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [avisoLimite, setAvisoLimite] = useState(false)
  const [automatico, setAutomatico] = useState<EstadoAutomatico | null>(null)
  const latestRequest = useRef(0)
  const messages = listado?.messages ?? []
  // Adjuntos marcados para extraer: la selección vive fuera del componente y abarca varios correos.
  useSyncExternalStore(seleccionAdjuntos.suscribir, seleccionAdjuntos.version)
  // Vistos por este usuario (estado de Nexora, no el leído del buzón): viven en el store y los comparte la insignia.
  useSyncExternalStore(inboxStore.subscribe, inboxStore.version)
  const vistos: Vistos | null = inboxStore.cachedVistos()
  // Los estados compartidos con la insignia (se actualizan al guardar una extracción); si aún no hay, los de la página.
  const estadosVigentes = inboxStore.cachedEstados() ?? estadosExtraccion
  const totalMarcados = seleccionAdjuntos.total()
  const alternarMarcado = (message: GmailMessage, attachment: GmailAttachment) => setAvisoLimite(seleccionAdjuntos.alternar(message.id, attachment) === 'limite')
  const limpiarSeleccion = () => { seleccionAdjuntos.limpiar(); setAvisoLimite(false) }
  // Con el envío automático encendido, "Extraer" siempre confirma antes, según el estado de lo marcado.
  const [confirmandoExtraccion, setConfirmandoExtraccion] = useState<{ adjuntos: (AdjuntoAExtraer & { clave: string })[] } | null>(null)
  const abrirEnLote = (archivos: ArchivoSeleccionado[]) => { setConfirmandoExtraccion(null); if (archivos.length > 0) navigate(urlExtraccionLote(archivos)) }
  const irAExtraer = () => abrirEnLote(seleccionAdjuntos.lista())
  const abrirSinPendientes = () => {
    const pendientes = (confirmandoExtraccion?.adjuntos ?? []).filter((adjunto) => adjunto.grupo === 'pendiente').map((adjunto) => adjunto.clave)
    const resto = seleccionAdjuntos.lista().filter((archivo) => !pendientes.includes(claveArchivo(archivo.messageId, archivo.partId)))
    if (resto.length === 0) { setConfirmandoExtraccion(null); return }
    seleccionAdjuntos.quitar(pendientes)
    abrirEnLote(resto)
  }
  const extraerMarcados = () => {
    if (totalMarcados === 0) return
    if (!envioAutomaticoEncendido(automatico)) { irAExtraer(); return }
    setConfirmandoExtraccion({ adjuntos: seleccionAdjuntos.lista().map((archivo) => {
      const mensaje = messages.find((message) => message.id === archivo.messageId)
      return { clave: claveArchivo(archivo.messageId, archivo.partId), ...grupoEnvioAutomatico(automatico, estadosVigentes[claveEstado(archivo.messageId, archivo.partId)], archivo.messageId, archivo.partId, mensaje?.receivedAt) }
    }) })
  }
  const confirmacion = confirmandoExtraccion ? confirmacionExtraer(confirmandoExtraccion.adjuntos) : null

  const setFolder = (nextFolder: MailFolder) => {
    inboxStore.setLastFolder(nextFolder)
    setFolderState(nextFolder)
  }

  const aplicarListado = (nuevo: Listado) => {
    setListado(nuevo)
    setSelected((current) => nuevo.messages.find((message) => message.id === current?.id) ?? nuevo.messages[0] ?? null)
  }

  /** ``automatica``: recarga silenciosa tras el ciclo automático (no cuenta como actividad del usuario). */
  const loadEmails = async (force = false, automatica = false) => {
    const requestId = ++latestRequest.current
    const isCurrent = () => requestId === latestRequest.current
    const cached = inboxStore.cachedListado(folder, filtroCorreo)
    setListado(cached)
    setLoading(force || cached === null)
    setError(null)
    try {
      const nextStatus = await inboxStore.loadStatus({ automatica })
      if (!isCurrent()) return
      setStatus(nextStatus)
      if (!nextStatus.connected) {
        setListado(null)
        setSelected(null)
        setEstadosExtraccion({})
        return
      }
      // Las carpetas de la cuenta (una vez; "Sincronizar" las vuelve a leer). Si fallan, se sigue con la bandeja.
      void inboxStore.loadCarpetas().then((lista) => { if (isCurrent()) setCarpetas(lista) }).catch(() => undefined)
      const nuevo = await inboxStore.loadListado(folder, filtroCorreo, { force, automatica })
      if (!isCurrent()) return
      aplicarListado(nuevo)
      void inboxStore.loadVistos({ force }).catch(() => undefined)
      void inboxStore.loadEstados({ force, automatica }).then((mapa) => { if (isCurrent()) setEstadosExtraccion(mapa) }).catch(() => undefined)
    } catch (requestError) {
      if (!isCurrent()) return
      setError(requestError instanceof Error ? requestError.message : 'No se pudo consultar el correo.')
    } finally {
      if (isCurrent()) setLoading(false)
    }
  }

  const cargarMas = async () => {
    if (!listado?.nextPageToken || cargandoMas) return
    const requestId = latestRequest.current
    setCargandoMas(true)
    try {
      const nuevo = await inboxStore.loadMore(folder, filtroCorreo)
      if (requestId === latestRequest.current && nuevo) aplicarListado(nuevo)
    } catch (requestError) {
      if (requestId === latestRequest.current) setError(requestError instanceof Error ? requestError.message : 'No se pudieron cargar más correos.')
    } finally {
      setCargandoMas(false)
    }
  }

  useEffect(() => { void loadEmails() }, [folder])

  /** "Sincronizar": vuelve a leer las carpetas de la cuenta y los mensajes de la carpeta abierta. */
  const sincronizar = async () => {
    setSincronizando(true)
    setError(null)
    try {
      const lista = await inboxStore.sincronizar()
      setCarpetas(lista)
      if (!lista.some((carpeta) => carpeta.id === folder)) { setFolder(BANDEJA_ENTRADA); return }
      await loadEmails(true)
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'No se pudo sincronizar el correo.')
    } finally {
      setSincronizando(false)
    }
  }

  // Extracción automática: estado del proceso cada minuto. Cuando guarda extracciones nuevas, se refresca la bandeja.
  const firmaAuto = useRef<string | null>(null)
  const recargarBandeja = useRef(loadEmails)
  recargarBandeja.current = loadEmails
  useEffect(() => {
    let vivo = true
    const consultar = async () => {
      try {
        const estado = publicarEstadoAutomatico(await automaticoApi.estado())
        if (!vivo) return
        setAutomatico(estado)
        // Terminó un ciclo (correos nuevos) o cambió lo extraído: se recargan la bandeja y los pendientes.
        const firma = firmaCiclo(estado)
        if (firmaAuto.current !== null && firma !== firmaAuto.current) void recargarBandeja.current(true, true)
        firmaAuto.current = firma
      } catch {
        if (vivo) setAutomatico(null) // Sin cuenta de correo o sin backend: el indicador simplemente no se muestra.
      }
    }
    void consultar()
    const temporizador = window.setInterval(() => void consultar(), 60_000)
    return () => { vivo = false; window.clearInterval(temporizador) }
  }, [])

  const estadoAdjunto = (message: GmailMessage, attachment: GmailAttachment): EstadoDocumento => {
    if (!attachment.partId) return 'sin_extraer'
    const clave = claveEstado(message.id, attachment.partId)
    return estadoDocumento(estadosVigentes[clave], automatico?.adjuntos[clave])
  }
  const abrirEnExtraccion = (message: GmailMessage, attachment: GmailAttachment) => {
    if (attachment.partId) navigate(urlExtraccionLote([{ messageId: message.id, attachmentId: attachment.id, partId: attachment.partId, filename: attachment.filename, mimeType: attachment.mimeType }]))
  }
  const pendienteAdjunto = (message: GmailMessage, attachment: GmailAttachment) => pendienteEnvioAutomatico(automatico, attachment.partId ? estadosVigentes[claveEstado(message.id, attachment.partId)] : undefined, message.id, attachment.partId ?? null, message.receivedAt)
  const indicador = conectadoGmail(status) ? textoIndicador(automatico) : null
  const avisoEnvio = conectadoGmail(status) ? textoAvisoEnvioAutomatico(automatico) : null
  const estadoCorreo = (message: GmailMessage) => resumenCorreo(message, estadosVigentes, automatico?.adjuntos)
  const vistoCorreo = (message: GmailMessage) => estaVisto(message, vistos)
  const pendienteCorreo = (message: GmailMessage) => esPendiente(estadoCorreo(message)?.estado ?? null, vistoCorreo(message))
  /** Abrir un correo (clic en la lista) lo marca como visto para este usuario; el buzón no se toca. */
  const abrirCorreo = (message: GmailMessage) => { setSelected(message); void inboxStore.marcarVisto(message) }
  const [marcandoTodos, setMarcandoTodos] = useState(false)
  const marcarTodosVistos = async () => {
    setMarcandoTodos(true)
    try { await inboxStore.marcarTodosVistos() } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'No se pudieron marcar los correos como vistos.')
    } finally { setMarcandoTodos(false) }
  }
  const visibleSelected = selected && messages.some((message) => message.id === selected.id) ? selected : messages[0] ?? null
  const conectado = Boolean(status?.connected)

  return (
    <>
      <PageHeading eyebrow="Centro de comunicaciones" title="Correos" description={`Los estados de cuenta y pólizas que llegan a la cuenta de correo, de cualquier banco o aseguradora. ${NOMBRE_PRODUCTO} no modifica tus correos.`} />
      {error && <ErrorNotice text={error} onClose={() => setError(null)} />}
      {status && !conectado && !error && <div className="mb-5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800"><div className="flex items-center gap-2"><CircleHelp size={17} /><span>{status.sinAcceso ? 'La cuenta de correo no está asignada a tu usuario: pide a un administrador que te la asigne.' : 'No hay una cuenta de correo configurada. Un administrador la configura en Correos → Correo.'}</span></div></div>}
      <div className="mb-6 rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0 flex-1 text-sm text-slate-600" role="status">
            {totalMarcados > 0 ? <><strong className="text-ink">{totalMarcados}</strong> archivo{totalMarcados === 1 ? '' : 's'} marcado{totalMarcados === 1 ? '' : 's'} para extraer.</> : 'Marca los PDF o imágenes que quieras extraer, de uno o varios correos.'}
            {avisoLimite && <span className="ml-1.5 font-semibold text-red-700">Máximo {LIMITE_LOTE} archivos por lote.</span>}
          </div>
          <div className="flex shrink-0 flex-wrap items-center gap-2.5">
            {totalMarcados > 0 && <button type="button" onClick={limpiarSeleccion} className="btn-soft whitespace-nowrap px-3.5 py-2"><X size={14} />Limpiar selección</button>}
            <button type="button" className="btn-soft whitespace-nowrap px-3.5 py-2" onClick={() => void marcarTodosVistos()} disabled={!conectado || marcandoTodos} title="Todos los correos quedan vistos para ti (no cambia el correo). Los «Sin extraer» siguen pendientes."><CheckCircle2 size={15} />Marcar todos como vistos</button>
            <button type="button" className="btn-soft whitespace-nowrap px-3.5 py-2" onClick={() => void sincronizar()} disabled={loading || sincronizando || !conectado} title="Vuelve a leer las carpetas y los mensajes de la cuenta"><RefreshCw size={15} className={loading || sincronizando ? 'animate-spin' : ''} />Sincronizar</button>
            <button type="button" className="btn-primary whitespace-nowrap px-4 py-2" onClick={extraerMarcados} disabled={totalMarcados === 0}><Sparkles size={15} />{totalMarcados > 0 ? `Extraer (${totalMarcados})` : 'Extraer'}</button>
          </div>
        </div>
        {(indicador || avisoEnvio) && <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-1.5 border-t border-slate-100 pt-2.5 text-xs">
          {indicador && <div className="flex items-center gap-2 text-slate-500" title={automatico?.ultimo_error ?? undefined}><span className={`inline-block h-2 w-2 shrink-0 rounded-full ${automatico?.activo ? (automatico.en_curso ? 'animate-pulse bg-blue-500' : 'bg-emerald-500') : 'bg-slate-300'}`} />{indicador}</div>}
          {avisoEnvio && <div role="note" className="flex items-center gap-1.5 text-violet-700"><Send size={12} className="shrink-0" />{avisoEnvio}</div>}
        </div>}
      </div>
      {confirmacion && <div role="alertdialog" aria-labelledby="confirmar-extraer" className="mb-6 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-900"><div id="confirmar-extraer" className={`leading-5 ${confirmacion.lineas.length > 0 ? 'font-bold' : ''}`}>{confirmacion.texto}</div>{confirmacion.lineas.length > 0 && <ul className="mt-1 space-y-0.5 leading-5">{confirmacion.lineas.map((linea) => <li key={linea}>{linea}</li>)}</ul>}<div className="mt-2.5 flex flex-wrap gap-2">
        {confirmacion.tipo === 'pendiente' && <><button type="button" onClick={() => setConfirmandoExtraccion(null)} className="btn-primary px-3 py-1.5 text-xs">Esperar al envío automático</button><button type="button" onClick={irAExtraer} className="btn-soft px-3 py-1.5 text-xs">Extraer de todos modos</button></>}
        {confirmacion.tipo === 'mixto_con_pendientes' && <><button type="button" onClick={() => setConfirmandoExtraccion(null)} className="btn-soft px-3 py-1.5 text-xs">Cancelar</button><button type="button" onClick={abrirSinPendientes} className="btn-primary px-3 py-1.5 text-xs">Abrir sin los pendientes</button><button type="button" onClick={irAExtraer} className="btn-soft px-3 py-1.5 text-xs">Continuar con todos</button></>}
        {(confirmacion.tipo === 'enviado_auto' || confirmacion.tipo === 'manual' || confirmacion.tipo === 'mixto') && <><button type="button" onClick={() => setConfirmandoExtraccion(null)} className="btn-soft px-3 py-1.5 text-xs">Cancelar</button><button type="button" onClick={irAExtraer} className="btn-primary px-3 py-1.5 text-xs">{confirmacion.tipo === 'enviado_auto' ? 'Abrir en modo manual' : 'Continuar en modo manual'}</button></>}
      </div></div>}
      {/* Alto fijo en pantallas anchas: cada columna tiene su propio scroll y la página no se estira con muchos correos. */}
      <div data-testid="bandeja-correos" className="panel grid min-h-[580px] grid-cols-1 overflow-hidden lg:h-[calc(100vh-7rem)] lg:min-h-[520px] lg:grid-cols-[255px_minmax(350px,1fr)_minmax(390px,1.1fr)] lg:grid-rows-[minmax(0,1fr)]">
        <CarpetasCorreo carpetas={carpetas} folder={folder} setFolder={setFolder} status={status} />
        <EmailMessageList messages={messages} selected={visibleSelected} loading={loading} nombreCarpeta={carpetas.find((carpeta) => carpeta.id === folder)?.nombre ?? (folder === BANDEJA_ENTRADA ? 'Bandeja de entrada' : folder)} estadoCorreo={estadoCorreo} pendiente={pendienteCorreo} visto={vistoCorreo} marcadosEn={(message) => seleccionAdjuntos.contarEnCorreo(message.id)} onSelect={abrirCorreo} puedeCargarMas={Boolean(listado?.nextPageToken)} cargandoMas={cargandoMas} onCargarMas={() => void cargarMas()} />
        {visibleSelected ? <GmailMessageDetail mail={visibleSelected} resumen={estadoCorreo(visibleSelected)} estadoAdjunto={(attachment) => estadoAdjunto(visibleSelected, attachment)} pendienteEnvio={(attachment) => pendienteAdjunto(visibleSelected, attachment)} estaMarcado={(attachment) => seleccionAdjuntos.estaMarcado(visibleSelected.id, attachment.partId)} onAlternar={(attachment) => alternarMarcado(visibleSelected, attachment)} onAbrir={(attachment) => abrirEnExtraccion(visibleSelected, attachment)} /> : <EmptyMailDetail />}
      </div>
    </>
  )
}

function EmailMessageList({ messages, selected, loading, nombreCarpeta, estadoCorreo, pendiente, visto, marcadosEn, onSelect, puedeCargarMas, cargandoMas, onCargarMas }: { messages: GmailMessage[]; selected: GmailMessage | null; loading: boolean; nombreCarpeta: string; estadoCorreo: (message: GmailMessage) => ResumenEstados | null; pendiente: (message: GmailMessage) => boolean; visto: (message: GmailMessage) => boolean; marcadosEn: (message: GmailMessage) => number; onSelect: (message: GmailMessage) => void; puedeCargarMas: boolean; cargandoMas: boolean; onCargarMas: () => void }) {
  return <div className="flex min-h-0 flex-col border-t border-slate-200 lg:border-l lg:border-t-0"><div className="shrink-0 border-b border-slate-200 px-4 py-4"><div className="font-semibold text-ink">{nombreCarpeta}</div><div className="mt-0.5 text-[11px] text-slate-400">{loading ? 'Consultando el correo...' : `${messages.length} estado${messages.length === 1 ? '' : 's'} de cuenta${puedeCargarMas ? ' · hay más' : ''}`}</div></div><div data-testid="lista-correos" className="max-h-[70vh] min-h-0 flex-1 overflow-y-auto overscroll-contain p-2 lg:max-h-none">{loading && <div className="flex items-center justify-center gap-2 py-14 text-xs text-slate-400"><RefreshCw size={16} className="animate-spin" />Consultando el correo</div>}{!loading && messages.length === 0 && <div className="px-5 py-14 text-center text-xs leading-5 text-slate-400">No hay estados de cuenta en esta carpeta.<br />Se muestran los correos con PDF o imagen cuyo asunto dice “estado de cuenta” o similar.</div>}{!loading && messages.map((mail) => <button key={mail.id} onClick={() => onSelect(mail)} className={`w-full rounded-xl border-b border-slate-100 p-3 text-left transition last:border-b-0 hover:bg-slate-50 ${selected?.id === mail.id ? 'bg-slate-50 ring-1 ring-slate-200' : ''}`}><div className="flex gap-3"><div className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-[11px] font-bold ${avatarTone(mail.senderEmail)}`}>{mail.sender.slice(0, 2).toUpperCase()}</div><div className="min-w-0 flex-1"><div className="flex items-center justify-between gap-2"><span className={`truncate text-xs ${visto(mail) ? 'font-semibold text-slate-600' : 'font-bold text-ink'}`}>{mail.sender}</span><span className="shrink-0 text-[10px] text-slate-400">{timeLabel(mail.receivedAt)}</span></div><div className={`mt-1 truncate text-xs ${visto(mail) ? 'text-slate-500' : 'font-semibold text-slate-700'}`}>{mail.subject || '(Sin asunto)'}</div><div className="mt-1 flex items-center gap-2 truncate text-[11px] text-slate-400"><span className="truncate">{mail.snippet || 'Sin vista previa'}</span>{mail.attachments.length > 0 && <Paperclip size={12} className="shrink-0" />}</div><div className="mt-2 flex flex-wrap items-center gap-1.5"><EstadoCorreoBadge resumen={estadoCorreo(mail)} /><MarcadosBadge cantidad={marcadosEn(mail)} /></div></div>{pendiente(mail) && <span data-testid={`pendiente-${mail.id}`} title="Pendiente de revisar: sin abrir o sin extraer" className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-coral" />}</div></button>)}{!loading && puedeCargarMas && <button type="button" onClick={onCargarMas} disabled={cargandoMas} className="btn-soft mt-2 w-full justify-center text-xs"><RefreshCw size={13} className={cargandoMas ? 'animate-spin' : ''} />{cargandoMas ? 'Cargando…' : 'Cargar más'}</button>}</div></div>
}

type ResumenEstados = { estado: EstadoDocumento; revisados: number; total: number }
const estiloEstadoDocumento: Record<EstadoDocumento, { etiqueta: string; clase: string }> = {
  sin_extraer: { etiqueta: 'Sin extraer', clase: claseEstado('sin_extraer') },
  borrador: { etiqueta: 'Borrador', clase: claseEstado('borrador') },
  revisado: { etiqueta: 'Revisado', clase: claseEstado('revisado') },
  enviado: { etiqueta: 'Enviado', clase: claseEstado('enviado') },
  automatico: { etiqueta: 'Extraído automáticamente', clase: claseEstado('automatico') },
  error_auto: { etiqueta: 'Error al extraer', clase: claseEstado('error_auto') },
  enviado_auto: { etiqueta: 'Enviado automáticamente', clase: claseEstado('enviado_auto') },
  requiere_revision: { etiqueta: 'Requiere revisión', clase: claseEstado('requiere_revision') },
  error_envio: { etiqueta: 'Error al enviar', clase: claseEstado('error_envio') },
  incierto_envio: { etiqueta: 'Incierto, verificar', clase: claseEstado('incierto_envio') },
}
const esAdjuntoDocumental = (attachment: GmailAttachment) => esCuerpoCorreo(attachment) || attachmentMime(attachment) === 'application/pdf' || attachmentMime(attachment).startsWith('image/')

/** Estado de un correo a partir de sus documentos: borrador si alguno lo es; revisado solo si todos lo están. */
function resumirEstados(estados: EstadoDocumento[]): ResumenEstados | null {
  if (estados.length === 0) return null
  const revisados = estados.filter((estado) => estado === 'revisado' || estado === 'enviado' || estado === 'enviado_auto' || estado === 'error_envio' || estado === 'incierto_envio').length
  // Lo que pide atención del usuario manda sobre el resto.
  const atencion = (['borrador', 'requiere_revision', 'error_envio', 'incierto_envio', 'automatico', 'error_auto'] as const).find((valor) => estados.includes(valor))
  const estado: EstadoDocumento = atencion ?? (revisados === estados.length ? (estados.every((e) => e === 'enviado_auto') ? 'enviado_auto' : estados.every((e) => e === 'enviado' || e === 'enviado_auto') ? 'enviado' : 'revisado') : revisados > 0 ? 'borrador' : 'sin_extraer')
  return { estado, revisados, total: estados.length }
}

/** Estado del correo (etiqueta) con los estados guardados y los del proceso automático; lo usan la lista y la insignia. */
function resumenCorreo(message: GmailMessage, estados: EstadosExtraccion, adjuntosAuto: Record<string, AdjuntoAutomatico> | undefined): ResumenEstados | null {
  // El cuerpo del correo como opción secundaria no cuenta para el estado del correo (lo principal es el adjunto).
  return resumirEstados(message.attachments.filter((attachment) => esAdjuntoDocumental(attachment) && !attachment.secundario).map((attachment) => {
    if (!attachment.partId) return 'sin_extraer'
    const clave = claveEstado(message.id, attachment.partId)
    return estadoDocumento(estados[clave], adjuntosAuto?.[clave])
  }))
}

/** El adjunto ya tiene una extracción guardada (automática o del usuario) que se puede abrir sin volver a extraer. */
const estadoTieneExtraccion = (estado: EstadoDocumento) => estado !== 'sin_extraer' && estado !== 'error_auto'
const conectadoGmail = (status: GmailStatus | null) => Boolean(status?.connected)

function EstadoDocumentoBadge({ estado }: { estado: EstadoDocumento }) {
  return <span className={`inline-flex rounded-full px-2 py-1 text-[9px] font-bold ${estiloEstadoDocumento[estado].clase}`}>{estiloEstadoDocumento[estado].etiqueta}</span>
}

function EstadoCorreoBadge({ resumen }: { resumen: ResumenEstados | null }) {
  if (!resumen) return null
  const parcial = resumen.total > 1 && resumen.revisados > 0 && resumen.revisados < resumen.total
  return <span title="Estado de la extracción de los documentos de este correo" className={`inline-flex rounded-full px-2 py-1 text-[9px] font-bold ${estiloEstadoDocumento[resumen.estado].clase}`}>{estiloEstadoDocumento[resumen.estado].etiqueta}{parcial && ` · ${resumen.revisados}/${resumen.total} revisados`}</span>
}

function MarcadosBadge({ cantidad }: { cantidad: number }) {
  if (cantidad === 0) return null
  return <span title="Adjuntos de este correo marcados para extraer" className="inline-flex items-center gap-1 rounded-full bg-orange-50 px-2 py-1 text-[9px] font-bold text-coral"><Check size={10} />{cantidad} marcado{cantidad === 1 ? '' : 's'}</span>
}

function GmailMessageDetail({ mail, resumen, estadoAdjunto, pendienteEnvio, estaMarcado, onAlternar, onAbrir }: { mail: GmailMessage; resumen: ResumenEstados | null; estadoAdjunto: (attachment: GmailAttachment) => EstadoDocumento; pendienteEnvio: (attachment: GmailAttachment) => boolean; estaMarcado: (attachment: GmailAttachment) => boolean; onAlternar: (attachment: GmailAttachment) => void; onAbrir: (attachment: GmailAttachment) => void }) {
  const [preview, setPreview] = useState<GmailAttachment | null>(null)
  return <div data-testid="detalle-correo" className="min-h-0 overflow-y-auto overscroll-contain border-t border-slate-200 bg-slate-50/30 lg:border-l lg:border-t-0"><div className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-200 bg-white/95 px-5 py-4 backdrop-blur"><span className="text-xs text-slate-500">Estado de cuenta</span><EstadoCorreoBadge resumen={resumen} /></div><div className="p-5 sm:p-7"><div className="mb-6 flex items-start gap-3"><div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-full text-xs font-bold ${avatarTone(mail.senderEmail)}`}>{mail.sender.slice(0, 2).toUpperCase()}</div><div className="min-w-0"><h3 className="font-display text-base font-bold text-ink">{mail.subject || '(Sin asunto)'}</h3><div className="mt-1 text-xs text-slate-500"><span className="font-semibold text-slate-700">{mail.sender}</span> &lt;{mail.senderEmail}&gt;</div><div className="mt-1 text-[11px] text-slate-400">Para: {mail.to || 'La cuenta de correo'} · {timeLabel(mail.receivedAt)}</div></div></div><div className="whitespace-pre-line text-sm leading-6 text-slate-600">{mail.body || mail.snippet || 'Este mensaje no contiene texto visible.'}</div>{mail.attachments.length > 0 && <div className="mt-8"><div className="mb-3 text-[10px] font-bold uppercase tracking-wider text-slate-400">{mail.attachments.length} archivo{mail.attachments.length === 1 ? '' : 's'} adjunto{mail.attachments.length === 1 ? '' : 's'}</div><div className="space-y-2">{mail.attachments.map((attachment) => <GmailAttachmentCard key={attachment.id} attachment={attachment} estado={esAdjuntoDocumental(attachment) ? estadoAdjunto(attachment) : null} pendienteEnvio={esAdjuntoDocumental(attachment) && pendienteEnvio(attachment)} onPreview={() => setPreview(attachment)} marcado={estaMarcado(attachment)} onAlternar={esSeleccionable(attachment) ? () => onAlternar(attachment) : null} onAbrir={esSeleccionable(attachment) && estadoTieneExtraccion(estadoAdjunto(attachment)) ? () => onAbrir(attachment) : null} />)}</div></div>}</div>{preview && <AttachmentPreview messageId={mail.id} attachment={preview} onClose={() => setPreview(null)} />}</div>
}

function CarpetasCorreo({ carpetas, folder, setFolder, status }: { carpetas: CarpetaCorreo[]; folder: MailFolder; setFolder: (value: MailFolder) => void; status: GmailStatus | null }) {
  return <div className="min-h-0 overflow-y-auto p-4"><div className="mb-4 px-2"><span className="eyebrow">Cuenta de correo</span><div className="mt-3 flex items-center gap-2.5 rounded-lg bg-slate-100 px-3 py-2.5 text-xs font-semibold text-ink"><span className="flex h-6 w-6 items-center justify-center rounded-md bg-blue-100 text-blue-600"><Mail size={13} /></span><span className="min-w-0 truncate">{status?.email ?? 'Sin cuenta de correo'}</span><span className={`ml-auto h-1.5 w-1.5 rounded-full ${status?.connected ? 'bg-emerald-500' : 'bg-amber-400'}`} /></div></div><div className="mb-2 px-2 text-[10px] font-bold uppercase tracking-wider text-slate-400">Carpetas</div><nav aria-label="Carpetas del correo" className="max-h-[440px] space-y-1 overflow-y-auto">{carpetas.map((carpeta) => { const FolderIcon = ICONOS_CARPETA[carpeta.especial ?? ''] ?? FileText; return <button key={carpeta.id} type="button" onClick={() => setFolder(carpeta.id)} aria-current={folder === carpeta.id ? 'true' : undefined} title={carpeta.nombre} className={`flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-xs font-medium transition ${folder === carpeta.id ? 'bg-slate-100 font-semibold text-ink' : 'text-slate-500 hover:bg-slate-50'}`}><FolderIcon size={16} className="shrink-0" /><span className="truncate">{carpeta.nombre}</span></button> })}</nav></div>
}

function GmailAttachmentCard({ attachment, estado, pendienteEnvio = false, onPreview, marcado, onAlternar, onAbrir = null }: { attachment: GmailAttachment; estado: EstadoDocumento | null; pendienteEnvio?: boolean; onPreview: () => void; marcado: boolean; onAlternar: (() => void) | null; onAbrir?: (() => void) | null }) {
  const previewable = esCuerpoCorreo(attachment) || attachmentMime(attachment) === 'application/pdf' || attachmentMime(attachment).startsWith('image/')
  // Solo PDF, imágenes y el cuerpo del correo se pueden marcar para extraer; los ya extraídos también (al abrirlos se carga lo guardado).
  return <div className={`flex max-w-md flex-wrap items-center gap-3 rounded-xl border bg-white p-3 ${marcado ? 'border-coral ring-1 ring-coral/30' : 'border-slate-200'}`}>{onAlternar ? <input type="checkbox" checked={marcado} onChange={onAlternar} aria-label={`Marcar ${attachment.filename} para extraer`} className="h-4 w-4 shrink-0 cursor-pointer rounded border-slate-300 text-coral focus:ring-coral" /> : <span className="h-4 w-4 shrink-0" aria-hidden="true" />}<div className="flex h-10 w-10 items-center justify-center rounded-lg bg-red-50 text-red-500">{attachmentMime(attachment).startsWith('image/') ? <FileImage size={20} /> : <FileText size={20} />}</div><div className="min-w-0 flex-1"><div className="truncate text-xs font-semibold text-ink">{attachment.filename}</div><div className="mt-0.5 text-[11px] text-slate-400">{esCuerpoCorreo(attachment) ? (attachment.secundario ? 'Datos dentro del correo (HTML) · opción secundaria: el correo también trae un adjunto' : 'Datos dentro del correo (HTML)') : <>{attachmentMime(attachment)} · {formatBytes(attachment.size)}</>}</div>{(estado || pendienteEnvio) && <div className="mt-1.5 flex flex-wrap gap-1">{estado && <EstadoDocumentoBadge estado={estado} />}{pendienteEnvio && <span className="inline-flex rounded-full bg-violet-50 px-2 py-1 text-[9px] font-bold text-violet-700">Pendiente de envío automático</span>}</div>}</div>{previewable && <button type="button" onClick={(event) => { event.preventDefault(); event.stopPropagation(); onPreview() }} className="btn-soft px-2.5 py-2 text-[11px]"><FileSearch size={13} />Visualizar</button>}{onAbrir && <button type="button" onClick={(event) => { event.preventDefault(); event.stopPropagation(); onAbrir() }} className="btn-soft px-2.5 py-2 text-[11px]"><Sparkles size={13} />Abrir en Extracción</button>}</div>
}

/** Vista previa en Correos: el cuerpo del correo en su visor seguro; PDF e imágenes como siempre. */
function AttachmentPreview({ messageId, attachment, onClose }: { messageId: string; attachment: GmailAttachment; onClose: () => void }) {
  if (!esCuerpoCorreo(attachment)) return <AttachmentPreviewArchivo messageId={messageId} attachment={attachment} onClose={onClose} />
  return <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/70 p-4" onClick={onClose}><div role="dialog" aria-label="Cuerpo del correo" className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl" onClick={(event) => event.stopPropagation()}>
    <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3"><div className="text-sm font-semibold text-ink">Cuerpo del correo <span className="ml-1 text-[11px] font-normal text-slate-400">(vista segura: sin scripts ni contenido remoto)</span></div><button type="button" onClick={onClose} aria-label="Cerrar" className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"><X size={18} /></button></div>
    <div className="min-h-0 flex-1 overflow-auto"><VisorCuerpoCorreo url={gmailApi.attachmentUrl(messageId, ID_CUERPO)} className="h-[80vh] w-full" /></div>
  </div></div>
}

function AttachmentPreviewArchivo({ messageId, attachment, onClose }: { messageId: string; attachment: GmailAttachment; onClose: () => void }) {
  const url = gmailApi.attachmentUrl(messageId, attachment.id)
  const previewMime = attachmentMime(attachment)
  const isImage = previewMime.startsWith('image/')
  const isPdf = previewMime === 'application/pdf'
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const [previewError, setPreviewError] = useState<string | null>(null)
  useEffect(() => {
    let objectUrl: string | null = null
    const controller = new AbortController()
    setPreviewUrl(null)
    setPreviewError(null)
    void fetch(url, { signal: controller.signal }).then(async (response) => {
      if (!response.ok) throw new Error(`No se pudo cargar el adjunto (${response.status}).`)
      const buffer = await response.arrayBuffer()
      if (controller.signal.aborted) return
      objectUrl = URL.createObjectURL(new Blob([buffer], { type: previewMime }))
      setPreviewUrl(objectUrl)
    }).catch((error: unknown) => {
      if (controller.signal.aborted) return
      setPreviewError(error instanceof Error ? error.message : 'No se pudo visualizar el adjunto.')
    })
    return () => { controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl) }
  }, [url, previewMime])
  return <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/70 p-4" onClick={onClose}><div className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl" onClick={(event) => event.stopPropagation()}><div className="flex items-center justify-between border-b border-slate-200 px-4 py-3"><div className="flex min-w-0 items-center gap-2"><FileText size={17} className="shrink-0 text-coral" /><span className="truncate text-sm font-semibold text-ink">{attachment.filename}</span></div><button onClick={onClose} className="rounded-lg p-2 text-slate-400 hover:bg-slate-100 hover:text-ink" aria-label="Cerrar visor"><X size={18} /></button></div><div className="flex min-h-[420px] flex-1 items-center justify-center overflow-auto bg-slate-100 p-4 sm:p-8">{!previewUrl && !previewError && <div className="flex items-center gap-2 text-sm text-slate-400"><RefreshCw size={16} className="animate-spin" />Cargando vista previa...</div>}{previewError && <div className="text-center text-sm text-red-600">{previewError}</div>}{previewUrl && isImage && <img src={previewUrl} alt={attachment.filename} className="max-h-[72vh] max-w-full rounded-lg object-contain shadow-lg" />}{previewUrl && isPdf && <iframe src={previewUrl} title={attachment.filename} className="h-[72vh] w-full rounded-lg bg-white" />}{previewUrl && !isImage && !isPdf && <div className="text-center text-sm text-slate-500">Este tipo de archivo no tiene vista previa disponible.</div>}</div><div className="flex items-center justify-between border-t border-slate-200 px-4 py-3 text-xs text-slate-400"><span>Vista previa desde el correo · {previewMime}</span><button onClick={onClose} className="btn-soft">Cerrar</button></div></div></div>
}

function attachmentMime(attachment: GmailAttachment) {
  if (attachment.mimeType && attachment.mimeType !== 'application/octet-stream') return attachment.mimeType
  const extension = attachment.filename.toLowerCase().split('.').pop()
  return ({ pdf: 'application/pdf', png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp', gif: 'image/gif' } as Record<string, string>)[extension ?? ''] ?? 'application/octet-stream'
}

function EmptyMailDetail() { return <div className="flex min-h-[480px] lg:min-h-0 items-center justify-center border-t border-slate-200 bg-slate-50/30 p-8 text-center lg:border-l lg:border-t-0"><div><div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-400"><Mail size={22} /></div><div className="mt-4 text-sm font-semibold text-ink">Selecciona un mensaje</div><div className="mt-1 text-xs text-slate-400">El contenido del correo aparecerá aquí.</div></div></div> }

function ErrorNotice({ text, onClose }: { text: string; onClose: () => void }) { return <div className="mb-5 flex items-center justify-between rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"><div className="flex items-center gap-2"><CircleHelp size={17} />{text}</div><button onClick={onClose}><X size={16} /></button></div> }
function timeLabel(value: string | null) { return value ? formatoMexico({ day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }).format(new Date(value)) : 'Sin fecha' }
function formatBytes(value: number) { return value < 1024 * 1024 ? `${Math.max(1, Math.round(value / 1024))} KB` : `${(value / (1024 * 1024)).toFixed(1)} MB` }

function Notice({ text, onClose }: { text: string; onClose: () => void }) { return <div className="mb-5 flex items-center justify-between rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700"><div className="flex items-center gap-2"><CheckCircle2 size={17} />{text}</div><button onClick={onClose}><X size={16} /></button></div> }

function ExtractionWorkspace() {
  const [params] = useSearchParams()
  const [mode, setMode] = useState<ExtractionMode>(() => params.get('mode') === 'gemini' ? 'gemini' : 'manual')
  const { archivos, lote } = useMemo(() => leerArchivos(params), [params])
  // Otra lista de archivos es otro lote: se reinicia todo (el aviso de salida protege los cambios sin guardar).
  const firmaLote = `${lote ? 'lote' : 'enlace'}|${archivos.map((archivo) => archivo.clave).join('|')}`
  return <div className="space-y-5"><ExtractionTabsWorkspace key={firmaLote} archivos={archivos} lote={lote} mode={mode} onModeChange={setMode} /></div>
}

/** Lo que cada pestaña informa a su contenedor: estado guardado (tras cargar) y si tiene cambios sin guardar. */
type ReportePestana = { guardado: EstadoExtraccion | null; sinGuardar: boolean }
type ColaPestana = { estado: EstadoCola; guardado: EstadoExtraccion | null; error: string | null }
/** Resultado de Gemini obtenido por la cola para un archivo; `id` evita aplicarlo dos veces. */
type ResultadoCola = { id: number; datos: GeminiExtractionResponse }
let idResultadoCola = 0

const estiloPestana: Record<EstadoPestana, { etiqueta: string; clase: string }> = {
  en_cola: { etiqueta: 'En cola', clase: claseEstado('en_cola') },
  extrayendo: { etiqueta: 'Extrayendo', clase: claseEstado('extrayendo') },
  extraido: { etiqueta: 'Extraído', clase: claseEstado('extraido') },
  error: { etiqueta: 'Error', clase: claseEstado('error') },
  borrador: { etiqueta: 'Borrador', clase: claseEstado('borrador') },
  revisado: { etiqueta: 'Revisado', clase: claseEstado('revisado') },
  enviado: { etiqueta: 'Enviado', clase: claseEstado('enviado') },
  borrador_local: { etiqueta: 'Borrador local', clase: claseEstado('borrador_local') },
  sin_extraer: { etiqueta: 'Sin extraer', clase: claseEstado('sin_extraer') },
}

/**
 * Extracción con pestañas: una por archivo. Cada pestaña es un ExtractionReviewWorkspace independiente que se monta
 * la primera vez que se abre y después se conserva oculto, así sus ediciones no se pierden ni se mezclan.
 * Aquí viven la cola (extracción en secuencia) y el único aviso de salida, que considera todas las pestañas.
 */
export function ExtractionTabsWorkspace({ archivos, lote, mode, onModeChange }: { archivos: ArchivoExtraccion[]; lote: boolean; mode: ExtractionMode; onModeChange: (mode: ExtractionMode) => void }) {
  const [activa, setActiva] = useState<string | null>(archivos[0]?.clave ?? null)
  const [visitadas, setVisitadas] = useState<string[]>(() => (archivos[0] ? [archivos[0].clave] : []))
  const [cola, setCola] = useState<Record<string, ColaPestana>>({})
  const [resultados, setResultados] = useState<Record<string, ResultadoCola>>({})
  const [reportes, setReportes] = useState<Record<string, ReportePestana>>({})
  const salidas = useRef(new Map<string, () => void>())
  const colaRef = useRef<ColaExtraccion<ArchivoExtraccion, GeminiExtractionResponse> | null>(null)
  const archivosIniciales = useRef(archivos)
  const cuentaRef = useRef<string | null>(inboxStore.cachedStatus()?.cuentaId ?? null)

  useEffect(() => {
    if (!lote) return
    const nueva = crearColaExtraccion<ArchivoExtraccion, GeminiExtractionResponse>({
      consultarGuardado: async (archivo) => (archivo.partId ? (await extraccionesApi.obtener(archivo.messageId, archivo.partId))?.estado ?? null : null),
      tieneBorradorLocal: async (archivo) => {
        if (!archivo.partId) return false
        const status = await inboxStore.loadStatus().catch(() => inboxStore.cachedStatus())
        // Cuenta con que se escribirán, al salir, los borradores locales de las pestañas que nunca se abrieron.
        if (status?.cuentaId) cuentaRef.current = status.cuentaId
        return Boolean(status?.cuentaId && borradores.leer(claveBorrador(status.cuentaId, archivo.messageId, archivo.partId)))
      },
      extraer: async (archivo, signal) => {
        const status = await geminiApi.status()
        if (!status.enabled) throw new Error('Gemini no está conectado o habilitado en FastAPI.')
        // Se piden los campos de la configuración (Configuración → Campos que se capturan).
        const plantilla = await plantillaVigente.cargar()
        return geminiApi.extract(archivo.messageId, archivo.attachmentId, { signal, campos: camposParaSolicitar(aplicarPlantilla([], plantilla)) })
      },
      alCambiar: (clave, evento) => {
        if (evento.estado !== 'terminado') {
          setCola((prev) => ({ ...prev, [clave]: { estado: evento.estado, guardado: null, error: null } }))
          return
        }
        const resultado = evento.resultado
        if (resultado.tipo === 'extraido') {
          idResultadoCola += 1
          const id = idResultadoCola
          setResultados((prev) => ({ ...prev, [clave]: { id, datos: resultado.resultado } }))
        }
        const siguiente: ColaPestana = resultado.tipo === 'guardado' ? { estado: 'guardado', guardado: resultado.estado, error: null }
          : resultado.tipo === 'error' ? { estado: 'error', guardado: null, error: resultado.mensaje }
            : { estado: resultado.tipo, guardado: null, error: null }
        setCola((prev) => ({ ...prev, [clave]: siguiente }))
      },
    })
    colaRef.current = nueva
    void nueva.agregar(archivosIniciales.current)
    return () => { nueva.cancelar(); colaRef.current = null }
  }, [lote])

  const activar = (clave: string) => {
    setActiva(clave)
    setVisitadas((prev) => (prev.includes(clave) ? prev : [...prev, clave]))
  }
  const reintentar = (clave: string) => {
    const archivo = archivos.find((item) => item.clave === clave)
    if (archivo) void colaRef.current?.agregar([archivo])
  }
  const reportar = useCallback((clave: string, reporte: ReportePestana) => setReportes((prev) => (prev[clave]?.guardado === reporte.guardado && prev[clave]?.sinGuardar === reporte.sinGuardar ? prev : { ...prev, [clave]: reporte })), [])
  const registrarSalida = useCallback((clave: string, alSalir: (() => void) | null) => {
    if (alSalir) salidas.current.set(clave, alSalir)
    else salidas.current.delete(clave)
  }, [])

  // Resultado de Gemini que aún no aplicó ninguna pestaña: la pestaña nunca se abrió (o no terminó de cargar), así que
  // no informa nada; el resultado solo vive aquí y también cuenta como cambio sin guardar.
  const sinAbrirConResultado = (clave: string) => Boolean(resultados[clave]) && !reportes[clave]
  const tieneCambios = (clave: string) => Boolean(reportes[clave]?.sinGuardar) || sinAbrirConResultado(clave)
  const conCambios = archivos.filter((archivo) => tieneCambios(archivo.clave))
  const haySinGuardar = conCambios.length > 0
  const porExtraer = archivos.filter((archivo) => cola[archivo.clave]?.estado === 'en_cola' || cola[archivo.clave]?.estado === 'extrayendo')
  const hayQueAvisar = haySinGuardar || porExtraer.length > 0
  const estadoDe = (clave: string) => estadoPestana(cola[clave]?.estado, reportes[clave] ? reportes[clave].guardado : undefined, cola[clave]?.guardado ?? null)

  /** Escribe ya el borrador local de cada archivo con cambios: las pestañas abiertas el suyo; aquí, los no abiertos. */
  const escribirBorradores = useRef<() => void>(() => undefined)
  escribirBorradores.current = () => {
    salidas.current.forEach((alSalir) => alSalir())
    const cuenta = cuentaRef.current ?? inboxStore.cachedStatus()?.cuentaId ?? null
    if (!cuenta) return
    for (const archivo of archivos) {
      const resultado = resultados[archivo.clave]
      if (!resultado || !archivo.partId || !sinAbrirConResultado(archivo.clave)) continue
      // Sin nada guardado en el backend (la cola no extrae lo guardado): el borrador parte de un documento vacío.
      const { documento } = documentoDesdeExtraccion(resultado.datos, [], nuevoLoteExtraccion(), aplicarPlantilla([], camposConfiguradosDe(resultado.datos)))
      borradores.guardar(claveBorrador(cuenta, archivo.messageId, archivo.partId), { version_base: null, guardadoEn: new Date().toISOString(), documento })
    }
  }

  // Al recargar o cerrar: el navegador muestra su aviso genérico (no permite texto propio) y, si de verdad se sale
  // (pagehide), se escriben los borradores locales para no perder lo extraído.
  useEffect(() => {
    if (!hayQueAvisar) return
    const alSalir = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    const alOcultar = () => escribirBorradores.current()
    window.addEventListener('beforeunload', alSalir)
    window.addEventListener('pagehide', alOcultar)
    // La sesión se cierra por inactividad: el login reemplaza la app, así que los borradores se escriben ya.
    window.addEventListener(EVENTO_GUARDAR_BORRADORES, alOcultar)
    return () => { window.removeEventListener('beforeunload', alSalir); window.removeEventListener('pagehide', alOcultar); window.removeEventListener(EVENTO_GUARDAR_BORRADORES, alOcultar) }
  }, [hayQueAvisar])

  // Aviso al navegar dentro de la app (otra sección u otro lote). Cambiar de pestaña no cambia la URL.
  const blocker = useBlocker(({ currentLocation, nextLocation }) => hayQueAvisar && (currentLocation.pathname !== nextLocation.pathname || currentLocation.search !== nextLocation.search))
  const salirSinGuardar = () => {
    // Borradores locales ya (sin esperar el debounce); al desmontar, la cola se cancela.
    escribirBorradores.current()
    blocker.proceed?.()
  }

  if (archivos.length === 0) return <ExtractionReviewWorkspace archivo={null} mode={mode} onModeChange={onModeChange} />

  const barra = <BarraPestanas archivos={archivos} activa={activa} onActivar={activar} estadoDe={estadoDe} sinGuardar={tieneCambios} />
  return <>
    {archivos.map((archivo, indice) => visitadas.includes(archivo.clave) && <div key={archivo.clave} role="tabpanel" id={`panel-extraccion-${indice}`} aria-labelledby={`pestana-extraccion-${indice}`} hidden={archivo.clave !== activa}>
      <ErrorBoundary zona="la revisión del documento"><ExtractionReviewWorkspace archivo={archivo} mode={mode} onModeChange={onModeChange} barraPestanas={archivo.clave === activa ? barra : null} cola={cola[archivo.clave]} resultadoCola={resultados[archivo.clave] ?? null} onReintentar={() => reintentar(archivo.clave)} onReporte={reportar} registrarSalida={registrarSalida} /></ErrorBoundary>
    </div>)}
    {blocker.state === 'blocked' && <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/60 p-4"><div role="alertdialog" aria-modal="true" aria-labelledby="titulo-salir" className="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl">
      <div id="titulo-salir" className="font-display text-lg font-bold text-ink">{haySinGuardar ? 'Hay cambios sin guardar' : 'La extracción sigue en curso'}</div>
      {haySinGuardar && <p className="mt-2 text-sm leading-6 text-slate-600">{conCambios.length === 1 ? <>Los cambios de <strong>{conCambios[0].filename}</strong> no están guardados en el backend.</> : <>{conCambios.length} archivos tienen cambios que no están guardados en el backend: {conCambios.map((archivo) => archivo.filename).join(', ')}.</>} Se conservarán como borrador local en este navegador y podrás restaurarlos al volver.</p>}
      {porExtraer.length > 0 && <p className="mt-2 text-sm font-semibold leading-6 text-amber-800">Quedan {porExtraer.length} archivo{porExtraer.length === 1 ? '' : 's'} por extraer; se cancelarán.</p>}
      <div className="mt-4 flex flex-wrap justify-end gap-2"><button type="button" onClick={() => blocker.reset?.()} className="btn-primary px-3 py-2 text-sm">{haySinGuardar ? 'Seguir editando' : 'Quedarme'}</button><button type="button" onClick={salirSinGuardar} className="btn-soft px-3 py-2 text-sm">{haySinGuardar ? 'Salir sin guardar' : 'Salir y cancelar'}</button></div>
    </div></div>}
  </>
}

function BarraPestanas({ archivos, activa, onActivar, estadoDe, sinGuardar }: { archivos: ArchivoExtraccion[]; activa: string | null; onActivar: (clave: string) => void; estadoDe: (clave: string) => EstadoPestana; sinGuardar: (clave: string) => boolean }) {
  return <nav aria-label="Archivos de este lote" className="panel overflow-hidden">
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-2.5"><div className="text-sm font-bold text-ink">Archivos</div><div className="text-[11px] text-slate-400">{archivos.length} archivo{archivos.length === 1 ? '' : 's'} · cada pestaña tiene su documento, sus movimientos y su validación</div></div>
    <div role="tablist" className="flex gap-1.5 overflow-x-auto p-2 scrollbar-thin">{archivos.map((archivo, indice) => {
      const estado = estiloPestana[estadoDe(archivo.clave)]
      const seleccionada = archivo.clave === activa
      const pendiente = sinGuardar(archivo.clave)
      return <button key={archivo.clave} type="button" role="tab" id={`pestana-extraccion-${indice}`} aria-selected={seleccionada} aria-controls={`panel-extraccion-${indice}`} onClick={() => onActivar(archivo.clave)} className={`flex min-w-0 max-w-[280px] shrink-0 items-center gap-2 rounded-lg border px-3 py-2 text-left text-xs transition ${seleccionada ? 'border-coral bg-orange-50/60 text-ink' : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'}`}>
        {/\.(png|jpe?g|webp|gif)$/i.test(archivo.filename) ? <FileImage size={14} className="shrink-0 text-coral" /> : <FileText size={14} className="shrink-0 text-coral" />}
        <span className="min-w-0 truncate font-semibold" title={archivo.filename}>{archivo.filename}</span>
        <span className={`shrink-0 rounded-full px-1.5 py-0.5 text-[9px] font-bold ${estado.clase}`}>{estado.etiqueta}</span>
        {pendiente && <span title="Cambios sin guardar" aria-label="Cambios sin guardar" className="h-2 w-2 shrink-0 rounded-full bg-amber-500" />}
      </button>
    })}</div>
  </nav>
}

type AvisoCombinacion = { conservadas: number; noAparecen: number; campos: string[] }
/** Una sola lista por documento: los modos manual y Gemini muestran y editan el mismo documento. */
type CampoResumenEditable = 'banco' | 'titular' | 'cuenta' | 'periodo' | 'moneda' | CampoMontoResumen
/** Celda a la que se copia el dato del documento al hacer clic en su recuadro. */
type DestinoCaptura = { tipo: 'movimiento'; id: string; campo: CampoEditable } | { tipo: 'resumen'; campo: Exclude<CampoResumenEditable, 'banco'> } | { tipo: 'documento'; campoId: string }
/** «RFC: XAXX…» → «XAXX…» cuando el texto del documento trae delante el nombre del dato. */
const sinNombreDelante = (texto: string, nombre: string) => {
  const limpio = texto.replace(/\s+/g, ' ').trim()
  const comparable = (valor: string) => valor.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
  const prefijo = comparable(nombre).replace(/\s+/g, ' ').trim()
  if (!prefijo || !comparable(limpio).startsWith(prefijo)) return limpio
  const resto = limpio.slice(prefijo.length).replace(/^[\s:.#-]+/, '').trim()
  return resto || limpio
}
const resumenVacio = (): Resumen => ({ banco: '', titular: '', cuenta: '', periodo: '', moneda: '', saldo_inicial: '', total_cargos: '', total_abonos: '', saldo_final: '', dudosos: [] })
const etiquetaResumen: Record<CampoResumenEditable, string> = { banco: 'Banco', titular: 'Titular', cuenta: 'Cuenta', periodo: 'Periodo', moneda: 'Moneda', saldo_inicial: 'Saldo inicial', total_abonos: 'Total abonos', total_cargos: 'Total cargos', saldo_final: 'Saldo final' }
const camposResumen: CampoResumenEditable[] = ['banco', 'titular', 'cuenta', 'periodo', 'moneda', 'saldo_inicial', 'total_abonos', 'total_cargos', 'saldo_final']
type VerificacionVisor = { estado: EstadoTextoDocumento; onTexto: (paginas: PaginaTexto[] | null) => void; marcas: MarcaVerificacion[]; disponible: boolean; visible: boolean; onAlternar: () => void; resaltado: Resaltado | null; onClicMarca: (marca: MarcaVerificacion) => void; panel: React.ReactNode }

type ListaDocumento = { documentKey: string | null; documento: DocumentoEditable; aviso: AvisoCombinacion | null; warnings: string[]; avisosCampos: Record<string, AvisoCampo> }
/** Mensaje junto a una columna manual tras buscarla con la IA. */
type AvisoCampo = { tipo: 'exito' | 'info' | 'error'; texto: string }
const avisoDeLlenado = (resultado: ResultadoLlenado): AvisoCampo => ({ tipo: resultado.estado === 'llenado' || resultado.estado === 'dato_del_documento' ? 'exito' : 'info', texto: mensajeLlenado(resultado) })
/** Última versión confirmada por el backend para este documento. */
type VersionGuardada = { documentKey: string; version: number; estado: EstadoExtraccion; actualizado: string; firma: string; envios: IntentoEnvio[]; enviado_en: string | null }
type OfertaBorrador = { documentKey: string; borrador: BorradorLocal; versionGuardada: number | null }
let loteExtraccion = 0
/** Identificador del lote con que se marcan las filas de una extracción (lo usa combinarExtraccion). */
function nuevoLoteExtraccion() {
  loteExtraccion += 1
  return `${Date.now().toString(36)}${loteExtraccion}`
}
const borradores = borradoresLocales()
const listaVacia = (documentKey: string | null): ListaDocumento => ({ documentKey, documento: documentoVacio(), aviso: null, warnings: [], avisosCampos: {} })
const etiquetaEstado: Record<EstadoExtraccion, string> = { borrador: 'Borrador', revisado: 'Revisado', enviado: 'Enviado' }

type PropsRevision = {
  archivo: ArchivoExtraccion | null
  mode: ExtractionMode
  onModeChange: (mode: ExtractionMode) => void
  /** Barra de pestañas: se muestra entre el área documento/movimientos y la validación. */
  barraPestanas?: React.ReactNode
  /** Estado de este archivo en la cola de extracción en lote (undefined fuera de un lote). */
  cola?: ColaPestana
  resultadoCola?: ResultadoCola | null
  onReintentar?: () => void
  onReporte?: (clave: string, reporte: ReportePestana) => void
  registrarSalida?: (clave: string, alSalir: (() => void) | null) => void
}

function ExtractionReviewWorkspace({ archivo, mode, onModeChange, barraPestanas = null, cola, resultadoCola = null, onReintentar, onReporte, registrarSalida }: PropsRevision) {
  const navigate = useNavigate()
  const [page, setPage] = useState(1)
  const [extracting, setExtracting] = useState(false)
  const [progress, setProgress] = useState(0)
  const [lista, setLista] = useState<ListaDocumento>(() => listaVacia(null))
  const [guardado, setGuardado] = useState<VersionGuardada | null>(null)
  const [carga, setCarga] = useState<{ documentKey: string | null; estado: 'cargando' | 'listo' | 'error'; error: string | null }>({ documentKey: null, estado: 'listo', error: null })
  const [recargas, setRecargas] = useState(0)
  const [cuentaId, setCuentaId] = useState<string | null>(() => inboxStore.cachedStatus()?.cuentaId ?? null)
  const [ofertaBorrador, setOfertaBorrador] = useState<OfertaBorrador | null>(null)
  const [abrirMenuCampo, setAbrirMenuCampo] = useState(0)
  const [sugerenciasCerradas, setSugerenciasCerradas] = useState<string | null>(null)
  const [guardando, setGuardando] = useState(false)
  const [resultadoGuardado, setResultadoGuardado] = useState<{ documentKey: string; tipo: 'exito' | 'error' | 'conflicto'; mensaje: string } | null>(null)
  const [confirmandoRevision, setConfirmandoRevision] = useState<ProblemasRevision | null>(null)
  const [geminiStatus, setGeminiStatus] = useState<GeminiStatus | null>(null)
  const [geminiError, setGeminiError] = useState<string | null>(null)
  const [confirmandoReextraccion, setConfirmandoReextraccion] = useState(false)
  // Verificación visual (solo de esta pestaña): texto del PDF, celda destino del clic, fila resaltada.
  const [textoDocumento, setTextoDocumento] = useState<{ documentKey: string | null; estado: 'listo' | 'sin_texto' | 'error'; paginas: PaginaTexto[] } | null>(null)
  const [verificacionVisible, setVerificacionVisible] = useState(true)
  const [destino, setDestino] = useState<DestinoCaptura | null>(null)
  const [resaltado, setResaltado] = useState<Resaltado | null>(null)
  const [mensajeCaptura, setMensajeCaptura] = useState<{ tipo: 'info' | 'error'; texto: string } | null>(null)
  const [filaPorAgregar, setFilaPorAgregar] = useState<number | null>(null)
  const [llenandoCampos, setLlenandoCampos] = useState<{ documentKey: string | null; campos: string[] }>({ documentKey: null, campos: [] })
  // Asocia cada extracción a su documento y descarta respuestas tardías de documentos anteriores.
  const [controlador] = useState(crearControladorExtraccion)
  const messageId = archivo?.messageId ?? null
  const attachmentId = archivo?.attachmentId ?? null
  const partId = archivo?.partId ?? null
  const filename = archivo?.filename ?? 'Documento recibido'
  const fileType = filename.split('.').pop()?.toUpperCase() ?? 'PDF'
  const documentKey = messageId && attachmentId ? `${messageId}:${partId ?? attachmentId}` : null
  const documentKeyActual = useRef(documentKey)
  useEffect(() => { documentKeyActual.current = documentKey }, [documentKey])
  // Solo lectura: saber si este documento todavía se enviará solo, para avisar antes de guardarlo a mano.
  const [estadoAuto, setEstadoAuto] = useState<EstadoAutomatico | null>(null)
  const [confirmandoGuardadoAuto, setConfirmandoGuardadoAuto] = useState<(() => void) | null>(null)
  useEffect(() => {
    let vivo = true
    setConfirmandoGuardadoAuto(null)
    if (!documentKey) return
    Promise.resolve().then(() => automaticoApi.estado()).then((valor) => { if (vivo) setEstadoAuto(valor ?? null) }).catch(() => { if (vivo) setEstadoAuto(null) })
    return () => { vivo = false }
  }, [documentKey])

  const deEsteDocumento = lista.documentKey === documentKey
  const documento = deEsteDocumento ? lista.documento : documentoVacio()
  const transactions = documento.transacciones
  // Sugerencias de la IA que aún no son columna (p. ej. de una extracción automática): el aviso abre el menú "+ Campo".
  const sugerenciasPendientes = sugerenciasDisponibles(documento.sugerencias_campos, documento.campos_extra).length
  const aviso = deEsteDocumento ? lista.aviso : null
  const versionGuardada = guardado?.documentKey === documentKey ? guardado : null
  const cargaLista = carga.documentKey === documentKey && carga.estado === 'listo'
  const sinGuardar = Boolean(documentKey) && cargaLista && hayCambios(documento, versionGuardada?.firma ?? null)
  const claveLocal = cuentaId && messageId && partId ? claveBorrador(cuentaId, messageId, partId) : null
  const oferta = ofertaBorrador?.documentKey === documentKey ? ofertaBorrador : null
  const avisoGuardado = resultadoGuardado?.documentKey === documentKey ? resultadoGuardado : null
  /** Cualquier cambio de contenido vuelve el documento a borrador hasta que se guarde o se marque como revisado. */
  const setTransactions = (actualizar: (items: Transaccion[]) => Transaccion[]) => setLista((prev) => {
    const base = prev.documentKey === documentKey ? prev : listaVacia(documentKey)
    return { ...base, documento: { ...base.documento, estado: 'borrador', transacciones: actualizar(base.documento.transacciones) } }
  })
  const dudososCount = transactions.reduce((total, transaccion) => total + transaccion.dudosos.length, 0)
  const correcciones = contarCorrecciones(transactions)
  const huboExtraccion = documento.resumen !== null || transactions.some((transaccion) => transaccion.origen !== 'manual')
  // La misma validación del backend, recalculada sobre la lista editada.
  // Tipo de documento: solo Estado de cuenta tiene columnas fijas y validación contable.
  const tipos = useSyncExternalStore(tiposVigentes.suscribir, tiposVigentes.actual)
  useEffect(() => { void tiposVigentes.cargar() }, [])
  const contable = esContable(documento.tipo_documento)
  const tipoActual = documento.tipo_documento?.tipo_id ? tipos.find((tipo) => tipo.id === documento.tipo_documento?.tipo_id) ?? null : contable ? tipos.find((tipo) => tipo.contable) ?? null : null
  // Fuera de estado de cuenta: la sección del tipo; sin sección no hay tabla. Un documento sin tipo puede traer "Filas".
  const seccionTabla = contable ? null : tipoActual ? tipoActual.seccion?.nombre ?? null : transactions.length > 0 ? 'Filas' : null
  const nombreSeccion = contable ? 'Movimientos' : seccionTabla ?? 'Datos del documento'
  const validacion = useMemo(() => (contable ? validarContabilidad(documento.resumen ?? {}, transactions, documento.formato_numerico) : VALIDACION_NO_APLICA), [contable, documento.resumen, transactions, documento.formato_numerico])
  const alertas = useMemo(() => alertasPorFila(validacion), [validacion])
  const problemas = useMemo(() => contarProblemas(validacion, documento.resumen, transactions, contable), [validacion, documento.resumen, transactions, contable])
  // Aviso de siniestro: sus campos son la plantilla del TIPO DE SINIESTRO (Colisión, Daños, GMM…), no los del tipo.
  const esAviso = Boolean(tipoActual?.catalogo_siniestros)
  const plantillasSiniestro = usePlantillasSiniestro(tipos.some((tipo) => tipo.catalogo_siniestros))
  const siniestroDocumento = esAviso ? documento.tipo_documento?.siniestro ?? null : null
  const plantillaDocumento = plantillasSiniestro.lista?.find((item) => item.id === siniestroDocumento?.id) ?? null
  const camposFuera = useMemo(() => (esAviso ? fueraDePlantilla(documento.campos_extra, plantillaDocumento) : new Set<string>()), [esAviso, documento.campos_extra, plantillaDocumento])
  /** Elegir el tipo de siniestro: carga los campos de su plantilla (ids sc-…) sin borrar lo capturado. */
  const elegirTipoSiniestro = (plantilla: PlantillaSiniestro) => setLista((prev) => {
    const base = prev.documentKey === documentKey ? prev : listaVacia(documentKey)
    return { ...base, documento: { ...base.documento, estado: 'borrador', ...elegirSiniestro(base.documento, plantilla) } }
  })
  const plantillaSiniestroActualizada = async () => {
    const lista = await plantillasSiniestro.recargar()
    const nueva = lista.find((item) => item.id === siniestroDocumento?.id)
    if (nueva) elegirTipoSiniestro(nueva)
  }
  /** "Cambiar tipo": el documento queda con el tipo elegido y recibe sus campos vacíos (nunca se borra nada). */
  const cambiarTipo = (tipoId: string) => {
    const tipo = tipos.find((item) => item.id === tipoId)
    if (!tipo) return
    setLista((prev) => {
      const base = prev.documentKey === documentKey ? prev : listaVacia(documentKey)
      const tipo_documento = deteccionManual(tipo, base.documento.tipo_documento)
      if (tipo.catalogo_siniestros) {
        // Aviso de siniestro: los campos los pone el tipo de siniestro (el que ya traía, o el que se elija en el selector).
        const plantilla = plantillasSiniestro.lista?.find((item) => item.id === tipo_documento.siniestro?.id)
        const documento = { ...base.documento, estado: 'borrador' as const, tipo_documento }
        return { ...base, documento: plantilla ? { ...documento, ...elegirSiniestro(documento, plantilla) } : documento }
      }
      const campos = aplicarPlantilla(base.documento.campos_extra, tipo.contable ? plantillaVigente.actual() : tipo.campos)
      return { ...base, documento: { ...base.documento, estado: 'borrador', campos_extra: campos, tipo_documento } }
    })
  }

  // Verificación visual: se recalcula con cada edición; nada de esto se guarda.
  const esPdf = filename.toLowerCase().endsWith('.pdf')
  const esImagen = /\.(png|jpe?g|webp|gif)$/i.test(filename)
  const textoActual = textoDocumento?.documentKey === documentKey ? textoDocumento : null
  const estadoTexto: EstadoTextoDocumento = esImagen ? 'imagen' : !esPdf ? 'otro' : textoActual?.estado ?? 'cargando'
  // La verificación visual compara movimientos de un estado de cuenta: en otros tipos no se calcula.
  const datosDocumento = useMemo(() => (contable && textoActual?.estado === 'listo' ? detectarDatos(textoActual.paginas) : null), [contable, textoActual])
  const verificacion = useMemo(() => (datosDocumento ? verificar(datosDocumento, { resumen: documento.resumen, transacciones: transactions, formato_numerico: documento.formato_numerico }) : null), [datosDocumento, documento.resumen, transactions, documento.formato_numerico])
  const verificando = verificacionVisible && verificacion !== null
  // Copiar a un dato del documento (RFC…): todo el texto del documento se vuelve clicable, no solo lo reconocido.
  const destinoDocumento = destino?.tipo === 'documento' ? destino.campoId : null
  const marcasTexto = useMemo<MarcaVerificacion[] | null>(() => {
    if (!destinoDocumento || textoActual?.estado !== 'listo') return null
    return textoActual.paginas.flatMap((pagina) => pagina.fragmentos.map((fragmento, indice) => ({
      id: `texto-${pagina.numero}-${indice}`, grupo: 'texto' as const, campo: 'concepto' as const, etiqueta: 'Texto', textoDocumento: fragmento.texto.trim(), valorCapturado: '', estado: 'no_se_captura' as const,
      recuadro: { pagina: pagina.numero, x: fragmento.x, y: fragmento.y, ancho: fragmento.ancho, alto: fragmento.alto }, filaDocumento: null, transaccionId: null,
    })).filter((marca) => marca.textoDocumento))
  }, [destinoDocumento, textoActual])
  const sinRespaldo = useMemo(() => new Set(verificando ? verificacion!.sinRespaldo : []), [verificando, verificacion])

  const aplicadoCola = useRef<number | null>(null)

  useEffect(() => {
    let active = true
    // Cambiar de documento cancela la extracción en curso: su respuesta tardía se descartará.
    controlador.cancelar()
    setLista(listaVacia(documentKey))
    setGuardado(null)
    setOfertaBorrador(null)
    setResultadoGuardado(null)
    setConfirmandoRevision(null)
    setGeminiError(null)
    setConfirmandoReextraccion(false)
    setExtracting(false)
    setProgress(0)
    aplicadoCola.current = null
    setDestino(null)
    setResaltado(null)
    setMensajeCaptura(null)
    setFilaPorAgregar(null)
    if (!documentKey) {
      setGeminiStatus(null)
      setCarga({ documentKey, estado: 'listo', error: null })
      return () => { active = false; controlador.cancelar() }
    }
    void geminiApi.status().then((status) => {
      if (active) setGeminiStatus(status)
    }).catch((error: unknown) => {
      if (active) setGeminiError(error instanceof Error ? `Extracción IA no disponible: ${error.message}` : 'Extracción IA no disponible.')
    })
    if (!messageId || !partId) {
      // Enlace antiguo sin partId: se puede revisar, pero no hay clave estable para guardar.
      setCarga({ documentKey, estado: 'listo', error: null })
      return () => { active = false; controlador.cancelar() }
    }
    // Primero lo guardado en el backend (fuente de verdad); solo si no existe se ofrece extraer.
    setCarga({ documentKey, estado: 'cargando', error: null })
    void Promise.all([extraccionesApi.obtener(messageId, partId), inboxStore.loadStatus().catch(() => inboxStore.cachedStatus())])
      .then(([guardadoBackend, status]) => {
        if (!active) return
        const cuenta = status?.cuentaId ?? null
        setCuentaId(cuenta)
        let firmaServidor: string | null = null
        if (guardadoBackend) {
          const documentoGuardado = documentoDesdeGuardado(guardadoBackend)
          firmaServidor = firmaContenido(documentoGuardado)
          setLista({ documentKey, documento: documentoGuardado, aviso: null, warnings: [], avisosCampos: {} })
          setGuardado({ documentKey, version: guardadoBackend.version, estado: guardadoBackend.estado, actualizado: guardadoBackend.actualizado, firma: firmaServidor, envios: guardadoBackend.envios ?? [], enviado_en: guardadoBackend.enviado_en })
        }
        const clave = cuenta ? claveBorrador(cuenta, messageId, partId) : null
        const borrador = clave ? borradores.leer(clave) : null
        if (clave && borrador) {
          // Un borrador idéntico a lo guardado no aporta nada: se descarta sin preguntar.
          if (firmaServidor !== null && firmaContenido(borrador.documento) === firmaServidor) borradores.borrar(clave)
          else setOfertaBorrador({ documentKey, borrador, versionGuardada: guardadoBackend?.version ?? null })
        }
        setCarga({ documentKey, estado: 'listo', error: null })
      })
      .catch((error: unknown) => {
        if (active) setCarga({ documentKey, estado: 'error', error: error instanceof Error ? error.message : 'No se pudo cargar la extracción guardada.' })
      })
    return () => { active = false; controlador.cancelar() }
  }, [documentKey, messageId, partId, controlador, recargas])

  // Borrador local: copia de los cambios aún no guardados, escrita ~2 s después de la última edición.
  useEffect(() => {
    if (!claveLocal || !sinGuardar || oferta) return
    const temporizador = window.setTimeout(() => borradores.guardar(claveLocal, { version_base: versionGuardada?.version ?? null, guardadoEn: new Date().toISOString(), documento }), 2000)
    return () => window.clearTimeout(temporizador)
  }, [claveLocal, sinGuardar, oferta, documento, versionGuardada])

  // El aviso al salir vive en el contenedor de pestañas (React Router admite un solo bloqueador): esta pestaña le
  // informa si tiene cambios sin guardar y le deja cómo escribir su borrador local al salir.
  const alSalirRef = useRef<() => void>(() => undefined)
  alSalirRef.current = () => {
    // El borrador local se escribe ya (sin esperar el debounce) para no perder los últimos cambios.
    if (claveLocal && !oferta && sinGuardar) borradores.guardar(claveLocal, { version_base: versionGuardada?.version ?? null, guardadoEn: new Date().toISOString(), documento })
  }
  useEffect(() => {
    if (!documentKey || !registrarSalida) return
    registrarSalida(documentKey, () => alSalirRef.current())
    return () => registrarSalida(documentKey, null)
  }, [documentKey, registrarSalida])
  const estadoGuardado = versionGuardada?.estado ?? null
  useEffect(() => {
    if (documentKey && cargaLista && onReporte) onReporte(documentKey, { guardado: estadoGuardado, sinGuardar })
  }, [documentKey, cargaLista, estadoGuardado, sinGuardar, onReporte])

  const cambiarCampo = (id: string, campo: CampoEditable, valor: string) => setTransactions((items) => items.map((item) => item.id === id ? editarCampo(item, campo, valor) : item))
  const eliminarTransaccion = (id: string) => setTransactions((items) => items.filter((item) => item.id !== id))
  const agregarTransaccion = () => setTransactions((items) => [...items, nuevaTransaccion()])
  /** Número del movimiento: escribir otro número lo mueve a esa posición (el orden por fecha se aplica al extraer). */
  const moverMovimiento = (id: string, numero: number) => setTransactions((items) => moverTransaccion(items, id, numero))
  /** Columnas adicionales ("+ Campo"): como cualquier cambio de contenido, vuelven el documento a borrador. */
  const setColumnas = (actualizar: (columnas: ColumnasDocumento) => ColumnasDocumento) => setLista((prev) => {
    const base = prev.documentKey === documentKey ? prev : listaVacia(documentKey)
    const { transacciones, campos_extra } = actualizar({ transacciones: base.documento.transacciones, campos_extra: base.documento.campos_extra })
    return { ...base, documento: { ...base.documento, estado: 'borrador', transacciones, campos_extra } }
  })
  const cambiarExtra = (id: string, campoId: string, valor: string) => setTransactions((items) => items.map((item) => item.id === id ? editarExtra(item, campoId, valor) : item))
  /**
   * "Agregar también a la configuración": el campo nuevo del documento queda vinculado (plantilla_id) a un campo nuevo
   * de la configuración. Si ya hay un campo configurado con ese nombre, se vincula a él; si no se puede guardar, el
   * campo queda solo en el documento y se avisa junto a él.
   */
  const vincularConfiguracion = (plantillaId: string, configurado: Omit<CampoPlantilla, 'id'>) => {
    const clave = documentKey
    const fijarVinculo = (nuevoId: string | null, aviso?: AvisoCampo) => setLista((prev) => {
      if (prev.documentKey !== clave) return prev
      const campo = prev.documento.campos_extra.find((item) => item.plantilla_id === plantillaId)
      if (!campo) return prev
      const { plantilla_id: _vinculo, ...resto } = campo
      const actualizado: CampoExtra = nuevoId ? { ...resto, plantilla_id: nuevoId } : resto
      return {
        ...prev,
        documento: { ...prev.documento, campos_extra: prev.documento.campos_extra.map((item) => (item === campo ? actualizado : item)) },
        avisosCampos: aviso ? { ...prev.avisosCampos, [campo.id]: aviso } : prev.avisosCampos,
      }
    })
    const tipoDelDocumento = esContable(documento.tipo_documento) ? null : documento.tipo_documento?.tipo_id ?? null
    void (async () => {
      try {
        if (tipoDelDocumento) {
          const tipo = (await tiposVigentes.cargar()).find((item) => item.id === tipoDelDocumento)
          if (!tipo) throw new Error('el tipo de documento ya no existe')
          const existente = tipo.campos.find((campo) => nombreComparable(campo.nombre) === nombreComparable(configurado.nombre))
          if (existente) { fijarVinculo(existente.id); return }
          const respuesta = await tiposDocumentoApi.editar(tipo.id, solicitudDe(tipo, agregarAPlantilla(tipo.campos, { ...configurado, id: plantillaId })))
          tiposVigentes.fijar(respuesta.tipos)
          return
        }
        const actual = await plantillaCamposApi.obtener()
        const existente = actual.campos.find((campo) => nombreComparable(campo.nombre) === nombreComparable(configurado.nombre))
        if (existente) { fijarVinculo(existente.id); return }
        const guardada = await plantillaCamposApi.guardar(agregarAPlantilla(actual.campos, { ...configurado, id: plantillaId }))
        plantillaVigente.fijar(guardada.campos)
      } catch (error) {
        fijarVinculo(null, { tipo: 'error', texto: `No se pudo agregar «${configurado.nombre}» a la configuración: ${error instanceof Error ? error.message : 'error desconocido'}` })
      }
    })()
  }
  /** Agrega el campo al documento y, si se pidió, lo vincula a la configuración con un id nuevo. */
  const agregarYVincular = (actualizar: (columnas: ColumnasDocumento) => ColumnasDocumento, configurado: Omit<CampoPlantilla, 'id'> | null) => {
    if (!configurado) { setColumnas(actualizar); return }
    const plantillaId = nuevoIdPlantilla()
    setColumnas((columnas) => {
      const resultado = actualizar(columnas)
      return { ...resultado, campos_extra: resultado.campos_extra.map((campo) => (columnas.campos_extra.some((previo) => previo.id === campo.id) ? campo : { ...campo, plantilla_id: plantillaId })) }
    })
    vincularConfiguracion(plantillaId, configurado)
  }
  const elegirSugerencia = (sugerencia: SugerenciaCampo, tambienConfiguracion = false) => agregarYVincular(
    (columnas) => aplicarSugerencia(columnas, sugerencia),
    tambienConfiguracion ? { nombre: sugerencia.nombre, origen: 'ia', alcance: sugerencia.valores.length > 0 ? 'movimiento' : 'documento', clave: sugerencia.clave } : null,
  )
  const agregarCampo = (nombre: string, alcance: AlcanceCampo, tambienConfiguracion = false) => agregarYVincular(
    (columnas) => ({ ...columnas, campos_extra: agregarCampoManual(columnas.campos_extra, nombre, alcance) }),
    tambienConfiguracion ? { nombre: nombre.replace(/\s+/g, ' ').trim(), origen: 'manual', alcance } : null,
  )
  const cambiarValorDocumento = (id: string, valor: string) => setColumnas((columnas) => ({ ...columnas, campos_extra: editarValorDocumento(columnas.campos_extra, id, valor) }))
  /** El usuario corrige el tipo que eligió la IA (una vez para todos ↔ en cada movimiento). */
  const cambiarTipoCampo = (id: string, alcance: AlcanceCampo) => setColumnas((columnas) => cambiarAlcance(columnas, id, alcance))
  const renombrarColumna = (id: string, nombre: string) => setColumnas((columnas) => ({ ...columnas, campos_extra: renombrarCampo(columnas.campos_extra, id, nombre) }))
  const eliminarColumna = (id: string) => setColumnas((columnas) => eliminarCampo(columnas, id))
  const cerrarAvisoCampo = (id: string) => setLista((prev) => (prev.documentKey === documentKey ? { ...prev, avisosCampos: Object.fromEntries(Object.entries(prev.avisosCampos).filter(([clave]) => clave !== id)) } : prev))
  /** "Llenar con IA": busca solo esta columna manual con las filas actuales y llena únicamente las celdas vacías. */
  const llenarConIa = async (campoId: string) => {
    const campo = documento.campos_extra.find((item) => item.id === campoId)
    if (!campo || !messageId || !attachmentId || !documentKey || llenandoCampos.campos.includes(campoId)) return
    const clave = documentKey
    const filas = transactions
    const ids = filas.map((fila) => fila.id)
    setLlenandoCampos((prev) => ({ documentKey: clave, campos: [...(prev.documentKey === clave ? prev.campos : []), campoId] }))
    let aviso: AvisoCampo | null = null
    let respuesta: Awaited<ReturnType<typeof geminiApi.llenarCampo>> | null = null
    try {
      respuesta = await geminiApi.llenarCampo(messageId, attachmentId, campo.nombre, filas.map(({ fecha, concepto, referencia, cargo, abono }) => ({ fecha, concepto, referencia, cargo, abono })))
    } catch (error) {
      aviso = { tipo: 'error', texto: `No se pudo buscar «${campo.nombre}»: ${error instanceof Error ? error.message : 'error desconocido'}` }
    }
    // Una respuesta tardía de otro documento se descarta.
    if (documentKeyActual.current !== clave) return
    setLlenandoCampos((prev) => (prev.documentKey === clave ? { ...prev, campos: prev.campos.filter((id) => id !== campoId) } : prev))
    setLista((prev) => {
      if (prev.documentKey !== clave) return prev
      const actual = prev.documento.campos_extra.find((item) => item.id === campoId)
      if (!actual) return prev
      if (!respuesta) return { ...prev, avisosCampos: { ...prev.avisosCampos, [campoId]: aviso! } }
      // Las filas borradas mientras se buscaba se ignoran; solo se llenan las celdas que siguen vacías.
      const { transacciones, campo: campoNuevo, resultado } = llenarColumnaManual(prev.documento.transacciones, actual, respuesta.encontrado, fuenteDeLlenado(respuesta, ids))
      // Un dato del documento se llena una sola vez en el campo, nunca en cada movimiento.
      const campos_extra = campoNuevo === actual ? prev.documento.campos_extra : prev.documento.campos_extra.map((item) => (item.id === campoId ? campoNuevo : item))
      const documentoNuevo = resultado.llenadas > 0 ? { ...prev.documento, estado: 'borrador' as const, transacciones, campos_extra } : prev.documento
      return { ...prev, documento: documentoNuevo, avisosCampos: { ...prev.avisosCampos, [campoId]: avisoDeLlenado(resultado) } }
    })
  }
  /** Edición del resumen: como cualquier cambio de contenido, vuelve el documento a borrador; el campo deja de ser dudoso. */
  const cambiarResumen = (campo: CampoResumenEditable, valor: string) => setLista((prev) => {
    const base = prev.documentKey === documentKey ? prev : listaVacia(documentKey)
    const actual = base.documento.resumen ?? resumenVacio()
    if (actual[campo] === valor) return base
    return { ...base, documento: { ...base.documento, estado: 'borrador', resumen: { ...actual, [campo]: valor, dudosos: actual.dudosos.filter((dudoso) => dudoso !== campo) } } }
  })

  const textoRecibido = useCallback((paginas: PaginaTexto[] | null) => {
    setTextoDocumento({ documentKey, estado: paginas === null ? 'error' : tieneCapaDeTexto(paginas) ? 'listo' : 'sin_texto', paginas: paginas ?? [] })
  }, [documentKey])
  const nombreDestino = (valor: DestinoCaptura) => {
    if (valor.tipo === 'documento') return `${documento.campos_extra.find((campo) => campo.id === valor.campoId)?.nombre ?? 'Dato'} del documento`
    if (valor.tipo === 'resumen') return `${etiquetaResumen[valor.campo]} del resumen`
    const posicion = transactions.findIndex((transaccion) => transaccion.id === valor.id)
    return `${ETIQUETA_CAMPO[valor.campo]} del movimiento ${posicion + 1}`
  }
  const enfocarCeldaMovimiento = (id: string, campo: CampoEditable) => {
    setDestino({ tipo: 'movimiento', id, campo })
    setResaltado({ transaccionId: id, filaDocumento: null, origen: 'tabla' })
    setFilaPorAgregar(null)
  }
  /** Dato del documento (RFC…): con el texto del documento listo, cualquier texto del documento se puede copiar a él. */
  const enfocarValorDocumento = (campoId: string) => {
    setFilaPorAgregar(null)
    if (estadoTexto !== 'listo') { setDestino(null); return }
    setDestino({ tipo: 'documento', campoId })
    setVerificacionVisible(true)
  }
  const enfocarCampoResumen = (campo: CampoResumenEditable) => {
    // El banco no se verifica en el documento: no tiene recuadro del que copiar.
    setDestino(campo === 'banco' ? null : { tipo: 'resumen', campo })
    setFilaPorAgregar(null)
  }
  /** Clic en un recuadro: copia a la celda destino, ofrece agregar un movimiento faltante o resalta su fila. */
  const clicMarca = (marca: MarcaVerificacion) => {
    setMensajeCaptura(null)
    if (destino?.tipo === 'documento') {
      const campo = documento.campos_extra.find((item) => item.id === destino.campoId)
      if (!campo) { setDestino(null); return }
      const texto = sinNombreDelante(marca.textoDocumento, campo.nombre).slice(0, 500)
      cambiarValorDocumento(campo.id, texto)
      setMensajeCaptura({ tipo: 'info', texto: `Copiado a ${campo.nombre} del documento: ${texto}` })
      setDestino(null)
      return
    }
    if (destino && verificacion) {
      if (!compatibles(destino.campo, marca.campo)) {
        setMensajeCaptura({ tipo: 'error', texto: `No se copió: ${marca.etiqueta.toLowerCase()} no corresponde a ${nombreDestino(destino).toLowerCase()}. Haz clic en ${destino.campo === 'fecha' ? 'una fecha' : ['cargo', 'abono', 'saldo', 'saldo_inicial', 'total_cargos', 'total_abonos', 'saldo_final'].includes(destino.campo) ? 'un importe' : 'un texto'} del documento.` })
        return
      }
      const valor = valorParaCaptura(destino.campo, marca.textoDocumento, verificacion.formato)
      if (!valor.ok) {
        setMensajeCaptura({ tipo: 'error', texto: `No se copió: ${valor.mensaje}` })
        return
      }
      if (destino.tipo === 'movimiento') cambiarCampo(destino.id, destino.campo, valor.valor)
      else cambiarResumen(destino.campo, valor.valor)
      setMensajeCaptura({ tipo: 'info', texto: `Copiado a ${nombreDestino(destino).toLowerCase()}: ${valor.valor}` })
      setDestino(null)
      return
    }
    if (marca.grupo === 'movimientos' && marca.filaDocumento !== null && marca.transaccionId === null && marca.estado === 'falta') {
      setFilaPorAgregar(marca.filaDocumento)
      setResaltado({ transaccionId: null, filaDocumento: marca.filaDocumento, origen: 'documento' })
      return
    }
    if (marca.grupo === 'movimientos') setResaltado({ transaccionId: marca.transaccionId, filaDocumento: marca.filaDocumento, origen: 'documento' })
  }
  const agregarDesdeDocumento = () => {
    const fila = filaPorAgregar === null ? null : datosDocumento?.filas[filaPorAgregar] ?? null
    if (!fila || !verificacion) return
    const nuevo = movimientoDesdeFila(fila, verificacion.formato)
    const emparejamiento = verificacion.emparejamiento
    setTransactions((items) => {
      const posicion = posicionParaInsertar(fila.indice, emparejamiento, items)
      return [...items.slice(0, posicion), nuevo, ...items.slice(posicion)]
    })
    setFilaPorAgregar(null)
    setResaltado({ transaccionId: nuevo.id, filaDocumento: fila.indice, origen: 'documento' })
    setMensajeCaptura({ tipo: 'info', texto: 'Movimiento agregado desde el documento.' })
  }
  const selectMode = (nextMode: ExtractionMode) => onModeChange(nextMode)

  const restaurarBorrador = () => {
    if (!oferta) return
    setLista({ documentKey, documento: oferta.borrador.documento, aviso: null, warnings: [], avisosCampos: {} })
    setOfertaBorrador(null)
  }
  const descartarBorrador = () => {
    if (claveLocal) borradores.borrar(claveLocal)
    setOfertaBorrador(null)
  }

  const guardar = async (estado: 'borrador' | 'revisado', confirmarProblemas = false) => {
    if (!messageId || !partId || !documentKey || guardando) return
    const clave = documentKey
    const enviado: DocumentoEditable = { ...documento, estado }
    const transaccionesEnviadas = documento.transacciones
    const camposEnviados = documento.campos_extra
    setConfirmandoRevision(null)
    setGuardando(true)
    setResultadoGuardado(null)
    const resultado = await ejecutarGuardado(() => extraccionesApi.guardar(messageId, partId, {
      version_base: versionGuardada?.version ?? null,
      estado,
      confirmar_problemas: confirmarProblemas,
      resumen: enviado.resumen ?? undefined,
      transacciones: enviado.transacciones,
      formato_numerico: enviado.formato_numerico,
      modelo: enviado.modelo,
      prompt_version: enviado.prompt_version,
      filename,
      attachmentId,
      campos_extra: enviado.campos_extra,
      sugerencias_campos: enviado.sugerencias_campos,
      ...(enviado.tipo_documento ? { tipo_documento: enviado.tipo_documento } : {}),
    }))
    if (documentKeyActual.current !== clave) return
    setGuardando(false)
    if (resultado.ok) {
      const { extraccion } = resultado
      setGuardado({ documentKey: clave, version: extraccion.version, estado: extraccion.estado, actualizado: extraccion.actualizado, firma: firmaContenido({ ...enviado, estado: extraccion.estado }), envios: extraccion.envios ?? [], enviado_en: extraccion.enviado_en })
      // Las ediciones hechas mientras se guardaba siguen pendientes; solo se refleja el estado si no hubo cambios.
      setLista((prev) => (prev.documentKey === clave && prev.documento.transacciones === transaccionesEnviadas && prev.documento.campos_extra === camposEnviados ? { ...prev, documento: { ...prev.documento, estado: extraccion.estado } } : prev))
      if (claveLocal) borradores.borrar(claveLocal)
      setOfertaBorrador(null)
      inboxStore.invalidarEstados()
      setResultadoGuardado({ documentKey: clave, tipo: 'exito', mensaje: `Guardado en el backend como ${etiquetaEstado[extraccion.estado].toLowerCase()} · versión ${extraccion.version}.` })
    } else if (resultado.tipo === 'revision_con_problemas' && resultado.problemas) {
      setConfirmandoRevision(resultado.problemas)
    } else {
      setResultadoGuardado({ documentKey: clave, tipo: resultado.tipo === 'conflicto' ? 'conflicto' : 'error', mensaje: `No se guardó: ${resultado.mensaje}` })
    }
  }
  /** Un envío (exitoso o no) devuelve la extracción auditada: se actualiza estado e historial sin tocar el contenido. */
  const alActualizarEnvio = (extraccion: ExtraccionGuardada) => {
    if (!documentKey || documentKeyActual.current !== documentKey) return
    const clave = documentKey
    const firma = firmaContenido(documentoDesdeGuardado(extraccion))
    setGuardado((prev) => (prev && prev.documentKey === clave ? { ...prev, version: extraccion.version, estado: extraccion.estado, actualizado: extraccion.actualizado, firma, envios: extraccion.envios ?? [], enviado_en: extraccion.enviado_en } : prev))
    setLista((prev) => (prev.documentKey === clave && firmaContenido({ ...prev.documento, estado: extraccion.estado }) === firma ? { ...prev, documento: { ...prev.documento, estado: extraccion.estado } } : prev))
    inboxStore.invalidarEstados()
  }
  const conAvisoEnvioAuto = (accion: () => void) => {
    if (envioAutomaticoSinEnviar(estadoAuto, messageId, partId, versionGuardada?.version ?? null)) setConfirmandoGuardadoAuto(() => accion)
    else accion()
  }
  const marcarRevisado = () => conAvisoEnvioAuto(() => {
    if (problemas.total > 0) setConfirmandoRevision(problemas)
    else void guardar('revisado')
  })
  const guardarCambios = () => conAvisoEnvioAuto(() => void guardar(documento.estado === 'revisado' ? 'revisado' : 'borrador', documento.estado === 'revisado'))
  const recargarGuardado = () => {
    if (claveLocal) borradores.guardar(claveLocal, { version_base: versionGuardada?.version ?? null, guardadoEn: new Date().toISOString(), documento })
    setRecargas((valor) => valor + 1)
  }

  /** Combina un resultado de Gemini con lo vigente de ESTE documento (lo guardado y las ediciones hechas mientras procesaba). */
  const aplicarResultadoGemini = (result: GeminiExtractionResponse, forzar: boolean) => {
    if (!documentKey) return
    const clave = documentKey
    const lote = nuevoLoteExtraccion()
    // Updater puro. El resultado queda como borrador con cambios sin guardar hasta que el usuario pulse Guardar.
    setLista((prev) => {
      const base = prev.documentKey === clave ? prev : listaVacia(clave)
      // Los campos de la configuración que el documento no tiene se agregan vacíos (nunca se borra nada).
      const campos = aplicarPlantilla(base.documento.campos_extra, camposConfiguradosDe(result))
      const { documento: combinado, combinacion, llenado } = documentoDesdeExtraccion(result, base.documento.transacciones, lote, campos)
      const mostrarAviso = forzar || combinacion.conservadas > 0 || llenado.length > 0
      return {
        documentKey: clave,
        documento: combinado,
        aviso: mostrarAviso ? { conservadas: combinacion.conservadas, noAparecen: combinacion.noAparecen, campos: llenado.map(mensajeLlenado) } : null,
        warnings: result.warnings,
        avisosCampos: Object.fromEntries(llenado.map((resultado) => [resultado.campoId, avisoDeLlenado(resultado)])),
      }
    })
  }

  // Resultado de la extracción en lote: solo llega el de este archivo (la cola lo entrega con su clave) y se aplica
  // una vez, cuando lo guardado ya cargó y no existe (la cola no extrae lo que ya está guardado).
  useEffect(() => {
    if (!resultadoCola || !documentKey || !cargaLista || versionGuardada || aplicadoCola.current === resultadoCola.id) return
    aplicadoCola.current = resultadoCola.id
    onModeChange('gemini')
    aplicarResultadoGemini(resultadoCola.datos, false)
  })

  const colaActiva = cola?.estado === 'en_cola' || cola?.estado === 'extrayendo'
  const solicitarExtraccion = () => {
    if (extracting || colaActiva || !documentKey) return
    if (huboExtraccion && correcciones > 0) {
      setConfirmandoReextraccion(true)
      return
    }
    void extraerConGemini()
  }
  const extraerConGemini = async () => {
    if (!messageId || !attachmentId || !documentKey) return
    const forzar = huboExtraccion
    setConfirmandoReextraccion(false)
    onModeChange('gemini')
    setGeminiError(null)
    setLista((prev) => (prev.documentKey === documentKey ? { ...prev, aviso: null } : prev))
    setExtracting(true)
    setProgress(25)
    await ejecutarExtraccion(controlador, documentKey, async (signal) => {
      const status = geminiStatus ?? await geminiApi.status()
      if (!status.enabled) throw new Error('Gemini no está conectado o habilitado en FastAPI.')
      const plantilla = await plantillaVigente.cargar()
      // Un tipo elegido a mano se respeta al volver a extraer; si no, el backend vuelve a detectarlo.
      const tipoId = documento.tipo_documento?.metodo === 'manual' ? documento.tipo_documento.tipo_id : null
      return geminiApi.extract(messageId, attachmentId, { forzar, signal, campos: camposParaSolicitar(aplicarPlantilla(documento.campos_extra, plantilla)), ...(tipoId ? { tipoId } : {}) })
    }, {
      exito: (result) => {
        aplicarResultadoGemini(result, forzar)
        setProgress(100)
      },
      error: (error) => {
        setProgress(0)
        setGeminiError(error instanceof Error ? `Extracción IA no disponible: ${error.message}` : 'Extracción IA no disponible.')
      },
      fin: () => setExtracting(false),
    })
  }

  if (!messageId || !attachmentId) return <div className="space-y-4"><section className="sticky top-2 z-20 flex items-center justify-between rounded-xl border border-slate-200 bg-white/95 p-4 shadow-sm backdrop-blur"><div><div className="eyebrow">Workspace de extracción</div><div className="text-sm font-bold text-ink">Sin documento seleccionado</div></div><button type="button" onClick={() => navigate('/emails')} className="btn-soft px-3 py-2"><ArrowLeft size={14} />Volver a correos</button></section><div className="grid gap-4 xl:grid-cols-[minmax(0,1.22fr)_minmax(390px,1fr)]"><EmptyDocumentViewer /><section className="panel flex min-h-[560px] items-center justify-center p-8 text-center"><div><div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-slate-400"><FileSearch size={22} /></div><div className="mt-4 text-sm font-bold text-ink">Sin transacciones para revisar</div><div className="mt-1.5 max-w-xs text-xs leading-5 text-slate-400">Selecciona un PDF o imagen desde Correos y pulsa Extraer para comenzar.</div></div></section></div></div>

  const cargando = carga.documentKey === documentKey && carga.estado === 'cargando'
  const errorCarga = carga.documentKey === documentKey && carga.estado === 'error' ? carga.error : null
  const puedeGuardar = Boolean(partId) && cargaLista && !guardando
  const puedeExtraer = cargaLista && !extracting && !colaActiva && !confirmandoReextraccion && geminiStatus?.enabled === true
  const estadoVisible = versionGuardada ? etiquetaEstado[versionGuardada.estado] : 'Sin guardar'
  const ultimoEnvioExitoso = versionGuardada?.envios.filter((intento) => intento.accion !== 'eliminar' && intento.resultado === 'exito').slice(-1)[0]
  const envioAuto = envioAutomaticoEncendido(estadoAuto) && versionGuardada ? ultimoEnvioAutomatico(versionGuardada.envios) : null
  const modificadoTrasEnvio = Boolean(ultimoEnvioExitoso) && (sinGuardar || (versionGuardada?.version ?? 0) > (ultimoEnvioExitoso?.version_extraccion ?? 0))

  return <div className="space-y-4">
    <section className="sticky top-2 z-20 rounded-xl border border-slate-200 bg-white/95 p-4 shadow-sm backdrop-blur">
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 flex-1 items-center gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-coral/10 text-coral"><FileText size={19} /></div>
            <div className="min-w-0 flex-1">
              <div className="eyebrow leading-snug">Revisión de {contable ? 'estado de cuenta' : (tipoActual?.nombre ?? 'documento').toLowerCase()} · {fileType}</div>
              <div title={filename} className="truncate text-base font-bold text-ink sm:text-lg">{filename}</div>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <span className={`inline-flex shrink-0 rounded-full px-3 py-1 text-xs font-bold ${claseEstado(versionGuardada?.estado ?? 'sin_extraer')}`}>{estadoVisible}{versionGuardada && ` · v${versionGuardada.version}`}</span>
            {sinGuardar && <span role="status" className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-amber-100 px-3 py-1 text-xs font-bold text-amber-800"><span className="h-1.5 w-1.5 rounded-full bg-amber-500" />Cambios sin guardar</span>}
            {modificadoTrasEnvio && <span className="inline-flex shrink-0 rounded-full bg-orange-100 px-3 py-1 text-xs font-bold text-orange-800">Modificado después del último envío</span>}
            <button type="button" onClick={() => navigate('/emails')} className="btn-soft px-3.5 py-2"><ArrowLeft size={14} />Volver</button>
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-3">
          <div className="flex flex-wrap items-center gap-3">
            <SelectorTipo tipos={tipos} detectado={documento.tipo_documento} actual={tipoActual} habilitado={cargaLista} onCambiar={cambiarTipo} />
            <div className="flex rounded-lg bg-slate-100 p-1"><button type="button" onClick={() => selectMode('manual')} className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-bold ${mode === 'manual' ? 'bg-white text-ink shadow-sm' : 'text-slate-500'}`}><UserRound size={13} />Manual</button><button type="button" onClick={() => selectMode('gemini')} className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-bold ${mode === 'gemini' ? 'bg-white text-violet-700 shadow-sm' : 'text-slate-500'}`}><Sparkles size={13} />Gemini</button></div>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            {mode === 'gemini' && <button type="button" onClick={solicitarExtraccion} disabled={!puedeExtraer} className="btn-primary px-3.5 py-2"><Sparkles size={14} className={extracting ? 'animate-pulse' : ''} />{extracting ? `Extrayendo ${progress}%` : cola?.estado === 'extrayendo' ? 'Extrayendo…' : cola?.estado === 'en_cola' ? 'En cola…' : geminiStatus?.enabled !== true ? 'Extracción IA no disponible' : huboExtraccion ? 'Re-extraer con Gemini' : 'Extraer con Gemini'}</button>}
            <button type="button" onClick={guardarCambios} disabled={!puedeGuardar || !sinGuardar} className="btn-soft px-3.5 py-2"><Check size={14} />{guardando ? 'Guardando…' : 'Guardar'}</button>
            <button type="button" onClick={marcarRevisado} disabled={!puedeGuardar || (contable ? transactions.length === 0 : transactions.length === 0 && documento.campos_extra.length === 0) || (versionGuardada !== null && versionGuardada.estado !== 'borrador' && !sinGuardar)} className="btn-primary px-3.5 py-2"><FileCheck2 size={14} />Marcar como revisado</button>
          </div>
        </div>
      </div>
      {documento.tipo_documento?.requiere_revision && <div role="status" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-800">Requiere revisión: {documento.tipo_documento.motivo ?? 'confirma el tipo de documento.'} No se enviará automáticamente. Elige el tipo o configúralo en Configuración → Tipos de documento.</div>}
      {envioAuto && <div role="status" className="mt-3 rounded-lg border border-violet-200 bg-violet-50 px-3 py-2.5 text-xs font-medium text-violet-800">{textoAvisoEnviadoAuto(envioAuto)}</div>}
      {!partId && <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-800">Este enlace no identifica el adjunto de forma estable, así que no se puede guardar. Vuelve a abrir el documento desde Correos.</div>}
      {mode === 'gemini' && !geminiStatus?.enabled && <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-800">{geminiError ?? 'Consultando disponibilidad de Gemini en FastAPI. La extracción no generará datos hasta que esté habilitado.'}</div>}
      {geminiError && geminiStatus?.enabled === true && <div className="mt-3"><ErrorNotice text={geminiError} onClose={() => setGeminiError(null)} /></div>}
      {extracting && <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-violet-500 transition-all" style={{ width: `${progress}%` }} /></div>}
      {!extracting && cola?.estado === 'extrayendo' && <div role="status" className="mt-3"><div className="mb-1 text-[11px] text-violet-700">Extrayendo con Gemini (un archivo a la vez)…</div><div className="h-1.5 overflow-hidden rounded-full bg-slate-100"><div className="h-full w-1/2 animate-pulse rounded-full bg-violet-500" /></div></div>}
      {cola?.estado === 'error' && <div role="alert" className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-xs text-red-700"><span>No se pudo extraer este archivo: {cola.error}</span>{onReintentar && <button type="button" onClick={onReintentar} className="btn-soft px-3 py-1.5 text-xs"><RefreshCw size={13} />Reintentar este archivo</button>}</div>}
      {errorCarga && <div role="alert" className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-xs text-red-700"><span>No se pudo cargar la extracción guardada: {errorCarga}</span><button type="button" onClick={() => setRecargas((valor) => valor + 1)} className="btn-soft px-3 py-1.5 text-xs"><RefreshCw size={13} />Reintentar</button></div>}
      {oferta && <div role="alertdialog" aria-labelledby="titulo-borrador-local" className="mt-3 rounded-lg border border-blue-200 bg-blue-50 px-3 py-3 text-xs text-blue-900"><div id="titulo-borrador-local" className="font-bold">Borrador local sin guardar · {formatoMexico({ dateStyle: 'medium', timeStyle: 'short' }).format(new Date(oferta.borrador.guardadoEn))}</div><div className="mt-1 leading-5">Este navegador conserva cambios que nunca llegaron al backend ({oferta.borrador.documento.transacciones.length} movimientos).{oferta.borrador.version_base !== oferta.versionGuardada && ` Se basan en ${oferta.borrador.version_base ? `la versión ${oferta.borrador.version_base}` : 'un documento sin guardar'} y lo guardado ahora es ${oferta.versionGuardada ? `la versión ${oferta.versionGuardada}` : 'nada'}.`}</div><div className="mt-2.5 flex flex-wrap gap-2"><button type="button" onClick={restaurarBorrador} className="btn-primary px-3 py-1.5 text-xs">Restaurar borrador local</button><button type="button" onClick={descartarBorrador} className="btn-soft px-3 py-1.5 text-xs">Descartar</button></div></div>}
      {confirmandoGuardadoAuto && <div role="alertdialog" aria-labelledby="confirmar-guardado-auto" className="mt-3 rounded-lg border border-amber-300 bg-amber-50 px-3 py-3 text-xs text-amber-900"><div id="confirmar-guardado-auto" className="leading-5">Este documento se enviará solo en la próxima revisión. Si lo guardas ahora, ya no se enviará automáticamente y tendrás que enviarlo a mano. ¿Continuar?</div><div className="mt-2.5 flex flex-wrap gap-2"><button type="button" onClick={() => setConfirmandoGuardadoAuto(null)} className="btn-primary px-3 py-1.5 text-xs">Esperar al envío automático</button><button type="button" onClick={() => { const accion = confirmandoGuardadoAuto; setConfirmandoGuardadoAuto(null); accion() }} className="btn-soft px-3 py-1.5 text-xs">Guardar de todos modos</button></div></div>}
      {confirmandoReextraccion && <div role="alertdialog" aria-labelledby="confirmar-reextraccion" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-3 text-xs text-amber-900"><div id="confirmar-reextraccion" className="font-bold">Este documento tiene {correcciones} corrección{correcciones === 1 ? '' : 'es'} manual{correcciones === 1 ? '' : 'es'}.</div><div className="mt-1 leading-5">Volver a extraer reemplaza solo las filas de la IA sin editar. Las filas manuales y las editadas se conservan; si una fila editada ya no aparece en la nueva extracción, se conserva marcada para revisión. El resultado queda como borrador hasta que lo guardes.</div><div className="mt-2.5 flex flex-wrap gap-2"><button type="button" onClick={() => void extraerConGemini()} className="btn-primary px-3 py-1.5 text-xs"><Sparkles size={13} />Re-extraer conservando correcciones</button><button type="button" onClick={() => setConfirmandoReextraccion(false)} className="btn-soft px-3 py-1.5 text-xs">Cancelar</button></div></div>}
      {confirmandoRevision && <div role="alertdialog" aria-labelledby="confirmar-revision" className="mt-3 rounded-lg border border-amber-300 bg-amber-50 px-3 py-3 text-xs text-amber-900"><div id="confirmar-revision" className="font-bold">Quedan {confirmandoRevision.total} problema{confirmandoRevision.total === 1 ? '' : 's'} sin resolver.</div><ul className="mt-1.5 list-disc space-y-0.5 pl-5">{confirmandoRevision.diferencias > 0 && <li>{confirmandoRevision.diferencias} comprobación{confirmandoRevision.diferencias === 1 ? '' : 'es'} contable{confirmandoRevision.diferencias === 1 ? '' : 's'} con diferencia.</li>}{confirmandoRevision.dudosos > 0 && <li>{confirmandoRevision.dudosos} importe{confirmandoRevision.dudosos === 1 ? '' : 's'} dudoso{confirmandoRevision.dudosos === 1 ? '' : 's'}.</li>}{confirmandoRevision.invalidos > 0 && <li>{confirmandoRevision.invalidos} importe{confirmandoRevision.invalidos === 1 ? '' : 's'} inválido{confirmandoRevision.invalidos === 1 ? '' : 's'}.</li>}{confirmandoRevision.en_revision > 0 && <li>{confirmandoRevision.en_revision} fila{confirmandoRevision.en_revision === 1 ? '' : 's'} marcada{confirmandoRevision.en_revision === 1 ? '' : 's'} para revisión.</li>}{confirmandoRevision.validacion_incompleta && <li>La validación contable no pudo completarse.</li>}</ul><div className="mt-2.5 flex flex-wrap gap-2"><button type="button" onClick={() => void guardar('revisado', true)} className="btn-primary px-3 py-1.5 text-xs">Marcar como revisado de todos modos</button><button type="button" onClick={() => setConfirmandoRevision(null)} className="btn-soft px-3 py-1.5 text-xs">Seguir revisando</button></div></div>}
      {aviso && <div className="mt-3"><AvisoReextraccion aviso={aviso} onClose={() => setLista((prev) => ({ ...prev, aviso: null }))} /></div>}
      {!contable && deEsteDocumento && lista.warnings.length > 0 && <div role="status" aria-label="Avisos de la extracción" className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-800"><ul className="list-disc space-y-0.5 pl-4">{lista.warnings.map((texto) => <li key={texto}>{texto}</li>)}</ul></div>}
      {sugerenciasPendientes > 0 && (transactions.length > 0 || !contable) && sugerenciasCerradas !== documentKey && <div role="status" className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-violet-200 bg-violet-50 px-3 py-2.5 text-xs text-violet-800"><span className="flex items-center gap-1.5"><Sparkles size={13} />La IA detectó {sugerenciasPendientes} campo{sugerenciasPendientes === 1 ? '' : 's'} que no está{sugerenciasPendientes === 1 ? '' : 'n'} en la tabla. Revisa las sugerencias y decide si agregarlos.</span><span className="flex gap-2"><button type="button" onClick={() => setAbrirMenuCampo((valor) => valor + 1)} className="btn-soft px-3 py-1.5 text-xs"><Plus size={13} />Ver sugerencias</button><button type="button" aria-label="Cerrar aviso de sugerencias" onClick={() => setSugerenciasCerradas(documentKey)} className="px-1 text-violet-500 hover:text-violet-800"><X size={14} /></button></span></div>}
      {avisoGuardado?.tipo === 'exito' && <div className="mt-3"><Notice text={avisoGuardado.mensaje} onClose={() => setResultadoGuardado(null)} /></div>}
      {avisoGuardado && avisoGuardado.tipo !== 'exito' && <div role="alert" className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"><span>{avisoGuardado.mensaje}{avisoGuardado.tipo === 'conflicto' && ' Tus cambios se conservan como borrador local en este navegador.'}</span><span className="flex gap-2">{avisoGuardado.tipo === 'conflicto' && <button type="button" onClick={recargarGuardado} className="btn-soft px-3 py-1.5 text-xs"><RefreshCw size={13} />Cargar la versión guardada</button>}<button type="button" onClick={() => setResultadoGuardado(null)} aria-label="Cerrar error"><X size={16} /></button></span></div>}
    </section>
    <div className="grid min-h-0 gap-4 2xl:h-[calc(100vh-226px)] 2xl:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)]">
      <section className="h-[75vh] min-h-[520px] min-w-0 overflow-hidden rounded-2xl 2xl:h-full"><DocumentViewer messageId={messageId} attachmentId={attachmentId} filename={filename} page={page} setPage={setPage} verificacion={{
        estado: estadoTexto,
        onTexto: textoRecibido,
        marcas: marcasTexto ?? (verificando ? verificacion!.marcas : []),
        disponible: contable && estadoTexto === 'listo',
        visible: verificacionVisible,
        onAlternar: () => { setVerificacionVisible((valor) => !valor); setDestino(null); setFilaPorAgregar(null) },
        resaltado,
        onClicMarca: clicMarca,
        panel: <PanelVerificacion noAplica={contable ? null : `La verificación visual compara los movimientos de un estado de cuenta; no aplica a ${tipoActual?.nombre ?? 'este tipo de documento'}.`} estado={estadoTexto} visible={verificacionVisible} resultado={verificacion} destino={destino ? nombreDestino(destino) : null} onCancelarDestino={() => setDestino(null)} mensaje={mensajeCaptura} onCerrarMensaje={() => setMensajeCaptura(null)} filaPorAgregar={filaPorAgregar === null ? null : datosDocumento?.filas[filaPorAgregar] ?? null} onAgregar={agregarDesdeDocumento} onCancelarAgregar={() => { setFilaPorAgregar(null); setResaltado(null) }} />,
      }} /></section>
      <section className="panel flex min-h-[520px] min-w-0 flex-col overflow-hidden 2xl:min-h-0">
        <div className="flex shrink-0 items-center justify-between border-b border-slate-200 px-4 py-3 sm:px-5"><div><div className="text-sm font-bold text-ink">{nombreSeccion}</div><div className="mt-0.5 text-[11px] text-slate-400">{versionGuardada ? `Guardado ${formatoMexico({ dateStyle: 'medium', timeStyle: 'short' }).format(new Date(versionGuardada.actualizado))}` : mode === 'gemini' ? 'Resultado del backend Gemini' : 'Captura manual'}</div></div>{(contable || seccionTabla) && <button type="button" onClick={agregarTransaccion} disabled={!cargaLista} className="btn-soft px-2.5 py-1.5 text-xs"><Plus size={14} />Agregar</button>}</div>
        {cargando && <div className="flex items-center justify-center gap-2 px-4 py-10 text-xs text-slate-400"><RefreshCw size={15} className="animate-spin" />Cargando la extracción guardada…</div>}
        {cargaLista && !versionGuardada && transactions.length === 0 && !extracting && !colaActiva && cola?.estado !== 'error' && <div className="border-b border-slate-100 bg-slate-50 px-4 py-3 text-xs text-slate-500">Este documento no tiene una extracción guardada. {mode === 'gemini' ? <>Pulsa <strong>Extraer con Gemini</strong> para obtenerla.</> : <>Captura los movimientos con <strong>Agregar</strong> o cambia al modo Gemini para extraerlos.</>}</div>}
        {!cargando && <div className="min-h-0 flex-1 overflow-auto scrollbar-thin"><TablaTransacciones transacciones={transactions} columnas={{
          campos: documento.campos_extra,
          seccion: contable ? undefined : seccionTabla,
          onCambiar: cambiarExtra,
          onCambiarValorDocumento: cambiarValorDocumento,
          onEnfocarDocumento: enfocarValorDocumento,
          destinoDocumento: destino?.tipo === 'documento' ? destino.campoId : null,
          onCambiarAlcance: cambiarTipoCampo,
          onRenombrar: renombrarColumna,
          onEliminar: eliminarColumna,
          onLlenar: (id) => void llenarConIa(id),
          llenando: llenandoCampos.documentKey === documentKey ? llenandoCampos.campos : [],
          motivoNoLlenar: geminiStatus?.enabled !== true ? 'Gemini no está conectado o habilitado.' : null,
          avisos: deEsteDocumento ? lista.avisosCampos : {},
          onCerrarAviso: cerrarAvisoCampo,
          menu: <MenuCampo campos={documento.campos_extra} sugerencias={documento.sugerencias_campos} huboExtraccionIa={huboExtraccion} onAplicar={elegirSugerencia} onAgregar={agregarCampo} solicitudAbrir={abrirMenuCampo} />,
          ...(esAviso ? {
            encabezadoDocumento: <SelectorSiniestro plantillas={plantillasSiniestro.lista} error={plantillasSiniestro.error} actual={siniestroDocumento} habilitado={cargaLista} onElegir={elegirTipoSiniestro}
              fuera={documento.campos_extra.filter((campo) => camposFuera.has(campo.id)).map((campo) => campo.nombre)} onPlantillaActualizada={plantillaSiniestroActualizada} />,
            fueraDePlantilla: camposFuera,
            sinDatos: siniestroDocumento ? undefined : 'Elige el tipo de siniestro para cargar los campos de su plantilla, o agrégalos con «+ Campo».',
          } : {}),
        }} alertas={alertas} onCambiar={cambiarCampo} onEliminar={eliminarTransaccion} onMover={moverMovimiento} sinRespaldo={sinRespaldo} resaltado={resaltado} destino={verificando && destino?.tipo === 'movimiento' ? destino : null} onEnfocar={enfocarCeldaMovimiento} /></div>}
        <div className="shrink-0 border-t border-slate-200 bg-slate-50/70 px-4 py-2.5 text-[11px] text-slate-400"><div className="flex flex-wrap items-center gap-1.5"><CircleHelp size={13} />{contable ? `${transactions.length} movimiento${transactions.length === 1 ? '' : 's'}.` : seccionTabla ? `${transactions.length} fila${transactions.length === 1 ? '' : 's'} en ${seccionTabla}.` : 'Este tipo no tiene sección repetible.'}{dudososCount > 0 && <span className="font-semibold text-amber-700">{dudososCount} importe{dudososCount === 1 ? '' : 's'} dudoso{dudososCount === 1 ? '' : 's'}: revísalo{dudososCount === 1 ? '' : 's'} contra el documento.</span>}</div></div>
      </section>
    </div>
    {barraPestanas}
    {contable && <PanelValidacion validacion={validacion} transacciones={transactions} conResumen={documento.resumen !== null} />}
    {partId && <div className="flex justify-end"><Link to={urlFlujo(messageId, partId)} className="btn-soft"><Workflow size={14} />Ver el flujo del documento</Link></div>}
    {partId && <ComparacionIA key={`comparar-${documentKey ?? 'sin-documento'}`} messageId={messageId} partId={partId} attachmentId={attachmentId} />}
    <ErrorBoundary key={`envio-${documentKey ?? 'sin-documento'}`} zona="el envío del documento"><PanelEnvioSaveData key={documentKey ?? 'sin-documento'} messageId={messageId} partId={partId} guardado={versionGuardada} sinGuardar={sinGuardar} modificadoTrasEnvio={modificadoTrasEnvio} onActualizado={alActualizarEnvio} /></ErrorBoundary>
    {contable && <ResumenEditable filename={filename} modelo={documento.modelo} resumen={documento.resumen} movimientos={transactions.length} warnings={deEsteDocumento ? lista.warnings : []} habilitado={cargaLista} destino={verificando && destino?.tipo === 'resumen' ? destino.campo : null} onCambiar={cambiarResumen} onEnfocar={enfocarCampoResumen} />}
  </div>
}

/** Tipo del documento con su color, cómo se detectó y un selector para cambiarlo. */
function SelectorTipo({ tipos, detectado, actual, habilitado, onCambiar }: { tipos: TipoDocumento[]; detectado: TipoDocumentoDetectado | undefined; actual: TipoDocumento | null; habilitado: boolean; onCambiar: (tipoId: string) => void }) {
  const nombre = actual?.nombre ?? detectado?.nombre ?? (detectado ? 'Sin configurar' : 'Estado de cuenta')
  const codigo = actual?.codigo ?? detectado?.codigo ?? (detectado ? null : 'EC')
  const color = actual?.color ?? detectado?.color ?? (detectado ? '#94a3b8' : '#2563eb')
  return <div className="flex min-w-0 shrink-0 flex-wrap items-center gap-2.5">
    <span data-testid="tipo-documento" title={textoDeteccion(detectado)} className="inline-flex max-w-[16rem] items-center gap-1.5 truncate rounded-full border px-3 py-1 text-xs font-bold" style={{ borderColor: `${color}55`, backgroundColor: `${color}14`, color }}>
      <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: color }} />{nombre}{codigo && ` · ${codigo}`}
    </span>
    {tipos.length > 0 && <select aria-label="Cambiar tipo de documento" value={actual?.id ?? ''} disabled={!habilitado} onChange={(event) => { if (event.target.value) onCambiar(event.target.value) }} className="max-w-[14rem] rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-700">
      {!actual && <option value="">Cambiar tipo…</option>}
      {tipos.map((tipo) => <option key={tipo.id} value={tipo.id}>{tipo.nombre} · {tipo.codigo}</option>)}
    </select>}
  </div>
}

function AvisoReextraccion({ aviso, onClose }: { aviso: AvisoCombinacion; onClose: () => void }) {
  const tono = aviso.noAparecen > 0 ? 'border-amber-200 bg-amber-50 text-amber-800' : 'border-emerald-200 bg-emerald-50 text-emerald-700'
  return <div role="status" className={`flex items-start justify-between gap-3 rounded-xl border px-4 py-3 text-sm ${tono}`}><div className="flex items-start gap-2"><CheckCircle2 size={17} className="mt-0.5 shrink-0" /><div><div className="font-semibold">Extracción combinada con tus correcciones.</div><div className="mt-0.5 text-xs">Se conservaron {aviso.conservadas} corrección{aviso.conservadas === 1 ? '' : 'es'}. {aviso.noAparecen} fila{aviso.noAparecen === 1 ? '' : 's'} quedaron marcadas como «no aparece en extracción».</div>{aviso.campos.length > 0 && <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs">{aviso.campos.map((texto) => <li key={texto}>{texto}</li>)}</ul>}</div></div><button type="button" onClick={onClose} aria-label="Cerrar aviso"><X size={16} /></button></div>
}

const etiquetaCampoInvalido = { cargo: 'Cargo dudoso o inválido.', abono: 'Abono dudoso o inválido.', saldo: 'Saldo dudoso o inválido.', cargo_y_abono: 'Tiene cargo y abono a la vez.' } as const

function alertasPorFila(validacion: ValidacionContable): Record<string, string[]> {
  const alertas: Record<string, string[]> = {}
  const agregar = (id: string, texto: string) => { alertas[id] = [...(alertas[id] ?? []), texto] }
  validacion.filas_discontinuas.forEach((fila) => agregar(fila.id, `Saldo esperado ${fila.saldo_esperado}, reportado ${fila.saldo_reportado} (diferencia ${fila.diferencia}).`))
  validacion.importes_invalidos.forEach((importe) => agregar(importe.id, etiquetaCampoInvalido[importe.campo]))
  return alertas
}

const estiloComprobacion = { ok: { etiqueta: 'Cuadra', clase: 'bg-emerald-50 text-emerald-700' }, diferencia: { etiqueta: 'Diferencia', clase: 'bg-red-50 text-red-700' }, no_verificable: { etiqueta: 'Sin verificar', clase: 'bg-slate-100 text-slate-600' } } as const
const tituloComprobacion = { total_cargos: 'Total de cargos', total_abonos: 'Total de abonos', saldo_final: 'Saldo inicial + abonos − cargos = saldo final', continuidad: 'Continuidad de saldos por fila' } as const

function PanelValidacion({ validacion, transacciones, conResumen }: { validacion: ValidacionContable; transacciones: Transaccion[]; conResumen: boolean }) {
  if (transacciones.length === 0 && !conResumen) return null
  const numero = (id: string) => transacciones.findIndex((transaccion) => transaccion.id === id) + 1
  const general = validacion.cuadra === true ? { texto: 'Cuadra', clase: 'border-emerald-200 bg-emerald-50 text-emerald-800' } : validacion.cuadra === false ? { texto: 'No cuadra', clase: 'border-red-200 bg-red-50 text-red-800' } : { texto: 'Sin verificar', clase: 'border-slate-200 bg-slate-50 text-slate-700' }
  return <section className="panel overflow-hidden" aria-labelledby="titulo-validacion"><div className="flex flex-col justify-between gap-3 border-b border-slate-200 p-5 sm:flex-row sm:items-center sm:p-6"><div><div className="eyebrow mb-2">Validación contable · tolerancia {validacion.tolerancia}</div><h2 id="titulo-validacion" className="font-display text-xl font-extrabold tracking-tight text-ink">¿Cuadra la lista revisada?</h2><p className="mt-1.5 text-sm text-slate-500">Se recalcula al editar. {conResumen ? 'Compara los movimientos contra el resumen extraído del documento.' : 'Sin resumen del documento: solo se verifica la continuidad de saldos.'}</p></div><span className={`shrink-0 rounded-full border px-3 py-1.5 text-xs font-bold ${general.clase}`}>{general.texto}</span></div><div className="grid gap-5 p-5 sm:p-6 lg:grid-cols-[minmax(0,1fr)_minmax(280px,.8fr)]"><div><dl className="mb-4 grid grid-cols-2 gap-3"><div className="rounded-lg border border-slate-100 bg-slate-50/60 p-3"><dt className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Suma de cargos</dt><dd className="mt-1 text-sm font-semibold tabular-nums text-ink">{validacion.suma_cargos ?? '—'}</dd></div><div className="rounded-lg border border-slate-100 bg-slate-50/60 p-3"><dt className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Suma de abonos</dt><dd className="mt-1 text-sm font-semibold tabular-nums text-ink">{validacion.suma_abonos ?? '—'}</dd></div></dl><ul className="space-y-2">{validacion.comprobaciones.map((item) => <li key={item.id} className="rounded-lg border border-slate-100 p-3"><div className="flex items-center justify-between gap-3"><span className="text-xs font-bold text-ink">{tituloComprobacion[item.id]}</span><span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold ${estiloComprobacion[item.estado].clase}`}>{estiloComprobacion[item.estado].etiqueta}</span></div>{(item.esperado !== null || item.calculado !== null) && <div className="mt-1 text-[11px] tabular-nums text-slate-500">Documento: {item.esperado ?? '—'} · Calculado: {item.calculado ?? '—'}{item.diferencia !== null && ` · Diferencia: ${item.diferencia}`}</div>}{item.mensaje && item.estado !== 'ok' && <div className="mt-1 text-[11px] text-slate-500">{item.mensaje}</div>}</li>)}</ul></div><div className="space-y-3 text-xs">{validacion.filas_discontinuas.length > 0 && <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-red-800"><div className="font-bold">Continuidad rota</div><ul className="mt-1.5 space-y-1">{validacion.filas_discontinuas.map((fila) => <li key={fila.id} className="tabular-nums">Fila {numero(fila.id)}: esperado {fila.saldo_esperado}, reportado {fila.saldo_reportado} (diferencia {fila.diferencia})</li>)}</ul></div>}{validacion.importes_invalidos.length > 0 && <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-amber-900"><div className="font-bold">Importes que impiden sumar</div><ul className="mt-1.5 space-y-1">{validacion.importes_invalidos.map((importe) => <li key={`${importe.id}-${importe.campo}`}>Fila {numero(importe.id)}: {etiquetaCampoInvalido[importe.campo]}</li>)}</ul></div>}{validacion.filas_excluidas.length > 0 && <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-slate-600">{validacion.filas_excluidas.length} fila{validacion.filas_excluidas.length === 1 ? '' : 's'} de saldo (inicial, anterior o final) excluida{validacion.filas_excluidas.length === 1 ? '' : 's'} de las sumas: fila{validacion.filas_excluidas.length === 1 ? '' : 's'} {validacion.filas_excluidas.map(numero).join(', ')}.</div>}{validacion.filas_discontinuas.length === 0 && validacion.importes_invalidos.length === 0 && validacion.filas_excluidas.length === 0 && <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-slate-500">Sin observaciones por fila.</div>}</div></div></section>
}

const CAMPOS_MONTO_DEL_RESUMEN: string[] = ['saldo_inicial', 'total_cargos', 'total_abonos', 'saldo_final']

/** Resumen del estado de cuenta, editable en ambos modos. Sin origen por campo: el tipo Resumen no lo tiene. */
function ResumenEditable({ filename, modelo, resumen, movimientos, warnings, habilitado, destino, onCambiar, onEnfocar }: { filename: string; modelo: string | null; resumen: Resumen | null; movimientos: number; warnings: string[]; habilitado: boolean; destino: CampoResumenEditable | null; onCambiar: (campo: CampoResumenEditable, valor: string) => void; onEnfocar: (campo: CampoResumenEditable) => void }) {
  const valores = resumen ?? resumenVacio()
  return <section className="panel overflow-hidden" aria-labelledby="titulo-resumen"><div className="border-b border-slate-200 bg-violet-50/50 p-5 sm:p-6"><div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-start"><div><div className="eyebrow mb-2 text-violet-700">Resumen del estado de cuenta</div><h2 id="titulo-resumen" className="font-display text-xl font-extrabold tracking-tight text-ink">Datos documentales</h2><p className="mt-1.5 text-sm text-slate-500">{modelo ? `Gemini · ${modelo}` : 'Captura manual'} · {movimientos} movimientos</p></div><span className="rounded-full bg-white px-3 py-2 text-xs font-semibold text-violet-700">{filename}</span></div></div><div className="grid gap-5 p-5 sm:p-6 lg:grid-cols-[minmax(0,1fr)_minmax(280px,.7fr)]"><div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{camposResumen.map((campo) => { const monto = CAMPOS_MONTO_DEL_RESUMEN.includes(campo); const dudoso = monto && valores.dudosos.includes(campo as CampoMontoResumen); return <label key={campo} className={`rounded-lg border p-3 ${destino === campo ? 'border-blue-300 ring-2 ring-blue-400' : dudoso ? 'border-amber-200 bg-amber-50' : 'border-slate-100 bg-slate-50/60'}`}><span className="flex items-center justify-between text-[10px] font-bold uppercase tracking-wider text-slate-400">{etiquetaResumen[campo]}{dudoso && <span className="text-amber-700">Dudoso</span>}</span><input aria-label={`${etiquetaResumen[campo]} del resumen`} value={valores[campo]} disabled={!habilitado} placeholder="No identificado" inputMode={monto ? 'decimal' : undefined} onFocus={() => onEnfocar(campo)} onChange={(event) => onCambiar(campo, event.target.value)} className={`mt-1 w-full rounded-md border border-transparent bg-transparent px-1 py-0.5 text-sm font-semibold outline-none placeholder:font-normal placeholder:text-slate-300 hover:border-slate-200 focus:border-coral focus:bg-white ${dudoso ? 'text-amber-900' : 'text-ink'} ${monto ? 'tabular-nums' : ''}`} /></label> })}</div><div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-slate-600"><div className="text-[10px] font-bold uppercase tracking-wider">Advertencias de la extracción</div>{warnings.length > 0 ? <ul className="mt-2 space-y-1 text-xs">{warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul> : <div className="mt-2 text-xs">Sin advertencias.</div>}</div></div></section>
}

const etiquetaResultadoEnvio: Record<IntentoEnvio['resultado'], { texto: string; clase: string }> = {
  exito: { texto: 'Éxito', clase: claseEstado('exito') },
  error: { texto: 'Error', clase: claseEstado('error') },
  incierto: { texto: 'Resultado incierto', clase: claseEstado('incierto') },
  en_curso: { texto: 'Interrumpido / desconocido', clase: claseEstado('interrumpido') },
  no_existe: { texto: 'Borrado en SaveData', clase: claseEstado('no_existe') },
}
const fechaHora = (valor: string | null) => (valor ? formatoMexico({ dateStyle: 'medium', timeStyle: 'medium' }).format(new Date(valor)) : '—')

/** Envío del documento revisado a SaveData. La vista previa y el envío los construye el backend. */
function PanelEnvioSaveData({ messageId, partId, guardado, sinGuardar, modificadoTrasEnvio, onActualizado }: { messageId: string; partId: string | null; guardado: VersionGuardada | null; sinGuardar: boolean; modificadoTrasEnvio: boolean; onActualizado: (extraccion: ExtraccionGuardada) => void }) {
  const [articulo, setArticulo] = useState('')
  const [cargaInicial, setCargaInicial] = useState(false)
  const [vista, setVista] = useState<VistaPreviaEnvio | null>(null)
  const [errorVista, setErrorVista] = useState<string | null>(null)
  const [enviando, setEnviando] = useState(false)
  const [confirmandoReenvio, setConfirmandoReenvio] = useState(false)
  // SaveData respondió que el registro ya no existe: se pregunta si agregarlo de nuevo.
  const [confirmandoAgregar, setConfirmandoAgregar] = useState(false)
  const [confirmandoEliminar, setConfirmandoEliminar] = useState(false)
  // Una eliminación a la vez, cancelable, con tiempo máximo; dos clics mandan una sola petición.
  const eliminacion = useEliminacion()
  const eliminando = eliminacion.eliminando !== null
  const [resultado, setResultado] = useState<{ tipo: 'exito' | 'error' | 'incierto'; mensaje: string; intento?: IntentoEnvio } | null>(null)
  const vivo = useRef(true)
  useEffect(() => { vivo.current = true; return () => { vivo.current = false } }, [])

  // La sucursal ya no se captura: va como valor fijo en la estructura del cuerpo (Tipos de documento → Envío).
  // El artículo es opcional: no va en ningún cuerpo, solo queda en el historial del intento.
  const articuloLimpio = articulo.trim()
  const datosArticulo = articuloLimpio ? { articulo: articuloLimpio } : {}
  const version = guardado?.version ?? null
  const estado = guardado?.estado ?? null

  // Vista previa del cuerpo exacto, generada por el backend (~0.4 s después del último cambio).
  useEffect(() => {
    setVista(null)
    setErrorVista(null)
    if (!partId || version === null) return
    const controller = new AbortController()
    const temporizador = window.setTimeout(() => {
      void savedataApi.vistaPrevia(messageId, partId, { ...(articuloLimpio ? { articulo: articuloLimpio } : {}), carga_inicial: cargaInicial }, controller.signal)
        .then((valor) => { if (!controller.signal.aborted) setVista(valor) })
        .catch((error: unknown) => { if (!controller.signal.aborted) setErrorVista(error instanceof Error ? error.message : 'No se pudo generar la vista previa.') })
    }, 400)
    return () => { window.clearTimeout(temporizador); controller.abort() }
  }, [messageId, partId, version, estado, articuloLimpio, cargaInicial])

  const motivosLocales = [
    !partId && 'El documento no tiene un identificador estable; ábrelo de nuevo desde Correos.',
    !guardado && 'Guarda la extracción antes de enviarla.',
    sinGuardar && 'Hay cambios sin guardar: guárdalos y marca el documento como revisado antes de enviar.',
    guardado && guardado.estado === 'borrador' && 'Solo se pueden enviar extracciones revisadas: marca el documento como revisado.',
  ].filter((motivo): motivo is string => Boolean(motivo))
  const motivos = [...motivosLocales, ...(vista?.motivos ?? []).filter((motivo) => !motivo.startsWith('Solo se pueden enviar'))]
  const puedeEnviar = motivos.length === 0 && vista !== null && vista.version === version && !enviando && !eliminando

  const enviar = async (confirmarReenvio: boolean, agregarDeNuevo = false) => {
    if (!partId || version === null) return
    setConfirmandoReenvio(false)
    setConfirmandoAgregar(false)
    setEnviando(true)
    setResultado(null)
    const respuesta = await ejecutarEnvio(() => savedataApi.enviar(messageId, partId, { version_base: version, ...datosArticulo, carga_inicial: cargaInicial, confirmar_reenvio: confirmarReenvio, agregar_de_nuevo: agregarDeNuevo }))
    if (!vivo.current) return
    setEnviando(false)
    if (respuesta.extraccion) onActualizado(respuesta.extraccion)
    if (respuesta.ok) setResultado({ tipo: 'exito', mensaje: respuesta.mensaje, intento: respuesta.intento })
    else if (respuesta.tipo === 'requiere_confirmar_reenvio') setConfirmandoReenvio(true)
    else if (respuesta.tipo === 'no_existe') setConfirmandoAgregar(true)
    else setResultado({ tipo: respuesta.tipo === 'incierto' ? 'incierto' : 'error', mensaje: respuesta.mensaje, intento: respuesta.intento })
  }
  const eliminar = async () => {
    if (!partId) return
    setConfirmandoEliminar(false)
    setResultado(null)
    const respuesta = await eliminacion.eliminar(`${messageId}__${partId}`, messageId, partId)
    if (!respuesta || !vivo.current) return
    if (respuesta.extraccion) onActualizado(respuesta.extraccion)
    setResultado(respuesta.ok ? { tipo: 'exito', mensaje: respuesta.mensaje } : { tipo: respuesta.incierto || respuesta.cancelado ? 'incierto' : 'error', mensaje: respuesta.mensaje })
    if (!respuesta.ok && !respuesta.extraccion) {
      // Cancelado o sin respuesta del backend: el intento se registra allá (a lo más 10 s); se vuelve a leer después.
      window.setTimeout(() => {
        void extraccionesApi.obtener(messageId, partId).then((valor) => { if (valor && vivo.current) onActualizado(valor) }).catch(() => undefined)
      }, 11_000)
    }
  }
  const solicitarEnvio = () => {
    if (vista?.borrado_en_savedata) setConfirmandoAgregar(true)
    else if (vista?.requiere_confirmar_reenvio) setConfirmandoReenvio(true)
    else void enviar(false)
  }

  const envios = [...(guardado?.envios ?? [])].reverse()
  const estadoServicio = estadoEnServicio(guardado?.envios ?? [])
  const motivoEliminar = motivoNoEliminar(estadoServicio, { esta: eliminando, enviando })
  // Textos de envío y reenvío: el nombre del conector (SaveData es uno más), o «el servicio».
  const servicio = vista?.conector?.nombre ?? null
  const aServicio = servicio ? `a ${servicio}` : 'al servicio'
  const enServicio = servicio ? `en ${servicio}` : 'en el servicio'
  const resultadoReenvio = (respuesta: ResultadoEnvio) => {
    if (!vivo.current) return
    if (respuesta.extraccion) onActualizado(respuesta.extraccion)
    if (respuesta.ok) setResultado({ tipo: 'exito', mensaje: respuesta.mensaje, intento: respuesta.intento })
    else setResultado({ tipo: respuesta.tipo === 'incierto' ? 'incierto' : 'error', mensaje: respuesta.mensaje, intento: respuesta.intento })
  }
  const previo = vista?.envio_previo ?? envios.find((intento) => intento.accion !== 'eliminar' && intento.resultado !== 'error') ?? null

  return <section className="panel overflow-hidden" aria-labelledby="titulo-envio-savedata">
    <div className="flex flex-col justify-between gap-3 border-b border-slate-200 bg-slate-50/60 p-5 sm:flex-row sm:items-start sm:p-6">
      <div><div className="eyebrow mb-2">Integración empresarial</div><h2 id="titulo-envio-savedata" className="font-display text-xl font-extrabold tracking-tight text-ink">Envío a {vista?.conector?.nombre ?? 'SaveData'}</h2><p className="mt-1.5 max-w-2xl text-sm text-slate-500">{vista?.conector?.version_cuerpo ? `Se envía con la estructura del cuerpo de su tipo de documento (v${vista.conector.version_cuerpo}).` : 'Se envía nuestra extracción revisada con el formato de siempre: archivo, resumen, transacciones (sin filas vacías) y totales validados por el backend.'} El navegador nunca contacta el servicio directamente.</p>{vista?.conector && <p data-testid="conector-envio" className="mt-1.5 text-[11px] font-semibold text-slate-600">Conector: {vista.conector.nombre} · {vista.conector.metodo} · {vista.conector.formato.toUpperCase()} · <span className="break-all font-mono font-normal">{vista.conector.url}</span></p>}</div>
      <div className="flex shrink-0 flex-col items-end gap-1.5">{guardado?.estado === 'enviado' && <span className="rounded-full bg-violet-50 px-3 py-1.5 text-xs font-bold text-violet-700">Enviado · {fechaHora(guardado.enviado_en)}</span>}{modificadoTrasEnvio && <span className="rounded-full bg-amber-100 px-3 py-1.5 text-xs font-bold text-amber-800">Modificado después del último envío</span>}</div>
    </div>
    <div className="grid gap-5 p-5 sm:p-6 xl:grid-cols-[minmax(0,.9fr)_minmax(360px,1.1fr)]">
      <div>
        <div className="grid gap-3 sm:grid-cols-2">
          <label><span className="mb-1.5 block text-[11px] font-bold text-slate-500">Artículo (opcional)</span><input type="text" value={articulo} maxLength={50} onChange={(event) => setArticulo(event.target.value)} className="input" placeholder="Ej. 10000453" /></label>
        </div>
        <label className="mt-4 flex items-center gap-2 text-xs font-semibold text-slate-600"><input type="checkbox" checked={cargaInicial} onChange={(event) => setCargaInicial(event.target.checked)} className="h-4 w-4 rounded border-slate-300 text-coral focus:ring-coral" />CargaInicial</label>
        {vista?.estructura && <div data-testid="envio-aviso" className={`mt-4 rounded-lg border px-3 py-2.5 text-xs ${vista.estructura.estructura === 'propia' && vista.siniestro ? 'border-slate-200 bg-slate-50 text-slate-700' : 'border-amber-200 bg-amber-50 text-amber-900'}`}>
          <div className="font-semibold">{textoOrigenAviso(vista.siniestro, vista.estructura, vista.conector?.nombre ?? null)}</div>
          {!vista.siniestro && <div className="mt-0.5">Elige el tipo de siniestro en «Datos del documento» para enviar con su estructura.</div>}
          {vista.siniestro && vista.estructura.estructura !== 'propia' && <div className="mt-0.5">{vista.siniestro.nombre} todavía no tiene estructura propia: se envía con el respaldo compartido.</div>}
        </div>}
        {vista?.totales && <dl className="mt-4 grid grid-cols-2 gap-3"><div className="rounded-lg border border-slate-100 bg-slate-50/60 p-3"><dt className="text-[10px] font-bold uppercase tracking-wider text-slate-400">H · Total de abonos</dt><dd className="mt-1 text-sm font-semibold tabular-nums text-ink">{vista.totales.abonos}</dd></div><div className="rounded-lg border border-slate-100 bg-slate-50/60 p-3"><dt className="text-[10px] font-bold uppercase tracking-wider text-slate-400">S · Total de cargos</dt><dd className="mt-1 text-sm font-semibold tabular-nums text-ink">{vista.totales.cargos}</dd></div></dl>}
        {motivos.length > 0 && <ul className="mt-4 space-y-1 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-900">{motivos.map((motivo) => <li key={motivo}>{motivo}</li>)}</ul>}
        {errorVista && <div role="alert" className="mt-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-xs text-red-700">{errorVista}</div>}
        {confirmandoReenvio && <div role="alertdialog" aria-labelledby="confirmar-reenvio" className="mt-4 rounded-lg border border-amber-300 bg-amber-50 px-3 py-3 text-xs text-amber-900"><div id="confirmar-reenvio" className="font-bold">Este documento ya se envió {aServicio}.</div><div className="mt-1 leading-5">{previo ? <>Último intento: {etiquetaResultadoEnvio[previo.resultado].texto.toLowerCase()} el {fechaHora(previo.terminado_en ?? previo.iniciado_en)} ({previo.sucursal != null && <>sucursal {previo.sucursal}, </>}artículo {previo.articulo}).</> : 'Hay un envío previo registrado.'} {previo && previo.resultado !== 'exito' && `No se sabe si ${servicio ?? 'el servicio'} lo recibió: verifícalo antes de reenviar para no duplicar los saldos.`} Se reenvía con el mismo Id ({vista?.interno?.Id ?? 'sin Id'}) como actualización: {servicio ?? 'el servicio'} debe reemplazar ese registro en lugar de crear otro.</div><div className="mt-2.5 flex flex-wrap gap-2"><button type="button" onClick={() => void enviar(true)} className="btn-primary px-3 py-1.5 text-xs"><Send size={13} />Actualizar {enServicio}</button><button type="button" onClick={() => setConfirmandoReenvio(false)} className="btn-soft px-3 py-1.5 text-xs">Cancelar</button></div></div>}
        {confirmandoAgregar && <div role="alertdialog" aria-labelledby="confirmar-agregar" className="mt-4 rounded-lg border border-red-300 bg-red-50 px-3 py-3 text-xs text-red-900"><div id="confirmar-agregar" className="font-bold">Este documento fue borrado {enServicio}.</div><div className="mt-1 leading-5">{servicio ?? 'El servicio'} respondió que el registro {vista?.interno?.Id ?? ''} ya no existe. ¿Quieres agregarlo de nuevo? Se enviará con el mismo Id como alta nueva, con los datos que tienes ahora.</div><div className="mt-2.5 flex flex-wrap gap-2"><button type="button" onClick={() => void enviar(true, true)} className="btn-primary px-3 py-1.5 text-xs"><Send size={13} />Agregar de nuevo</button><button type="button" onClick={() => setConfirmandoAgregar(false)} className="btn-soft px-3 py-1.5 text-xs">Cancelar</button></div></div>}
        {resultado?.tipo === 'exito' && <div role="status" className="mt-4"><Notice text={resultado.intento ? `${resultado.mensaje} (HTTP ${resultado.intento.http_status ?? 200}).` : resultado.mensaje} onClose={() => setResultado(null)} /></div>}
        {resultado && resultado.tipo !== 'exito' && <div role="alert" className={`mt-4 rounded-xl border px-4 py-3 text-sm ${resultado.tipo === 'incierto' ? 'border-amber-300 bg-amber-50 text-amber-900' : 'border-red-200 bg-red-50 text-red-700'}`}><div className="flex items-start justify-between gap-3"><div><div className="font-semibold">{resultado.tipo === 'incierto' ? `Resultado incierto: no se sabe si ${servicio ?? 'el servicio'} recibió el envío.` : 'El envío no se completó.'}</div><div className="mt-0.5 text-xs">{resultado.mensaje}{resultado.intento?.http_status ? ` · HTTP ${resultado.intento.http_status}` : ''}</div>{resultado.intento?.respuesta && <pre className="mt-2 max-h-24 overflow-auto whitespace-pre-wrap rounded bg-white/70 p-2 text-[10px]">{resultado.intento.respuesta}</pre>}</div><button type="button" onClick={() => setResultado(null)} aria-label="Cerrar resultado"><X size={16} /></button></div></div>}
        <button type="button" onClick={solicitarEnvio} disabled={!puedeEnviar} className="btn-primary mt-4 w-full justify-center"><Send size={15} />{enviando ? `Enviando ${aServicio}…` : vista?.eliminado_de_savedata ? `Enviar de nuevo ${aServicio}` : vista?.borrado_en_savedata ? `Agregar de nuevo ${aServicio}` : vista?.requiere_confirmar_reenvio ? `Actualizar ${enServicio}` : `Enviar ${aServicio}`}</button>
        {vista?.eliminado_de_savedata && <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5 text-xs text-slate-600">Este documento se eliminó de SaveData. Si lo envías otra vez, se agrega como nuevo con el mismo Id ({vista.interno?.Id ?? '—'}).</div>}
        {envios.length > 0 && !confirmandoEliminar && <div className="mt-2 flex gap-2">
          <span className="flex-1" title={motivoEliminar ?? undefined}><button type="button" onClick={() => setConfirmandoEliminar(true)} disabled={motivoEliminar !== null} title={motivoEliminar ?? undefined} className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-red-200 px-3 py-2 text-xs font-semibold text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50">{eliminando ? <><Loader2 size={13} className="animate-spin" />Eliminando de SaveData…</> : 'Eliminar de SaveData'}</button></span>
          {eliminando && <button type="button" onClick={eliminacion.cancelar} className="btn-soft shrink-0 px-3 py-2 text-xs">Cancelar</button>}
        </div>}
        {envios.length > 0 && !eliminando && motivoEliminar && <div className="mt-1 text-[11px] text-slate-400">{motivoEliminar}</div>}
        {confirmandoEliminar && <div role="alertdialog" aria-labelledby="confirmar-eliminar" className="mt-3 rounded-lg border border-red-300 bg-red-50 px-3 py-3 text-xs text-red-900"><div id="confirmar-eliminar" className="font-bold">¿Eliminar este documento de SaveData?</div><div className="mt-1 leading-5">Se borrará de la base de datos de SaveData el registro con Id {vista?.interno?.Id ?? '—'}. En {NOMBRE_PRODUCTO} el documento y su historial se quedan; puedes corregirlo y enviarlo de nuevo cuando quieras.</div><div className="mt-2.5 flex flex-wrap gap-2"><button type="button" onClick={() => void eliminar()} disabled={eliminando} className="rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-700 disabled:opacity-50">Sí, eliminar de SaveData</button><button type="button" onClick={() => setConfirmandoEliminar(false)} className="btn-soft px-3 py-1.5 text-xs">Cancelar</button></div></div>}
      </div>
      <div className="min-w-0">
        <div className="mb-2 flex items-center justify-between"><h3 className="text-sm font-bold text-ink">Vista previa del cuerpo exacto</h3><Code2 size={17} className="text-slate-400" /></div>
        <pre aria-label="Cuerpo exacto que se enviará a SaveData" className="scrollbar-thin min-h-[120px] overflow-auto whitespace-pre-wrap break-all rounded-xl bg-ink p-4 text-[11px] leading-5 text-slate-200">{vista ? vista.cuerpo : errorVista ? '—' : 'Generando vista previa…'}</pre>
        {vista?.agregados_auto && vista.agregados_auto.length > 0 && <div data-testid="agregados-auto" className="mt-2 rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-xs text-sky-900">
          <div className="font-semibold">Al final del cuerpo, porque la estructura no les asigna una propiedad:</div>
          <ul className="mt-1 space-y-0.5">{vista.agregados_auto.map((agregado) => <li key={agregado.campo}><code className="font-mono">{agregado.llave}</code> ← {agregado.nombre} <span className="ml-1 rounded-full bg-sky-100 px-1.5 py-0.5 text-[10px] font-semibold text-sky-700">agregado automáticamente</span></li>)}</ul>
          <div className="mt-1 text-[11px] text-sky-700">Para darles su lugar, agrégalos a la plantilla y luego, en la estructura, «Agregar campos nuevos de la plantilla».</div>
        </div>}
        {vista?.estructura && (vista.advertencias ?? []).length > 0 && <ul data-testid="advertencias-cuerpo" className="mt-2 space-y-0.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-900">{(vista.advertencias ?? []).map((texto) => <li key={texto}>{texto}</li>)}</ul>}
        {vista && <details className="mt-2 text-xs text-slate-500"><summary className="cursor-pointer font-semibold">Ver el JSON interno con formato (solo lectura)</summary><pre className="scrollbar-thin mt-2 overflow-auto rounded-lg bg-slate-50 p-3 text-[11px] leading-5 text-slate-700">{JSON.stringify(vista.interno, null, 2)}</pre></details>}
        <div className="mt-5"><h3 className="mb-2 text-sm font-bold text-ink">Historial de envíos</h3>{envios.length === 0 ? <div className="rounded-lg border border-dashed border-slate-200 p-4 text-center text-xs text-slate-400">Este documento aún no se ha enviado.</div> : <ul className="space-y-2">{envios.map((intento) => <li key={intento.id} className="rounded-lg border border-slate-100 p-3 text-xs"><div className="flex flex-wrap items-center justify-between gap-2"><span className="font-semibold text-slate-700">{fechaHora(intento.terminado_en ?? intento.iniciado_en)}{intento.accion === 'eliminar' ? ' · eliminación' : intento.reenvio_de ? (intento.modo_reenvio === 'regenerar' ? ' · reenvío regenerado' : ' · reenvío tal cual') : intento.agregado_de_nuevo ? ' · agregado de nuevo' : intento.reenvio && ' · actualización'}{intento.automatico && ' · envío automático'}</span><span className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${etiquetaResultadoEnvio[intento.resultado].clase}`}>{textoResultadoIntento(intento, etiquetaResultadoEnvio)}</span></div><div className="mt-1 text-slate-500">{intento.accion === 'eliminar' ? 'Eliminación del registro en SaveData' : <>{intento.sucursal != null && <>Sucursal {intento.sucursal} · </>}Artículo {intento.articulo}{intento.totales && <> · H {intento.totales.abonos} · S {intento.totales.cargos}</>}</>}{intento.http_status ? ` · HTTP ${intento.http_status}` : ''}</div>{intento.error && <div className="mt-1 text-red-700">{intento.error}</div>}{intento.conector && <div className="mt-0.5 text-slate-400">{intento.estructura ? <>{textoOrigenAviso(intento.siniestro, intento.estructura, intento.conector.nombre)}{intento.agregados_auto?.length ? ` · ${intento.agregados_auto.length === 1 ? '1 dato agregado' : `${intento.agregados_auto.length} datos agregados`} automáticamente` : ''}</> : <>Conector: {intento.conector.nombre}{intento.version_cuerpo ? ` · estructura v${intento.version_cuerpo}` : ''}</>}</div>}<details className="mt-1"><summary className="cursor-pointer text-slate-400">Petición enviada y respuesta</summary>{intento.peticion && <pre className="mt-1 overflow-auto whitespace-pre-wrap break-all rounded bg-slate-50 p-2 text-[10px]">{`${intento.peticion.metodo} ${intento.peticion.url}\n${Object.entries(intento.peticion.headers).map(([clave, valor]) => `${clave}: ${valor}`).join('\n')}`}</pre>}<pre className="mt-1 overflow-auto whitespace-pre-wrap break-all rounded bg-slate-50 p-2 text-[10px]">{intento.cuerpo}</pre>{intento.respuesta && <pre className="mt-1 overflow-auto whitespace-pre-wrap break-all rounded bg-slate-50 p-2 text-[10px]">{intento.respuesta}</pre>}</details>{partId && intento.accion !== 'eliminar' && intento.resultado !== 'en_curso' && <ReenvioIntento messageId={messageId} partId={partId} intento={intento} deshabilitado={enviando || eliminando || sinGuardar} onResultado={resultadoReenvio} />}</li>)}</ul>}</div>
      </div>
    </div>
  </section>
}

const columnasTabla: { campo: CampoEditable; etiqueta: string; monto: boolean; ancho: string }[] = [
  { campo: 'fecha', etiqueta: 'Fecha', monto: false, ancho: 'w-[92px]' },
  { campo: 'concepto', etiqueta: 'Concepto', monto: false, ancho: '' },
  { campo: 'referencia', etiqueta: 'Referencia', monto: false, ancho: 'w-[96px]' },
  { campo: 'cargo', etiqueta: 'Cargo', monto: true, ancho: 'w-[96px]' },
  { campo: 'abono', etiqueta: 'Abono', monto: true, ancho: 'w-[96px]' },
  { campo: 'saldo', etiqueta: 'Saldo', monto: true, ancho: 'w-[104px]' },
]
const tonoOrigen: Record<Transaccion['origen'], string> = { ia: 'bg-violet-50 text-violet-700', ia_editada: 'bg-blue-50 text-blue-700', manual: 'bg-slate-100 text-slate-600' }

const etiquetaRevision: Record<NonNullable<Transaccion['revision']>, string> = { no_aparece_en_extraccion: 'No aparece en extracción', fila_de_saldo_con_importe: 'Fila de saldo: no se suma' }

function NumeroMovimiento({ numero, total, onMover }: { numero: number; total: number; onMover: (numero: number) => void }) {
  const [texto, setTexto] = useState(String(numero))
  useEffect(() => { setTexto(String(numero)) }, [numero])
  const aplicar = () => {
    const valor = Number(texto.trim())
    if (!/^\d+$/.test(texto.trim()) || valor < 1) { setTexto(String(numero)); return }
    if (valor !== numero) onMover(Math.min(valor, total))
    else setTexto(String(numero))
  }
  return <input aria-label={`Número del movimiento ${numero}`} title={`Movimiento ${numero} de ${total}. Escribe otro número para moverlo a esa posición.`} value={texto} inputMode="numeric"
    onChange={(event) => setTexto(event.target.value.replace(/\D/g, ''))} onBlur={aplicar}
    onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); aplicar(); (event.target as HTMLInputElement).blur() } else if (event.key === 'Escape') { setTexto(String(numero)); (event.target as HTMLInputElement).blur() } }}
    className="w-full rounded-md border border-transparent bg-transparent px-1 py-1.5 text-center text-xs font-bold tabular-nums text-slate-500 outline-none transition hover:border-slate-200 focus:border-coral focus:bg-white focus:text-ink focus:ring-2 focus:ring-coral/10" />
}

type ColumnasTabla = {
  campos: CampoExtra[]
  /**
   * Solo fuera de estado de cuenta: nombre de la sección repetible (la tabla no muestra las columnas fijas), o null si
   * el tipo no tiene sección (no hay tabla). Los datos "Una vez" se muestran aparte, en "Datos del documento".
   */
  seccion?: string | null
  onCambiar: (id: string, campoId: string, valor: string) => void
  /** Valor de un campo del documento (se guarda una sola vez). */
  onCambiarValorDocumento: (id: string, valor: string) => void
  /** Al enfocar un dato del documento: se puede copiar a él cualquier texto del documento. */
  onEnfocarDocumento: (id: string) => void
  /** Dato del documento que recibirá el texto pulsado en el documento. */
  destinoDocumento: string | null
  onRenombrar: (id: string, nombre: string) => void
  onEliminar: (id: string) => void
  /** "Llenar con IA" de una columna manual. */
  onLlenar: (id: string) => void
  llenando: string[]
  /** Por qué no se puede llenar con IA ahora (null si se puede). */
  motivoNoLlenar: string | null
  avisos: Record<string, AvisoCampo>
  onCerrarAviso: (id: string) => void
  /** Corrige el tipo del campo: una vez para todos ↔ en cada movimiento. */
  onCambiarAlcance: (id: string, alcance: AlcanceCampo) => void
  menu: React.ReactNode
  /** Aviso de siniestro: el selector de tipo de siniestro, arriba de «Datos del documento». */
  encabezadoDocumento?: React.ReactNode
  /** Aviso de siniestro: datos del documento que no están en la plantilla de su tipo de siniestro. */
  fueraDePlantilla?: Set<string>
  /** Texto cuando no hay datos «Una vez» (en vez del general). */
  sinDatos?: string
}

function TablaTransacciones({ transacciones, columnas, alertas, onCambiar, onEliminar, onMover, sinRespaldo, resaltado, destino, onEnfocar }: { transacciones: Transaccion[]; columnas: ColumnasTabla; alertas: Record<string, string[]>; onCambiar: (id: string, campo: CampoEditable, valor: string) => void; onEliminar: (id: string) => void; onMover: (id: string, numero: number) => void; sinRespaldo: Set<string>; resaltado: Resaltado | null; destino: { id: string; campo: CampoEditable } | null; onEnfocar: (id: string, campo: CampoEditable) => void }) {
  const tabla = useRef<HTMLDivElement>(null)
  const filaResaltada = resaltado?.transaccionId ?? null
  // Desde el documento: lleva la lista al movimiento del recuadro pulsado.
  useEffect(() => {
    if (!filaResaltada || resaltado?.origen !== "documento") return
    const fila = [...(tabla.current?.querySelectorAll<HTMLElement>("[data-movimiento]") ?? [])].find((elemento) => elemento.dataset.movimiento === filaResaltada)
    fila?.scrollIntoView?.({ block: "nearest", inline: "nearest" })
  }, [filaResaltada, resaltado?.origen])
  const delDocumento = columnas.campos.filter(esDelDocumento)
  const porMovimiento = columnas.campos.filter((campo) => !esDelDocumento(campo))
  const encabezado = (campo: CampoExtra) => <EncabezadoCampo campo={campo} campos={columnas.campos} onRenombrar={columnas.onRenombrar} onEliminar={columnas.onEliminar} onLlenar={() => columnas.onLlenar(campo.id)} llenando={columnas.llenando.includes(campo.id)} motivoNoLlenar={columnas.motivoNoLlenar} aviso={columnas.avisos[campo.id] ?? null} onCerrarAviso={() => columnas.onCerrarAviso(campo.id)} onCambiarAlcance={(alcance) => columnas.onCambiarAlcance(campo.id, alcance)} puedeSerDelDocumento={puedeSerDelDocumento(transacciones, campo)} />
  const noEc = columnas.seccion !== undefined
  const anchoNombres = noEc ? 176 : 112
  const entradaDocumento = (campo: CampoExtra) => <div className="relative"><input aria-label={`${campo.nombre} del documento`} data-ia={campo.valor_ia || undefined} value={campo.valor ?? ''} title={campo.valor_ia ? `Llenado por la IA: ${campo.valor}` : campo.valor || undefined} maxLength={500} placeholder="Sin capturar" onFocus={() => columnas.onEnfocarDocumento(campo.id)} onChange={(event) => columnas.onCambiarValorDocumento(campo.id, event.target.value)} className={claseEntrada(Boolean(campo.valor_ia), `bg-white ${campo.valor_ia ? 'pr-6' : ''} ${columnas.destinoDocumento === campo.id ? 'ring-2 ring-blue-400' : ''}`)} />{campo.valor_ia && <Sparkles size={10} aria-hidden className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-violet-400" />}</div>
  const claseEntrada = (resaltada: boolean, extra = '') => `w-full rounded-md border px-2 py-1.5 text-xs text-ink outline-none transition focus:border-coral focus:bg-white focus:ring-2 focus:ring-coral/10 ${resaltada ? 'border-violet-100 bg-violet-50 text-violet-900' : 'border-transparent bg-slate-50/70 hover:border-slate-200'} ${extra}`
  return <div ref={tabla} className="text-xs">
    {noEc && <section aria-label="Datos del documento" className="border-b border-slate-200 px-3 py-3">
      <div className="mb-2 flex items-center justify-between gap-2"><div className="text-[11px] font-bold uppercase tracking-wider text-slate-500">Datos del documento <span className="font-normal normal-case tracking-normal text-slate-400">· una vez</span></div>{!columnas.seccion && columnas.menu}</div>
      {columnas.encabezadoDocumento}
      {delDocumento.length === 0 && <p className="text-[11px] text-slate-400">{columnas.sinDatos ?? 'Sin datos «Una vez». Agrégalos con «+ Campo» o en Configuración → Tipos de documento.'}</p>}
      <div className="space-y-1.5">{delDocumento.map((campo) => <div key={campo.id} className="grid grid-cols-[minmax(8rem,14rem)_minmax(0,1fr)] items-start gap-2"><div data-campo={campo.id} className="min-w-0 pt-1 text-[10px] font-bold uppercase tracking-wider text-slate-500">{encabezado(campo)}{columnas.fueraDePlantilla?.has(campo.id) && <span data-testid={`fuera-plantilla-${campo.id}`} className="mt-0.5 block text-[9px] font-semibold normal-case tracking-normal text-amber-700">No está en la plantilla</span>}</div>{entradaDocumento(campo)}</div>)}</div>
    </section>}
    {(!noEc || columnas.seccion) && <table aria-label={columnas.seccion ? `${columnas.seccion} del documento` : 'Movimientos del estado de cuenta'} style={{ width: anchoNombres + transacciones.length * 188, minWidth: noEc ? '100%' : undefined }} className="table-fixed border-collapse text-xs">
        <colgroup><col className={noEc ? 'w-44' : 'w-28'} />{transacciones.map((transaccion) => <col key={transaccion.id} className="w-[188px]" />)}</colgroup>
        <thead><tr>
          <th scope="col" className="sticky left-0 top-0 z-20 border-b border-r border-slate-200 bg-slate-50 px-2 py-1.5 text-left align-top text-[10px] font-bold uppercase tracking-wider text-slate-400"><div title="Número del movimiento. Escribe otro número para moverlo.">#</div><div className="mt-1 normal-case tracking-normal">{columnas.menu}</div></th>
          {transacciones.map((transaccion, index) => {
            const activa = filaResaltada === transaccion.id
            return <th key={transaccion.id} scope="col" data-movimiento={transaccion.id} data-activo={activa || undefined} aria-label={`Movimiento ${index + 1}`} className={`sticky top-0 z-10 border-b border-r border-slate-200 px-1.5 py-1.5 text-left align-top font-normal ${activa ? 'bg-blue-50' : alertas[transaccion.id] ? 'bg-red-50' : transaccion.revision ? 'bg-amber-50' : 'bg-slate-50'}`}>
              <div className="flex items-center gap-1"><div className="w-10"><NumeroMovimiento numero={index + 1} total={transacciones.length} onMover={(numero) => onMover(transaccion.id, numero)} /></div><span className="flex-1" /><button type="button" onClick={() => onEliminar(transaccion.id)} className="rounded-md p-1 text-slate-400 hover:bg-red-50 hover:text-red-600" aria-label={`Eliminar movimiento ${index + 1}`}><Trash2 size={13} /></button></div>
              <div className="mt-0.5 flex flex-wrap gap-1"><span className={`inline-flex whitespace-nowrap rounded-full px-1.5 py-0.5 text-[9px] font-bold ${tonoOrigen[transaccion.origen]}`}>{etiquetaOrigen(transaccion.origen)}</span>{transaccion.revision && <span className="inline-flex rounded-full bg-amber-100 px-1.5 py-0.5 text-[9px] font-bold text-amber-800">{etiquetaRevision[transaccion.revision]}</span>}{sinRespaldo.has(transaccion.id) && <span title="La verificación visual no encontró este movimiento en el texto del documento." className="inline-flex rounded-full bg-rose-100 px-1.5 py-0.5 text-[9px] font-bold text-rose-700">No aparece en el documento</span>}{alertas[transaccion.id] && <span title={alertas[transaccion.id].join(' ')} className="inline-flex cursor-help rounded-full bg-red-100 px-1.5 py-0.5 text-[9px] font-bold text-red-700">{alertas[transaccion.id].length} alerta{alertas[transaccion.id].length === 1 ? '' : 's'}</span>}</div>
            </th>
          })}
        </tr></thead>
        <tbody>
          {transacciones.length > 0 && !columnas.seccion && columnasTabla.map((columna) => <tr key={columna.campo} className="border-b border-slate-100 align-top">
            <th scope="row" className="sticky left-0 z-[5] border-r border-slate-200 bg-white px-2 py-2.5 text-left text-[10px] font-bold uppercase tracking-wider text-slate-400">{columna.etiqueta}</th>
            {transacciones.map((transaccion, index) => {
              const dudoso = columna.monto && transaccion.dudosos.includes(columna.campo as CampoMonto)
              const esDestino = destino?.id === transaccion.id && destino.campo === columna.campo
              const clases = `w-full rounded-md border px-1.5 py-1.5 text-xs text-ink outline-none transition focus:border-coral focus:bg-white focus:ring-2 focus:ring-coral/10 ${esDestino ? 'ring-2 ring-blue-400' : ''} ${columna.monto ? 'text-right tabular-nums' : ''} ${dudoso ? 'border-amber-300 bg-amber-50 text-amber-900' : 'border-transparent bg-transparent hover:border-slate-200'}`
              const comunes = { 'aria-label': `${columna.etiqueta} del movimiento ${index + 1}`, value: transaccion[columna.campo], onFocus: () => onEnfocar(transaccion.id, columna.campo), title: dudoso ? 'Importe dudoso: no se pudo interpretar sin adivinar. Revísalo contra el documento.' : transaccion[columna.campo] || undefined }
              return <td key={transaccion.id} className={`border-r border-slate-100 px-1 py-1 ${filaResaltada === transaccion.id ? 'bg-blue-50/70' : ''}`}>{columna.campo === 'concepto'
                ? <textarea {...comunes} rows={1} style={{ fieldSizing: 'content' } as React.CSSProperties} onChange={(event) => onCambiar(transaccion.id, columna.campo, event.target.value)} className={`${clases} block min-h-[30px] resize-none overflow-hidden leading-snug`} />
                : <input {...comunes} inputMode={columna.monto ? 'decimal' : undefined} onChange={(event) => onCambiar(transaccion.id, columna.campo, event.target.value)} className={clases} />}</td>
            })}
          </tr>)}
          {transacciones.length > 0 && porMovimiento.map((campo) => <tr key={campo.id} className="border-b border-slate-100 align-top">
            <th scope="row" data-campo={campo.id} className="sticky left-0 z-[5] border-r border-slate-200 bg-white px-2 py-2 text-left text-[10px] font-bold uppercase tracking-wider text-slate-500">{encabezado(campo)}</th>
            {transacciones.map((transaccion, index) => {
              const valor = transaccion.extras?.[campo.id] ?? ''
              const deIa = esCeldaDeIa(transaccion, campo.id)
              return <td key={transaccion.id} className={`relative border-r border-slate-100 px-1 py-1 ${filaResaltada === transaccion.id ? 'bg-blue-50/70' : ''}`}><input aria-label={`${campo.nombre} del movimiento ${index + 1}`} data-ia={deIa || undefined} value={valor} title={deIa ? `Llenado por la IA: ${valor}` : valor || undefined} maxLength={500} onChange={(event) => columnas.onCambiar(transaccion.id, campo.id, event.target.value)} className={`w-full rounded-md border px-1.5 py-1.5 text-xs text-ink outline-none transition focus:border-coral focus:bg-white focus:ring-2 focus:ring-coral/10 ${deIa ? 'border-violet-100 bg-violet-50 pr-5 text-violet-900' : 'border-transparent bg-transparent hover:border-slate-200'}`} />{deIa && <Sparkles size={10} aria-hidden className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-violet-400" />}</td>
            })}
          </tr>)}
          {!noEc && delDocumento.map((campo) => <tr key={campo.id} className="border-b border-slate-100 align-top">
            <th scope="row" data-campo={campo.id} className="sticky left-0 z-[5] border-r border-slate-200 bg-white px-2 py-2 text-left text-[10px] font-bold uppercase tracking-wider text-slate-500">{encabezado(campo)}</th>
            {/* Dato que aparece una sola vez en el estado de cuenta: una sola casilla para todos los movimientos. */}
            <td colSpan={Math.max(1, transacciones.length)} className="px-1 py-1"><div className="sticky left-[7.25rem] w-[min(100%,22rem)]" title="Aparece una sola vez en el estado de cuenta: vale para todos los movimientos."><div className="relative"><input aria-label={`${campo.nombre} del documento`} data-ia={campo.valor_ia || undefined} value={campo.valor ?? ''} title={campo.valor_ia ? `Llenado por la IA: ${campo.valor}` : campo.valor || undefined} maxLength={500} placeholder="Sin capturar" onFocus={() => columnas.onEnfocarDocumento(campo.id)} onChange={(event) => columnas.onCambiarValorDocumento(campo.id, event.target.value)} className={claseEntrada(Boolean(campo.valor_ia), `bg-white ${campo.valor_ia ? 'pr-6' : ''} ${columnas.destinoDocumento === campo.id ? 'ring-2 ring-blue-400' : ''}`)} />{campo.valor_ia && <Sparkles size={10} aria-hidden className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-violet-400" />}</div></div></td>
          </tr>)}
        </tbody>
      </table>}
    {transacciones.length === 0 && !noEc && <div className="px-5 py-14 text-center text-xs text-slate-400">Sin movimientos. Usa <strong>Agregar</strong> para capturar uno.</div>}
    {transacciones.length === 0 && noEc && columnas.seccion && <div className="px-5 py-8 text-center text-xs text-slate-400">Sin filas en {columnas.seccion}. Usa <strong>Agregar</strong> para capturar una.</div>}
  </div>
}

/** Encabezado de una columna adicional: nombre, renombrar y eliminar (con confirmación, porque borra sus valores). */
function EncabezadoCampo({ campo, campos, onRenombrar, onEliminar, onLlenar, llenando, motivoNoLlenar, aviso, onCerrarAviso, onCambiarAlcance = () => undefined, puedeSerDelDocumento = true }: { campo: CampoExtra; campos: CampoExtra[]; onRenombrar: (id: string, nombre: string) => void; onEliminar: (id: string) => void; onLlenar: () => void; llenando: boolean; motivoNoLlenar: string | null; aviso: AvisoCampo | null; onCerrarAviso: () => void; onCambiarAlcance?: (alcance: AlcanceCampo) => void; puedeSerDelDocumento?: boolean }) {
  const [modo, setModo] = useState<'normal' | 'renombrar' | 'confirmar'>('normal')
  const [nombre, setNombre] = useState(campo.nombre)
  const error = modo === 'renombrar' ? errorNombreCampo(nombre, campos, campo.id) : null
  const confirmar = () => {
    if (error) return
    onRenombrar(campo.id, nombre)
    setModo('normal')
  }
  if (modo === 'renombrar') return <div className="normal-case tracking-normal">
    <input autoFocus aria-label={`Nuevo nombre del campo ${campo.nombre}`} value={nombre} maxLength={60} onChange={(event) => setNombre(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter') confirmar(); if (event.key === 'Escape') setModo('normal') }} className={`w-full rounded-md border bg-white px-1.5 py-1 text-[11px] font-semibold text-ink outline-none focus:ring-2 ${error ? 'border-red-300 focus:ring-red-100' : 'border-slate-300 focus:ring-coral/10'}`} />
    {error && <div role="alert" className="mt-0.5 text-[10px] font-normal text-red-600">{error}</div>}
    <div className="mt-1 flex gap-1"><button type="button" onClick={confirmar} disabled={Boolean(error)} aria-label="Guardar el nuevo nombre" className="rounded bg-ink px-1.5 py-0.5 text-[10px] font-bold text-white disabled:opacity-40">Guardar</button><button type="button" onClick={() => setModo('normal')} className="rounded px-1.5 py-0.5 text-[10px] font-semibold text-slate-500 hover:bg-slate-100">Cancelar</button></div>
  </div>
  if (modo === 'confirmar') return <div role="alertdialog" aria-label={`Eliminar el campo ${campo.nombre}`} className="normal-case tracking-normal">
    <div className="text-[10px] font-semibold leading-tight text-red-700">¿Eliminar «{campo.nombre}» y sus valores?</div>
    <div className="mt-1 flex gap-1"><button type="button" onClick={() => onEliminar(campo.id)} className="rounded bg-red-600 px-1.5 py-0.5 text-[10px] font-bold text-white">Eliminar</button><button type="button" onClick={() => setModo('normal')} className="rounded px-1.5 py-0.5 text-[10px] font-semibold text-slate-500 hover:bg-slate-100">Cancelar</button></div>
  </div>
  const tonoAviso = aviso?.tipo === 'error' ? 'bg-red-50 text-red-700' : aviso?.tipo === 'exito' ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-800'
  return <div>
  <div className="flex items-center gap-1">
    <span className="min-w-0 flex-1 truncate" title={campo.origen === 'ia' ? `${campo.nombre} · sugerido por la IA` : campo.nombre}>{campo.origen === 'ia' && <Sparkles size={10} className="mr-1 inline text-violet-500" aria-hidden />}{campo.nombre}</span>
    {esBuscable(campo) && <button type="button" onClick={onLlenar} disabled={llenando || motivoNoLlenar !== null} aria-label={`Llenar con IA el campo ${campo.nombre}`} title={motivoNoLlenar ?? (llenando ? 'Buscando en el documento…' : esDelDocumento(campo) ? 'Llenar con IA: busca este dato en el documento y llena su único valor' : 'Llenar con IA: busca este dato en el documento y llena solo las celdas vacías')} className="rounded p-0.5 text-violet-500 hover:bg-violet-100 hover:text-violet-700 disabled:cursor-not-allowed disabled:opacity-40">{llenando ? <RefreshCw size={11} className="animate-spin" /> : <Sparkles size={11} />}</button>}
    {esDelDocumento(campo)
      ? <button type="button" onClick={() => onCambiarAlcance('movimiento')} aria-label={`Cambiar ${campo.nombre} a un valor en cada movimiento`} title="Es un dato del documento (una vez para todos). Cambiar a un valor en cada movimiento: el valor se copia a cada movimiento." className="rounded p-0.5 text-slate-400 hover:bg-slate-200 hover:text-ink"><ArrowRightLeft size={11} /></button>
      : <button type="button" onClick={() => onCambiarAlcance('documento')} disabled={!puedeSerDelDocumento} aria-label={`Cambiar ${campo.nombre} a dato del documento`} title={puedeSerDelDocumento ? 'Es un valor por movimiento. Cambiar a dato del documento (una vez para todos).' : 'Los movimientos tienen valores distintos: no puede ser un dato único del documento sin perder datos.'} className="rounded p-0.5 text-slate-400 hover:bg-slate-200 hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"><ArrowRightLeft size={11} /></button>}
    <button type="button" onClick={() => { setNombre(campo.nombre); setModo('renombrar') }} aria-label={`Renombrar el campo ${campo.nombre}`} className="rounded p-0.5 text-slate-400 hover:bg-slate-200 hover:text-ink"><Pencil size={11} /></button>
    <button type="button" onClick={() => setModo('confirmar')} aria-label={`Eliminar el campo ${campo.nombre}`} className="rounded p-0.5 text-slate-400 hover:bg-red-50 hover:text-red-600"><X size={11} /></button>
  </div>
  {aviso && <div role="status" className={`mt-1 flex items-start gap-1 rounded-md px-1.5 py-1 text-[10px] font-normal normal-case leading-tight tracking-normal ${tonoAviso}`}><span className="min-w-0 flex-1">{aviso.texto}</span><button type="button" onClick={onCerrarAviso} aria-label={`Cerrar el mensaje de ${campo.nombre}`} className="shrink-0 opacity-70 hover:opacity-100"><X size={10} /></button></div>}
  </div>
}

/** Botón "+ Campo": agrega una columna desde las sugerencias de la IA o con un nombre escrito a mano. */
function MenuCampo({ campos, sugerencias, huboExtraccionIa, onAplicar, onAgregar, solicitudAbrir = 0 }: { campos: CampoExtra[]; sugerencias: SugerenciaCampo[]; huboExtraccionIa: boolean; onAplicar: (sugerencia: SugerenciaCampo, tambienConfiguracion: boolean) => void; onAgregar: (nombre: string, alcance: AlcanceCampo, tambienConfiguracion: boolean) => void; solicitudAbrir?: number }) {
  const [abierto, setAbierto] = useState(false)
  const [tambienConfiguracion, setTambienConfiguracion] = useState(false)
  const [alcance, setAlcance] = useState<AlcanceCampo>('documento')
  const [posicion, setPosicion] = useState<{ top: number; right: number } | null>(null)
  const [nombre, setNombre] = useState('')
  const [intentado, setIntentado] = useState(false)
  const boton = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const disponibles = sugerenciasDisponibles(sugerencias, campos)
  const lleno = campos.length >= MAX_CAMPOS_EXTRA
  const error = errorNombreCampo(nombre, campos)
  const cerrar = () => { setAbierto(false); setNombre(''); setIntentado(false) }
  useEffect(() => {
    if (!abierto) return
    // El menú es fijo en pantalla: se cierra al hacer clic fuera, al desplazar la tabla o con Escape.
    const fuera = (event: Event) => {
      const objetivo = event.target as Node | null
      if (objetivo && (menu.current?.contains(objetivo) || boton.current?.contains(objetivo))) return
      cerrar()
    }
    const tecla = (event: KeyboardEvent) => { if (event.key === 'Escape') cerrar() }
    document.addEventListener('mousedown', fuera)
    document.addEventListener('scroll', fuera, true)
    document.addEventListener('keydown', tecla)
    return () => { document.removeEventListener('mousedown', fuera); document.removeEventListener('scroll', fuera, true); document.removeEventListener('keydown', tecla) }
  }, [abierto])
  const abrir = () => {
    const caja = boton.current?.getBoundingClientRect()
    setPosicion(caja ? { top: caja.bottom + 4, right: Math.max(8, window.innerWidth - caja.right) } : null)
    setAbierto(true)
  }
  const alternar = () => (abierto ? cerrar() : abrir())
  // El aviso de sugerencias pendientes pide abrir el menú: primero se lleva el botón a la vista (el menú se cierra al
  // desplazar, así que se abre cuando el desplazamiento ya terminó).
  useEffect(() => {
    if (solicitudAbrir === 0) return
    boton.current?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
    const temporizador = window.setTimeout(abrir, 80)
    return () => window.clearTimeout(temporizador)
  }, [solicitudAbrir])
  const agregarManual = () => {
    setIntentado(true)
    if (error || lleno) return
    onAgregar(nombre, alcance, tambienConfiguracion)
    cerrar()
  }
  const vacio = sugerencias.length === 0 ? (huboExtraccionIa ? 'La IA no encontró campos adicionales en este documento.' : 'Extrae con Gemini para ver los campos que la IA encuentre en el documento.') : 'Ya agregaste todos los campos que sugirió la IA.'
  return <>
    <button ref={boton} type="button" onClick={alternar} aria-expanded={abierto} aria-haspopup="dialog" className="btn-soft whitespace-nowrap px-2 py-1 text-[11px]"><Plus size={12} />Campo</button>
    {abierto && <div ref={menu} role="dialog" aria-label="Agregar campo" style={posicion ?? undefined} className="fixed z-50 w-72 rounded-xl border border-slate-200 bg-white p-3 text-left text-xs font-normal normal-case tracking-normal text-slate-600 shadow-xl">
      <div className="flex items-center gap-1.5 text-[11px] font-bold text-violet-700"><Sparkles size={12} />Sugerencias de la IA</div>
      <p className="mt-0.5 text-[10px] leading-4 text-slate-400">Campos que aparecen en el documento y no están capturados. La IA no inventa campos ni valores.</p>
      <label className="mt-2 flex cursor-pointer items-center gap-1.5 rounded-lg bg-slate-50 px-2 py-1.5 text-[11px] text-slate-600"><input type="checkbox" checked={tambienConfiguracion} onChange={(event) => setTambienConfiguracion(event.target.checked)} className="h-3.5 w-3.5 rounded border-slate-300 text-coral focus:ring-coral" />Agregar también a la configuración</label>
      {disponibles.length === 0 ? <div className="mt-2 rounded-lg bg-slate-50 px-2.5 py-2 text-[11px] text-slate-500">{vacio}</div> : <ul className="scrollbar-thin mt-2 max-h-56 space-y-1 overflow-auto">{disponibles.map((sugerencia) => {
        const filas = filasConValor(sugerencia)
        const ejemplo = sugerencia.valores[0]?.valor ?? sugerencia.valor_documento ?? ''
        return <li key={sugerencia.clave}><button type="button" disabled={lleno} onClick={() => { onAplicar(sugerencia, tambienConfiguracion); cerrar() }} className="w-full rounded-lg border border-slate-100 px-2.5 py-2 text-left hover:border-violet-200 hover:bg-violet-50/60 disabled:opacity-50">
          <div className="flex items-center justify-between gap-2"><span className="truncate font-bold text-ink">{sugerencia.nombre}</span>{filas === null ? <span className="shrink-0 rounded-full bg-amber-100 px-1.5 py-0.5 text-[9px] font-bold text-amber-800">Valor único del documento</span> : <span className="shrink-0 text-[10px] text-slate-400">{filas} fila{filas === 1 ? '' : 's'} con dato</span>}</div>
          <div className="mt-0.5 truncate text-[10px] text-slate-500" title={ejemplo}>Ej.: {ejemplo}</div>
          {filas === null && <div className="mt-0.5 text-[10px] text-amber-700">Va una sola vez para todos los movimientos.</div>}
        </button></li>
      })}</ul>}
      <div className="mt-3 border-t border-slate-100 pt-2.5">
        <label htmlFor="nombre-campo-manual" className="flex items-center gap-1.5 text-[11px] font-bold text-ink"><UserRound size={12} />Manual</label>
        <div className="mt-1.5 flex gap-1.5"><input id="nombre-campo-manual" value={nombre} maxLength={60} placeholder="Nombre del campo" onChange={(event) => setNombre(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter') agregarManual() }} className="min-w-0 flex-1 rounded-md border border-slate-200 px-2 py-1.5 text-xs text-ink outline-none focus:border-coral focus:ring-2 focus:ring-coral/10" /><button type="button" onClick={agregarManual} className="btn-primary px-2.5 py-1.5 text-xs">Agregar</button></div>
        {intentado && (error || lleno) && <div role="alert" className="mt-1 text-[10px] text-red-600">{lleno ? `La tabla admite hasta ${MAX_CAMPOS_EXTRA} campos adicionales.` : error}</div>}
        <fieldset className="mt-2"><legend className="text-[10px] font-semibold text-slate-500">¿Dónde aparece este dato?</legend>
          <div className="mt-1 grid grid-cols-2 gap-1">{([['documento', 'Una vez para todos', 'Ej.: RFC, número de crédito'], ['movimiento', 'En cada movimiento', 'Ej.: sucursal, folio']] as const).map(([valor, titulo, ejemplo]) => <label key={valor} className={`cursor-pointer rounded-lg border px-2 py-1.5 ${alcance === valor ? 'border-coral bg-coral/5 text-ink' : 'border-slate-200 text-slate-500 hover:border-slate-300'}`}><input type="radio" name="alcance-campo" value={valor} checked={alcance === valor} onChange={() => setAlcance(valor)} className="sr-only" /><span className="block text-[11px] font-bold">{titulo}</span><span className="block text-[10px] text-slate-400">{ejemplo}</span></label>)}</div>
        </fieldset>
      </div>
    </div>}
  </>
}

function DocumentViewer({ messageId, attachmentId, filename, page, setPage, verificacion = null }: { messageId: string | null; attachmentId: string | null; filename: string; page: number; setPage: (page: number) => void; verificacion?: VerificacionVisor | null }) {
  if (messageId && attachmentId) return <GmailDocumentPreview messageId={messageId} attachmentId={attachmentId} filename={filename} page={page} setPage={setPage} verificacion={verificacion} />
  return <EmptyDocumentViewer />
}

function EmptyDocumentViewer() {
  return <div className="panel flex h-full min-h-[520px] items-center justify-center overflow-hidden"><div className="max-w-xs px-6 text-center"><div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-slate-100 text-slate-400"><FileSearch size={24} /></div><div className="mt-4 text-sm font-bold text-ink">No hay documento seleccionado</div><div className="mt-1.5 text-xs leading-5 text-slate-400">Abre un PDF o imagen desde Correos y pulsa Extraer para visualizarlo aquí.</div></div></div>
}

/** Visor de Extracción: el cuerpo del correo en su visor seguro (sin verificación visual: no es un PDF). */
function GmailDocumentPreview(props: { messageId: string; attachmentId: string; filename: string; page: number; setPage: (page: number) => void; verificacion: VerificacionVisor | null }) {
  if (props.attachmentId !== ID_CUERPO && props.filename !== NOMBRE_CUERPO) return <GmailArchivoPreview {...props} />
  return <div className="panel flex h-full flex-col overflow-hidden"><div className="flex shrink-0 items-center gap-2 border-b border-slate-200 px-4 py-3 text-xs font-semibold text-ink"><FileText size={16} className="shrink-0 text-coral" />Cuerpo del correo<span className="font-normal text-slate-400">· vista segura, sin scripts ni contenido remoto</span></div>
    <div className="min-h-0 flex-1 overflow-auto"><VisorCuerpoCorreo url={gmailApi.attachmentUrl(props.messageId, ID_CUERPO)} /></div></div>
}

function GmailArchivoPreview({ messageId, attachmentId, filename, page, setPage, verificacion }: { messageId: string; attachmentId: string; filename: string; page: number; setPage: (page: number) => void; verificacion: VerificacionVisor | null }) {
  const url = gmailApi.attachmentUrl(messageId, attachmentId)
  const isPdf = filename.toLowerCase().endsWith('.pdf')
  const isImage = /\.(png|jpe?g|webp|gif)$/i.test(filename)
  const previewMime = isPdf ? 'application/pdf' : isImage ? attachmentMime({ id: attachmentId, filename, mimeType: '', size: 0, partId: '' }) : 'application/octet-stream'
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const [datosPdf, setDatosPdf] = useState<Uint8Array | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    let objectUrl: string | null = null
    const controller = new AbortController()
    setPreviewUrl(null)
    setDatosPdf(null)
    setLoading(true)
    setError(null)
    void fetch(url, { signal: controller.signal }).then(async (response) => {
      if (!response.ok) throw new Error(`No se pudo cargar el documento (${response.status}).`)
      const buffer = await response.arrayBuffer()
      if (controller.signal.aborted) return
      objectUrl = URL.createObjectURL(new Blob([buffer], { type: previewMime }))
      setPreviewUrl(objectUrl)
      if (isPdf) setDatosPdf(new Uint8Array(buffer))
    }).catch((requestError: unknown) => {
      if (controller.signal.aborted) return
      setError(requestError instanceof Error ? requestError.message : 'No se pudo visualizar el documento.')
    }).finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => { controller.abort(); if (objectUrl) URL.revokeObjectURL(objectUrl) }
  }, [url, previewMime, isPdf])
  // PDF con capa de texto: visor propio con la verificación. Escaneados, o si pdf.js no pudo abrirlo: visor del navegador.
  if (isPdf && datosPdf && verificacion && verificacion.estado !== 'sin_texto' && verificacion.estado !== 'error') {
    return <VisorPdf datos={datosPdf} filename={filename} urlExterna={previewUrl} pagina={page} onPagina={setPage} onTexto={verificacion.onTexto} marcas={verificacion.marcas} verificacionDisponible={verificacion.disponible} verificacionVisible={verificacion.visible} onAlternarVerificacion={verificacion.onAlternar} resaltado={verificacion.resaltado} onClicMarca={verificacion.onClicMarca} panel={verificacion.panel} />
  }
  return <div className="panel flex h-full flex-col overflow-hidden"><div className="flex shrink-0 items-center justify-between border-b border-slate-200 px-4 py-3"><div className="flex min-w-0 items-center gap-2 text-xs font-semibold text-ink"><FileText size={16} className="shrink-0 text-coral" /><span className="truncate">{filename}</span></div><a href={previewUrl ?? undefined} target="_blank" rel="noreferrer" className={`shrink-0 rounded-full bg-blue-50 px-2.5 py-1 text-[10px] font-bold text-blue-700 hover:bg-blue-100 ${previewUrl ? '' : 'pointer-events-none opacity-50'}`}>Abrir en otra pestaña</a></div>{previewUrl && verificacion?.panel}{previewUrl && verificacion?.estado === 'error' && <div role="note" className="shrink-0 border-b border-amber-200 bg-amber-50 px-4 py-2 text-[11px] text-amber-800">No se pudo preparar la verificación visual de este PDF; se muestra con el visor del navegador.</div>}<div className={`flex min-h-0 flex-1 items-center justify-center overflow-auto bg-slate-100/80 ${previewUrl && isPdf ? '' : 'p-5 sm:p-8'}`}>{loading && <div className="flex items-center gap-2 text-sm text-slate-400"><RefreshCw size={16} className="animate-spin" />Cargando documento...</div>}{error && <div className="text-sm text-red-600">{error}</div>}{previewUrl && isPdf && <iframe src={`${previewUrl}#navpanes=0&view=FitH`} title={filename} className="h-full w-full bg-white" />}{previewUrl && isImage && <img src={previewUrl} alt={filename} className="max-h-full max-w-full rounded-lg object-contain shadow-lg" />}{!loading && !error && !isPdf && !isImage && <div className="text-center text-sm text-slate-500">Este formato no tiene visor integrado.</div>}</div></div>
}

/** Conectores: servicios que reciben los datos de los documentos (SaveData y otros). Solo administradores. */
function ConectoresPage() {
  const [conectores, setConectores] = useState<Conector[] | null>(null)
  return <><PageHeading eyebrow="Integraciones" title="Conectores" description="Servicios que reciben los datos de los documentos (SaveData y otros): URL, método, headers y formato del cuerpo." />
    <div className="space-y-6"><ConectoresSeccion onConectores={setConectores} /><EstructuraDesdeImagen conectores={conectores} /></div></>
}

export function SettingsPageV3() {
  const { seccion } = useParams()
  const { estado: estadoAcceso } = useAcceso()
  const verSeccion = (id: SeccionConfig) => puedeVer(estadoAcceso, pestanaDeSeccionConfig(id))
  const navigate = useNavigate()
  const [gmailStatus, setGmailStatus] = useState<GmailStatus | null>(null)
  const [geminiStatus, setGeminiStatus] = useState<GeminiStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const loadSettings = async () => {
    try {
      const [nextGmail, nextGemini] = await Promise.all([inboxStore.loadStatus(), verSeccion('ia') ? geminiApi.status() : Promise.resolve(null)])
      setGmailStatus(nextGmail)
      setGeminiStatus(nextGemini)
    } catch (requestError) { setError(requestError instanceof Error ? requestError.message : 'No se pudo cargar la configuración.') }
  }
  useEffect(() => { void loadSettings() }, [])
  // Estado de la extracción automática para el punto del menú: una consulta al abrir y, después, el evento que publica la tarjeta.
  const [estadoAuto, setEstadoAuto] = useState<EstadoAutomatico | null>(null)
  useEffect(() => {
    let vivo = true
    let recibioEvento = false
    const escuchar = (evento: Event) => { recibioEvento = true; setEstadoAuto((evento as CustomEvent<EstadoAutomatico>).detail) }
    window.addEventListener(EVENTO_ESTADO_AUTOMATICO, escuchar)
    Promise.resolve().then(() => automaticoApi.estado()).then((valor) => { if (vivo && !recibioEvento && valor) setEstadoAuto(valor) }).catch(() => undefined)
    return () => { vivo = false; window.removeEventListener(EVENTO_ESTADO_AUTOMATICO, escuchar) }
  }, [])
  const avisar = useCallback((texto: string) => { setNotice(texto); setError(null) }, [])
  const activa = SECCIONES_CONFIG.find((item) => item.id === seccion)
  if (!activa) return <Navigate to="/configuracion" replace />
  const gmailConectado = Boolean(gmailStatus?.connected)
  const indicadores: Record<SeccionConfig, IndicadorSeccion | null> = {
    ia: geminiStatus ? (geminiStatus.enabled ? { ok: true, texto: 'IA activa' } : { ok: false, texto: 'IA desactivada' }) : { ok: null, texto: 'Consultando' },
    'tipos-documento': null,
    automatizacion: estadoAuto ? (estadoAuto.activo ? { ok: true, texto: 'Activa' } : { ok: false, texto: 'En pausa' }) : { ok: null, texto: 'Consultando' },
  }
  const sinGmail = gmailStatus !== null && !gmailConectado
  const avisoSinGmail = <div className="panel flex flex-col items-start gap-3 p-5 sm:flex-row sm:items-center sm:justify-between sm:p-6"><div className="flex items-center gap-2.5 text-sm text-slate-600"><CircleHelp size={17} className="shrink-0 text-amber-600" /><span>{puedeVer(estadoAcceso, 'correo.cuenta') ? 'Configura la cuenta de correo para ver esta sección' : 'Un administrador debe configurar la cuenta de correo (Correos → Correo) para ver esta sección'}</span></div>{puedeVer(estadoAcceso, 'correo.cuenta') && <button type="button" onClick={() => navigate('/correos/correo')} className="btn-primary shrink-0"><Plug size={14} />Ir a Correos → Correo</button>}</div>
  const contenido: Record<SeccionConfig, React.ReactNode> = {
    'tipos-documento': gmailConectado ? <TiposDocumentoSeccion onNotice={(texto) => { setNotice(texto); setError(null) }} onError={setError} editorEstadoDeCuenta={<TarjetaCamposConfigurados onNotice={(texto) => { setNotice(texto); setError(null) }} onError={setError} />} /> : sinGmail ? avisoSinGmail : null,
    automatizacion: gmailConectado ? <TarjetaExtraccionAutomatica onNotice={(texto) => { setNotice(texto); setError(null) }} onError={setError} /> : sinGmail ? avisoSinGmail : null,
    ia: <SeccionConfiguracionIA onNotice={avisar} onError={setError} onEstado={setGeminiStatus} />,
  }
  return <><PageHeading eyebrow="Integraciones y preferencias" title="Configuración" description={`Administra los tipos de documento, la automatización y la IA desde ${NOMBRE_PRODUCTO} sin editar el archivo .env.`}><span className="flex items-center gap-2 rounded-full border border-blue-200 bg-blue-50 px-3 py-2 text-xs font-semibold text-blue-700"><ShieldCheck size={14} />Configuración en backend</span></PageHeading>{error && <ErrorNotice text={error} onClose={() => setError(null)} />}{notice && <Notice text={notice} onClose={() => setNotice(null)} />}<div className="xl:grid xl:grid-cols-[260px_minmax(0,1fr)] xl:items-start xl:gap-8">
    <MenuSeccionesConfig indicadores={indicadores} />
    <div className="min-w-0">{SECCIONES_CONFIG.map((item) => (
      // Las secciones no se desmontan al cambiar: se ocultan, para conservar lo escrito y las consultas de cada tarjeta.
      <section key={item.id} hidden={item.id !== activa.id} aria-labelledby={`titulo-seccion-${item.id}`}>
        <div className="mb-5"><h3 id={`titulo-seccion-${item.id}`} className="font-display text-xl font-bold tracking-tight text-ink">{item.label}</h3><p className="mt-1 text-sm text-slate-500">{item.detalle}</p></div>
        {contenido[item.id]}
      </section>
    ))}</div>
  </div></>
}

// «Acceso» ya no aparece: el login está siempre encendido (para recuperar el acceso: scripts/acceso_emergencia.py).
type SeccionConfig = 'tipos-documento' | 'automatizacion' | 'ia'
type IndicadorSeccion = { ok: boolean | null; texto: string }
const SECCIONES_CONFIG: { id: SeccionConfig; label: string; descripcion: string; detalle: string; icon: Icon }[] = [
  { id: 'tipos-documento', label: 'Tipos de documento', descripcion: 'Tipos, reglas y campos', detalle: 'Cómo se reconoce cada documento que llega (pólizas, estados de cuenta…) y qué datos se capturan de cada tipo.', icon: FileStack },
  { id: 'automatizacion', label: 'Automatización', descripcion: 'Extracción y envío automáticos', detalle: 'Extracción y envío automáticos, estado del proceso, último ciclo, avisos y descartados.', icon: Workflow },
  { id: 'ia', label: 'Configuración de IA', descripcion: 'Clave, modelo y prueba', detalle: 'Proveedor de IA, API key (nunca se muestra completa), modelo y prueba de conexión.', icon: Gem },
]

/** Menú de secciones de Configuración: columna a la izquierda en pantallas anchas; pestañas desplazables arriba en angostas. */
function MenuSeccionesConfig({ indicadores }: { indicadores: Record<SeccionConfig, IndicadorSeccion | null> }) {
  const { estado } = useAcceso()
  return <nav aria-label="Secciones de configuración" className="-mx-5 mb-6 overflow-x-auto px-5 pb-1 sm:-mx-8 sm:px-8 xl:sticky xl:top-6 xl:mx-0 xl:mb-0 xl:overflow-visible xl:px-0 xl:pb-0">
    <ul className="flex gap-2 xl:flex-col xl:gap-1">{SECCIONES_CONFIG.filter(({ id }) => puedeVer(estado, pestanaDeSeccionConfig(id))).map(({ id, label, descripcion, icon: SeccionIcon }) => {
      const indicador = indicadores[id]
      return <li key={id} className="shrink-0">
        <NavLink to={`/configuracion/${id}`} className={({ isActive }) => `group flex items-center gap-3 rounded-xl border px-3 py-2.5 text-left transition ${isActive ? 'border-coral/30 bg-white shadow-sm' : 'border-transparent hover:border-slate-200 hover:bg-white/70'}`}>
          {({ isActive }) => <>
            <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg transition ${isActive ? 'bg-coral text-white shadow-md shadow-coral/20' : 'bg-slate-100 text-slate-500 group-hover:text-ink'}`}><SeccionIcon size={17} /></span>
            <span className="min-w-0 xl:flex-1"><span className={`block whitespace-nowrap text-[13px] font-bold ${isActive ? 'text-ink' : 'text-slate-600'}`}>{label}</span><span className="hidden text-[11px] leading-4 text-slate-400 xl:block">{descripcion}</span></span>
            {indicador && <span data-testid={`indicador-${id}`} data-estado={indicador.ok === null ? 'consultando' : indicador.ok ? 'ok' : 'error'} title={indicador.texto} className={`ml-1 h-2 w-2 shrink-0 rounded-full ${indicador.ok === null ? 'bg-slate-300' : indicador.ok ? 'bg-emerald-500' : 'bg-red-500'}`}><span className="sr-only">{indicador.texto}</span></span>}
          </>}
        </NavLink>
      </li>
    })}</ul>
  </nav>
}

/**
 * Configuración de campos: los campos que se capturan de cada estado de cuenta, definidos una vez por cuenta.
 * Paso 1: la IA sugiere campos a partir de un estado de cuenta de ejemplo (no se guarda). Paso 2: la lista final.
 */
export function TarjetaCamposConfigurados({ onNotice, onError }: { onNotice: (texto: string) => void; onError: (texto: string) => void }) {
  const [configurada, setConfigurada] = useState<boolean | null>(null)
  const [campos, setCampos] = useState<CampoPlantilla[]>([])
  const [guardados, setGuardados] = useState<string>('[]')
  const [archivo, setArchivo] = useState<File | null>(null)
  const [sugerencias, setSugerencias] = useState<SugerenciaPlantilla[] | null>(null)
  const [marcadas, setMarcadas] = useState<Set<string>>(new Set())
  const [sugiriendo, setSugiriendo] = useState(false)
  const [guardando, setGuardando] = useState(false)
  const [nombre, setNombre] = useState('')
  const [alcance, setAlcance] = useState<AlcanceCampo>('documento')
  const [renombrando, setRenombrando] = useState<{ id: string; nombre: string } | null>(null)
  const mensaje = (requestError: unknown, defecto: string) => (requestError instanceof Error ? requestError.message : defecto)
  useEffect(() => {
    let vivo = true
    void plantillaCamposApi.obtener().then((plantilla) => {
      if (!vivo) return
      setConfigurada(plantilla.configurada)
      setCampos(plantilla.campos)
      setGuardados(plantilla.configurada ? JSON.stringify(plantilla.campos) : '')
    }).catch((requestError: unknown) => { if (vivo) onError(mensaje(requestError, 'No se pudo cargar la configuración de campos.')) })
    return () => { vivo = false }
  }, [])
  const sinGuardar = configurada !== null && JSON.stringify(campos) !== guardados
  const errorNombre = nombre.trim() ? errorNombrePlantilla(nombre, campos) : null
  const nuevas = sugerencias ? sugerenciasNuevas(sugerencias, campos) : []

  const sugerir = async () => {
    if (!archivo) return
    setSugiriendo(true)
    try {
      const lista = await plantillaCamposApi.sugerir(archivo)
      setSugerencias(lista)
      setMarcadas(new Set())
    } catch (requestError) { onError(mensaje(requestError, 'No se pudieron sugerir campos.')) } finally { setSugiriendo(false) }
  }
  const agregarMarcadas = () => {
    let lista = campos
    for (const sugerencia of nuevas.filter((item) => marcadas.has(item.clave))) lista = agregarAPlantilla(lista, { nombre: sugerencia.nombre, origen: 'ia', alcance: sugerencia.alcance, clave: sugerencia.clave })
    setCampos(lista)
    setMarcadas(new Set())
  }
  const agregarManual = () => {
    if (!nombre.trim() || errorNombre) return
    setCampos((lista) => agregarAPlantilla(lista, { nombre, origen: 'manual', alcance }))
    setNombre('')
  }
  const guardar = async () => {
    setGuardando(true)
    try {
      const plantilla = await plantillaCamposApi.guardar(campos)
      setConfigurada(true)
      setCampos(plantilla.campos)
      setGuardados(JSON.stringify(plantilla.campos))
      plantillaVigente.fijar(plantilla.campos)
      onNotice('Configuración de campos guardada. Se usará en la extracción automática, al extraer y en «Llenar con IA».')
    } catch (requestError) { onError(mensaje(requestError, 'No se pudo guardar la configuración de campos.')) } finally { setGuardando(false) }
  }
  const alternarMarcada = (clave: string) => setMarcadas((previas) => { const siguiente = new Set(previas); if (siguiente.has(clave)) siguiente.delete(clave); else siguiente.add(clave); return siguiente })

  return <section className="panel p-5 sm:p-6" aria-labelledby="titulo-config-campos">
    <div className="mb-5 flex items-start gap-3"><div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-orange-50 text-coral"><FileText size={19} /></div><div><h3 id="titulo-config-campos" className="font-display text-base font-bold text-ink">Campos que se capturan de cada estado de cuenta</h3><p className="mt-1 text-xs text-slate-500">Se definen una vez. Los usan la extracción automática, la extracción manual y «Llenar con IA». Un documento ya guardado conserva sus campos y recibe los nuevos vacíos.</p></div></div>
    {configurada === false && <p className="mb-4 rounded-lg bg-blue-50 px-3 py-2 text-[11px] text-blue-800">Lista precargada con los campos de tus extracciones guardadas. Revísala y pulsa «Guardar campos» para confirmarla.</p>}

    <div className="rounded-xl border border-slate-200 p-4">
      <div className="text-xs font-bold text-ink">Paso 1 · Sugerencias con IA</div>
      <p className="mt-1 text-[11px] text-slate-500">Sube un estado de cuenta de ejemplo (PDF o imagen). La IA sugiere los campos que encuentra; nunca inventa campos. El archivo no se guarda ni se envía a SaveData.</p>
      <div className="mt-3 flex flex-wrap items-center gap-2"><input type="file" accept="application/pdf,image/png,image/jpeg,image/webp" aria-label="Estado de cuenta de ejemplo" onChange={(event) => { setArchivo(event.target.files?.[0] ?? null); setSugerencias(null) }} className="text-xs" /><button type="button" onClick={() => void sugerir()} disabled={!archivo || sugiriendo} className="btn-soft"><Sparkles size={14} className={sugiriendo ? 'animate-pulse' : ''} />{sugiriendo ? 'Leyendo el documento…' : 'Sugerir campos con IA'}</button></div>
      {sugerencias && (nuevas.length === 0 ? <p className="mt-3 text-[11px] text-slate-500">{sugerencias.length === 0 ? 'La IA no encontró campos adicionales en este documento.' : 'Todos los campos sugeridos ya están en la lista.'}</p> : <div className="mt-3">
        <ul className="space-y-1">{nuevas.map((sugerencia) => <li key={sugerencia.clave}><label className="flex cursor-pointer items-start gap-2 rounded-lg border border-slate-100 px-2.5 py-2 text-xs hover:bg-slate-50"><input type="checkbox" checked={marcadas.has(sugerencia.clave)} onChange={() => alternarMarcada(sugerencia.clave)} aria-label={`Usar ${sugerencia.nombre}`} className="mt-0.5 h-3.5 w-3.5 rounded border-slate-300 text-coral focus:ring-coral" /><span className="min-w-0 flex-1"><span className="font-bold text-ink">{sugerencia.nombre}</span> <span className="ml-1 rounded-full bg-slate-100 px-1.5 py-0.5 text-[9px] font-bold text-slate-600">{etiquetaAlcance(sugerencia.alcance)}</span><span className="mt-0.5 block truncate text-[10px] text-slate-500" title={sugerencia.ejemplo}>Ej.: {sugerencia.ejemplo}</span></span></label></li>)}</ul>
        <button type="button" onClick={agregarMarcadas} disabled={marcadas.size === 0} className="btn-primary mt-2"><Plus size={14} />Agregar seleccionados</button>
      </div>)}
    </div>

    <div className="mt-4 rounded-xl border border-slate-200 p-4">
      <div className="text-xs font-bold text-ink">Paso 2 · Lista final</div>
      <ul className="mt-3 space-y-1 text-xs" aria-label="Campos que se capturan">
        {CAMPOS_FIJOS.map((fijo) => <li key={fijo} className="flex items-center gap-2 rounded-lg bg-slate-50 px-2.5 py-1.5 text-slate-500"><span className="flex-1 font-semibold">{fijo}</span><span className="text-[10px]">Fijo · En cada movimiento</span></li>)}
        {campos.map((campo) => <li key={campo.id} className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-100 px-2.5 py-1.5">
          {renombrando?.id === campo.id
            ? <span className="flex flex-1 items-center gap-1"><input autoFocus aria-label={`Nuevo nombre de ${campo.nombre}`} value={renombrando.nombre} maxLength={60} onChange={(event) => setRenombrando({ id: campo.id, nombre: event.target.value })} onKeyDown={(event) => { if (event.key === 'Enter' && !errorNombrePlantilla(renombrando.nombre, campos, campo.id)) { setCampos((lista) => renombrarEnPlantilla(lista, campo.id, renombrando.nombre)); setRenombrando(null) } if (event.key === 'Escape') setRenombrando(null) }} className="input py-1 text-xs" /><button type="button" disabled={Boolean(errorNombrePlantilla(renombrando.nombre, campos, campo.id))} onClick={() => { setCampos((lista) => renombrarEnPlantilla(lista, campo.id, renombrando.nombre)); setRenombrando(null) }} className="btn-soft px-2 py-1 text-[11px]">Listo</button></span>
            : <span className="min-w-0 flex-1 truncate font-semibold text-ink">{campo.nombre}</span>}
          <span className={`rounded-full px-1.5 py-0.5 text-[9px] font-bold ${campo.origen === 'ia' ? 'bg-violet-50 text-violet-700' : 'bg-slate-100 text-slate-600'}`}>{campo.origen === 'ia' ? 'IA' : 'Manual'}</span>
          <select aria-label={`Tipo de ${campo.nombre}`} value={campo.alcance} onChange={(event) => setCampos((lista) => cambiarTipoEnPlantilla(lista, campo.id, event.target.value as AlcanceCampo))} className="rounded-md border border-slate-200 bg-white px-1.5 py-1 text-[11px]"><option value="documento">Una vez</option><option value="movimiento">En cada movimiento</option></select>
          <button type="button" onClick={() => setRenombrando({ id: campo.id, nombre: campo.nombre })} aria-label={`Renombrar ${campo.nombre}`} className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-ink"><Pencil size={12} /></button>
          <button type="button" onClick={() => setCampos((lista) => quitarDePlantilla(lista, campo.id))} aria-label={`Quitar ${campo.nombre}`} className="rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"><X size={12} /></button>
        </li>)}
      </ul>
      <div className="mt-3 flex flex-wrap items-center gap-2"><input value={nombre} maxLength={60} onChange={(event) => setNombre(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter') agregarManual() }} placeholder="Nombre del campo" aria-label="Nombre del campo nuevo" className="input max-w-[14rem] py-1.5 text-xs" /><select aria-label="Tipo del campo nuevo" value={alcance} onChange={(event) => setAlcance(event.target.value as AlcanceCampo)} className="rounded-md border border-slate-200 bg-white px-1.5 py-1.5 text-[11px]"><option value="documento">Una vez</option><option value="movimiento">En cada movimiento</option></select><button type="button" onClick={agregarManual} disabled={!nombre.trim() || Boolean(errorNombre)} className="btn-soft"><Plus size={14} />Agregar a mano</button></div>
      {errorNombre && <p role="alert" className="mt-1 text-[10px] text-red-600">{errorNombre}</p>}
    </div>
    <div className="mt-4 flex items-center gap-3"><button type="button" onClick={() => void guardar()} disabled={guardando || configurada === null || (!sinGuardar && configurada === true)} className="btn-primary"><Check size={14} />Guardar campos</button>{sinGuardar && configurada && <span className="text-[11px] font-semibold text-amber-700">Cambios sin guardar</span>}</div>
  </section>
}

/** Configuración de la extracción automática: interruptor (activar o pausar), "Revisar ahora" y los campos que se pedirán. */
export function TarjetaExtraccionAutomatica({ onNotice, onError }: { onNotice: (texto: string) => void; onError: (texto: string) => void }) {
  const [estado, setEstado] = useState<EstadoAutomatico | null>(null)
  const [ocupado, setOcupado] = useState(false)
  const mensaje = (requestError: unknown, defecto: string) => (requestError instanceof Error ? requestError.message : defecto)
  useEffect(() => {
    let vivo = true
    void automaticoApi.estado().then((valor) => { if (vivo) setEstado(publicarEstadoAutomatico(valor)) }).catch((requestError: unknown) => { if (vivo) onError(mensaje(requestError, 'No se pudo consultar la extracción automática.')) })
    return () => { vivo = false }
  }, [])
  // Estado real: se vuelve a consultar cada minuto, y cada 3 s mientras hay un ciclo en curso o una revisión pedida.
  const intervalo = intervaloConsulta(estado)
  useEffect(() => {
    let vivo = true
    const temporizador = window.setInterval(() => {
      automaticoApi.estado().then((valor) => { if (vivo) setEstado(publicarEstadoAutomatico(valor)) }).catch(() => undefined)
    }, intervalo)
    return () => { vivo = false; window.clearInterval(temporizador) }
  }, [intervalo])
  const alternar = async () => {
    if (!estado || ocupado) return
    setOcupado(true)
    try {
      const valor = publicarEstadoAutomatico(await automaticoApi.configurar(!estado.activo))
      setEstado(valor)
      onNotice(valor.activo ? 'Extracción automática activada: solo se procesarán los correos que lleguen a partir de su activación.' : 'Extracción automática en pausa.')
    } catch (requestError) { onError(mensaje(requestError, 'No se pudo cambiar la extracción automática.')) } finally { setOcupado(false) }
  }
  const revisar = async () => {
    setOcupado(true)
    try { setEstado(publicarEstadoAutomatico(await automaticoApi.revisarAhora())); onNotice('Revisión solicitada. Al terminar, la tarjeta mostrará el resumen del ciclo.') } catch (requestError) { onError(mensaje(requestError, 'No se pudo iniciar la revisión.')) } finally { setOcupado(false) }
  }
  const envioActivo = Boolean(estado?.envio_activo)
  const soloSiCuadra = estado?.solo_si_cuadra !== false
  const savedataLista = Boolean(estado?.savedata_configurada)
  const configurarEnvio = async (nuevoActivo: boolean, nuevoSoloSiCuadra: boolean) => {
    if (!estado || ocupado) return
    setOcupado(true)
    try {
      const valor = await automaticoApi.configurarEnvio(nuevoActivo, nuevoSoloSiCuadra)
      setEstado(valor)
      if (nuevoActivo !== envioActivo) onNotice(valor.envio_activo ? 'Envío automático activado: los estados de cuenta que se extraigan desde ahora se enviarán solos a SaveData.' : 'Envío automático desactivado: el envío a SaveData vuelve a ser manual.')
    } catch (requestError) { onError(mensaje(requestError, 'No se pudo cambiar el envío automático.')) } finally { setOcupado(false) }
  }
  const activo = Boolean(estado?.activo)
  return <section className="panel p-5 sm:p-6" aria-labelledby="titulo-config-automatico"><div className="mb-5 flex items-start justify-between gap-4"><div className="flex gap-3"><div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-violet-50 text-violet-600"><Sparkles size={19} /></div><div><h3 id="titulo-config-automatico" className="font-display text-base font-bold text-ink">Extracción automática</h3><p className="mt-1 text-xs text-slate-500">Cada {textoIntervalo(estado?.intervalo_minutos ?? 20)} revisa la cuenta de correo y extrae los estados de cuenta nuevos como borrador.{envioActivo ? ' Después los envía solos a SaveData.' : ' El envío a SaveData es manual.'}</p>{envioAutomaticoEncendido(estado) && <p role="note" className="mt-2 rounded-lg border border-violet-200 bg-violet-50 px-3 py-2 text-xs font-medium text-violet-800">{TEXTO_ENVIO_AUTOMATICO_CONFIG}</p>}</div></div><button type="button" role="switch" aria-checked={activo} aria-label="Extracción automática" onClick={() => void alternar()} disabled={!estado || ocupado} className="flex items-center gap-2 text-xs font-semibold text-slate-500"><span className={`relative h-5 w-9 rounded-full transition ${activo ? 'bg-emerald-500' : 'bg-slate-200'}`}><span className={`absolute top-1 h-3 w-3 rounded-full bg-white shadow transition ${activo ? 'left-5' : 'left-1'}`} /></span>{activo ? 'Activa' : 'En pausa'}</button></div><EditorIntervalo estado={estado} deshabilitado={!estado || ocupado} onEstado={(valor) => setEstado(publicarEstadoAutomatico(valor))} onNotice={onNotice} onError={onError} /><div className="grid gap-4 sm:grid-cols-2"><SettingField label="Estado" value={textoIndicador(estado) ?? 'Consultando…'} /><SettingField label="Activa desde" value={estado?.activado_en ? formatoMexico({ dateStyle: 'medium', timeStyle: 'short' }).format(new Date(estado.activado_en)) : 'Nunca activada'} /></div>{estado && <ResumenUltimoCiclo estado={estado} />}{estado?.ultimo_error && !estado.ultimo_ciclo && <p className="mt-3 text-[11px] text-red-700">Última revisión con problemas: {estado.ultimo_error}</p>}{estado && <AvisosAutomatico estado={estado} onActualizado={setEstado} />}<ListaDescartes descartados={estado?.descartados ?? []} />{estado?.campos_por_tipo?.length ? <div className="mt-4 text-xs text-slate-500" data-testid="campos-por-tipo"><div className="font-semibold text-slate-600">Campos que se buscarán automáticamente:</div><ul className="mt-1 list-disc space-y-0.5 pl-5">{textoCamposPorTipo(estado.campos_por_tipo).map((linea) => <li key={linea}>{linea}</li>)}</ul></div> : <p className="mt-4 text-xs text-slate-500">{textoCamposAutomaticos(estado?.campos ?? [])}</p>}<div className="mt-4"><button type="button" onClick={() => void revisar()} disabled={!activo || ocupado || Boolean(estado?.en_curso)} className="btn-primary"><RefreshCw size={14} className={estado?.en_curso ? 'animate-spin' : ''} />Revisar ahora</button></div>
    <div className="mt-5 space-y-3 border-t border-slate-100 pt-4">
      <Interruptor etiqueta="Envío automático a SaveData" descripcion="Al terminar de extraer, marca el documento como revisado y lo envía con el mismo formato e Id que el envío manual. Solo aplica a lo que se extraiga después de encenderlo y a documentos que no hayas editado." activo={envioActivo} disabled={!estado || ocupado || (!envioActivo && !savedataLista)} onCambiar={() => void configurarEnvio(!envioActivo, soloSiCuadra)} />
      {estado && !savedataLista && <p className="text-[11px] text-amber-800">SAVEDATA_URL no está configurada en el backend: se extrae, pero no se envía nada.</p>}
      <Interruptor etiqueta="Enviar solo si cuadra" descripcion="Si la validación contable no cuadra o hay importes inválidos o dudosos, no se envía y queda como «Requiere revisión». Apagado, se envía igual y los problemas quedan anotados en el historial." activo={soloSiCuadra} disabled={!estado || ocupado} onCambiar={() => void configurarEnvio(envioActivo, !soloSiCuadra)} />
    </div></section>
}
function Interruptor({ etiqueta, descripcion, activo, disabled, onCambiar }: { etiqueta: string; descripcion: string; activo: boolean; disabled: boolean; onCambiar: () => void }) {
  return <div className="flex items-start justify-between gap-4"><div><div className="text-xs font-bold text-ink">{etiqueta}</div><p className="mt-0.5 text-[11px] leading-4 text-slate-500">{descripcion}</p></div><button type="button" role="switch" aria-checked={activo} aria-label={etiqueta} onClick={onCambiar} disabled={disabled} className="flex shrink-0 items-center gap-2 text-xs font-semibold text-slate-500 disabled:opacity-50"><span className={`relative h-5 w-9 rounded-full transition ${activo ? 'bg-emerald-500' : 'bg-slate-200'}`}><span className={`absolute top-1 h-3 w-3 rounded-full bg-white shadow transition ${activo ? 'left-5' : 'left-1'}`} /></span>{activo ? 'Sí' : 'No'}</button></div>
}
function SettingField({ label, value, placeholder = false }: { label: string; value: string; placeholder?: boolean }) { return <label><span className="mb-1.5 block text-[11px] font-bold text-slate-500">{label}</span><div className={`input flex items-center justify-between ${placeholder ? 'text-slate-400' : ''}`}>{value}{placeholder && <span className="text-[10px] text-slate-400">No guardar</span>}</div></label> }

function avatarTone(tone: string) { const tones: Record<string, string> = { blue: 'bg-blue-100 text-blue-700', purple: 'bg-violet-100 text-violet-700', coral: 'bg-orange-100 text-orange-700', amber: 'bg-amber-100 text-amber-700' }; return tones[tone] ?? tones.blue }

export default App
