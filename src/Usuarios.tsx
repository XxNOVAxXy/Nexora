import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Loader2, Mail, Pencil, RefreshCw, Search, Trash2, UserCheck, UserPlus, UserX, Users, X } from 'lucide-react'
import { accesoApi, correoValido, etiquetaRol, MAX_CORREO, normalizarCorreo, type CuentaCorreo, type Rol, type UsuarioAcceso } from './services/accesoApi'
import { SeccionDobleFactor, useAcceso } from './Acceso'
import { CATALOGO_PESTANAS, PESTANAS_ASIGNABLES, PESTANAS_PREDETERMINADAS, type Pestana } from './compartido/pestanas'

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

  const describir = (campo: keyof Errores) => (visibles[campo] ? `campo-${campo}-error` : undefined)
  const titulo = editando ? 'Editar usuario' : 'Agregar usuario'
  return <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/60 p-4" onMouseDown={() => { if (!guardando) onCerrar() }}>
    <div role="dialog" aria-modal="true" aria-labelledby="titulo-modal-usuario" className="max-h-[92vh] w-full max-w-lg overflow-y-auto rounded-2xl bg-white p-5 shadow-2xl sm:p-6" onMouseDown={(evento) => evento.stopPropagation()}>
      <div className="mb-4 flex items-start justify-between gap-3">
        <div><div className="eyebrow mb-1">Usuarios</div><h2 id="titulo-modal-usuario" className="font-display text-xl font-extrabold tracking-tight text-ink">{titulo}</h2>
          {esSuperadmin && <p role="note" className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] font-semibold text-amber-900">El SuperAdmin no se puede dar de baja, eliminar ni cambiar de rol</p>}</div>
        <button type="button" aria-label="Cerrar" className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-ink" disabled={guardando} onClick={onCerrar}><X size={18} /></button>
      </div>
      <form onSubmit={(evento) => void guardar(evento)} noValidate aria-label={titulo} className="space-y-3.5">
        <Campo etiqueta="Correo (para iniciar sesión)" id="campo-correo" error={visibles.correo}>
          <input ref={primerCampo} id="campo-correo" type="email" autoComplete="off" spellCheck={false} maxLength={254} value={forma.correo} aria-invalid={Boolean(visibles.correo)} aria-describedby={describir('correo')}
            onChange={(e) => cambiar({ correo: e.target.value })} placeholder="nombre@empresa.com" className="input py-1.5 text-sm" />
        </Campo>
        <Campo etiqueta="Nombre" id="campo-nombre" error={visibles.nombre}>
          <input id="campo-nombre" value={forma.nombre} maxLength={150} aria-invalid={Boolean(visibles.nombre)} aria-describedby={describir('nombre')} onChange={(e) => cambiar({ nombre: e.target.value })} className="input py-1.5 text-sm" />
        </Campo>
        <div className="grid gap-3.5 sm:grid-cols-2">
          <Campo etiqueta="Rol" id="campo-rol" ayuda={!puedeAdministrarAdmins ? 'Solo el SuperAdmin crea administradores.' : undefined}>
            <select id="campo-rol" value={forma.rol} disabled={esSuperadmin || (!puedeAdministrarAdmins && forma.rol !== 'admin')} onChange={(e) => cambiar({ rol: e.target.value as Rol })} className="input py-1.5 text-sm">
              <option value="operador">Operador</option>
              <option value="admin" disabled={!puedeAdministrarAdmins}>Administrador</option>
            </select>
          </Campo>
          <Campo etiqueta="Estatus" id="campo-estatus" ayuda={forma.activo ? undefined : 'Inactivo: no puede iniciar sesión.'}>
            <select id="campo-estatus" value={forma.activo ? 'activo' : 'inactivo'} disabled={esSuperadmin} onChange={(e) => cambiar({ activo: e.target.value === 'activo' })} className="input py-1.5 text-sm">
              <option value="activo">Activo</option>
              <option value="inactivo">Inactivo</option>
            </select>
          </Campo>
        </div>
        <Campo etiqueta={editando ? 'Contraseña nueva (opcional)' : 'Contraseña'} id="campo-contrasena" error={visibles.contrasena}
          ayuda={editando ? 'Déjala vacía para no cambiarla. Si la cambias, se cierran sus sesiones.' : `Mínimo ${MIN_CONTRASENA} caracteres.`}>
          <input id="campo-contrasena" type="password" autoComplete="new-password" value={forma.contrasena} maxLength={128} aria-invalid={Boolean(visibles.contrasena)} aria-describedby={describir('contrasena')}
            onChange={(e) => cambiar({ contrasena: e.target.value })} className="input py-1.5 text-sm" />
        </Campo>
        {forma.rol === 'operador'
          ? <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-3.5" role="group" aria-label="Pestañas que ve">
            <div className="mb-2 text-[11px] font-bold text-slate-500">Pestañas que ve</div>
            <SelectorPestanas usuario={forma.correo || 'nuevo'} seleccion={forma.pestanas} deshabilitado={guardando} onCambiar={(pestanas) => cambiar({ pestanas })} />
          </div>
          : <p className="text-[11px] text-slate-500">Un administrador ve todas las pestañas.</p>}
        {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-700">{error}</div>}
        <div className="flex flex-wrap justify-end gap-2 pt-1">
          <button type="button" className="btn-soft py-2 text-xs" disabled={guardando} onClick={onCerrar}>Cancelar</button>
          <button type="submit" className="btn-primary py-2 text-xs" disabled={guardando}>{guardando ? <Loader2 size={14} className="animate-spin" /> : editando ? <Pencil size={14} /> : <UserPlus size={14} />}{editando ? 'Guardar cambios' : 'Agregar usuario'}</button>
        </div>
      </form>
    </div>
  </div>
}

