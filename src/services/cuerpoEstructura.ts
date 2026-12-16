/**
 * Estructura del cuerpo (mapeo manual, Fase C2): el árbol de propiedades que espera el conector de un tipo de documento.
 * Funciones puras para el editor: crear, cambiar, mover y quitar nodos; armar la estructura desde un JSON de ejemplo; y la
 * vista previa en vivo con marcadores ("<Nombre>") en JSON o XML. El backend vuelve a validar todo y arma el cuerpo real.
 */

export type TipoNodo = 'valor' | 'objeto' | 'lista'
export type TipoValorFijo = 'texto' | 'numero' | 'booleano' | 'nulo'
export type DatoSistema = 'fecha_envio' | 'id_documento' | 'aseguradora' | 'tipo_codigo' | 'tipo_nombre' | 'archivo' | 'actualizacion'

export type Origen =
  | { tipo: 'ninguno' }
  | { tipo: 'campo'; campo: string }
  | { tipo: 'fijo'; valor: string; tipo_valor: TipoValorFijo }
  | { tipo: 'sistema'; dato: DatoSistema }

export type Nodo = {
  id: string
  nombre: string
  tipo: TipoNodo
  origen?: Origen | null
  obligatorio?: boolean
  propiedades?: Nodo[]
  elementos?: Nodo[]
  recorre_seccion?: boolean
}

export type Estructura = { propiedades: Nodo[] }
export type CampoDisponible = { id: string; nombre: string; alcance: 'documento' | 'movimiento'; grupo: string }
export type OpcionSistema = { id: DatoSistema; nombre: string }

export const MAX_NODOS = 300
export const MAX_PROFUNDIDAD = 8

let contador = 0
export const nuevoId = () => `n${Date.now().toString(36)}${(contador++).toString(36)}${Math.random().toString(36).slice(2, 6)}`

export function nuevoNodo(tipo: TipoNodo, nombre = ''): Nodo {
  if (tipo === 'objeto') return { id: nuevoId(), nombre, tipo, propiedades: [] }
  if (tipo === 'lista') return { id: nuevoId(), nombre, tipo, elementos: [], recorre_seccion: false }
  return { id: nuevoId(), nombre, tipo, origen: { tipo: 'ninguno' }, obligatorio: false }
}

/** Hijos de un nodo: las propiedades de un objeto o los elementos de una lista. */
const hijosDe = (nodo: Nodo): Nodo[] => (nodo.tipo === 'objeto' ? nodo.propiedades ?? [] : nodo.tipo === 'lista' ? nodo.elementos ?? [] : [])
const conHijos = (nodo: Nodo, hijos: Nodo[]): Nodo => (nodo.tipo === 'objeto' ? { ...nodo, propiedades: hijos } : { ...nodo, elementos: hijos })

/** Aplica ``cambio`` a la lista que contiene el nodo ``id`` (o a la raíz si ``id`` es null). */
function enLista(nodos: Nodo[], padreId: string | null, cambio: (lista: Nodo[]) => Nodo[]): Nodo[] {
  if (padreId === null) return cambio(nodos)
  return nodos.map((nodo) => {
    if (nodo.id === padreId) return conHijos(nodo, cambio(hijosDe(nodo)))
    const hijos = hijosDe(nodo)
    return hijos.length ? conHijos(nodo, enLista(hijos, padreId, cambio)) : nodo
  })
}

export function padreDe(nodos: Nodo[], id: string, padre: string | null = null): string | null | undefined {
  for (const nodo of nodos) {
    if (nodo.id === id) return padre
    const encontrado = padreDe(hijosDe(nodo), id, nodo.id)
    if (encontrado !== undefined) return encontrado
  }
  return undefined
}

export function buscar(nodos: Nodo[], id: string): Nodo | null {
  for (const nodo of nodos) {
    if (nodo.id === id) return nodo
    const encontrado = buscar(hijosDe(nodo), id)
    if (encontrado) return encontrado
  }
  return null
}

