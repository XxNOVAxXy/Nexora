import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { KeyRound, LayoutGrid, Loader2, Mail, RefreshCw, UserPlus, Users } from 'lucide-react'
import { accesoApi, type CuentaCorreo, type Rol, type UsuarioAcceso } from './services/accesoApi'
import { SeccionDobleFactor, useAcceso } from './Acceso'
import { formatoMexico } from './services/fechas'
import { CATALOGO_PESTANAS, PESTANAS_ASIGNABLES, type Pestana } from './compartido/pestanas'

const mensaje = (error: unknown, otro: string) => (error instanceof Error ? error.message : otro)
const fechaHora = (valor: string | null | undefined) => (valor ? formatoMexico({ dateStyle: 'medium', timeStyle: 'short' }).format(new Date(valor)) : '—')
const ROL: Record<Rol, string> = { admin: 'Administrador', operador: 'Operador' }

type Aviso = { ok: boolean; texto: string } | null

function Avisos({ error, aviso }: { error: string | null; aviso: Aviso }) {
  return <>
    {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>}
    {aviso && <div role={aviso.ok ? 'status' : 'alert'} className={`rounded-xl border px-4 py-3 text-sm ${aviso.ok ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : 'border-red-200 bg-red-50 text-red-700'}`}>{aviso.texto}</div>}
  </>
}

function Encabezado({ titulo, descripcion, children }: { titulo: string; descripcion: string; children?: ReactNode }) {
  return <section className="panel p-5 sm:p-6"><div className="flex items-start justify-between gap-3"><div><div className="eyebrow mb-2">Sistema</div><h1 className="font-display text-2xl font-extrabold tracking-tight text-ink">{titulo}</h1><p className="mt-1.5 max-w-2xl text-sm text-slate-500">{descripcion}</p></div>{children}</div></section>
}

const nuevoVacio = { usuario: '', nombre: '', correo: '', rol: 'operador' as Rol, contrasena: '' }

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

