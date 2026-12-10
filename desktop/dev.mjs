import { spawn } from 'node:child_process'
import { once } from 'node:events'
import electron from 'electron'
import { createServer } from 'vite'

const server = await createServer()
let client
try {
  await server.listen()
  server.printUrls()
  const address = server.resolvedUrls.local[0]
  if (process.argv.includes('--browser')) {
    await new Promise((resolve) => {
      process.once('SIGINT', resolve)
      process.once('SIGTERM', resolve)
    })
  } else {
    client = spawn(electron, ['.', ...process.argv.slice(2)], {
      stdio: 'inherit',
      env: { ...process.env, SEBLAND_DESKTOP_DEV_URL: address },
    })
    const terminate = () => client.kill('SIGTERM')
    process.once('SIGINT', terminate)
    process.once('SIGTERM', terminate)
    const [code] = await once(client, 'exit')
    process.exitCode = code ?? 0
  }
} finally {
  await server.close()
}
