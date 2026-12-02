import { createContext, useCallback, useContext, useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { KeyRound, Loader2, LogIn, LogOut, ShieldCheck, UserPlus, Zap } from 'lucide-react'
import { accesoApi, correoValido, ESTADO_SIN_LOGIN, etiquetaRol, normalizarCorreo, type ConfigAcceso, type EstadoAcceso, type InicioDobleFactor, type UsuarioAcceso } from './services/accesoApi'
import { EVENTO_GUARDAR_BORRADORES, EVENTO_SESION } from './services/sesionFetch'
import { AvisoInactividad } from './Inactividad'
import { NOMBRE_PRODUCTO } from './compartido/marca'

type ContextoAcceso = {
  estado: EstadoAcceso
  /** Vuelve a preguntar al backend (después de entrar, salir o cambiar el interruptor). */
  recargar: () => Promise<void>
  salir: () => Promise<void>
}

const mensaje = (error: unknown, otro: string) => (error instanceof Error ? error.message : otro)

// Sin proveedor (pruebas de pantallas sueltas) se comporta como hoy: login apagado y usuario "sistema".
const Contexto = createContext<ContextoAcceso>({ estado: ESTADO_SIN_LOGIN, recargar: async () => undefined, salir: async () => undefined })

export const useAcceso = () => useContext(Contexto)

/** Un estado de acceso fijo (pruebas: ver la app como operador o como administrador). */
export function ProveedorAccesoFijo({ estado, children }: { estado: EstadoAcceso; children: ReactNode }) {
  return <Contexto.Provider value={{ estado, recargar: async () => undefined, salir: async () => undefined }}>{children}</Contexto.Provider>
}
export const esAdmin = (estado: EstadoAcceso) => estado.usuario?.rol === 'admin'

/** Envuelve la app: con el login encendido y sin sesión no se muestra ninguna pantalla, solo el login. */
export const MENSAJE_SESION_VENCIDA = 'Tu sesión se cerró por inactividad. Inicia sesión de nuevo; los cambios sin guardar quedaron como borrador en este navegador.'

export function ProveedorAcceso({ children }: { children: ReactNode }) {
  const [estado, setEstado] = useState<EstadoAcceso | null>(null)
  const [aviso, setAviso] = useState<string | null>(null)
  const recargar = useCallback(async () => {
    try { setEstado(await accesoApi.estado()) } catch { setEstado((actual) => actual ?? ESTADO_SIN_LOGIN) }
  }, [])
  /** Sesión vencida (aviso local o 401 del backend): primero los borradores, luego el login con el motivo. */
  const porInactividad = useCallback(async (cerrarEnBackend: boolean) => {
    window.dispatchEvent(new Event(EVENTO_GUARDAR_BORRADORES))
    setAviso(MENSAJE_SESION_VENCIDA)
    if (cerrarEnBackend) { try { await accesoApi.salir() } catch { /* sin red: el backend la vence solo */ } }
    await recargar()
  }, [recargar])
  const salir = useCallback(async () => {
    try { await accesoApi.salir() } finally {
      // Recargar la página borra lo que quedó en memoria de la sesión anterior (correos, extracciones…).
      window.location.assign('/')
    }
  }, [])
  useEffect(() => { void recargar() }, [recargar])
  useEffect(() => {
    const alPerderSesion = (evento: Event) => {
      if ((evento as CustomEvent<string>).detail === 'vencida') void porInactividad(false)
      else void recargar()
    }
    window.addEventListener(EVENTO_SESION, alPerderSesion)
    return () => window.removeEventListener(EVENTO_SESION, alPerderSesion)
  }, [recargar, porInactividad])

  if (estado === null) return <div className="flex min-h-screen items-center justify-center bg-paper text-sm text-slate-400"><Loader2 size={18} className="mr-2 animate-spin" />Cargando {NOMBRE_PRODUCTO}…</div>
  if (estado.habilitado && !estado.autenticado) {
    // Sesión a medias (doble factor): sin el código o sin activarlo no se ve nada más.
    if (estado.estado_sesion === 'falta_codigo') return <PantallaCodigo onListo={setEstado} onCancelar={() => void salir()} />
    if (estado.estado_sesion === 'falta_configurar') return <PantallaActivar onListo={() => void recargar()} onCancelar={() => void salir()} />
    return <PantallaLogin aviso={aviso} onEntrar={(nuevo) => { setAviso(null); setEstado(nuevo) }} />
  }
  return <Contexto.Provider value={{ estado, recargar, salir }}>
    {children}
    {estado.habilitado && estado.autenticado && <AvisoInactividad onVencida={() => void porInactividad(true)} onCerrarSesion={() => void salir()} />}
  </Contexto.Provider>
}

function Marca() {
  return <div className="flex items-center gap-2.5">
    <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-coral text-white shadow-lg shadow-coral/20"><Zap size={21} fill="currentColor" /></div>
    <div className="font-display text-[22px] font-extrabold tracking-tight text-white">{NOMBRE_PRODUCTO}</div>
  </div>
}

/** Pantalla de inicio de sesión (mismo diseño de Nexora). El mensaje de error nunca dice si el usuario existe. */
export function PantallaLogin({ onEntrar, aviso = null }: { onEntrar: (estado: EstadoAcceso) => void; aviso?: string | null }) {
  const [correo, setCorreo] = useState('')
  const [contrasena, setContrasena] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [enviando, setEnviando] = useState(false)
  const entrar = async (evento: FormEvent) => {
    evento.preventDefault()
    if (!correo.trim() || !contrasena) { setError('Escribe tu correo y tu contraseña.'); return }
    setEnviando(true)
    setError(null)
    try {
      const estado = await accesoApi.entrar(normalizarCorreo(correo), contrasena)
      setContrasena('')
      onEntrar(estado)
    } catch (motivo) {
      setContrasena('')
      setError(mensaje(motivo, 'No se pudo iniciar sesión.'))
    } finally { setEnviando(false) }
  }
  return <MarcoAcceso>
      <form onSubmit={(evento) => void entrar(evento)} aria-label="Iniciar sesión">
        <div className="eyebrow mb-2">Acceso</div>
        <h1 className="font-display text-[28px] font-extrabold tracking-[-0.04em] text-ink">Iniciar sesión</h1>
        <p className="mt-1.5 text-sm text-slate-500">Escribe tu correo y la contraseña que te dio el administrador.</p>
        {aviso && <div role="status" className="mt-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">{aviso}</div>}
        <div className="mt-7 space-y-4">
          {/* type="text": quien aún no tiene correo registrado (usuarios de antes) entra con su usuario de siempre. */}
          <label className="block"><span className="mb-1.5 block text-[11px] font-bold text-slate-500">Correo</span><input aria-label="Correo" type="text" inputMode="email" autoComplete="username" autoCapitalize="none" spellCheck={false} autoFocus value={correo} onChange={(e) => setCorreo(e.target.value)} placeholder="nombre@empresa.com" className="input" /></label>
          <label className="block"><span className="mb-1.5 block text-[11px] font-bold text-slate-500">Contraseña</span><input aria-label="Contraseña" type="password" autoComplete="current-password" value={contrasena} onChange={(e) => setContrasena(e.target.value)} className="input" /></label>
        </div>
        {error && <div role="alert" className="mt-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>}
        <button type="submit" disabled={enviando} className="btn-primary mt-6 w-full">{enviando ? <Loader2 size={15} className="animate-spin" /> : <LogIn size={15} />}Entrar</button>
        <p className="mt-4 text-[11px] leading-4 text-slate-400">¿Aún no tienes correo registrado en {NOMBRE_PRODUCTO}? Escribe tu usuario de siempre y pide al administrador que capture tu correo.</p>
      </form>
  </MarcoAcceso>
}

/** Marco de las pantallas sin sesión (login, código, activar doble factor): mismo diseño de Nexora. */
function MarcoAcceso({ children }: { children: ReactNode }) {
  return <div className="flex min-h-screen items-center justify-center bg-paper px-5 py-10 text-ink">
    <div className="grid w-full max-w-[880px] overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_10px_30px_rgba(29,38,53,0.08)] md:grid-cols-[1fr_1.1fr]">
      <div className="hidden flex-col justify-between bg-ink p-8 text-slate-300 md:flex">
        <Marca />
        <div><div className="font-display text-2xl font-extrabold leading-tight tracking-tight text-white">Estados de cuenta y pólizas, del correo a SaveData.</div><p className="mt-3 text-xs leading-5 text-slate-400">Inicia sesión para ver los correos, revisar las extracciones y enviar a SaveData.</p></div>
        <div className="flex items-center gap-2 text-[11px] text-slate-500"><ShieldCheck size={14} className="text-emerald-400" />Sesión protegida: cookie HttpOnly y cierre por inactividad.</div>
      </div>
      <div className="p-7 sm:p-10">
        <div className="mb-6 md:hidden"><div className="inline-flex rounded-xl bg-ink px-3 py-2"><Marca /></div></div>
        {children}
      </div>
    </div>
  </div>
}

const AvisoError = ({ texto }: { texto: string | null }) => (texto ? <div role="alert" className="mt-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{texto}</div> : null)

/** Segundo paso del login: el código de 6 dígitos de la app autenticadora o un código de respaldo. */
export function PantallaCodigo({ onListo, onCancelar }: { onListo: (estado: EstadoAcceso) => void; onCancelar: () => void }) {
  const [codigo, setCodigo] = useState('')
  const [respaldo, setRespaldo] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [enviando, setEnviando] = useState(false)
  const enviar = async (evento: FormEvent) => {
    evento.preventDefault()
    if (!codigo.trim()) return
    setEnviando(true)
    setError(null)
    try { onListo(await accesoApi.verificarCodigo(codigo.trim())) } catch (motivo) { setCodigo(''); setError(mensaje(motivo, 'No se pudo verificar el código.')) } finally { setEnviando(false) }
  }
  return <MarcoAcceso>
    <form onSubmit={(evento) => void enviar(evento)} aria-label="Código de verificación">
      <div className="eyebrow mb-2">Doble factor</div>
      <h1 className="font-display text-[28px] font-extrabold tracking-[-0.04em] text-ink">Escribe el código</h1>
      <p className="mt-1.5 text-sm text-slate-500">{respaldo ? 'Escribe uno de tus códigos de respaldo (cada uno sirve una sola vez).' : 'Abre tu app autenticadora (Google Authenticator u otra) y escribe el código de 6 dígitos de ' + NOMBRE_PRODUCTO + '.'}</p>
      <label className="mt-7 block"><span className="mb-1.5 block text-[11px] font-bold text-slate-500">{respaldo ? 'Código de respaldo' : 'Código de 6 dígitos'}</span>
        <input aria-label={respaldo ? 'Código de respaldo' : 'Código de 6 dígitos'} autoFocus autoComplete="one-time-code" inputMode={respaldo ? 'text' : 'numeric'} maxLength={respaldo ? 12 : 6} value={codigo} onChange={(e) => setCodigo(respaldo ? e.target.value : e.target.value.replace(/\D/g, ''))} className="input text-center font-mono text-lg tracking-[0.3em]" /></label>
      <AvisoError texto={error} />
      <button type="submit" disabled={enviando || (!respaldo && codigo.length !== 6) || !codigo} className="btn-primary mt-6 w-full">{enviando ? <Loader2 size={15} className="animate-spin" /> : <ShieldCheck size={15} />}Verificar</button>
      <div className="mt-4 flex items-center justify-between text-xs">
        <button type="button" className="font-semibold text-slate-500 hover:text-ink" onClick={() => { setRespaldo(!respaldo); setCodigo(''); setError(null) }}>{respaldo ? 'Usar la app autenticadora' : 'Usar un código de respaldo'}</button>
        <button type="button" className="font-semibold text-slate-500 hover:text-ink" onClick={onCancelar}>Cancelar</button>
      </div>
    </form>
  </MarcoAcceso>
}

/** Códigos de respaldo: se muestran una sola vez, para guardarlos fuera de Nexora. */
export function CodigosRespaldo({ codigos, onListo }: { codigos: string[]; onListo: () => void }) {
  return <div aria-label="Códigos de respaldo" role="region" className="rounded-xl border border-amber-200 bg-amber-50 p-4">
    <div className="text-sm font-bold text-amber-900">Guarda tus códigos de respaldo</div>
    <p className="mt-1 text-[11px] text-amber-900/80">Si pierdes el teléfono, cada uno te deja entrar una vez. No se vuelven a mostrar.</p>
    <ul className="mt-3 grid grid-cols-2 gap-1.5 font-mono text-sm text-ink">{codigos.map((codigo) => <li key={codigo} className="rounded-md bg-white px-2 py-1 text-center">{codigo}</li>)}</ul>
    <div className="mt-3 flex gap-2">
      <button type="button" className="btn-soft py-1.5 text-xs" onClick={() => void navigator.clipboard?.writeText(codigos.join('\n')).catch(() => undefined)}>Copiar</button>
      <button type="button" className="btn-primary py-1.5 text-xs" onClick={onListo}>Ya los guardé</button>
    </div>
  </div>
}

/** Activar el doble factor: QR (o el secreto para escribirlo a mano) y el primer código. */
export function ActivarDobleFactor({ onActivado }: { onActivado: () => void }) {
  const [inicio, setInicio] = useState<InicioDobleFactor | null>(null)
  const [codigo, setCodigo] = useState('')
  const [codigos, setCodigos] = useState<string[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [ocupado, setOcupado] = useState(false)
  const generar = async () => {
    setOcupado(true)
    setError(null)
    try { setInicio(await accesoApi.iniciarDobleFactor()); setCodigo('') } catch (motivo) { setError(mensaje(motivo, 'No se pudo generar el código QR.')) } finally { setOcupado(false) }
  }
  const activar = async (evento: FormEvent) => {
    evento.preventDefault()
    setOcupado(true)
    setError(null)
    try { const respuesta = await accesoApi.activarDobleFactor(codigo); setCodigos(respuesta.codigos_respaldo); setInicio(null) } catch (motivo) { setCodigo(''); setError(mensaje(motivo, 'No se pudo activar.')) } finally { setOcupado(false) }
  }
  if (codigos) return <CodigosRespaldo codigos={codigos} onListo={onActivado} />
  if (!inicio) return <div><button type="button" className="btn-primary py-2 text-xs" disabled={ocupado} onClick={() => void generar()}>{ocupado ? <Loader2 size={14} className="animate-spin" /> : <ShieldCheck size={14} />}Activar doble factor</button><AvisoError texto={error} /></div>
  return <form onSubmit={(evento) => void activar(evento)} aria-label="Activar doble factor" className="space-y-3">
    <ol className="list-decimal space-y-1 pl-4 text-xs text-slate-600"><li>En tu app autenticadora, agrega una cuenta escaneando este código.</li><li>Escribe el código de 6 dígitos que muestra.</li></ol>
    {/* A su tamaño natural (el backend lo manda ≥ 240 px con margen blanco): escalarlo lo deja borroso o lo recorta. */}
    <div className="inline-block rounded-lg border border-slate-200 bg-white"><img src={inicio.qr} alt="Código QR para la app autenticadora" data-testid="qr-doble-factor" className="block max-w-none" style={{ imageRendering: 'pixelated' }} /></div>
    <div className="text-[11px] text-slate-500">¿No puedes escanear? Escribe esta clave: <code className="select-all break-all rounded bg-slate-100 px-1.5 py-0.5 font-mono text-ink">{inicio.secreto}</code></div>
    <div className="flex flex-wrap items-end gap-2">
      <label className="text-[11px] font-bold text-slate-500">Código de 6 dígitos<input aria-label="Código para activar" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={codigo} onChange={(e) => setCodigo(e.target.value.replace(/\D/g, ''))} className="input mt-1 w-36 py-1.5 text-center font-mono text-sm tracking-[0.25em]" /></label>
      <button type="submit" className="btn-primary py-2 text-xs" disabled={ocupado || codigo.length !== 6}>Activar</button>
    </div>
    <AvisoError texto={error} />
  </form>
}

/** El administrador exige doble factor y este usuario aún no lo tiene: lo activa antes de entrar. */
export function PantallaActivar({ onListo, onCancelar }: { onListo: () => void; onCancelar: () => void }) {
  return <MarcoAcceso>
    <div className="eyebrow mb-2">Doble factor obligatorio</div>
    <h1 className="font-display text-[28px] font-extrabold tracking-[-0.04em] text-ink">Activa el doble factor</h1>
    <p className="mb-6 mt-1.5 text-sm text-slate-500">El administrador pide un código del teléfono además de la contraseña. Actívalo para entrar.</p>
    <ActivarDobleFactor onActivado={onListo} />
    <button type="button" className="mt-5 text-xs font-semibold text-slate-500 hover:text-ink" onClick={onCancelar}>Cancelar y salir</button>
  </MarcoAcceso>
}

/** Mi perfil → Doble factor: activarlo, regenerar los códigos de respaldo o quitarlo (piden la contraseña). */
export function SeccionDobleFactor() {
  const { estado, recargar } = useAcceso()
  const [perfil, setPerfil] = useState<UsuarioAcceso | null>(null)
  const [contrasena, setContrasena] = useState('')
  const [codigos, setCodigos] = useState<string[] | null>(null)
  const [aviso, setAviso] = useState<{ ok: boolean; texto: string } | null>(null)
  const [ocupado, setOcupado] = useState(false)
  const cargar = useCallback(() => { accesoApi.perfil().then(({ usuario }) => setPerfil(usuario)).catch(() => undefined) }, [])
  useEffect(cargar, [cargar])
  if (!estado.habilitado || !perfil) return null
  const conContrasena = async (trabajo: () => Promise<string>) => {
    setOcupado(true)
    setAviso(null)
    try { setAviso({ ok: true, texto: await trabajo() }) } catch (motivo) { setAviso({ ok: false, texto: mensaje(motivo, 'No se pudo completar.') }) } finally { setContrasena(''); setOcupado(false) }
  }
  return <section className="panel p-5" aria-label="Doble factor">
    <div className="mb-1 flex items-center gap-2 text-sm font-bold text-ink"><ShieldCheck size={16} />Doble factor</div>
    <p className="mb-4 text-[11px] text-slate-500">{perfil.doble_factor ? 'Activo: al entrar se pide un código de tu app autenticadora.' : 'Además de la contraseña, pide un código de 6 dígitos de una app autenticadora (Google Authenticator u otra).'}{estado.exigir_doble_factor ? ' El administrador lo exige a todos.' : ''}</p>
    {aviso && <div role={aviso.ok ? 'status' : 'alert'} className={`mb-3 rounded-lg border px-3 py-2 text-xs ${aviso.ok ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : 'border-red-200 bg-red-50 text-red-700'}`}>{aviso.texto}</div>}
    {codigos ? <CodigosRespaldo codigos={codigos} onListo={() => setCodigos(null)} />
      : !perfil.doble_factor ? <ActivarDobleFactor onActivado={() => { cargar(); void recargar() }} />
      : <div className="flex flex-wrap items-end gap-2">
        <label className="text-[11px] font-bold text-slate-500">Tu contraseña<input aria-label="Contraseña para el doble factor" type="password" autoComplete="current-password" value={contrasena} onChange={(e) => setContrasena(e.target.value)} className="input mt-1 py-1.5 text-xs" /></label>
        <button type="button" className="btn-soft py-2 text-xs" disabled={ocupado || !contrasena} onClick={() => void conContrasena(async () => { const respuesta = await accesoApi.regenerarCodigos(contrasena); setCodigos(respuesta.codigos_respaldo); return 'Códigos nuevos: los anteriores ya no sirven.' })}>Códigos de respaldo nuevos</button>
        {!estado.exigir_doble_factor && <button type="button" className="btn-soft py-2 text-xs text-red-700" disabled={ocupado || !contrasena} onClick={() => void conContrasena(async () => { const respuesta = await accesoApi.quitarDobleFactor(contrasena); setPerfil(respuesta.usuario); await recargar(); return 'Doble factor quitado.' })}>Quitar doble factor</button>}
      </div>}
  </section>
}


/** Pie del menú lateral: quién está en la sesión y "Cerrar sesión" (solo con el login encendido). */
export function UsuarioEnSesion({ onClose }: { onClose?: () => void }) {
  const { estado, salir } = useAcceso()
  if (!estado.habilitado || !estado.usuario) return null
  const { nombre } = estado.usuario
  // Nombre y rol (al tocarlos se abre Mi perfil) y «Cerrar sesión»; nada más.
  return <div className="flex items-center gap-2 rounded-lg border border-white/10 bg-white/[.04] px-2.5 py-2">
    <Link to="/perfil" onClick={onClose} title="Mi perfil" className="min-w-0 flex-1 rounded-md hover:bg-white/[.05]"><div className="truncate text-xs font-semibold text-white">{nombre}</div><div className="truncate text-[10px] text-slate-500">{etiquetaRol(estado.usuario)}</div></Link>
    <button type="button" onClick={() => { onClose?.(); void salir() }} className="flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1.5 text-[11px] font-semibold text-slate-300 hover:bg-white/10 hover:text-white"><LogOut size={14} />Cerrar sesión</button>
  </div>
}

const vacio = { correo: '', nombre: '', contrasena: '', confirmar: '' }

/** Configuración → Acceso: interruptor "Habilitar login", primer administrador, inactividad y duración máxima. */
export function SeccionAcceso({ onNotice, onError }: { onNotice: (texto: string) => void; onError: (texto: string) => void }) {
  const { recargar } = useAcceso()
  const [config, setConfig] = useState<ConfigAcceso | null>(null)
  const [minutos, setMinutos] = useState('15')
  const [horas, setHoras] = useState('8')
  const [ocupado, setOcupado] = useState(false)
  const [crearAdmin, setCrearAdmin] = useState(false)
  const [confirmarApagar, setConfirmarApagar] = useState(false)
  const [forma, setForma] = useState(vacio)
  const [errorForma, setErrorForma] = useState<string | null>(null)

  const cargar = useCallback(async () => {
    try { const valor = await accesoApi.config(); setConfig(valor); setMinutos(String(valor.minutos_inactividad)); setHoras(String(valor.horas_maximas)) } catch (error) { onError(mensaje(error, 'No se pudo leer la configuración del acceso.')) }
  }, [onError])
  useEffect(() => { void cargar() }, [cargar])

  const guardar = async (cambios: Parameters<typeof accesoApi.guardarConfig>[0], aviso: string) => {
    setOcupado(true)
    try { setConfig(await accesoApi.guardarConfig(cambios)); onNotice(aviso); await recargar() } catch (error) { onError(mensaje(error, 'No se pudo guardar el acceso.')) } finally { setOcupado(false) }
  }
  const alternar = () => {
    if (!config) return
    if (config.habilitado) { setConfirmarApagar(true); return }
    if (!config.hay_admin) { setCrearAdmin(true); return }
    void guardar({ habilitado: true }, `Login habilitado: desde ahora ${NOMBRE_PRODUCTO} pide correo y contraseña.`)
  }
  const crearYEncender = async (evento: FormEvent) => {
    evento.preventDefault()
    if (!correoValido(forma.correo)) { setErrorForma('Escribe un correo válido: con él iniciará sesión.'); return }
    if (forma.contrasena !== forma.confirmar) { setErrorForma('Las contraseñas no coinciden.'); return }
    setOcupado(true)
    setErrorForma(null)
    try {
      await accesoApi.crearUsuario({ correo: normalizarCorreo(forma.correo), nombre: forma.nombre.trim(), rol: 'admin', contrasena: forma.contrasena })
      setForma(vacio)
      setCrearAdmin(false)
      setConfig(await accesoApi.guardarConfig({ habilitado: true }))
      onNotice('SuperAdmin creado y login habilitado. Inicia sesión con ese correo.')
      await recargar()
    } catch (error) { setErrorForma(mensaje(error, 'No se pudo crear el administrador.')) } finally { setOcupado(false) }
  }
  const minutosValidos = /^\d{1,3}$/.test(minutos) && Number(minutos) >= 5 && Number(minutos) <= 240
  const horasValidas = /^\d{1,2}$/.test(horas) && Number(horas) >= 1 && Number(horas) <= 72
  const sesionSinCambios = config !== null && Number(minutos) === config.minutos_inactividad && Number(horas) === config.horas_maximas

  if (!config) return <div className="panel flex items-center gap-2 p-5 text-sm text-slate-400"><Loader2 size={16} className="animate-spin" />Consultando el acceso…</div>
  return <div className="space-y-5">
    <section className="panel p-5 sm:p-6" aria-labelledby="titulo-login">
      <div className="mb-5 flex items-start gap-3"><div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-violet-50 text-violet-600"><KeyRound size={19} /></div><div><h3 id="titulo-login" className="font-display text-base font-bold text-ink">Login</h3><p className="mt-1 text-xs text-slate-500">Apagado, {NOMBRE_PRODUCTO} funciona como siempre y todo queda a nombre del usuario «sistema». Encendido, nadie ve ninguna pantalla sin iniciar sesión. El ciclo automático sigue corriendo aunque nadie haya entrado.</p></div></div>
      <div className="flex items-start justify-between gap-4">
        <div><div className="text-xs font-bold text-ink">Habilitar login</div><p className="mt-0.5 text-[11px] leading-4 text-slate-500">{config.habilitado ? `Encendido${config.actualizado_por ? ` por ${config.actualizado_por}` : ''}.` : config.hay_admin ? 'Apagado. Ya hay un administrador: puedes encenderlo.' : 'Apagado. Para encenderlo, primero crea el administrador.'}</p></div>
        <button type="button" role="switch" aria-checked={config.habilitado} aria-label="Habilitar login" onClick={alternar} disabled={ocupado} className="flex shrink-0 items-center gap-2 text-xs font-semibold text-slate-500 disabled:opacity-50"><span className={`relative h-5 w-9 rounded-full transition ${config.habilitado ? 'bg-emerald-500' : 'bg-slate-200'}`}><span className={`absolute top-1 h-3 w-3 rounded-full bg-white shadow transition ${config.habilitado ? 'left-5' : 'left-1'}`} /></span>{config.habilitado ? 'Sí' : 'No'}</button>
      </div>
      {confirmarApagar && <div role="alertdialog" aria-label="Confirmar apagar login" className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900">
        <div className="font-bold">¿Apagar el login?</div><p className="mt-1">Cualquiera que abra {NOMBRE_PRODUCTO} podrá usarlo sin contraseña. Queda registrado en la bitácora con tu usuario.</p>
        <div className="mt-3 flex gap-2"><button type="button" className="btn-primary py-1.5 text-xs" disabled={ocupado} onClick={() => { setConfirmarApagar(false); void guardar({ habilitado: false }, 'Login apagado.') }}>Sí, apagar</button><button type="button" className="btn-soft py-1.5 text-xs" onClick={() => setConfirmarApagar(false)}>Cancelar</button></div>
      </div>}
      {crearAdmin && <form onSubmit={(evento) => void crearYEncender(evento)} aria-label="Crear administrador" className="mt-5 rounded-xl border border-slate-200 bg-slate-50/60 p-4">
        <div className="mb-1 flex items-center gap-2 text-sm font-bold text-ink"><UserPlus size={16} />Primero, el administrador</div>
        <p className="mb-4 text-[11px] text-slate-500">Para no dejar a nadie fuera, el login solo se enciende si existe un administrador. Será el SuperAdmin: no se puede eliminar ni dar de baja, y solo él administra a los demás administradores. Guarda esta contraseña: la necesitarás para entrar.</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="text-[11px] font-bold text-slate-500">Correo (para iniciar sesión)<input aria-label="Correo del administrador" type="email" autoComplete="username" value={forma.correo} onChange={(e) => setForma({ ...forma, correo: e.target.value })} placeholder="nombre@empresa.com" className="input mt-1 py-1.5 text-xs" /></label>
          <label className="text-[11px] font-bold text-slate-500">Nombre<input aria-label="Nombre del administrador" value={forma.nombre} onChange={(e) => setForma({ ...forma, nombre: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
          <label className="text-[11px] font-bold text-slate-500">Contraseña (mínimo 8)<input aria-label="Contraseña del administrador" type="password" autoComplete="new-password" value={forma.contrasena} onChange={(e) => setForma({ ...forma, contrasena: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
          <label className="text-[11px] font-bold text-slate-500">Repite la contraseña<input aria-label="Repite la contraseña" type="password" autoComplete="new-password" value={forma.confirmar} onChange={(e) => setForma({ ...forma, confirmar: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
        </div>
        {errorForma && <div role="alert" className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">{errorForma}</div>}
        <div className="mt-4 flex gap-2"><button type="submit" disabled={ocupado || !forma.correo.trim() || !forma.nombre.trim() || forma.contrasena.length < 8} className="btn-primary py-2 text-xs">Crear administrador y encender</button><button type="button" className="btn-soft py-2 text-xs" onClick={() => { setCrearAdmin(false); setForma(vacio); setErrorForma(null) }}>Cancelar</button></div>
      </form>}
    </section>
    <section className="panel p-5 sm:p-6" aria-labelledby="titulo-doble-factor">
      <h3 id="titulo-doble-factor" className="font-display text-base font-bold text-ink">Doble factor</h3>
      <div className="mt-3 flex items-start justify-between gap-4">
        <div><div className="text-xs font-bold text-ink">Exigir doble factor a todos</div><p className="mt-0.5 text-[11px] leading-4 text-slate-500">Cada usuario lo activa en Mi perfil con una app autenticadora. Encendido, quien no lo tenga debe activarlo antes de seguir (tú también).</p></div>
        <button type="button" role="switch" aria-checked={config.exigir_doble_factor} aria-label="Exigir doble factor a todos" disabled={ocupado} onClick={() => void guardar({ exigir_doble_factor: !config.exigir_doble_factor }, config.exigir_doble_factor ? 'El doble factor ya no es obligatorio.' : 'Doble factor obligatorio para todos.')} className="flex shrink-0 items-center gap-2 text-xs font-semibold text-slate-500 disabled:opacity-50"><span className={`relative h-5 w-9 rounded-full transition ${config.exigir_doble_factor ? 'bg-emerald-500' : 'bg-slate-200'}`}><span className={`absolute top-1 h-3 w-3 rounded-full bg-white shadow transition ${config.exigir_doble_factor ? 'left-5' : 'left-1'}`} /></span>{config.exigir_doble_factor ? 'Sí' : 'No'}</button>
      </div>
    </section>
    <section className="panel p-5 sm:p-6" aria-labelledby="titulo-sesion">
      <h3 id="titulo-sesion" className="font-display text-base font-bold text-ink">Sesión</h3>
      <p className="mt-1 text-xs text-slate-500">La sesión se cierra sola tras estos minutos sin actividad (teclado, clics o acciones; las consultas automáticas no cuentan) y, aunque haya actividad, al cumplir la duración máxima. Un minuto antes aparece el aviso «Seguir conectado». Tras 5 intentos fallidos, el usuario queda bloqueado 15 minutos.</p>
      <div className="mt-4 flex flex-wrap items-end gap-3">
        <label className="text-[11px] font-bold text-slate-500">Minutos de inactividad (5 a 240)<input aria-label="Minutos de inactividad" inputMode="numeric" value={minutos} onChange={(e) => setMinutos(e.target.value)} className="input mt-1 w-32 py-1.5 text-xs" /></label>
        <label className="text-[11px] font-bold text-slate-500">Duración máxima en horas (1 a 72)<input aria-label="Duración máxima en horas" inputMode="numeric" value={horas} onChange={(e) => setHoras(e.target.value)} className="input mt-1 w-32 py-1.5 text-xs" /></label>
        <button type="button" className="btn-soft py-2 text-xs" disabled={ocupado || !minutosValidos || !horasValidas || sesionSinCambios} onClick={() => void guardar({ minutos_inactividad: Number(minutos), horas_maximas: Number(horas) }, `La sesión se cierra tras ${minutos} min sin actividad y dura como máximo ${horas} h.`)}>Guardar</button>
      </div>
    </section>
  </div>
}