function ConfirmarEliminar({ usuario, ocupado, onConfirmar, onCancelar }: { usuario: UsuarioAcceso; ocupado: boolean; onConfirmar: () => void; onCancelar: () => void }) {
  const cancelar = useRef<HTMLButtonElement>(null)
  useEffect(() => { cancelar.current?.focus() }, [])
  return <div className="fixed inset-0 z-50 flex items-center justify-center bg-ink/60 p-4">
    <div role="alertdialog" aria-modal="true" aria-labelledby="titulo-eliminar" aria-describedby="texto-eliminar" className="w-full max-w-md rounded-2xl bg-white p-5 shadow-2xl">
      <h2 id="titulo-eliminar" className="font-display text-lg font-extrabold text-ink">¿Eliminar a {usuario.nombre}?</h2>
      <p id="texto-eliminar" className="mt-2 text-sm text-slate-600">{usuario.correo ?? usuario.usuario} desaparecerá del tablero y ya no podrá iniciar sesión. La bitácora conserva lo que hizo. Su correo quedará libre para otro usuario.</p>
      <div className="mt-5 flex justify-end gap-2">
        <button ref={cancelar} type="button" className="btn-soft py-2 text-xs" disabled={ocupado} onClick={onCancelar}>Cancelar</button>
        <button type="button" className="btn-primary bg-red-600 py-2 text-xs hover:bg-red-700" disabled={ocupado} onClick={onConfirmar}>{ocupado ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />}Sí, eliminar</button>
      </div>
    </div>
  </div>
}

// --- Tablero de usuarios --------------------------------------------------------------------------------