export function cambiarNodo(estructura: Estructura, id: string, cambio: Partial<Nodo>): Estructura {
  const recorrer = (nodos: Nodo[]): Nodo[] => nodos.map((nodo) => {
    if (nodo.id === id) {
      const nuevo = { ...nodo, ...cambio }
      // Cambiar de tipo: se queda el nombre y se arma lo que necesita el tipo nuevo.
      if (cambio.tipo && cambio.tipo !== nodo.tipo) return { ...nuevoNodo(cambio.tipo, nodo.nombre), id: nodo.id }
      return nuevo
    }
    const hijos = hijosDe(nodo)
    return hijos.length ? conHijos(nodo, recorrer(hijos)) : nodo
  })
  return { propiedades: recorrer(estructura.propiedades) }
}

export function agregarNodo(estructura: Estructura, padreId: string | null, nodo: Nodo): Estructura {
  return { propiedades: enLista(estructura.propiedades, padreId, (lista) => [...lista, nodo]) }
}

export function quitarNodo(estructura: Estructura, id: string): Estructura {
  const padre = padreDe(estructura.propiedades, id)
  if (padre === undefined) return estructura
  return { propiedades: enLista(estructura.propiedades, padre, (lista) => lista.filter((nodo) => nodo.id !== id)) }
}

/** Sube (-1) o baja (+1) un nodo entre sus hermanos. */
export function moverNodo(estructura: Estructura, id: string, direccion: -1 | 1): Estructura {
  const padre = padreDe(estructura.propiedades, id)
  if (padre === undefined) return estructura
  return {
    propiedades: enLista(estructura.propiedades, padre, (lista) => {
      const indice = lista.findIndex((nodo) => nodo.id === id)
      const destino = indice + direccion
      if (indice < 0 || destino < 0 || destino >= lista.length) return lista
      const copia = [...lista]
      ;[copia[indice], copia[destino]] = [copia[destino], copia[indice]]
      return copia
    }),
  }
}

export function contarNodos(nodos: Nodo[]): number {
  return nodos.reduce((total, nodo) => total + 1 + contarNodos(hijosDe(nodo)), 0)
}

/** Árbol desde un JSON de ejemplo: solo nombres y anidación (los valores se asignan después). */
export function desdeJsonEjemplo(texto: string): Estructura {
  let datos: unknown
  try { datos = JSON.parse(texto) } catch (error) { throw new Error(`No es JSON válido: ${error instanceof Error ? error.message : 'revisa comas y comillas'}.`) }
  if (!datos || typeof datos !== 'object' || Array.isArray(datos)) throw new Error('El ejemplo debe ser un objeto JSON ({ … }).')
  const desdeValor = (valor: unknown, nombre: string, profundidad: number): Nodo => {
    if (profundidad > MAX_PROFUNDIDAD) throw new Error(`El ejemplo tiene más de ${MAX_PROFUNDIDAD} niveles de anidación.`)
    if (Array.isArray(valor)) {
      const lista = nuevoNodo('lista', nombre)
      // Solo el primer elemento como plantilla: los demás son repeticiones del mismo formato.
      return valor.length ? { ...lista, elementos: [desdeValor(valor[0], '', profundidad + 1)] } : lista
    }
    if (valor && typeof valor === 'object') return { ...nuevoNodo('objeto', nombre), propiedades: Object.entries(valor).map(([clave, hijo]) => desdeValor(hijo, clave, profundidad + 1)) }
    return nuevoNodo('valor', nombre)
  }
  const estructura = { propiedades: Object.entries(datos as Record<string, unknown>).map(([clave, valor]) => desdeValor(valor, clave, 1)) }
  if (contarNodos(estructura.propiedades) > MAX_NODOS) throw new Error(`El ejemplo pasa de ${MAX_NODOS} propiedades.`)
  return estructura
}

/** Ids de los campos asignados en cualquier parte del árbol. */
export function camposAsignados(nodos: Nodo[]): Set<string> {
  const usados = new Set<string>()
  const recorrer = (lista: Nodo[]) => lista.forEach((nodo) => {
    if (nodo.tipo === 'valor' && nodo.origen?.tipo === 'campo') usados.add(nodo.origen.campo)
    recorrer(hijosDe(nodo))
  })
  recorrer(nodos)
  return usados
}

/**
 * «Agregar campos nuevos de la plantilla»: una propiedad al final de la raíz por cada campo «del documento» que aún no
 * esté asignado en ningún lugar, con el nombre del campo y ya asignada a él. No cambia ni reordena lo que ya existe, y
 * no agrega un campo si ya hay en la raíz una propiedad con ese nombre. Los de la sección repetible no se agregan (van
 * dentro de una lista que la recorra).
 */
