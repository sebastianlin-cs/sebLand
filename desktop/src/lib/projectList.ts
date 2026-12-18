import type { Project, Thread } from './contracts'

export function groupThreads(projects: Project[], threads: Thread[], pinned: string[]) {
  const groups = new Map(projects.map((project) => [project.id, { project, items: [] as Thread[] }]))
  const pins = new Set(pinned)
  const byId = new Map<string, { project: Project; thread: Thread }>()
  for (const thread of threads) {
    const group = groups.get(thread.project)
    if (!group) continue
    if (pins.has(thread.id)) byId.set(thread.id, { project: group.project, thread })
    else group.items.push(thread)
  }
  for (const { items } of groups.values()) {
    items.sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at) || a.id.localeCompare(b.id))
  }
  const favorites = [...pins].flatMap((id) => byId.get(id) ?? [])
  return { groups: [...groups.values()], favorites }
}

export function needsAttention(thread: Thread) {
  return thread.status === 'waiting' || !!thread.orchestrator?.pending.length || !!thread.orchestrator?.error
}

export function isRunning(thread: Thread) {
  return thread.status === 'running' || thread.orchestrator?.status === 'thinking'
}

export function recentThreads(items: Thread[], current: string | null, hasDraft: (id: string) => boolean) {
  return items.filter((thread, index) =>
    index < 6 || thread.id === current || needsAttention(thread) || isRunning(thread) || hasDraft(thread.id))
}
