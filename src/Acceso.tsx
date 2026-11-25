import { createContext, useCallback, useContext, useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { KeyRound, Loader2, LogIn, LogOut, ShieldCheck, UserPlus, Zap } from 'lucide-react'
import { accesoApi, ESTADO_SIN_LOGIN, type ConfigAcceso, type EstadoAcceso } from './services/accesoApi'
import { EVENTO_SESION } from './services/sesionFetch'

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
export function ProveedorAcceso({ children }: { children: ReactNode }) {
  const [estado, setEstado] = useState<EstadoAcceso | null>(null)
  const recargar = useCallback(async () => {
    try { setEstado(await accesoApi.estado()) } catch { setEstado((actual) => actual ?? ESTADO_SIN_LOGIN) }
  }, [])
  const salir = useCallback(async () => {
    try { await accesoApi.salir() } finally {
      // Recargar la página borra lo que quedó en memoria de la sesión anterior (correos, extracciones…).
      window.location.assign('/')
    }
  }, [])
  useEffect(() => { void recargar() }, [recargar])
  useEffect(() => {
    const alPerderSesion = () => { void recargar() }
    window.addEventListener(EVENTO_SESION, alPerderSesion)
    return () => window.removeEventListener(EVENTO_SESION, alPerderSesion)
  }, [recargar])

  if (estado === null) return <div className="flex min-h-screen items-center justify-center bg-paper text-sm text-slate-400"><Loader2 size={18} className="mr-2 animate-spin" />Cargando Nexora…</div>
  if (estado.habilitado && !estado.autenticado) return <PantallaLogin onEntrar={setEstado} />
  return <Contexto.Provider value={{ estado, recargar, salir }}>{children}</Contexto.Provider>
}

function Marca() {
  return <div className="flex items-center gap-2.5">
    <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-coral text-white shadow-lg shadow-coral/20"><Zap size={21} fill="currentColor" /></div>
    <div><div className="font-display text-[22px] font-extrabold tracking-tight text-white">nexora</div><div className="text-[9px] uppercase tracking-[0.2em] text-slate-500">transaction intelligence</div></div>
  </div>
}

/** Pantalla de inicio de sesión (mismo diseño de Nexora). El mensaje de error nunca dice si el usuario existe. */
export function PantallaLogin({ onEntrar }: { onEntrar: (estado: EstadoAcceso) => void }) {
  const [usuario, setUsuario] = useState('')
  const [contrasena, setContrasena] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [enviando, setEnviando] = useState(false)
  const entrar = async (evento: FormEvent) => {
    evento.preventDefault()
    if (!usuario.trim() || !contrasena) { setError('Escribe tu usuario y tu contraseña.'); return }
    setEnviando(true)
    setError(null)
    try {
      const estado = await accesoApi.entrar(usuario.trim(), contrasena)
      setContrasena('')
      onEntrar(estado)
    } catch (motivo) {
      setContrasena('')
      setError(mensaje(motivo, 'No se pudo iniciar sesión.'))
    } finally { setEnviando(false) }
  }
  return <div className="flex min-h-screen items-center justify-center bg-paper px-5 py-10 text-ink">
    <div className="grid w-full max-w-[880px] overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_10px_30px_rgba(29,38,53,0.08)] md:grid-cols-[1fr_1.1fr]">
      <div className="hidden flex-col justify-between bg-ink p-8 text-slate-300 md:flex">
        <Marca />
        <div><div className="font-display text-2xl font-extrabold leading-tight tracking-tight text-white">Estados de cuenta y pólizas, del correo a SaveData.</div><p className="mt-3 text-xs leading-5 text-slate-400">Inicia sesión para ver los correos, revisar las extracciones y enviar a SaveData.</p></div>
        <div className="flex items-center gap-2 text-[11px] text-slate-500"><ShieldCheck size={14} className="text-emerald-400" />Sesión protegida: cookie HttpOnly y cierre por inactividad.</div>
      </div>
      <form onSubmit={(evento) => void entrar(evento)} className="p-7 sm:p-10" aria-label="Iniciar sesión">
        <div className="mb-6 md:hidden"><div className="inline-flex rounded-xl bg-ink px-3 py-2"><Marca /></div></div>
        <div className="eyebrow mb-2">Acceso</div>
        <h1 className="font-display text-[28px] font-extrabold tracking-[-0.04em] text-ink">Iniciar sesión</h1>
        <p className="mt-1.5 text-sm text-slate-500">Escribe el usuario y la contraseña que te dio el administrador.</p>
        <div className="mt-7 space-y-4">
          <label className="block"><span className="mb-1.5 block text-[11px] font-bold text-slate-500">Usuario</span><input aria-label="Usuario" autoComplete="username" autoFocus value={usuario} onChange={(e) => setUsuario(e.target.value)} className="input" /></label>
          <label className="block"><span className="mb-1.5 block text-[11px] font-bold text-slate-500">Contraseña</span><input aria-label="Contraseña" type="password" autoComplete="current-password" value={contrasena} onChange={(e) => setContrasena(e.target.value)} className="input" /></label>
        </div>
        {error && <div role="alert" className="mt-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>}
        <button type="submit" disabled={enviando} className="btn-primary mt-6 w-full">{enviando ? <Loader2 size={15} className="animate-spin" /> : <LogIn size={15} />}Entrar</button>
      </form>
    </div>
  </div>
}

/** Pie del menú lateral: quién está en la sesión y "Cerrar sesión" (solo con el login encendido). */
export function UsuarioEnSesion({ onClose }: { onClose?: () => void }) {
  const { estado, salir } = useAcceso()
  if (!estado.habilitado || !estado.usuario) return null
  const { nombre, rol } = estado.usuario
  return <div className="mb-3 flex items-center gap-2 rounded-lg border border-white/10 bg-white/[.04] px-2.5 py-2">
    <Link to="/perfil" onClick={onClose} title="Mi perfil" className="min-w-0 flex-1 rounded-md hover:bg-white/[.05]"><div className="truncate text-xs font-semibold text-white">{nombre}</div><div className="text-[10px] text-slate-500">{rol === 'admin' ? 'Administrador' : 'Operador'} · Mi perfil</div></Link>
    <button type="button" onClick={() => { onClose?.(); void salir() }} className="flex shrink-0 items-center gap-1.5 rounded-md px-2 py-1.5 text-[11px] font-semibold text-slate-300 hover:bg-white/10 hover:text-white"><LogOut size={14} />Cerrar sesión</button>
  </div>
}

const vacio = { usuario: '', nombre: '', contrasena: '', confirmar: '' }

/** Configuración → Acceso: interruptor "Habilitar login", primer administrador y horas de inactividad. */
export function SeccionAcceso({ onNotice, onError }: { onNotice: (texto: string) => void; onError: (texto: string) => void }) {
  const { recargar } = useAcceso()
  const [config, setConfig] = useState<ConfigAcceso | null>(null)
  const [horas, setHoras] = useState('8')
  const [ocupado, setOcupado] = useState(false)
  const [crearAdmin, setCrearAdmin] = useState(false)
  const [confirmarApagar, setConfirmarApagar] = useState(false)
  const [forma, setForma] = useState(vacio)
  const [errorForma, setErrorForma] = useState<string | null>(null)

  const cargar = useCallback(async () => {
    try { const valor = await accesoApi.config(); setConfig(valor); setHoras(String(valor.horas_inactividad)) } catch (error) { onError(mensaje(error, 'No se pudo leer la configuración del acceso.')) }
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
    void guardar({ habilitado: true }, 'Login habilitado: desde ahora Nexora pide usuario y contraseña.')
  }
  const crearYEncender = async (evento: FormEvent) => {
    evento.preventDefault()
    if (forma.contrasena !== forma.confirmar) { setErrorForma('Las contraseñas no coinciden.'); return }
    setOcupado(true)
    setErrorForma(null)
    try {
      await accesoApi.crearUsuario({ usuario: forma.usuario.trim(), nombre: forma.nombre.trim(), rol: 'admin', contrasena: forma.contrasena })
      setForma(vacio)
      setCrearAdmin(false)
      setConfig(await accesoApi.guardarConfig({ habilitado: true }))
      onNotice('Administrador creado y login habilitado. Inicia sesión con ese usuario.')
      await recargar()
    } catch (error) { setErrorForma(mensaje(error, 'No se pudo crear el administrador.')) } finally { setOcupado(false) }
  }
  const horasValidas = /^\d{1,2}$/.test(horas) && Number(horas) >= 1 && Number(horas) <= 72

  if (!config) return <div className="panel flex items-center gap-2 p-5 text-sm text-slate-400"><Loader2 size={16} className="animate-spin" />Consultando el acceso…</div>
  return <div className="space-y-5">
    <section className="panel p-5 sm:p-6" aria-labelledby="titulo-login">
      <div className="mb-5 flex items-start gap-3"><div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-violet-50 text-violet-600"><KeyRound size={19} /></div><div><h3 id="titulo-login" className="font-display text-base font-bold text-ink">Login</h3><p className="mt-1 text-xs text-slate-500">Apagado, Nexora funciona como siempre y todo queda a nombre del usuario «sistema». Encendido, nadie ve ninguna pantalla sin iniciar sesión. El ciclo automático sigue corriendo aunque nadie haya entrado.</p></div></div>
      <div className="flex items-start justify-between gap-4">
        <div><div className="text-xs font-bold text-ink">Habilitar login</div><p className="mt-0.5 text-[11px] leading-4 text-slate-500">{config.habilitado ? `Encendido${config.actualizado_por ? ` por ${config.actualizado_por}` : ''}.` : config.hay_admin ? 'Apagado. Ya hay un administrador: puedes encenderlo.' : 'Apagado. Para encenderlo, primero crea el administrador.'}</p></div>
        <button type="button" role="switch" aria-checked={config.habilitado} aria-label="Habilitar login" onClick={alternar} disabled={ocupado} className="flex shrink-0 items-center gap-2 text-xs font-semibold text-slate-500 disabled:opacity-50"><span className={`relative h-5 w-9 rounded-full transition ${config.habilitado ? 'bg-emerald-500' : 'bg-slate-200'}`}><span className={`absolute top-1 h-3 w-3 rounded-full bg-white shadow transition ${config.habilitado ? 'left-5' : 'left-1'}`} /></span>{config.habilitado ? 'Sí' : 'No'}</button>
      </div>
      {confirmarApagar && <div role="alertdialog" aria-label="Confirmar apagar login" className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900">
        <div className="font-bold">¿Apagar el login?</div><p className="mt-1">Cualquiera que abra Nexora podrá usarlo sin contraseña. Queda registrado en la bitácora con tu usuario.</p>
        <div className="mt-3 flex gap-2"><button type="button" className="btn-primary py-1.5 text-xs" disabled={ocupado} onClick={() => { setConfirmarApagar(false); void guardar({ habilitado: false }, 'Login apagado.') }}>Sí, apagar</button><button type="button" className="btn-soft py-1.5 text-xs" onClick={() => setConfirmarApagar(false)}>Cancelar</button></div>
      </div>}
      {crearAdmin && <form onSubmit={(evento) => void crearYEncender(evento)} aria-label="Crear administrador" className="mt-5 rounded-xl border border-slate-200 bg-slate-50/60 p-4">
        <div className="mb-1 flex items-center gap-2 text-sm font-bold text-ink"><UserPlus size={16} />Primero, el administrador</div>
        <p className="mb-4 text-[11px] text-slate-500">Para no dejar a nadie fuera, el login solo se enciende si existe un administrador. Guarda esta contraseña: la necesitarás para entrar.</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="text-[11px] font-bold text-slate-500">Usuario<input aria-label="Usuario del administrador" autoComplete="username" value={forma.usuario} onChange={(e) => setForma({ ...forma, usuario: e.target.value })} placeholder="admin" className="input mt-1 py-1.5 text-xs" /></label>
          <label className="text-[11px] font-bold text-slate-500">Nombre<input aria-label="Nombre del administrador" value={forma.nombre} onChange={(e) => setForma({ ...forma, nombre: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
          <label className="text-[11px] font-bold text-slate-500">Contraseña (mínimo 8)<input aria-label="Contraseña del administrador" type="password" autoComplete="new-password" value={forma.contrasena} onChange={(e) => setForma({ ...forma, contrasena: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
          <label className="text-[11px] font-bold text-slate-500">Repite la contraseña<input aria-label="Repite la contraseña" type="password" autoComplete="new-password" value={forma.confirmar} onChange={(e) => setForma({ ...forma, confirmar: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
        </div>
        {errorForma && <div role="alert" className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">{errorForma}</div>}
        <div className="mt-4 flex gap-2"><button type="submit" disabled={ocupado || !forma.usuario.trim() || !forma.nombre.trim() || forma.contrasena.length < 8} className="btn-primary py-2 text-xs">Crear administrador y encender</button><button type="button" className="btn-soft py-2 text-xs" onClick={() => { setCrearAdmin(false); setForma(vacio); setErrorForma(null) }}>Cancelar</button></div>
      </form>}
    </section>
    <section className="panel p-5 sm:p-6" aria-labelledby="titulo-sesion">
      <h3 id="titulo-sesion" className="font-display text-base font-bold text-ink">Sesión</h3>
      <p className="mt-1 text-xs text-slate-500">La sesión se cierra sola tras estas horas sin usar Nexora. Tras 5 intentos fallidos, el usuario queda bloqueado 15 minutos.</p>
      <div className="mt-4 flex flex-wrap items-end gap-3">
        <label className="text-[11px] font-bold text-slate-500">Horas de inactividad (1 a 72)<input aria-label="Horas de inactividad" inputMode="numeric" value={horas} onChange={(e) => setHoras(e.target.value)} className="input mt-1 w-32 py-1.5 text-xs" /></label>
        <button type="button" className="btn-soft py-2 text-xs" disabled={ocupado || !horasValidas || Number(horas) === config.horas_inactividad} onClick={() => void guardar({ horas_inactividad: Number(horas) }, `La sesión vence tras ${horas} h sin actividad.`)}>Guardar</button>
      </div>
    </section>
  </div>
}
