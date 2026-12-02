import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { ArrowLeft, ChevronLeft, ChevronRight, Loader2, Mail, Pencil, RefreshCw, Search, ShieldOff, Trash2, UserCheck, UserPlus, UserX, Users, X } from 'lucide-react'
import { accesoApi, correoValido, etiquetaRol, MAX_CORREO, normalizarCorreo, type CuentaCorreo, type OpcionUsuario, type PaginaUsuarios, type Rol, type UsuarioAcceso } from './services/accesoApi'
import { useLocation, useNavigate } from 'react-router-dom'
import { SeccionDobleFactor, useAcceso } from './Acceso'
import { CATALOGO_PESTANAS, PESTANAS_ASIGNABLES, PESTANAS_PREDETERMINADAS, type Pestana } from './compartido/pestanas'
import { NOMBRE_PRODUCTO } from './compartido/marca'

const mensaje = (error: unknown, otro: string) => (error instanceof Error ? error.message : otro)
const MIN_CONTRASENA = 8

type Aviso = { ok: boolean; texto: string } | null

function Avisos({ error, aviso }: { error: string | null; aviso: Aviso }) {
  return <>
    {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>}
    {aviso && <div role={aviso.ok ? 'status' : 'alert'} className={`rounded-xl border px-4 py-3 text-sm ${aviso.ok ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : 'border-red-200 bg-red-50 text-red-700'}`}>{aviso.texto}</div>}
  </>
}

function Encabezado({ titulo, descripcion, children }: { titulo: string; descripcion: string; children?: ReactNode }) {
  return <section className="panel p-5 sm:p-6"><div className="flex flex-wrap items-start justify-between gap-3"><div><div className="eyebrow mb-2">Sistema</div><h1 className="font-display text-2xl font-extrabold tracking-tight text-ink">{titulo}</h1><p className="mt-1.5 max-w-2xl text-sm text-slate-500">{descripcion}</p></div>{children}</div></section>
}

const GRUPOS = ['Operación', 'Configuración', 'Sistema'] as const

/** Casillas de pestañas de un operador, por grupo. Usuarios y Configuración > Acceso son solo de administradores. */
export function SelectorPestanas({ usuario, seleccion, onCambiar, deshabilitado = false }: { usuario: string; seleccion: string[]; onCambiar: (seleccion: string[]) => void; deshabilitado?: boolean }) {
  const alternar = (pestana: Pestana) => onCambiar(seleccion.includes(pestana.id) ? seleccion.filter((id) => id !== pestana.id) : [...seleccion, pestana.id])
  return <div className="grid gap-4 sm:grid-cols-3">{GRUPOS.map((grupo) => <fieldset key={grupo} aria-label={`${grupo} (${usuario})`}>
    <legend className="mb-1.5 text-[10px] font-bold uppercase tracking-[0.14em] text-slate-400">{grupo}</legend>
    {CATALOGO_PESTANAS.filter((pestana) => pestana.grupo === grupo).map((pestana) => pestana.solo_admin
      ? <div key={pestana.id} className="flex items-center gap-2 py-0.5 text-xs text-slate-400" title="Solo administradores"><input type="checkbox" disabled checked={false} aria-label={`${pestana.etiqueta} (solo administradores)`} />{pestana.etiqueta} <span className="text-[10px]">(solo administradores)</span></div>
      : <label key={pestana.id} className="flex items-center gap-2 py-0.5 text-xs text-slate-700"><input type="checkbox" aria-label={pestana.etiqueta} checked={seleccion.includes(pestana.id)} disabled={deshabilitado} onChange={() => alternar(pestana)} />{pestana.etiqueta}</label>)}
  </fieldset>)}</div>
}

// --- Modal «Agregar usuario» / «Editar usuario» ---------------------------------------------------------

type Formulario = { correo: string; nombre: string; rol: Rol; contrasena: string; activo: boolean; pestanas: string[] }
type Errores = Partial<Record<'correo' | 'nombre' | 'contrasena', string>>

/** Validación en pantalla (el backend vuelve a validar todo). Al editar, la contraseña es opcional. */
export function validarFormulario(forma: Formulario, editando: boolean): Errores {
  const errores: Errores = {}
  if (!forma.correo.trim()) errores.correo = 'El correo es obligatorio.'
  else if (normalizarCorreo(forma.correo).length > MAX_CORREO) errores.correo = `El correo no puede pasar de ${MAX_CORREO} caracteres.`
  else if (!correoValido(forma.correo)) errores.correo = 'Escribe un correo válido (nombre@empresa.com).'
  if (!forma.nombre.trim()) errores.nombre = 'El nombre es obligatorio.'
  if (!editando && !forma.contrasena) errores.contrasena = 'La contraseña es obligatoria.'
  else if (forma.contrasena && forma.contrasena.length < MIN_CONTRASENA) errores.contrasena = `La contraseña debe tener al menos ${MIN_CONTRASENA} caracteres.`
  return errores
}

