import { createReadStream, existsSync, readdirSync, readFileSync } from 'node:fs'
import { basename, join, resolve } from 'node:path'
import { defineConfig, loadEnv, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'

/** Sirve (en desarrollo) y copia (en el build) las fuentes estándar y los wasm de pdf.js bajo /pdfjs/. */
function recursosPdfjs(): Plugin {
  const carpetas = ['standard_fonts', 'wasm'].map((nombre) => ({ nombre, ruta: resolve('node_modules/pdfjs-dist', nombre) }))
  return {
    name: 'nexora-recursos-pdfjs',
    configureServer(server) {
      for (const { nombre, ruta } of carpetas) {
        server.middlewares.use(`/pdfjs/${nombre}/`, (req, res, next) => {
          const archivo = join(ruta, basename(decodeURIComponent((req.url ?? '').split('?')[0])))
          if (!existsSync(archivo)) return next()
          res.setHeader('Content-Type', archivo.endsWith('.wasm') ? 'application/wasm' : archivo.endsWith('.js') ? 'text/javascript' : 'application/octet-stream')
          createReadStream(archivo).pipe(res)
        })
      }
    },
    generateBundle() {
      for (const { nombre, ruta } of carpetas) {
        for (const archivo of readdirSync(ruta)) {
          if (archivo.startsWith('LICENSE')) continue
          this.emitFile({ type: 'asset', fileName: `pdfjs/${nombre}/${archivo}`, source: readFileSync(join(ruta, archivo)) })
        }
      }
    },
  }
}

/** Pone el nombre del producto (src/compartido/marca.json) en el <title> y los metadatos de index.html. */
function nombreProducto(): Plugin {
  const nombre = (JSON.parse(readFileSync(resolve('src/compartido/marca.json'), 'utf-8')) as { nombre_producto: string }).nombre_producto
  const escapado = nombre.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/"/g, '&quot;')
  return { name: 'nombre-producto', transformIndexHtml: (html) => html.replaceAll('%NOMBRE_PRODUCTO%', escapado) }
}

/**
 * VITE_API_URL solo puede ser una ruta relativa (ver src/services/apiBase.ts). Una URL absoluta (p. ej. la del puerto
 * del backend en un .env viejo) no se incrusta en el build: el frontend usa /api del mismo origen (Apache o Vite).
 */
function apiUrlDelBuild(mode: string): string {
  const valor = (loadEnv(mode, process.cwd(), 'VITE_').VITE_API_URL ?? '').trim()
  if (!valor || (valor.startsWith('/') && !valor.startsWith('//'))) return valor
  console.warn(`[nexora] VITE_API_URL=${valor} no es una ruta relativa: se ignora y el frontend usará /api del mismo origen.`)
  return ''
}

export default defineConfig(({ mode }) => ({
  plugins: [react(), recursosPdfjs(), nombreProducto()],
  define: {
    'import.meta.env.VITE_API_URL': JSON.stringify(apiUrlDelBuild(mode)),
  },
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
}))
