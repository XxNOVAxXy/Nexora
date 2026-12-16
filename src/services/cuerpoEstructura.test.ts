import { describe, expect, it } from 'vitest'
import { agregarCamposNuevos, agregarNodo, aXml, buscar, cambiarNodo, conMarcadores, desdeJsonEjemplo, moverNodo, nuevoNodo, quitarNodo, revisar, type CampoDisponible, type Estructura, type Nodo } from './cuerpoEstructura'

const campos: CampoDisponible[] = [
  { id: 'c-nombre', nombre: 'Nombre', alcance: 'documento', grupo: 'Datos del documento' },
  { id: 'c-cob', nombre: 'Cobertura', alcance: 'movimiento', grupo: 'Coberturas' },
]
const sistema = [{ id: 'fecha_envio' as const, nombre: 'Fecha de envío' }]
const valor = (id: string, nombre: string, origen: Nodo['origen'], obligatorio = false): Nodo => ({ id, nombre, tipo: 'valor', origen, obligatorio })

describe('estructura del cuerpo', () => {
  it('agrega, cambia, mueve y quita nodos (también anidados)', () => {
    let estructura: Estructura = { propiedades: [] }
    const datos = { ...nuevoNodo('objeto', 'Datos'), id: 'd' }
    estructura = agregarNodo(estructura, null, { ...nuevoNodo('valor', 'A'), id: 'a' })
    estructura = agregarNodo(estructura, null, datos)
    estructura = agregarNodo(estructura, 'd', { ...nuevoNodo('valor', 'X'), id: 'x' })
    estructura = agregarNodo(estructura, 'd', { ...nuevoNodo('valor', 'Y'), id: 'y' })
    estructura = cambiarNodo(estructura, 'y', { nombre: 'RFC' })
    estructura = moverNodo(estructura, 'y', -1)
    expect(buscar(estructura.propiedades, 'd')?.propiedades?.map((nodo) => nodo.nombre)).toEqual(['RFC', 'X'])
    estructura = moverNodo(estructura, 'd', -1)
    expect(estructura.propiedades.map((nodo) => nodo.id)).toEqual(['d', 'a'])
    estructura = quitarNodo(estructura, 'x')
    expect(buscar(estructura.propiedades, 'x')).toBeNull()
    // Cambiar el tipo conserva id y nombre y arma lo que necesita el tipo nuevo.
    estructura = cambiarNodo(estructura, 'a', { tipo: 'lista' })
    expect(buscar(estructura.propiedades, 'a')).toMatchObject({ id: 'a', nombre: 'A', tipo: 'lista', elementos: [] })
  })

  it('desde un JSON de ejemplo: solo nombres y anidación; de una lista toma el primer elemento', () => {
    const estructura = desdeJsonEjemplo('{"Nombre": "x", "Poliza": 1, "Tipo": ["Activo"], "Datos": {"RFC": null}, "Coberturas": [{"Nombre": "a", "Suma": 1}, {"Nombre": "b"}]}')
    const forma = (nodo: Nodo): unknown => ({ n: nodo.nombre, t: nodo.tipo, h: [...(nodo.propiedades ?? []), ...(nodo.elementos ?? [])].map(forma) })
    expect(estructura.propiedades.map(forma)).toEqual([
      { n: 'Nombre', t: 'valor', h: [] }, { n: 'Poliza', t: 'valor', h: [] }, { n: 'Tipo', t: 'lista', h: [{ n: '', t: 'valor', h: [] }] },
      { n: 'Datos', t: 'objeto', h: [{ n: 'RFC', t: 'valor', h: [] }] },
      { n: 'Coberturas', t: 'lista', h: [{ n: '', t: 'objeto', h: [{ n: 'Nombre', t: 'valor', h: [] }, { n: 'Suma', t: 'valor', h: [] }] }] },
    ])
    expect(estructura.propiedades[0].origen).toEqual({ tipo: 'ninguno' })
    expect(() => desdeJsonEjemplo('[1]')).toThrow('objeto JSON')
    expect(() => desdeJsonEjemplo('{mal')).toThrow('No es JSON válido')
  })

  it('vista previa con marcadores en JSON y en XML', () => {
    const estructura: Estructura = { propiedades: [
      valor('1', 'Nombre', { tipo: 'campo', campo: 'c-nombre' }), valor('2', 'Enviado', { tipo: 'sistema', dato: 'fecha_envio' }),
      { id: '3', nombre: 'Tipo', tipo: 'lista', elementos: [valor('4', '', { tipo: 'fijo', valor: 'Activo', tipo_valor: 'texto' })] },
      valor('5', 'Prima', { tipo: 'fijo', valor: '12.5', tipo_valor: 'numero' }), valor('6', 'Nada', { tipo: 'ninguno' }),
    ] }
    const vista = conMarcadores(estructura, campos, sistema)
    expect(vista).toEqual({ Nombre: '<Nombre>', Enviado: '<Fecha de envío>', Tipo: ['Activo'], Prima: 12.5, Nada: null })
    const xml = aXml(vista, 'Poliza')
    expect(xml).toContain('<Poliza>')
    expect(xml).toContain('<Nombre>&lt;Nombre&gt;</Nombre>')
    expect(xml).toContain('<Tipo>Activo</Tipo>')
    expect(xml).toContain('<Nada/>')
  })

  it('revisa nombres, listas que recorren la sección y campos fuera de su sección', () => {
    const estructura: Estructura = { propiedades: [
      valor('1', '', { tipo: 'ninguno' }), valor('2', 'A', { tipo: 'campo', campo: 'c-cob' }), valor('3', 'A', { tipo: 'fijo', valor: 'x', tipo_valor: 'numero' }),
      { id: '4', nombre: 'Coberturas', tipo: 'lista', recorre_seccion: true, elementos: [valor('5', '', { tipo: 'campo', campo: 'c-cob' })] },
      { id: '6', nombre: 'Mal', tipo: 'lista', recorre_seccion: true, elementos: [] },
    ] }
    const problemas = revisar(estructura, campos, 'Coberturas')
    const de = (id: string) => problemas.filter((problema) => problema.id === id).map((problema) => [problema.grave, problema.texto])
    expect(de('1')).toEqual([[true, 'La propiedad necesita un nombre.'], [false, 'Sin asignar: se enviará null.']])
    expect(de('2')[0][1]).toContain('dentro de una lista')
    expect(de('3').map(([grave]) => grave)).toEqual([true, true])
    expect(de('5')).toEqual([])
    expect(de('6')[0][0]).toBe(true)
  })

  it('agregar campos nuevos de la plantilla: solo los que faltan, al final, sin pisar lo ya asignado', () => {
    const plantilla: CampoDisponible[] = [...campos, { id: 'c-poliza', nombre: 'Póliza', alcance: 'documento', grupo: 'Datos del documento' },
      { id: 'c-fecha', nombre: 'Fecha', alcance: 'documento', grupo: 'Datos del documento' }]
    const actual: Estructura = { propiedades: [
      valor('1', 'nombre_asegurado', { tipo: 'campo', campo: 'c-nombre' }, true),
      { id: '2', nombre: 'Datos', tipo: 'objeto', propiedades: [valor('3', 'num_poliza', { tipo: 'campo', campo: 'c-poliza' })] },
      valor('4', 'Fecha', { tipo: 'fijo', valor: 'hoy', tipo_valor: 'texto' }),
    ] }
    const { estructura, agregados } = agregarCamposNuevos(actual, plantilla)
    // Nombre y Póliza ya están asignados (aunque sea anidado); «Fecha» ya existe como nombre; Cobertura es de la sección.
    expect(agregados).toEqual([])
    expect(estructura).toBe(actual)
    const otro = agregarCamposNuevos({ propiedades: actual.propiedades.slice(0, 2) }, plantilla)
    expect(otro.agregados).toEqual(['Fecha'])
    expect(otro.estructura.propiedades.slice(0, 2)).toEqual(actual.propiedades.slice(0, 2))
    expect(otro.estructura.propiedades[2]).toMatchObject({ nombre: 'Fecha', tipo: 'valor', origen: { tipo: 'campo', campo: 'c-fecha' } })
    expect(agregarCamposNuevos({ propiedades: [] }, plantilla).agregados).toEqual(['Nombre', 'Póliza', 'Fecha'])
  })
})