export function agregarCamposNuevos(estructura: Estructura, campos: CampoDisponible[]): { estructura: Estructura; agregados: string[] } {
  const usados = camposAsignados(estructura.propiedades)
  const nombres = new Set(estructura.propiedades.map((nodo) => nodo.nombre.trim()))
  const nuevos: Nodo[] = []
  for (const campo of campos) {
    const nombre = campo.nombre.trim().slice(0, 100)
    if (campo.alcance !== 'documento' || usados.has(campo.id) || !nombre || nombres.has(nombre)) continue
    if (contarNodos(estructura.propiedades) + nuevos.length >= MAX_NODOS) break
    nombres.add(nombre)
    nuevos.push({ ...nuevoNodo('valor', nombre), origen: { tipo: 'campo', campo: campo.id } })
  }
  return { estructura: nuevos.length ? { propiedades: [...estructura.propiedades, ...nuevos] } : estructura, agregados: nuevos.map((nodo) => nodo.nombre) }
}

// --- Revisión -----------------------------------------------------------------------------------------------

export type Problema = { id: string; ruta: string; texto: string; grave: boolean }

/** Errores (impiden guardar) y avisos del árbol, con la ruta de cada propiedad. */
export function revisar(estructura: Estructura, campos: CampoDisponible[], seccion: string | null): Problema[] {
  const problemas: Problema[] = []
  const porId = new Map(campos.map((campo) => [campo.id, campo]))
  const recorrer = (nodos: Nodo[], ruta: string, conNombre: boolean, enSeccion: boolean, profundidad: number) => {
    const vistos = new Set<string>()
    nodos.forEach((nodo, indice) => {
      const aqui = conNombre ? (ruta ? `${ruta}.${nodo.nombre || '(sin nombre)'}` : nodo.nombre || '(sin nombre)') : `${ruta}[${indice + 1}]`
      if (profundidad > MAX_PROFUNDIDAD) problemas.push({ id: nodo.id, ruta: aqui, texto: `Más de ${MAX_PROFUNDIDAD} niveles de anidación.`, grave: true })
      if (conNombre) {
        const nombre = nodo.nombre.trim()
        if (!nombre) problemas.push({ id: nodo.id, ruta: aqui, texto: 'La propiedad necesita un nombre.', grave: true })
        else if (vistos.has(nombre)) problemas.push({ id: nodo.id, ruta: aqui, texto: 'El nombre está repetido en este nivel.', grave: true })
        vistos.add(nombre)
      }
      if (nodo.tipo === 'valor') {
        const origen = nodo.origen ?? { tipo: 'ninguno' }
        if (origen.tipo === 'ninguno') problemas.push({ id: nodo.id, ruta: aqui, texto: 'Sin asignar: se enviará null.', grave: false })
        if (origen.tipo === 'campo') {
          const campo = porId.get(origen.campo)
          if (!campo) problemas.push({ id: nodo.id, ruta: aqui, texto: 'El campo asignado ya no existe en el tipo.', grave: false })
          else if (campo.alcance === 'movimiento' && !enSeccion) problemas.push({ id: nodo.id, ruta: aqui, texto: `«${campo.nombre}» es de ${seccion ?? 'la sección repetible'}: ponlo dentro de una lista que la recorra.`, grave: false })
        }
        if (origen.tipo === 'fijo' && origen.tipo_valor === 'numero' && Number.isNaN(Number(origen.valor.replace(/,/g, '')))) problemas.push({ id: nodo.id, ruta: aqui, texto: `«${origen.valor}» no es un número.`, grave: true })
        if (origen.tipo === 'fijo' && origen.tipo_valor === 'booleano' && !['true', 'false'].includes(origen.valor.toLowerCase())) problemas.push({ id: nodo.id, ruta: aqui, texto: 'Un verdadero/falso debe ser true o false.', grave: true })
      }
      if (nodo.tipo === 'lista') {
        if (nodo.recorre_seccion && (nodo.elementos ?? []).length !== 1) problemas.push({ id: nodo.id, ruta: aqui, texto: 'Una lista que recorre la sección lleva exactamente un elemento (el que se repite por fila).', grave: true })
        if (nodo.recorre_seccion && enSeccion) problemas.push({ id: nodo.id, ruta: aqui, texto: 'No puede recorrer la sección dentro de otra lista que ya la recorre.', grave: true })
        if (!nodo.recorre_seccion && !(nodo.elementos ?? []).length) problemas.push({ id: nodo.id, ruta: aqui, texto: 'Lista vacía: se enviará [].', grave: false })
        recorrer(nodo.elementos ?? [], aqui, false, enSeccion || Boolean(nodo.recorre_seccion), profundidad + 1)
      }
      if (nodo.tipo === 'objeto') recorrer(nodo.propiedades ?? [], aqui, true, enSeccion, profundidad + 1)
    })
  }
  recorrer(estructura.propiedades, '', true, false, 1)
  if (contarNodos(estructura.propiedades) > MAX_NODOS) problemas.push({ id: '', ruta: '', texto: `La estructura pasa de ${MAX_NODOS} propiedades.`, grave: true })
  return problemas
}