/** Usuarios (solo administradores): crear, editar, activar o desactivar, cambiar rol, restablecer contraseña y asignar cuentas. */
export function UsuariosPage() {
  const { estado } = useAcceso()
  const [usuarios, setUsuarios] = useState<UsuarioAcceso[] | null>(null)
  const [cuentas, setCuentas] = useState<CuentaCorreo[]>([])
  const [error, setError] = useState<string | null>(null)
  const [aviso, setAviso] = useState<Aviso>(null)
  const [nuevo, setNuevo] = useState(nuevoVacio)
  const [ocupado, setOcupado] = useState<string | null>(null)
  const [editando, setEditando] = useState<{ id: string; nombre: string; correo: string } | null>(null)
  const [restableciendo, setRestableciendo] = useState<{ id: string; contrasena: string } | null>(null)
  const [pestanas, setPestanas] = useState<{ id: string; seleccion: string[] } | null>(null)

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
  const crear = (evento: FormEvent) => {
    evento.preventDefault()
    void accion('crear', async () => {
      const { usuario } = await accesoApi.crearUsuario({ usuario: nuevo.usuario.trim(), nombre: nuevo.nombre.trim(), correo: nuevo.correo.trim() || null, rol: nuevo.rol, contrasena: nuevo.contrasena })
      setNuevo(nuevoVacio) // la contraseña no se queda en pantalla
      return `Usuario ${usuario.usuario} creado.`
    })
  }
  const editar = (usuario: UsuarioAcceso, cambios: Parameters<typeof accesoApi.editarUsuario>[1], texto: string) =>
    void accion(`editar-${usuario.id}`, async () => { await accesoApi.editarUsuario(String(usuario.id), cambios); return texto })

  return <div className="space-y-5">
    <Encabezado titulo="Usuarios" descripcion="Quién puede entrar a Nexora, con qué rol y qué pestañas ve. El administrador ve todo; a cada operador le marcas sus pestañas (al crearlo recibe Correos, Extracción, Captura manual y Envíos) y solo ve las cuentas de correo que tiene asignadas.">
      <button type="button" onClick={cargar} className="btn-soft shrink-0"><RefreshCw size={15} />Actualizar</button>
    </Encabezado>
    {!estado.habilitado && <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">El login está apagado: los usuarios se pueden preparar aquí, pero Nexora no los pide hasta que lo enciendas en Configuración → Acceso.</div>}
    <Avisos error={error} aviso={aviso} />

    <form onSubmit={crear} className="panel p-5" aria-label="Agregar usuario">
      <div className="mb-3 flex items-center gap-2 text-sm font-bold text-ink"><UserPlus size={16} />Agregar usuario</div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <label className="text-[11px] font-bold text-slate-500">Usuario<input aria-label="Usuario nuevo" autoComplete="off" value={nuevo.usuario} onChange={(e) => setNuevo({ ...nuevo, usuario: e.target.value })} placeholder="ana.lopez" className="input mt-1 py-1.5 text-xs" /></label>
        <label className="text-[11px] font-bold text-slate-500">Nombre<input aria-label="Nombre nuevo" value={nuevo.nombre} onChange={(e) => setNuevo({ ...nuevo, nombre: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
        <label className="text-[11px] font-bold text-slate-500">Correo (opcional)<input aria-label="Correo nuevo" type="email" value={nuevo.correo} onChange={(e) => setNuevo({ ...nuevo, correo: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
        <label className="text-[11px] font-bold text-slate-500">Rol<select aria-label="Rol nuevo" value={nuevo.rol} onChange={(e) => setNuevo({ ...nuevo, rol: e.target.value as Rol })} className="input mt-1 py-1.5 text-xs"><option value="operador">Operador</option><option value="admin">Administrador</option></select></label>
        <label className="text-[11px] font-bold text-slate-500">Contraseña (mínimo 8)<input aria-label="Contraseña nueva" type="password" autoComplete="new-password" value={nuevo.contrasena} onChange={(e) => setNuevo({ ...nuevo, contrasena: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
      </div>
      <button type="submit" className="btn-primary mt-4 py-2 text-xs" disabled={ocupado !== null || !nuevo.usuario.trim() || !nuevo.nombre.trim() || nuevo.contrasena.length < 8}>{ocupado === 'crear' ? <Loader2 size={14} className="animate-spin" /> : <UserPlus size={14} />}Crear usuario</button>
    </form>

    <section className="panel overflow-hidden" aria-label="Lista de usuarios">
      <div className="flex items-center gap-2 border-b border-slate-100 px-5 py-4 text-sm font-bold text-ink"><Users size={16} />Usuarios</div>
      {usuarios === null ? <div className="flex items-center gap-2 p-5 text-sm text-slate-400"><Loader2 size={16} className="animate-spin" />Cargando…</div>
        : usuarios.length === 0 ? <div className="p-5 text-sm text-slate-500">Todavía no hay usuarios.</div>
        : <ul className="divide-y divide-slate-100">{usuarios.map((usuario) => {
          const id = String(usuario.id)
          const enEdicion = editando?.id === id
          return <li key={id} className="px-5 py-4" aria-label={`Usuario ${usuario.usuario}`}>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2"><span className="text-sm font-bold text-ink">{usuario.nombre}</span><span className="text-xs text-slate-400">@{usuario.usuario}</span>
                  {!usuario.activo && <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-bold text-slate-500">Inactivo</span>}
                  {usuario.bloqueado_hasta && <span className="rounded-full bg-red-50 px-2 py-0.5 text-[10px] font-bold text-red-700">Bloqueado</span>}
                  {usuario.doble_factor && <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-bold text-emerald-700">Doble factor</span>}
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500">{usuario.correo || 'Sin correo'} · Último acceso: {fechaHora(usuario.ultimo_acceso)}</div>
                <div className="mt-0.5 text-[11px] text-slate-500">Pestañas: {usuario.rol === 'admin' ? 'todas (administrador)' : (usuario.pestanas ?? []).length === 0 ? 'ninguna' : PESTANAS_ASIGNABLES.filter((p) => usuario.pestanas?.includes(p.id)).map((p) => p.etiqueta).join(', ')}</div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select aria-label={`Rol de ${usuario.usuario}`} value={usuario.rol} disabled={ocupado !== null} onChange={(e) => editar(usuario, { rol: e.target.value as Rol }, `${usuario.usuario} ahora es ${ROL[e.target.value as Rol].toLowerCase()}.`)} className="input w-auto py-1.5 text-xs"><option value="operador">Operador</option><option value="admin">Administrador</option></select>
                <button type="button" className="btn-soft py-1.5 text-xs" disabled={ocupado !== null} onClick={() => editar(usuario, { activo: !usuario.activo }, usuario.activo ? `${usuario.usuario} desactivado: ya no puede entrar.` : `${usuario.usuario} activado.`)}>{usuario.activo ? 'Desactivar' : 'Activar'}</button>
                <button type="button" className="btn-soft py-1.5 text-xs" onClick={() => setEditando(enEdicion ? null : { id, nombre: usuario.nombre, correo: usuario.correo ?? '' })}>Editar</button>
                <button type="button" className="btn-soft py-1.5 text-xs" aria-expanded={pestanas?.id === id} onClick={() => setPestanas(pestanas?.id === id ? null : { id, seleccion: usuario.pestanas ?? [] })}><LayoutGrid size={13} />Pestañas</button>
                <button type="button" className="btn-soft py-1.5 text-xs" onClick={() => setRestableciendo(restableciendo?.id === id ? null : { id, contrasena: '' })}><KeyRound size={13} />Restablecer contraseña</button>
                {usuario.doble_factor && <button type="button" className="btn-soft py-1.5 text-xs" disabled={ocupado !== null} onClick={() => void accion(`2fa-${id}`, async () => { await accesoApi.quitarDobleFactorDe(id); return `Doble factor de ${usuario.usuario} quitado (teléfono perdido): se cerraron sus sesiones.` })}>Quitar doble factor</button>}
              </div>
            </div>
            {enEdicion && editando && <div className="mt-3 flex flex-wrap items-end gap-2">
              <label className="text-[11px] font-bold text-slate-500">Nombre<input aria-label={`Nombre de ${usuario.usuario}`} value={editando.nombre} onChange={(e) => setEditando({ ...editando, nombre: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
              <label className="text-[11px] font-bold text-slate-500">Correo<input aria-label={`Correo de ${usuario.usuario}`} value={editando.correo} onChange={(e) => setEditando({ ...editando, correo: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
              <button type="button" className="btn-primary py-1.5 text-xs" disabled={!editando.nombre.trim() || ocupado !== null} onClick={() => { editar(usuario, { nombre: editando.nombre.trim(), correo: editando.correo.trim() || null }, `Datos de ${usuario.usuario} guardados.`); setEditando(null) }}>Guardar</button>
            </div>}
            {pestanas?.id === id && <div className="mt-3 rounded-xl border border-slate-200 bg-slate-50/60 p-4" aria-label={`Pestañas de ${usuario.usuario}`} role="group">
              {usuario.rol === 'admin'
                ? <p className="text-xs text-slate-600">Un administrador ve todas las pestañas, incluidas Usuarios y Configuración &gt; Acceso. Para limitarlo, cámbialo a operador.</p>
                : <>
                  <SelectorPestanas usuario={usuario.usuario} seleccion={pestanas.seleccion} deshabilitado={ocupado !== null} onCambiar={(seleccion) => setPestanas({ id, seleccion })} />
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    <button type="button" className="btn-primary py-1.5 text-xs" disabled={ocupado !== null} onClick={() => { const seleccion = PESTANAS_ASIGNABLES.map((p) => p.id).filter((p) => pestanas.seleccion.includes(p)); setPestanas(null); editar(usuario, { pestanas: seleccion }, seleccion.length ? `Pestañas de ${usuario.usuario} guardadas.` : `${usuario.usuario} quedó sin pestañas: solo verá Mi perfil.`) }}>Guardar pestañas</button>
                    <span className="text-[11px] text-slate-500">El cambio vale desde su siguiente acción; el backend rechaza lo que no tenga asignado.</span>
                  </div>
                </>}
            </div>}
            {restableciendo?.id === id && <div className="mt-3 flex flex-wrap items-end gap-2">
              <label className="text-[11px] font-bold text-slate-500">Contraseña nueva (mínimo 8)<input aria-label={`Contraseña nueva de ${usuario.usuario}`} type="password" autoComplete="new-password" value={restableciendo.contrasena} onChange={(e) => setRestableciendo({ id, contrasena: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
              <button type="button" className="btn-primary py-1.5 text-xs" disabled={restableciendo.contrasena.length < 8 || ocupado !== null} onClick={() => { const contrasena = restableciendo.contrasena; setRestableciendo(null); void accion(`clave-${id}`, async () => { await accesoApi.restablecerContrasena(id, contrasena); return `Contraseña de ${usuario.usuario} restablecida: se cerraron sus sesiones y quedó desbloqueado.` }) }}>Guardar contraseña</button>
            </div>}
          </li>
        })}</ul>}
    </section>

    <section className="panel overflow-hidden" aria-label="Cuentas de correo por usuario">
      <div className="border-b border-slate-100 px-5 py-4"><div className="flex items-center gap-2 text-sm font-bold text-ink"><Mail size={16} />Cuentas de correo</div><p className="mt-1 text-[11px] text-slate-500">Cada cuenta pertenece a un usuario: el operador solo ve sus cuentas y sus documentos. Sin asignar, solo la ven los administradores.</p></div>
      {cuentas.length === 0 ? <div className="p-5 text-sm text-slate-500">No hay cuentas conectadas (Gmail o IMAP).</div>
        : <ul className="divide-y divide-slate-100">{cuentas.map((cuenta) => <li key={cuenta.correo} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
          <div><div className="text-sm font-semibold text-ink">{cuenta.correo}</div><div className="text-[11px] uppercase tracking-wider text-slate-400">{cuenta.proveedor}</div></div>
          <select aria-label={`Usuario de ${cuenta.correo}`} value={cuenta.usuario_id ?? ''} disabled={ocupado !== null || usuarios === null} onChange={(e) => { const destino = e.target.value || null; void accion(`cuenta-${cuenta.correo}`, async () => { await accesoApi.asignarCuenta(cuenta.correo, destino); return destino ? `${cuenta.correo} asignada.` : `${cuenta.correo} quedó sin asignar.` }) }} className="input w-auto min-w-[220px] py-1.5 text-xs">
            <option value="">Sin asignar (solo administradores)</option>
            {(usuarios ?? []).map((usuario) => <option key={String(usuario.id)} value={String(usuario.id)}>{usuario.nombre} (@{usuario.usuario})</option>)}
          </select>
        </li>)}</ul>}
    </section>
  </div>
}

/** Mi perfil: nombre, correo y contraseña (pide la actual). */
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
    void trabajar(async () => { const { usuario: valor } = await accesoApi.editarPerfil(datos.nombre.trim(), datos.correo.trim() || null); setUsuario(valor); await recargar(); return 'Tus datos quedaron guardados.' })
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
    <Encabezado titulo="Mi perfil" descripcion={usuario ? `@${usuario.usuario} · ${ROL[usuario.rol]}` : 'Tus datos y tu contraseña.'} />
    {error ? <Avisos error={error} aviso={null} /> : <Avisos error={null} aviso={aviso} />}
    <form onSubmit={guardarDatos} className="panel p-5" aria-label="Mis datos">
      <div className="mb-3 text-sm font-bold text-ink">Mis datos</div>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="text-[11px] font-bold text-slate-500">Nombre<input aria-label="Mi nombre" value={datos.nombre} onChange={(e) => setDatos({ ...datos, nombre: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
        <label className="text-[11px] font-bold text-slate-500">Correo<input aria-label="Mi correo" type="email" value={datos.correo} onChange={(e) => setDatos({ ...datos, correo: e.target.value })} className="input mt-1 py-1.5 text-xs" /></label>
      </div>
      <button type="submit" className="btn-primary mt-4 py-2 text-xs" disabled={ocupado || !usuario || !datos.nombre.trim()}>Guardar mis datos</button>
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
