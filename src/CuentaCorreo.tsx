import { useEffect, useState } from 'react'
import { CheckCircle2, CircleAlert, Info, Loader2, Mail, PlugZap, Save, ShieldCheck } from 'lucide-react'
import { cuentaCorreoApi, puertoPara, type AyudaCorreo, type CuentaCorreo, type SeguridadCorreo, type SolicitudCuentaCorreo } from './services/cuentaCorreoApi'
import { inboxStore } from './services/inboxStore'
import { formatoMexico } from './services/fechas'
import { NOMBRE_PRODUCTO } from './compartido/marca'

const VACIA: SolicitudCuentaCorreo = { correo: '', servidor: '', seguridad: 'ssl', puerto: 993, contrasena: '' }
const AYUDA_PREDETERMINADA = 'Para Gmail: servidor imap.gmail.com, SSL/TLS, puerto 993 y una contraseña de aplicación (Cuenta de Google → Seguridad → Verificación en 2 pasos → Contraseñas de aplicaciones). La contraseña normal de la cuenta no funciona.'
const mensaje = (error: unknown, otro: string) => (error instanceof Error ? error.message : otro)
const fechaHora = (valor: string | null | undefined) => (valor ? formatoMexico({ dateStyle: 'medium', timeStyle: 'short' }).format(new Date(valor)) : null)
const desdeCuenta = (cuenta: CuentaCorreo): SolicitudCuentaCorreo => ({ correo: cuenta.correo, servidor: cuenta.servidor, seguridad: cuenta.seguridad ?? 'ssl', puerto: cuenta.puerto, contrasena: '' })

/**
 * Correos → Correo (solo administradores): la cuenta de correo de la que Nexora lee los documentos. Una sola, por
 * IMAP (también Gmail). «Guardar» prueba la conexión: si falla no guarda y dice el motivo; si conecta, guarda.
 * La contraseña se guarda cifrada y nunca se muestra; al editar, dejarla vacía conserva la guardada.
 */