const ordenPestanas = (seleccion: string[]) => PESTANAS_ASIGNABLES.map((pestana) => pestana.id).filter((id) => seleccion.includes(id))

function Campo({ etiqueta, error, id, children, ayuda }: { etiqueta: string; error?: string; id: string; children: ReactNode; ayuda?: string }) {
  return <div>
    <label htmlFor={id} className="mb-1 block text-[11px] font-bold text-slate-500">{etiqueta}</label>
    {children}
    {error ? <p id={`${id}-error`} className="mt-1 text-[11px] font-semibold text-red-600">{error}</p> : ayuda ? <p className="mt-1 text-[11px] text-slate-400">{ayuda}</p> : null}
  </div>
}

function ModalUsuario({ usuario, puedeAdministrarAdmins, onCerrar, onGuardado }: {
  usuario: UsuarioAcceso | null
  puedeAdministrarAdmins: boolean
  onCerrar: () => void
  onGuardado: (texto: string) => void
}) {
  const editando = usuario !== null
  const esSuperadmin = Boolean(usuario?.superadmin)
  const [forma, setForma] = useState<Formulario>(() => usuario
    ? { correo: usuario.correo ?? '', nombre: usuario.nombre, rol: usuario.rol, contrasena: '', activo: usuario.activo !== false, pestanas: usuario.rol === 'operador' ? (usuario.pestanas ?? []) : [...PESTANAS_PREDETERMINADAS] }
    : { correo: '', nombre: '', rol: 'operador', contrasena: '', activo: true, pestanas: [...PESTANAS_PREDETERMINADAS] })
  const [intentado, setIntentado] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [guardando, setGuardando] = useState(false)
  const primerCampo = useRef<HTMLInputElement>(null)
  useEffect(() => { primerCampo.current?.focus() }, [])
  useEffect(() => {
    const alPresionar = (evento: KeyboardEvent) => { if (evento.key === 'Escape' && !guardando) onCerrar() }
    window.addEventListener('keydown', alPresionar)
    return () => window.removeEventListener('keydown', alPresionar)
  }, [guardando, onCerrar])

  const errores = validarFormulario(forma, editando)
  const visibles: Errores = intentado ? errores : {}
  const cambiar = (cambios: Partial<Formulario>) => { setForma({ ...forma, ...cambios }); setError(null) }

  const guardar = async (evento: FormEvent) => {
    evento.preventDefault()
    setIntentado(true)
    if (Object.keys(errores).length) return
    setGuardando(true)
    setError(null)
    const correo = normalizarCorreo(forma.correo)
    const nombre = forma.nombre.trim()
    const pestanas = forma.rol === 'operador' ? ordenPestanas(forma.pestanas) : undefined
    try {
      if (usuario) {
        await accesoApi.editarUsuario(String(usuario.id), {
          correo, nombre, ...(esSuperadmin ? {} : { rol: forma.rol, activo: forma.activo }),
          ...(forma.contrasena ? { contrasena: forma.contrasena } : {}), ...(pestanas ? { pestanas } : {}),
        })
        onGuardado('Usuario actualizado.')
      } else {
        await accesoApi.crearUsuario({ correo, nombre, rol: forma.rol, contrasena: forma.contrasena, activo: forma.activo, ...(pestanas ? { pestanas } : {}) })
        onGuardado('Usuario creado.')
      }
    } catch (motivo) {
      // Flujo alterno: no se pudo guardar (p. ej. correo repetido). El modal sigue abierto con lo capturado.
      setError(mensaje(motivo, editando ? 'No se pudo actualizar el usuario.' : 'No se pudo agregar el usuario.'))
      setForma((actual) => ({ ...actual, contrasena: '' }))
    } finally { setGuardando(false) }
  }

  const quitarDobleFactor = async () => {
    if (!usuario) return
    setGuardando(true)
    setError(null)
    try { await accesoApi.quitarDobleFactorDe(String(usuario.id)); onGuardado('Doble factor quitado: se cerraron sus sesiones.') }
    catch (motivo) { setError(mensaje(motivo, 'No se pudo quitar el doble factor.')) } finally { setGuardando(false) }
  }

  const describir = (campo: keyof Errores) => (visibles[campo] ? `campo-${campo}-error` : undefined)
  const titulo = editando ? 'Editar usuario' : 'Agregar usuario'
  return <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/60 p-4" onMouseDown={() => { if (!guardando) onCerrar() }}>
    <div role="dialog" aria-modal="true" aria-labelledby="titulo-modal-usuario" data-testid="modal-usuario" className="max-h-[94vh] w-full max-w-3xl overflow-y-auto rounded-2xl bg-white p-5 shadow-2xl sm:p-8" onMouseDown={(evento) => evento.stopPropagation()}>
      <div className="mb-4 flex items-start justify-between gap-3">
        <div><div className="eyebrow mb-1">Usuarios</div><h2 id="titulo-modal-usuario" className="font-display text-xl font-extrabold tracking-tight text-ink">{titulo}</h2>
          {esSuperadmin && <p role="note" className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] font-semibold text-amber-900">El SuperAdmin no se puede dar de baja, eliminar ni cambiar de rol</p>}</div>
        <button type="button" aria-label="Cerrar" className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-ink" disabled={guardando} onClick={onCerrar}><X size={18} /></button>
      </div>
      <form onSubmit={(evento) => void guardar(evento)} noValidate aria-label={titulo} className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
        <Campo etiqueta="Correo (para iniciar sesión)" id="campo-correo" error={visibles.correo}>
          <input ref={primerCampo} id="campo-correo" type="email" autoComplete="off" spellCheck={false} maxLength={254} value={forma.correo} aria-invalid={Boolean(visibles.correo)} aria-describedby={describir('correo')}
            onChange={(e) => cambiar({ correo: e.target.value })} placeholder="nombre@empresa.com" className="input py-2 text-sm" />
        </Campo>
        <Campo etiqueta="Nombre" id="campo-nombre" error={visibles.nombre}>
          <input id="campo-nombre" value={forma.nombre} maxLength={150} aria-invalid={Boolean(visibles.nombre)} aria-describedby={describir('nombre')} onChange={(e) => cambiar({ nombre: e.target.value })} className="input py-2 text-sm" />
        </Campo>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Campo etiqueta="Rol" id="campo-rol" ayuda={!puedeAdministrarAdmins ? 'Solo el SuperAdmin crea administradores.' : undefined}>
            <select id="campo-rol" value={forma.rol} disabled={esSuperadmin || (!puedeAdministrarAdmins && forma.rol !== 'admin')} onChange={(e) => cambiar({ rol: e.target.value as Rol })} className="input py-2 text-sm">
              <option value="operador">Operador</option>
              <option value="admin" disabled={!puedeAdministrarAdmins}>Administrador</option>
            </select>
          </Campo>
          <Campo etiqueta="Estatus" id="campo-estatus" ayuda={forma.activo ? undefined : 'Inactivo: no puede iniciar sesión.'}>
            <select id="campo-estatus" value={forma.activo ? 'activo' : 'inactivo'} disabled={esSuperadmin} onChange={(e) => cambiar({ activo: e.target.value === 'activo' })} className="input py-2 text-sm">
              <option value="activo">Activo</option>
              <option value="inactivo">Inactivo</option>
            </select>
          </Campo>
        </div>
        <Campo etiqueta={editando ? 'Contraseña nueva (opcional)' : 'Contraseña'} id="campo-contrasena" error={visibles.contrasena}
          ayuda={editando ? 'Déjala vacía para no cambiarla. Si la cambias, se cierran sus sesiones.' : `Mínimo ${MIN_CONTRASENA} caracteres.`}>
          <input id="campo-contrasena" type="password" autoComplete="new-password" value={forma.contrasena} maxLength={128} aria-invalid={Boolean(visibles.contrasena)} aria-describedby={describir('contrasena')}
            onChange={(e) => cambiar({ contrasena: e.target.value })} className="input py-2 text-sm" />
        </Campo>
        {forma.rol === 'operador'
          ? <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4" role="group" aria-label="Pestañas que ve">
            <div className="mb-2 text-[11px] font-bold text-slate-500">Pestañas que ve</div>
            <SelectorPestanas usuario={forma.correo || 'nuevo'} seleccion={forma.pestanas} deshabilitado={guardando} onCambiar={(pestanas) => cambiar({ pestanas })} />
          </div>
          : <p className="text-[11px] text-slate-500">Un administrador ve todas las pestañas.</p>}
        {usuario?.doble_factor && <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 px-3.5 py-2.5">
          <span className="text-[11px] text-slate-600">Tiene doble factor. Si perdió su teléfono, quítalo: se cierran sus sesiones.</span>
          <button type="button" className="btn-soft py-1.5 text-xs" disabled={guardando} onClick={() => void quitarDobleFactor()}><ShieldOff size={13} />Quitar doble factor</button>
        </div>}
        {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-700">{error}</div>}
        <div className="flex flex-wrap justify-end gap-2 pt-1">
          <button type="button" className="btn-soft py-2 text-xs" disabled={guardando} onClick={onCerrar}>Cancelar</button>
          <button type="submit" className="btn-primary py-2 text-xs" disabled={guardando}>{guardando ? <Loader2 size={14} className="animate-spin" /> : editando ? <Pencil size={14} /> : <UserPlus size={14} />}{editando ? 'Guardar cambios' : 'Agregar usuario'}</button>
        </div>
      </form>
    </div>
  </div>
}

type Confirmacion = { usuario: UsuarioAcceso; accion: 'desactivar' | 'activar' | 'eliminar' }
const PREGUNTAS: Record<Confirmacion['accion'], string> = {
  desactivar: '¿Deseas desactivar el usuario?',
  activar: '¿Deseas activar el usuario?',
  eliminar: '¿Deseas eliminar el usuario?',
}
const DETALLES: Record<Confirmacion['accion'], string> = {
  desactivar: 'No podrá iniciar sesión y se cerrarán sus sesiones abiertas. Después lo puedes activar o eliminar.',
  activar: 'Podrá volver a iniciar sesión.',
  eliminar: 'Desaparecerá del tablero y no podrá iniciar sesión. La bitácora conserva lo que hizo y su correo quedará libre.',
}
const EXITOS: Record<Confirmacion['accion'], string> = { desactivar: 'Usuario desactivado.', activar: 'Usuario activado.', eliminar: 'Usuario eliminado.' }

/** Confirmación Sí / No de Nexora (no la del navegador). «No» tiene el foco: Enter no confirma por accidente. */
export function ConfirmarSiNo({ pregunta, detalle, ocupado, onSi, onNo }: { pregunta: string; detalle: ReactNode; ocupado: boolean; onSi: () => void; onNo: () => void }) {
  const no = useRef<HTMLButtonElement>(null)
  useEffect(() => { no.current?.focus() }, [])
  useEffect(() => {
    const alPresionar = (evento: KeyboardEvent) => { if (evento.key === 'Escape' && !ocupado) onNo() }
    window.addEventListener('keydown', alPresionar)
    return () => window.removeEventListener('keydown', alPresionar)
  }, [ocupado, onNo])
  return <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/60 p-4">
    <div role="alertdialog" aria-modal="true" aria-labelledby="titulo-confirmar" aria-describedby="texto-confirmar" className="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl">
      <h2 id="titulo-confirmar" className="font-display text-lg font-extrabold text-ink">{pregunta}</h2>
      <div id="texto-confirmar" className="mt-2 text-sm text-slate-600">{detalle}</div>
      <div className="mt-5 flex justify-end gap-2">
        <button ref={no} type="button" className="btn-soft min-w-[72px] justify-center py-2 text-xs" disabled={ocupado} onClick={onNo}>No</button>
        <button type="button" className="btn-primary min-w-[72px] justify-center py-2 text-xs" disabled={ocupado} onClick={onSi}>{ocupado && <Loader2 size={14} className="animate-spin" />}Sí</button>
      </div>
    </div>
  </div>
}

function Paginador({ pagina, porPagina, total, ocupado, onIr }: { pagina: number; porPagina: number; total: number; ocupado: boolean; onIr: (pagina: number) => void }) {
  const paginas = Math.max(1, Math.ceil(total / porPagina))
  const desde = total === 0 ? 0 : (pagina - 1) * porPagina + 1
  const hasta = Math.min(total, pagina * porPagina)
  return <nav aria-label="Paginación de usuarios" className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 px-5 py-3 text-xs text-slate-500">
    <span>Mostrando {desde}–{hasta} de {total}</span>
    <div className="flex items-center gap-2">
      <button type="button" className="btn-soft py-1.5 text-xs" disabled={ocupado || pagina <= 1} onClick={() => onIr(pagina - 1)}><ChevronLeft size={14} />Anterior</button>
      <span aria-current="page" className="font-semibold text-ink">Página {pagina} de {paginas}</span>
      <button type="button" className="btn-soft py-1.5 text-xs" disabled={ocupado || pagina >= paginas} onClick={() => onIr(pagina + 1)}>Siguiente<ChevronRight size={14} /></button>
    </div>
  </nav>
}

// --- Tablero de usuarios --------------------------------------------------------------------------------

const POR_PAGINA = 10

/** Usuarios (administradores): tablero paginado en el backend, con búsqueda; el mismo modal agrega y edita.
 *  Acciones según el estatus: activo → Editar y Desactivar; inactivo → Activar y Eliminar; SuperAdmin → solo Editar. */
export function UsuariosPage() {
  const { estado } = useAcceso()
  const yo = estado.usuario
  const soySuperadmin = Boolean(yo?.superadmin || yo?.sistema)
  const [pagina, setPagina] = useState<PaginaUsuarios | null>(null)
  const [numero, setNumero] = useState(1)
  const [busqueda, setBusqueda] = useState('')
  const [buscar, setBuscar] = useState('')
  const [cuentas, setCuentas] = useState<CuentaCorreo[]>([])
  const [opciones, setOpciones] = useState<OpcionUsuario[]>([])
  const [error, setError] = useState<string | null>(null)
  const [aviso, setAviso] = useState<Aviso>(null)
  const [modal, setModal] = useState<{ usuario: UsuarioAcceso | null } | null>(null)
  const [confirmacion, setConfirmacion] = useState<Confirmacion | null>(null)
  const [ocupado, setOcupado] = useState<string | null>(null)
  const [version, setVersion] = useState(0)
  const recargar = useCallback(() => setVersion((valor) => valor + 1), [])

  // La búsqueda va al backend (LIKE en correo y nombre) un momento después de dejar de escribir, desde la página 1.
  useEffect(() => {
    const espera = window.setTimeout(() => { setBuscar(busqueda.trim()); setNumero(1) }, 300)
    return () => window.clearTimeout(espera)
  }, [busqueda])

  useEffect(() => {
    let vigente = true
    setError(null)
    accesoApi.usuarios({ pagina: numero, por_pagina: POR_PAGINA, buscar })
      .then((respuesta) => {
        if (!vigente) return
        // Si la página se quedó vacía (p. ej. se eliminó el último de la última página), se regresa una.
        if (respuesta.usuarios.length === 0 && respuesta.total > 0 && numero > 1) { setNumero(Math.max(1, Math.ceil(respuesta.total / POR_PAGINA))); return }
        setPagina(respuesta)
      })
      .catch((motivo: unknown) => { if (vigente) setError(mensaje(motivo, 'No se pudieron cargar los usuarios.')) })
    return () => { vigente = false }
  }, [numero, buscar, version])

  useEffect(() => {
    accesoApi.cuentas().then((respuesta) => { setCuentas(respuesta.cuentas); setOpciones(respuesta.usuarios ?? []) })
      .catch((motivo: unknown) => setError(mensaje(motivo, 'No se pudieron cargar las cuentas de correo.')))
  }, [version])

  /** Cada acción termina con una alerta de éxito o de falla y se vuelve a pedir la página actual. */
  const accion = async (nombre: string, trabajo: () => Promise<string>) => {
    setOcupado(nombre)
    setAviso(null)
    try { setAviso({ ok: true, texto: await trabajo() }); recargar() } catch (motivo) { setAviso({ ok: false, texto: mensaje(motivo, 'No se pudo completar la acción.') }) } finally { setOcupado(null) }
  }

  /** Por qué el usuario en sesión no puede tocar a ``usuario`` (null: sí puede). */
  const bloqueo = (usuario: UsuarioAcceso, que: 'editar' | 'estatus' | 'eliminar'): string | null => {
    if (usuario.rol === 'admin' && !soySuperadmin) return 'Solo el SuperAdmin edita, desactiva o elimina administradores.'
    if (que !== 'editar' && yo?.id != null && String(yo.id) === String(usuario.id)) return 'No puedes desactivarte ni eliminarte a ti mismo.'
    return null
  }

  const confirmar = () => {
    if (!confirmacion) return
    const { usuario, accion: que } = confirmacion
    void accion(`${que}-${usuario.id}`, async () => {
      try {
        if (que === 'eliminar') await accesoApi.eliminarUsuario(String(usuario.id))
        else await accesoApi.editarUsuario(String(usuario.id), { activo: que === 'activar' })
      } finally { setConfirmacion(null) }
      return EXITOS[que]
    })
  }

  const lista = pagina?.usuarios ?? null
  const sinCorreo = (lista ?? []).filter((usuario) => !usuario.correo).length
  const boton = (usuario: UsuarioAcceso, que: Confirmacion['accion'], etiqueta: string, icono: ReactNode, clase = '') => {
    const motivo = bloqueo(usuario, que === 'eliminar' ? 'eliminar' : 'estatus')
    return <button type="button" className={`btn-soft py-1.5 text-xs ${clase}`} disabled={ocupado !== null || motivo !== null} title={motivo ?? undefined} aria-label={`${etiqueta} a ${usuario.nombre}`}
      onClick={() => { setAviso(null); setConfirmacion({ usuario, accion: que }) }}>{icono}{etiqueta}</button>
  }

  return <div className="space-y-5">
    <Encabezado titulo="Usuarios" descripcion={`Quién puede entrar a ${NOMBRE_PRODUCTO} (con su correo), con qué rol y si está vigente. El SuperAdmin es el primer administrador: solo él crea, edita o elimina administradores.`}>
      <div className="flex shrink-0 flex-wrap gap-2">
        <button type="button" onClick={recargar} className="btn-soft"><RefreshCw size={15} />Actualizar</button>
        <button type="button" onClick={() => { setAviso(null); setModal({ usuario: null }) }} className="btn-primary"><UserPlus size={15} />Agregar usuario</button>
      </div>
    </Encabezado>
    {!estado.habilitado && <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">El login está apagado: los usuarios se pueden preparar aquí, pero {NOMBRE_PRODUCTO} no los pide hasta que se encienda con scripts/acceso_emergencia.py encender.</div>}
    {sinCorreo > 0 && <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">{sinCorreo === 1 ? 'Un usuario de esta página no tiene' : `${sinCorreo} usuarios de esta página no tienen`} correo: mientras tanto entra{sinCorreo === 1 ? '' : 'n'} con su usuario de antes. Captúralo con «Editar».</div>}
    <Avisos error={error} aviso={aviso} />

    <section className="panel overflow-hidden" aria-label="Tablero de usuarios">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
        <div className="flex items-center gap-2 text-sm font-bold text-ink"><Users size={16} />Usuarios{pagina ? <span className="text-xs font-semibold text-slate-400">({pagina.total})</span> : null}</div>
        <label className="relative w-full sm:w-72"><span className="sr-only">Buscar por nombre o correo</span><Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
          <input type="search" aria-label="Buscar por nombre o correo" placeholder="Buscar por nombre o correo" maxLength={150} value={busqueda} onChange={(e) => setBusqueda(e.target.value)} className="input py-1.5 pl-8 text-xs" /></label>
      </div>
      {lista === null ? <div className="flex items-center gap-2 p-5 text-sm text-slate-400"><Loader2 size={16} className="animate-spin" />Cargando…</div>
        : lista.length === 0 ? <div className="p-5 text-sm text-slate-500">{buscar ? 'Ningún usuario coincide con la búsqueda.' : 'Todavía no hay usuarios.'}</div>
        : <div className="overflow-x-auto"><table className="w-full min-w-[720px] text-left text-sm">
          <thead><tr className="border-b border-slate-100 text-[10px] font-bold uppercase tracking-[0.12em] text-slate-400">
            <th scope="col" className="px-5 py-2.5">Correo</th><th scope="col" className="px-3 py-2.5">Nombre</th><th scope="col" className="px-3 py-2.5">Rol</th><th scope="col" className="px-3 py-2.5">Estatus</th><th scope="col" className="px-5 py-2.5 text-right">Acciones</th>
          </tr></thead>
          <tbody className="divide-y divide-slate-100">{lista.map((usuario) => {
            const id = String(usuario.id)
            const activo = usuario.activo !== false
            const noEditar = bloqueo(usuario, 'editar')
            return <tr key={id} aria-label={`Usuario ${usuario.correo ?? usuario.usuario}`} className="align-middle">
              <td className="px-5 py-3">{usuario.correo ? <span className="font-medium text-ink">{usuario.correo}</span> : <span className="rounded-full bg-amber-50 px-2 py-0.5 text-[10px] font-bold text-amber-800" title={`Entra con su usuario de antes: ${usuario.usuario}`}>Falta correo</span>}</td>
              <td className="px-3 py-3"><div className="font-semibold text-ink">{usuario.nombre}</div>
                <div className="mt-0.5 flex flex-wrap gap-1">
                  {usuario.bloqueado_hasta && <span className="rounded-full bg-red-50 px-2 py-0.5 text-[10px] font-bold text-red-700">Bloqueado</span>}
                  {usuario.doble_factor && <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-bold text-emerald-700">Doble factor</span>}
                </div></td>
              <td className="px-3 py-3 text-slate-700">{etiquetaRol(usuario)}</td>
              <td className="px-3 py-3"><span className={`rounded-full px-2 py-0.5 text-[11px] font-bold ${activo ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'}`}>{activo ? 'Activo' : 'Inactivo'}</span></td>
              <td className="px-5 py-3"><div className="flex flex-wrap justify-end gap-1.5">
                {/* SuperAdmin: solo Editar. Activo: Editar y Desactivar. Inactivo: Activar y Eliminar. */}
                {(usuario.superadmin || activo) && <button type="button" className="btn-soft py-1.5 text-xs" disabled={ocupado !== null || noEditar !== null} title={noEditar ?? undefined} aria-label={`Editar ${usuario.nombre}`} onClick={() => { setAviso(null); setModal({ usuario }) }}><Pencil size={13} />Editar</button>}
                {!usuario.superadmin && activo && boton(usuario, 'desactivar', 'Desactivar', <UserX size={13} />)}
                {!usuario.superadmin && !activo && boton(usuario, 'activar', 'Activar', <UserCheck size={13} />)}
                {!usuario.superadmin && !activo && boton(usuario, 'eliminar', 'Eliminar', <Trash2 size={13} />, 'text-red-700')}
              </div></td>
            </tr>
          })}</tbody>
        </table></div>}
      {pagina && pagina.total > 0 && <Paginador pagina={pagina.pagina} porPagina={pagina.por_pagina} total={pagina.total} ocupado={ocupado !== null} onIr={setNumero} />}
    </section>

    <section className="panel overflow-hidden" aria-label="Cuentas de correo por usuario">
      <div className="border-b border-slate-100 px-5 py-4"><div className="flex items-center gap-2 text-sm font-bold text-ink"><Mail size={16} />Cuentas de correo</div><p className="mt-1 text-[11px] text-slate-500">Cada cuenta pertenece a un usuario: el operador solo ve sus cuentas y sus documentos. Sin asignar, solo la ven los administradores.</p></div>
      {cuentas.length === 0 ? <div className="p-5 text-sm text-slate-500">No hay una cuenta de correo configurada (Correos → Correo).</div>
        : <ul className="divide-y divide-slate-100">{cuentas.map((cuenta) => <li key={cuenta.correo} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
          <div><div className="text-sm font-semibold text-ink">{cuenta.correo}</div><div className="text-[11px] uppercase tracking-wider text-slate-400">{cuenta.proveedor === 'historico' ? 'Histórica (cuenta anterior)' : 'IMAP'}</div></div>
          <select aria-label={`Usuario de ${cuenta.correo}`} value={cuenta.usuario_id ?? ''} disabled={ocupado !== null} onChange={(e) => { const destino = e.target.value || null; void accion(`cuenta-${cuenta.correo}`, async () => { await accesoApi.asignarCuenta(cuenta.correo, destino); return destino ? `${cuenta.correo} asignada.` : `${cuenta.correo} quedó sin asignar.` }) }} className="input w-auto min-w-[220px] py-1.5 text-xs">
            <option value="">Sin asignar (solo administradores)</option>
            {opciones.map((opcion) => <option key={opcion.id} value={opcion.id}>{opcion.nombre} ({opcion.correo ?? opcion.usuario})</option>)}
          </select>
        </li>)}</ul>}
    </section>

    {modal && <ModalUsuario usuario={modal.usuario} puedeAdministrarAdmins={soySuperadmin} onCerrar={() => setModal(null)}
      onGuardado={(texto) => { setModal(null); setAviso({ ok: true, texto }); recargar() }} />}
    {confirmacion && <ConfirmarSiNo pregunta={PREGUNTAS[confirmacion.accion]} ocupado={ocupado !== null} onSi={confirmar} onNo={() => setConfirmacion(null)}
      detalle={<><span className="font-semibold text-ink">{confirmacion.usuario.nombre}</span>{confirmacion.usuario.correo ? ` (${confirmacion.usuario.correo})` : ''}. {DETALLES[confirmacion.accion]}</>} />}
  </div>
}

/** Mi perfil: nombre, correo (con él se inicia sesión) y contraseña (pide la actual). */
/** «← Volver»: a la pantalla anterior; si se entró directo (sin historial en la app), a Correos. */
function BotonVolver() {
  const navigate = useNavigate()
  const { key } = useLocation()
  return <button type="button" onClick={() => (key === 'default' ? navigate('/emails') : navigate(-1))} className="-ml-1 flex items-center gap-1 rounded-md px-1 py-0.5 text-sm font-semibold text-slate-500 hover:text-ink"><ArrowLeft size={16} />Volver</button>
}

export function PerfilPage({ extra }: { extra?: ReactNode }) {
  const { recargar } = useAcceso()
  const [usuario, setUsuario] = useState<UsuarioAcceso | null>(null)
  const [datos, setDatos] = useState({ nombre: '', correo: '' })
  const [claves, setClaves] = useState({ actual: '', nueva: '', confirmar: '' })
  const [error, setError] = useState<string | null>(null)
  const [aviso, setAviso] = useState<Aviso>(null)
  const [ocupado, setOcupado] = useState(false)

  useEffect(() => {
    accesoApi.perfil().then(({ usuario: valor }) => { setUsuario(valor); setDatos({ nombre: valor.nombre, correo: valor.correo ?? '' }) })
      .catch((motivo: unknown) => setError(mensaje(motivo, 'No se pudo cargar tu perfil.')))
  }, [])

  const trabajar = async (trabajo: () => Promise<string>) => {
    setOcupado(true)
    setAviso(null)
    try { setAviso({ ok: true, texto: await trabajo() }) } catch (motivo) { setAviso({ ok: false, texto: mensaje(motivo, 'No se pudo guardar.') }) } finally { setOcupado(false) }
  }
  const guardarDatos = (evento: FormEvent) => {
    evento.preventDefault()
    if (!correoValido(datos.correo)) { setAviso({ ok: false, texto: 'Escribe un correo válido: con él inicias sesión.' }); return }
    void trabajar(async () => { const { usuario: valor } = await accesoApi.editarPerfil(datos.nombre.trim(), normalizarCorreo(datos.correo)); setUsuario(valor); await recargar(); return 'Tus datos quedaron guardados.' })
  }
  const cambiarClave = (evento: FormEvent) => {
    evento.preventDefault()
    if (claves.nueva !== claves.confirmar) { setAviso({ ok: false, texto: 'La contraseña nueva y su confirmación no coinciden.' }); return }
    void trabajar(async () => {
      try { await accesoApi.cambiarContrasena(claves.actual, claves.nueva) } finally { setClaves({ actual: '', nueva: '', confirmar: '' }) }
      return 'Contraseña cambiada. Se cerraron tus otras sesiones abiertas.'
    })
  }

  return <div className="space-y-5">
    <BotonVolver />
    <Encabezado titulo="Mi perfil" descripcion={usuario ? `${usuario.correo ?? usuario.usuario} · ${etiquetaRol(usuario)}` : 'Tus datos y tu contraseña.'} />
    {error ? <Avisos error={error} aviso={null} /> : <Avisos error={null} aviso={aviso} />}
    {usuario && !usuario.correo && <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">Aún no tienes correo: escríbelo abajo. Desde ese momento iniciarás sesión con él.</div>}
    <form onSubmit={guardarDatos} className="panel p-5" aria-label="Mis datos">
      <div className="mb-3 text-sm font-bold text-ink">Mis datos</div>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="text-[11px] font-bold text-slate-500">Nombre<input aria-label="Mi nombre" value={datos.nombre} onChange={(e) => setDatos({ ...datos, nombre: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
        <label className="text-[11px] font-bold text-slate-500">Correo (para iniciar sesión)<input aria-label="Mi correo" type="email" value={datos.correo} onChange={(e) => setDatos({ ...datos, correo: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
      </div>
      <button type="submit" className="btn-primary mt-4 py-2 text-xs" disabled={ocupado || !usuario || !datos.nombre.trim() || !datos.correo.trim()}>Guardar mis datos</button>
    </form>
    <form onSubmit={cambiarClave} className="panel p-5" aria-label="Cambiar contraseña">
      <div className="mb-3 text-sm font-bold text-ink">Cambiar contraseña</div>
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="text-[11px] font-bold text-slate-500">Contraseña actual<input aria-label="Contraseña actual" type="password" autoComplete="current-password" value={claves.actual} onChange={(e) => setClaves({ ...claves, actual: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
        <label className="text-[11px] font-bold text-slate-500">Nueva (mínimo 8)<input aria-label="Contraseña nueva" type="password" autoComplete="new-password" value={claves.nueva} onChange={(e) => setClaves({ ...claves, nueva: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
        <label className="text-[11px] font-bold text-slate-500">Repite la nueva<input aria-label="Repite la contraseña nueva" type="password" autoComplete="new-password" value={claves.confirmar} onChange={(e) => setClaves({ ...claves, confirmar: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
      </div>
      <button type="submit" className="btn-primary mt-4 py-2 text-xs" disabled={ocupado || !claves.actual || claves.nueva.length < 8}>Cambiar contraseña</button>
    </form>
    <SeccionDobleFactor />
    {extra}
  </div>
}
