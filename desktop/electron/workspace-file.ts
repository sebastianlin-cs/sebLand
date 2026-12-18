import { createHash, randomUUID } from 'node:crypto'
import { realpathSync } from 'node:fs'
import { lstat, mkdir, readFile, rename, rm, writeFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import { basename, dirname, isAbsolute, join } from 'node:path'
import { checkedPrefs, emptyPrefs } from './workspace-prefs.js'

// Match the backend's resolved home even before the first project creates the directory.
function canonicalHome(path: string): string {
  try {
    return realpathSync.native(path)
  } catch {
    const parent = dirname(path)
    return parent === path ? path : join(canonicalHome(parent), basename(path))
  }
}

// Ports, tokens and executable paths can change between launches of the same workspace.
export function workspaceFile(userData: string, env: NodeJS.ProcessEnv, dev: boolean) {
  const backend = env.SEBLAND_DESKTOP_BACKEND || (dev ? 'sebland-mock' : 'sebland')
  const home = env.SEBLAND_HOME || '~/.sebland'
  const expanded = home.replace(/^~(?=\/|$)/, () => env.HOME || homedir())
  // Preserve '..' until the symlink preceding it has been resolved, as pathlib does.
  const directory = isAbsolute(expanded) ? expanded : process.cwd() + '/' + expanded
  const source = basename(backend) === 'sebland-mock' ? 'mock' : dev ? 'dev' : 'desktop'
  const namespace = createHash('sha256').update(canonicalHome(directory)).digest('hex').slice(0, 24)
  const file = join(userData, `workspace-v1-${source}-${namespace}.json`)
  let writes = Promise.resolve()

  async function load() {
    await writes
    try {
      const info = await lstat(file)
      if (!info.isFile() || info.size > 2 * 1024 * 1024) throw new Error()
      return checkedPrefs(JSON.parse(await readFile(file, 'utf8')))
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code === 'ENOENT') return emptyPrefs()
      throw new Error('无法读取工作区偏好。')
    }
  }

  async function save(value: unknown) {
    const data = JSON.stringify(checkedPrefs(value))
    const operation = writes.then(async () => {
      await mkdir(userData, { recursive: true, mode: 0o700 })
      const temporary = `${file}.${randomUUID()}.tmp`
      try {
        await writeFile(temporary, data, { flag: 'wx', mode: 0o600 })
        await rename(temporary, file)
      } catch (error) {
        await rm(temporary, { force: true })
        throw error
      }
    })
    // Report the error to this caller, but leave the queue usable for the next edit.
    writes = operation.catch(() => {})
    return operation.catch(() => { throw new Error('无法保存工作区偏好。') })
  }

  return { load, save, drain: () => writes }
}
