import { execFile, spawn } from 'node:child_process'
import { homedir } from 'node:os'
import { delimiter, join } from 'node:path'
import { StringDecoder } from 'node:string_decoder'

export type Handshake = { port: number; token: string }
export type BackendExit = { code: number | null; signal: string | null; error?: string }

export function findBackendEnvironment(): Promise<NodeJS.ProcessEnv> {
  const inherited = { ...process.env }
  return new Promise((resolve) => {
    execFile(inherited.SHELL || '/bin/zsh', ['-ilc', 'env'], { timeout: 3000, killSignal: 'SIGKILL' },
      (error, stdout) => {
        const entries = new Map(stdout.split(/\r?\n/).flatMap((line) => {
          const index = line.indexOf('=')
          const key = line.slice(0, index)
          return key === 'PATH' || key === 'SEBLAND_HOME' ? [[key, line.slice(index + 1)]] : []
        }))
        const fallback = [join(homedir(), '.local', 'bin'), inherited.PATH].filter(Boolean).join(delimiter)
        const result: NodeJS.ProcessEnv = { ...inherited, PATH: (!error && entries.get('PATH')) || fallback }
        const stateHome = !error && entries.get('SEBLAND_HOME')
        if (stateHome) result.SEBLAND_HOME = stateHome
        resolve(result)
      })
  })
}

export function startBackend(executable: string, ui: string | undefined, env: NodeJS.ProcessEnv) {
  const child = spawn(executable, ui ? ['serve', '--ui', ui] : ['serve'], {
    env,
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  let closed = false
  let spawnError: string | undefined
  let stderr = ''
  const decoder = new StringDecoder('utf8')
  child.stderr.on('data', (chunk: Buffer) => {
    stderr = (stderr + decoder.write(chunk)).slice(-8192)
  })

  const exit = new Promise<BackendExit>((resolve) => {
    child.once('error', (error) => { spawnError = error.message })
    child.once('close', (code, signal) => {
      closed = true
      stderr = (stderr + decoder.end()).slice(-8192)
      resolve({ code, signal, error: spawnError })
    })
  })

  const ready = new Promise<Handshake>((resolve, reject) => {
    let firstLine = ''
    const timer = setTimeout(() => finish(new Error('等待后端握手超过 10 秒。')), 10_000)
    function finish(value: Error | Handshake) {
      clearTimeout(timer)
      child.stdout.off('data', readHandshake)
      if (value instanceof Error) reject(value)
      else resolve(value)
    }
    function readHandshake(chunk: string) {
      firstLine += chunk
      const newline = firstLine.indexOf('\n')
      if (newline < 0 && firstLine.length < 16_384) return
      try {
        if (newline < 0 || newline > 16_384) throw new Error()
        const { port, token } = JSON.parse(firstLine.slice(0, newline)) as Handshake
        if (!Number.isInteger(port) || port < 1 || port > 65535 ||
            typeof token !== 'string' || !/^[a-f0-9]{64}$/i.test(token)) throw new Error()
        finish({ port, token })
      } catch {
        finish(new Error('后端第一行不是有效的握手 JSON。'))
      }
    }
    child.stdout.setEncoding('utf8')
    child.stdout.on('data', readHandshake)
    void exit.then((result) => finish(new Error(backendExitMessage(result, '后端在握手前退出'))))
  })

  return {
    ready,
    exit,
    stderr: () => stderr.trimEnd().split(/\r?\n/).slice(-12).join('\n'),
    async stop() {
      if (closed) return
      child.kill('SIGTERM')
      const timeout = setTimeout(() => {
        child.kill('SIGKILL')
        child.stdout.destroy()
        child.stderr.destroy()
      }, 3000)
      try {
        await exit
      } finally {
        clearTimeout(timeout)
      }
    },
  }
}

export function backendExitMessage(result: BackendExit, prefix = '后端已退出'): string {
  return `${prefix}（${result.error ?? result.signal ?? `退出码 ${result.code}`}）。`
}