// --- Vista previa en vivo (marcadores) ---------------------------------------------------------------------

export function valorFijo(origen: Extract<Origen, { tipo: 'fijo' }>): unknown {
  if (origen.tipo_valor === 'nulo') return null
  if (origen.tipo_valor === 'numero') { const numero = Number(origen.valor.replace(/,/g, '')); return Number.isNaN(numero) ? origen.valor : numero }
  if (origen.tipo_valor === 'booleano') return origen.valor.toLowerCase() === 'true'
  return origen.valor
}

/** El cuerpo con marcadores: un campo es "<Nombre del campo>", un dato del sistema "<Fecha de envío>". */
export function conMarcadores(estructura: Estructura, campos: CampoDisponible[], sistema: OpcionSistema[]): Record<string, unknown> {
  const nombreCampo = new Map(campos.map((campo) => [campo.id, campo.nombre]))
  const nombreSistema = new Map(sistema.map((dato) => [dato.id, dato.nombre]))
  const evaluar = (nodo: Nodo): unknown => {
    if (nodo.tipo === 'objeto') return Object.fromEntries((nodo.propiedades ?? []).map((hijo) => [hijo.nombre, evaluar(hijo)]))
    if (nodo.tipo === 'lista') return (nodo.elementos ?? []).map(evaluar)
    const origen = nodo.origen ?? { tipo: 'ninguno' }
    if (origen.tipo === 'campo') return `<${nombreCampo.get(origen.campo) ?? origen.campo}>`
    if (origen.tipo === 'sistema') return `<${nombreSistema.get(origen.dato) ?? origen.dato}>`
    if (origen.tipo === 'fijo') return valorFijo(origen)
    return null
  }
  return Object.fromEntries(estructura.propiedades.map((nodo) => [nodo.nombre, evaluar(nodo)]))
}

const etiqueta = (nombre: string) => { const limpio = nombre.trim().replace(/[^A-Za-z0-9_.-]/g, '_') || 'campo'; return /^[A-Za-z_]/.test(limpio) ? limpio : `_${limpio}` }
const escapar = (texto: string) => texto.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')

function xmlDe(nombre: string, valor: unknown, sangria: string): string[] {
  const tag = etiqueta(nombre)
  if (Array.isArray(valor)) return valor.flatMap((elemento) => xmlDe(nombre, elemento, sangria))
  if (valor && typeof valor === 'object') {
    const entradas = Object.entries(valor as Record<string, unknown>)
    if (!entradas.length) return [`${sangria}<${tag}/>`]
    return [`${sangria}<${tag}>`, ...entradas.flatMap(([clave, hijo]) => xmlDe(clave, hijo, `${sangria}  `)), `${sangria}</${tag}>`]
  }
  const texto = valor === null || valor === undefined ? '' : escapar(String(valor))
  return [texto ? `${sangria}<${tag}>${texto}</${tag}>` : `${sangria}<${tag}/>`]
}

/** Mismo XML que arma el backend (conectores.a_xml): una lista repite la etiqueta de su propiedad. */
export function aXml(valor: Record<string, unknown>, raiz = 'Documento'): string {
  return ['<?xml version="1.0" encoding="UTF-8"?>', ...xmlDe(raiz, valor, '')].join('\n')
}

export const ESTRUCTURA_VACIA: Estructura = { propiedades: [] }
