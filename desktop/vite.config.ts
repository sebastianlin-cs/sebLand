import { request } from 'node:http'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import type { Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import { backendExitMessage, findBackendEnvironment, startBackend } from './electron/backend.ts'

function localBackend(): Plugin {
  return {
    name: 'sebland-local-backend',
    apply: 'serve',
    async configureServer(server) {
      const env = await findBackendEnvironment()
      const executable = process.env.SEBLAND_DESKTOP_BACKEND ||
        fileURLToPath(new URL('./mock/sebland-mock', import.meta.url))
      const service = startBackend(executable, undefined, env)
      server.httpServer?.once('close', () => { void service.stop() })
      let handshake
      try {
        handshake = await service.ready
      } catch (error) {
        await service.stop()
        throw new Error([String(error), service.stderr()].filter(Boolean).join('\n'))
      }
      const { port, token } = handshake
      let failed = ''
      void service.exit.then((result) => {
        failed = [backendExitMessage(result), service.stderr()].filter(Boolean).join('\n')
      })
      server.middlewares.use((incoming, response, next) => {
        const url = incoming.url ?? '/'
        if (!/^\/api(?:\/|\?|$)/.test(url) &&
            (process.env.SEBLAND_DESKTOP_BACKEND || !url.startsWith('/__mock/'))) return next()
        const reject = (status: number, code: string, message: string) => {
          response.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' })
          response.end(JSON.stringify({ error: { code, message } }))
        }
        const address = server.httpServer?.address()
        const host = address && typeof address === 'object' ? `127.0.0.1:${address.port}` : ''
        if (incoming.headers.host !== host ||
            (incoming.headers.origin && incoming.headers.origin !== `http://${host}`)) {
          reject(403, 'forbidden', '请求的 Host 或 Origin 不合规。')
          return
        }
        if (failed) {
          reject(502, 'internal', failed)
          return
        }
        const headers = { ...incoming.headers, host: `127.0.0.1:${port}`, authorization: `Bearer ${token}` }
        delete headers.origin
        const outgoing = request({ host: '127.0.0.1', port, method: incoming.method, path: url, headers },
          (upstream) => {
            response.writeHead(upstream.statusCode ?? 502, upstream.headers)
            response.flushHeaders()
            upstream.on('error', () => response.destroy())
            upstream.pipe(response)
          })
        outgoing.on('error', () => {
          if (response.headersSent) response.destroy()
          else reject(502, 'internal', '无法连接本地服务。')
        })
        response.on('close', () => outgoing.destroy())
        incoming.pipe(outgoing)
      })
    },
  }
}

const strictCsp: Plugin = {
  name: 'sebland-csp',
  apply: 'build',
  transformIndexHtml: {
    order: 'pre',
    handler: () => [{
      tag: 'meta',
      attrs: {
        'http-equiv': 'Content-Security-Policy',
        content: "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-src 'none'; form-action 'self'",
      },
      injectTo: 'head-prepend',
    }],
  },
}

export default defineConfig({
  plugins: [react(), localBackend(), strictCsp],
  server: {
    host: '127.0.0.1',
    cors: false,
    fs: { strict: true },
    watch: { ignored: ['**/dist-electron/**', '**/release/**'] },
  },
})