export function CuentaCorreoPage() {
  const [cuenta, setCuenta] = useState<CuentaCorreo | null>(null)
  const [ayuda, setAyuda] = useState<AyudaCorreo | null>(null)
  const [forma, setForma] = useState<SolicitudCuentaCorreo>(VACIA)
  const [cargando, setCargando] = useState(true)
  const [guardando, setGuardando] = useState(false)
  const [probando, setProbando] = useState(false)
  const [aviso, setAviso] = useState<{ ok: boolean; texto: string } | null>(null)

  useEffect(() => {
    let vivo = true
    cuentaCorreoApi.obtener()
      .then((valor) => { if (!vivo) return; setCuenta(valor.cuenta); setAyuda(valor.ayuda); if (valor.cuenta) setForma(desdeCuenta(valor.cuenta)) })
      .catch((error: unknown) => { if (vivo) setAviso({ ok: false, texto: mensaje(error, 'No se pudo cargar la configuración del correo.') }) })
      .finally(() => { if (vivo) setCargando(false) })
    return () => { vivo = false }
  }, [])

  const cambiar = (cambio: Partial<SolicitudCuentaCorreo>) => setForma((actual) => ({ ...actual, ...cambio }))
  const cambiarSeguridad = (seguridad: SeguridadCorreo) => cambiar({ seguridad, puerto: ayuda?.puertos[seguridad] ?? puertoPara(seguridad) })
  const completa = /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(forma.correo.trim()) && forma.servidor.trim() !== '' && forma.puerto >= 1 && forma.puerto <= 65535
    && (cuenta !== null || forma.contrasena !== '')

  const limpia = () => ({ ...forma, correo: forma.correo.trim(), servidor: forma.servidor.trim() })

  /** «Comprobar conexión»: prueba lo escrito sin guardar y dice si conecta o por qué no. */
  const comprobar = async () => {
    if (!completa || probando || guardando) return
    setProbando(true)
    setAviso(null)
    try {
      const respuesta = await cuentaCorreoApi.probar(limpia())
      setAviso({ ok: true, texto: respuesta.mensaje || 'Conexión correcta' })
    } catch (error) {
      setAviso({ ok: false, texto: mensaje(error, 'No se pudo comprobar la conexión.') })
    } finally {
      setProbando(false)
    }
  }

  const guardar = async () => {
    if (!completa || guardando || probando) return
    setGuardando(true)
    setAviso(null)
    try {
      const respuesta = await cuentaCorreoApi.guardar(limpia())
      setCuenta(respuesta.cuenta)
      setForma(desdeCuenta(respuesta.cuenta)) // la contraseña no se queda en pantalla
      setAviso({ ok: true, texto: respuesta.mensaje || 'Configuración guardada' })
      // La bandeja vuelve a leer la cuenta (puede ser otra).
      inboxStore.clear()
      void inboxStore.loadStatus().catch(() => undefined)
    } catch (error) {
      setAviso({ ok: false, texto: mensaje(error, 'No se guardó la configuración.') })
    } finally {
      setGuardando(false)
    }
  }

  const textoAyuda = ayuda?.gmail.texto ?? AYUDA_PREDETERMINADA
  const actualizado = fechaHora(cuenta?.actualizado)

  return <div className="space-y-5">
    <section className="panel p-5 sm:p-6">
      <div className="eyebrow mb-2">Correos</div>
      <h1 className="font-display text-2xl font-extrabold tracking-tight text-ink">Configuración de cuenta de correo</h1>
      <p className="mt-1.5 max-w-2xl text-sm text-slate-500">La cuenta de la que {NOMBRE_PRODUCTO} lee los estados de cuenta y las pólizas. Se conecta por IMAP; al guardar se prueba la conexión y solo se guarda si conecta.</p>
    </section>

    {aviso && <div role={aviso.ok ? 'status' : 'alert'} className={`flex items-start gap-2 rounded-xl border px-4 py-3 text-sm ${aviso.ok ? 'border-emerald-200 bg-emerald-50 text-emerald-800' : 'border-red-200 bg-red-50 text-red-700'}`}>
      {aviso.ok ? <CheckCircle2 size={17} className="mt-0.5 shrink-0" /> : <CircleAlert size={17} className="mt-0.5 shrink-0" />}<span>{aviso.texto}</span>
    </div>}

    <section className="panel p-5 sm:p-6" aria-labelledby="titulo-cuenta-correo">
      <div className="mb-5 flex items-start gap-3">
        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-600"><Mail size={19} /></div>
        <div>
          <h2 id="titulo-cuenta-correo" className="font-display text-base font-bold text-ink">Cuenta de correo</h2>
          <p className="mt-1 text-xs text-slate-500">{cuenta ? <>Configurada: <strong className="text-ink">{cuenta.correo}</strong>{actualizado ? ` · actualizada el ${actualizado}` : ''}</> : cargando ? 'Consultando…' : 'Todavía no hay una cuenta configurada.'}</p>
        </div>
      </div>

      <div role="note" className="mb-5 flex items-start gap-2 rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-xs leading-5 text-blue-900">
        <Info size={15} className="mt-0.5 shrink-0" /><span>{textoAyuda}</span>
      </div>

      <form className="grid gap-4 sm:grid-cols-2" onSubmit={(evento) => { evento.preventDefault(); void guardar() }}>
        <label className="text-[11px] font-bold text-slate-500 sm:col-span-2">Correo
          <input aria-label="Correo" type="email" autoComplete="username" value={forma.correo} onChange={(e) => cambiar({ correo: e.target.value })} placeholder="estados@empresa.com" className="input mt-1" disabled={cargando} />
          <span className="mt-1 block font-normal text-slate-400">También es el usuario de IMAP.</span>
        </label>
        <label className="text-[11px] font-bold text-slate-500">Servidor
          <input aria-label="Servidor" value={forma.servidor} onChange={(e) => cambiar({ servidor: e.target.value })} placeholder="imap.gmail.com" className="input mt-1" disabled={cargando} />
        </label>
        <label className="text-[11px] font-bold text-slate-500">Seguridad
          <select aria-label="Seguridad" value={forma.seguridad} onChange={(e) => cambiarSeguridad(e.target.value as SeguridadCorreo)} className="input mt-1" disabled={cargando}>
            <option value="ssl">SSL/TLS (993)</option>
            <option value="starttls">STARTTLS (143)</option>
          </select>
        </label>
        <label className="text-[11px] font-bold text-slate-500">Puerto
          <input aria-label="Puerto" type="number" min={1} max={65535} value={forma.puerto} onChange={(e) => cambiar({ puerto: Number(e.target.value) })} className="input mt-1" disabled={cargando} />
        </label>
        <label className="text-[11px] font-bold text-slate-500">Contraseña
          <input aria-label="Contraseña" type="password" autoComplete="new-password" value={forma.contrasena} onChange={(e) => cambiar({ contrasena: e.target.value })}
            placeholder={cuenta ? '•••••••• (guardada)' : 'Contraseña de aplicación'} className="input mt-1" disabled={cargando} />
          <span className="mt-1 block font-normal text-slate-400">{cuenta ? 'Déjala vacía para conservar la guardada.' : 'Se guarda cifrada y nunca se vuelve a mostrar.'}</span>
        </label>
        <div className="flex flex-wrap items-center gap-3 sm:col-span-2">
          <button type="button" className="btn-soft disabled:cursor-not-allowed disabled:opacity-50" onClick={() => void comprobar()} disabled={!completa || probando || guardando || cargando}>
            {probando ? <Loader2 size={14} className="animate-spin" /> : <PlugZap size={14} />}{probando ? 'Comprobando…' : 'Comprobar conexión'}</button>
          <button type="submit" className="btn-primary" disabled={!completa || guardando || probando || cargando}>{guardando ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />}{guardando ? 'Probando conexión…' : 'Guardar'}</button>
          <span className="flex items-center gap-1.5 text-[11px] text-slate-400"><ShieldCheck size={13} className="text-emerald-600" />Antes de guardar se prueba la conexión con el servidor.</span>
        </div>
      </form>
    </section>
  </div>
}
