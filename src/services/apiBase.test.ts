import { describe, expect, it } from 'vitest'
import { resolverApiUrl } from './apiBase'

describe('resolverApiUrl', () => {
  it('en desarrollo siempre usa el proxy de Vite', () => {
    expect(resolverApiUrl('http://localhost:8000/api', true)).toBe('/api')
  })

  it('en producción usa /api del mismo origen por defecto', () => {
    expect(resolverApiUrl(undefined, false)).toBe('/api')
    expect(resolverApiUrl('', false)).toBe('/api')
  })

  it('ignora URLs absolutas para que el build no quede amarrado a localhost', () => {
    expect(resolverApiUrl('http://localhost:8000/api', false)).toBe('/api')
    expect(resolverApiUrl('https://otro.ejemplo/api', false)).toBe('/api')
    expect(resolverApiUrl('//otro.ejemplo/api', false)).toBe('/api')
  })

  it('respeta una subruta relativa y quita la barra final', () => {
    expect(resolverApiUrl('/nexora/api/', false)).toBe('/nexora/api')
  })
})