/** Usuarios (administradores): tablero con búsqueda y el modal para agregar o editar; dar de baja, reactivar y eliminar. */
export function UsuariosPage() {
  const { estado } = useAcceso()
  const yo = estado.usuario
  const soySuperadmin = Boolean(yo?.superadmin || yo?.sistema)
  const [usuarios, setUsuarios] = useState<UsuarioAcceso[] | null>(null)
  const [cuentas, setCuentas] = useState<CuentaCorreo[]>([])
  const [error, setError] = useState<string | null>(null)
  const [aviso, setAviso] = useState<Aviso>(null)
  const [busqueda, setBusqueda] = useState('')
  const [modal, setModal] = useState<{ usuario: UsuarioAcceso | null } | null>(null)
  const [porEliminar, setPorEliminar] = useState<UsuarioAcceso | null>(null)
  const [ocupado, setOcupado] = useState<string | null>(null)

  const cargar = useCallback(() => {
    setError(null)
    Promise.all([accesoApi.usuarios(), accesoApi.cuentas()])
      .then(([lista, conocidas]) => { setUsuarios(lista.usuarios); setCuentas(conocidas.cuentas) })
      .catch((motivo: unknown) => setError(mensaje(motivo, 'No se pudieron cargar los usuarios.')))
  }, [])
  useEffect(cargar, [cargar])

  const accion = async (nombre: string, trabajo: () => Promise<string>) => {
    setOcupado(nombre)
    setAviso(null)
    try { setAviso({ ok: true, texto: await trabajo() }); cargar() } catch (motivo) { setAviso({ ok: false, texto: mensaje(motivo, 'No se pudo completar.') }) } finally { setOcupado(null) }
  }

  const visibles = useMemo(() => {
    const texto = busqueda.trim().toLowerCase()
    if (!usuarios || !texto) return usuarios
    return usuarios.filter((usuario) => `${usuario.nombre} ${usuario.correo ?? ''} ${usuario.usuario}`.toLowerCase().includes(texto))
  }, [usuarios, busqueda])

  /** Lo que el usuario en sesión no puede hacer con ``usuario`` (null: sí puede). */
  const bloqueo = (usuario: UsuarioAcceso, que: 'editar' | 'baja' | 'eliminar'): string | null => {
    if (usuario.superadmin && que !== 'editar') return 'El SuperAdmin no se puede dar de baja, eliminar ni cambiar de rol'
    if (usuario.rol === 'admin' && !soySuperadmin) return 'Solo el SuperAdmin edita, da de baja o elimina administradores.'
    if (que === 'eliminar' && yo?.id != null && String(yo.id) === String(usuario.id)) return 'No puedes eliminarte a ti mismo.'
    if (que === 'baja' && yo?.id != null && String(yo.id) === String(usuario.id) && usuario.activo !== false) return 'No puedes darte de baja a ti mismo.'
    return null
  }

  const alternarBaja = (usuario: UsuarioAcceso) => {
    const activo = usuario.activo !== false
    void accion(`baja-${usuario.id}`, async () => {
      await accesoApi.editarUsuario(String(usuario.id), { activo: !activo })
      return activo ? `Usuario dado de baja: ${usuario.nombre} ya no puede iniciar sesión.` : `Usuario reactivado: ${usuario.nombre} ya puede iniciar sesión.`
    })
  }
  const eliminar = (usuario: UsuarioAcceso) => void accion(`eliminar-${usuario.id}`, async () => {
    try { await accesoApi.eliminarUsuario(String(usuario.id)) } finally { setPorEliminar(null) }
    return 'Usuario eliminado.'
  })
  const sinCorreo = (usuarios ?? []).filter((usuario) => !usuario.correo).length

  return <div className="space-y-5">
    <Encabezado titulo="Usuarios" descripcion="Quién puede entrar a Nexora (con su correo), con qué rol y si está vigente. El SuperAdmin es el primer administrador: solo él crea, edita o elimina administradores.">
      <div className="flex shrink-0 flex-wrap gap-2">
        <button type="button" onClick={cargar} className="btn-soft"><RefreshCw size={15} />Actualizar</button>
        <button type="button" onClick={() => { setAviso(null); setModal({ usuario: null }) }} className="btn-primary"><UserPlus size={15} />Agregar usuario</button>
      </div>
    </Encabezado>
    {!estado.habilitado && <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">El login está apagado: los usuarios se pueden preparar aquí, pero Nexora no los pide hasta que lo enciendas en Configuración → Acceso.</div>}
    {sinCorreo > 0 && <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">{sinCorreo === 1 ? 'Un usuario no tiene' : `${sinCorreo} usuarios no tienen`} correo: mientras tanto entra{sinCorreo === 1 ? '' : 'n'} con su usuario de antes. Captúralo con «Editar».</div>}
    <Avisos error={error} aviso={aviso} />

    <section className="panel overflow-hidden" aria-label="Tablero de usuarios">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
        <div className="flex items-center gap-2 text-sm font-bold text-ink"><Users size={16} />Usuarios{usuarios ? <span className="text-xs font-semibold text-slate-400">({usuarios.length})</span> : null}</div>
        <label className="relative w-full sm:w-72"><span className="sr-only">Buscar por nombre o correo</span><Search size={14} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
          <input type="search" aria-label="Buscar por nombre o correo" placeholder="Buscar por nombre o correo" value={busqueda} onChange={(e) => setBusqueda(e.target.value)} className="input py-1.5 pl-8 text-xs" /></label>
      </div>
      {visibles === null ? <div className="flex items-center gap-2 p-5 text-sm text-slate-400"><Loader2 size={16} className="animate-spin" />Cargando…</div>
        : visibles.length === 0 ? <div className="p-5 text-sm text-slate-500">{busqueda.trim() ? 'Ningún usuario coincide con la búsqueda.' : 'Todavía no hay usuarios.'}</div>
        : <div className="overflow-x-auto"><table className="w-full min-w-[720px] text-left text-sm">
          <thead><tr className="border-b border-slate-100 text-[10px] font-bold uppercase tracking-[0.12em] text-slate-400">
            <th scope="col" className="px-5 py-2.5">Correo</th><th scope="col" className="px-3 py-2.5">Nombre</th><th scope="col" className="px-3 py-2.5">Rol</th><th scope="col" className="px-3 py-2.5">Estatus</th><th scope="col" className="px-5 py-2.5 text-right">Acciones</th>
          </tr></thead>
          <tbody className="divide-y divide-slate-100">{visibles.map((usuario) => {
            const id = String(usuario.id)
            const activo = usuario.activo !== false
            const [noEditar, noBaja, noEliminar] = [bloqueo(usuario, 'editar'), bloqueo(usuario, 'baja'), bloqueo(usuario, 'eliminar')]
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
                <button type="button" className="btn-soft py-1.5 text-xs" disabled={ocupado !== null || noEditar !== null} title={noEditar ?? undefined} aria-label={`Editar ${usuario.nombre}`} onClick={() => { setAviso(null); setModal({ usuario }) }}><Pencil size={13} />Editar</button>
                {/* El SuperAdmin no se da de baja ni se elimina: en su fila solo queda «Editar». */}
                {!usuario.superadmin && <>
                  <button type="button" className="btn-soft py-1.5 text-xs" disabled={ocupado !== null || noBaja !== null} title={noBaja ?? undefined} aria-label={`${activo ? 'Dar de baja' : 'Reactivar'} a ${usuario.nombre}`} onClick={() => alternarBaja(usuario)}>{activo ? <UserX size={13} /> : <UserCheck size={13} />}{activo ? 'Dar de baja' : 'Reactivar'}</button>
                  <button type="button" className="btn-soft py-1.5 text-xs text-red-700" disabled={ocupado !== null || noEliminar !== null} title={noEliminar ?? undefined} aria-label={`Eliminar a ${usuario.nombre}`} onClick={() => setPorEliminar(usuario)}><Trash2 size={13} />Eliminar</button>
                </>}
                {usuario.doble_factor && noEditar === null && <button type="button" className="btn-soft py-1.5 text-xs" disabled={ocupado !== null} onClick={() => void accion(`2fa-${id}`, async () => { await accesoApi.quitarDobleFactorDe(id); return `Doble factor de ${usuario.nombre} quitado (teléfono perdido): se cerraron sus sesiones.` })}>Quitar doble factor</button>}
              </div></td>
            </tr>
          })}</tbody>
        </table></div>}
    </section>

    <section className="panel overflow-hidden" aria-label="Cuentas de correo por usuario">
      <div className="border-b border-slate-100 px-5 py-4"><div className="flex items-center gap-2 text-sm font-bold text-ink"><Mail size={16} />Cuentas de correo</div><p className="mt-1 text-[11px] text-slate-500">Cada cuenta pertenece a un usuario: el operador solo ve sus cuentas y sus documentos. Sin asignar, solo la ven los administradores.</p></div>
      {cuentas.length === 0 ? <div className="p-5 text-sm text-slate-500">No hay cuentas conectadas (Gmail o IMAP).</div>
        : <ul className="divide-y divide-slate-100">{cuentas.map((cuenta) => <li key={cuenta.correo} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
          <div><div className="text-sm font-semibold text-ink">{cuenta.correo}</div><div className="text-[11px] uppercase tracking-wider text-slate-400">{cuenta.proveedor}</div></div>
          <select aria-label={`Usuario de ${cuenta.correo}`} value={cuenta.usuario_id ?? ''} disabled={ocupado !== null || usuarios === null} onChange={(e) => { const destino = e.target.value || null; void accion(`cuenta-${cuenta.correo}`, async () => { await accesoApi.asignarCuenta(cuenta.correo, destino); return destino ? `${cuenta.correo} asignada.` : `${cuenta.correo} quedó sin asignar.` }) }} className="input w-auto min-w-[220px] py-1.5 text-xs">
            <option value="">Sin asignar (solo administradores)</option>
            {(usuarios ?? []).map((usuario) => <option key={String(usuario.id)} value={String(usuario.id)}>{usuario.nombre} ({usuario.correo ?? usuario.usuario})</option>)}
          </select>
        </li>)}</ul>}
    </section>

    {modal && <ModalUsuario usuario={modal.usuario} puedeAdministrarAdmins={soySuperadmin} onCerrar={() => setModal(null)}
      onGuardado={(texto) => { setModal(null); setAviso({ ok: true, texto }); cargar() }} />}
    {porEliminar && <ConfirmarEliminar usuario={porEliminar} ocupado={ocupado !== null} onCancelar={() => setPorEliminar(null)} onConfirmar={() => eliminar(porEliminar)} />}
  </div>
}

/** Mi perfil: nombre, correo (con él se inicia sesión) y contraseña (pide la actual). */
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
