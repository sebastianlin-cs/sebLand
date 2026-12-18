// Shared by the renderer and the main process. Keep this module free of Node/Electron imports.
export interface WorkspacePrefs {
  pinned: string[]
  archived: string[]
  closed: string[]
  projectOrder: string[]
  collapsed: string[]
  lastProject: string | null
  lastThreads: Record<string, string>
}

export function emptyPrefs(): WorkspacePrefs {
  return { pinned: [], archived: [], closed: [], projectOrder: [], collapsed: [], lastProject: null, lastThreads: {} }
}

const limit = 20_000
const fields = new Set(Object.keys(emptyPrefs()))

function record(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && Object.getPrototypeOf(value) === Object.prototype
}

function id(value: unknown): value is string {
  return typeof value === 'string' && /^[0-9a-f]{8}$/.test(value)
}

function invalid(): never {
  throw new Error('工作区偏好格式无效。')
}

function ids(value: unknown): string[] {
  if (!Array.isArray(value) || value.length > limit) invalid()
  const unique = [...new Set<unknown>(value)]
  if (!unique.every(id)) invalid()
  return unique
}

// Never stringify the caller's object. Only validated project/thread IDs may cross the storage boundary.
export function checkedPrefs(value: unknown): WorkspacePrefs {
  if (!record(value) || Object.keys(value).some((key) => !fields.has(key))) invalid()
  const { lastProject, lastThreads } = value
  if ((lastProject !== null && !id(lastProject)) || !record(lastThreads)) invalid()
  const entries = Object.entries(lastThreads)
  if (entries.length > limit) invalid()
  const recent: Record<string, string> = {}
  for (const [project, thread] of entries) {
    if (!id(project) || !id(thread)) invalid()
    recent[project] = thread
  }
  return {
    pinned: ids(value.pinned), archived: ids(value.archived), closed: ids(value.closed),
    projectOrder: ids(value.projectOrder), collapsed: ids(value.collapsed),
    lastProject, lastThreads: recent,
  }
}
