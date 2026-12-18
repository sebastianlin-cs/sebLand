import type { Activity } from './activity'
import type { Project, Thread } from './contracts'
import type { WorkspacePrefs } from './preferences'
import { threadDraft } from './drafts'

export type View = { project: string; thread: string | null; request?: string }
export type History = { back: View[]; forward: View[] }
export type Direction = keyof History
export type LibrarySection = 'recent' | 'archived' | 'closed'

export function toggleId(ids: string[], id: string) {
  return ids.includes(id) ? ids.filter((value) => value !== id) : [id, ...ids]
}

export function moveProject(projects: Project[], id: string, delta: -1 | 1) {
  const ids = projects.map((item) => item.id)
  const index = ids.indexOf(id)
  const target = index + delta
  if (index >= 0 && ids[target]) [ids[index], ids[target]] = [ids[target], ids[index]]
  return ids
}

export function workspaceIndex(projects: Project[], threads: Thread[], prefs: WorkspacePrefs) {
  const rank = new Map(prefs.projectOrder.map((id, index) => [id, index]))
  const ordered = [...projects].sort((a, b) =>
    (rank.get(a.id) ?? rank.size) - (rank.get(b.id) ?? rank.size))
  const closed = new Set(prefs.closed)
  const archived = new Set(prefs.archived)
  const visible = ordered.filter((project) => !closed.has(project.id))
  const available = new Set(visible.map((item) => item.id))
  const active = threads.filter((t) => !archived.has(t.id))
    .sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at) || a.id.localeCompare(b.id))
  const recent = active.filter((t) => available.has(t.project))
  const byId = new Map(active.map((item) => [item.id, item]))
  function resume(project: string): View {
    const saved = byId.get(prefs.lastThreads[project])
    const thread = saved?.project === project ? saved : active.find((item) => item.project === project)
    return { project, thread: thread?.id ?? null }
  }
  function valid(view: View) {
    return available.has(view.project) && (view.thread ? byId.get(view.thread)?.project === view.project : !resume(view.project).thread)
  }
  function resolve(selected: View | null): View | null {
    if (selected && available.has(selected.project)) return valid(selected) ? selected : resume(selected.project)
    return first ? resume(first.id) : null
  }
  function showActivity(row: Activity) {
    // Hiding an idle chat never suppresses a request, task, failure or later background run.
    return 'task' in row || row.group !== 'other' || row.thread.status !== 'idle'
      || (!closed.has(row.project.id) && !archived.has(row.thread.id))
  }
  const first = visible.find((p) => p.id === prefs.lastProject) ?? visible[0]
  return {
    ordered, visible, recent, valid, resume, showActivity, resolve,
    closed: ordered.filter((item) => closed.has(item.id)),
    archived: threads.filter((item) => archived.has(item.id)).sort((a, b) =>
      Date.parse(b.updated_at) - Date.parse(a.updated_at) || a.id.localeCompare(b.id)),
  }
}

export type WorkspaceIndex = ReturnType<typeof workspaceIndex>

export function remember(prefs: WorkspacePrefs, next: View): WorkspacePrefs {
  return {
    ...prefs, lastProject: next.project,
    lastThreads: next.thread ? { ...prefs.lastThreads, [next.project]: next.thread } : prefs.lastThreads,
    archived: prefs.archived.filter((id) => id !== next.thread),
    closed: prefs.closed.filter((id) => id !== next.project),
    collapsed: prefs.collapsed.filter((id) => id !== next.project),
  }
}

function sameView(a: View | null, b: View) {
  return a?.project === b.project && a.thread === b.thread
}

// Removing a project can turn A → B → A into A → A, trapping Back on the current page.
export function historyFor(trail: History, view: View | null, index: WorkspaceIndex): History {
  function filter(entries: View[]) {
    const kept: View[] = []
    for (const entry of entries) {
      if (index.valid(entry) && !sameView(kept.at(-1) ?? view, entry)) kept.push(entry)
    }
    return kept
  }
  return { back: filter(trail.back), forward: filter(trail.forward) }
}

// Never replay an old confirmation focus or reopen something from the archive via Back.
export function navigate(history: History, current: View | null, next: View, direction?: Direction): History {
  if (!current || sameView(current, next)) return history
  const entry = { project: current.project, thread: current.thread }
  if (direction === 'back') return { back: history.back.slice(1), forward: [entry, ...history.forward] }
  return { back: [entry, ...history.back].slice(0, 80), forward: direction ? history.forward.slice(1) : [] }
}

export function protectedWork(thread: Thread) {
  if (thread.status === 'running' || thread.orchestrator?.status === 'thinking') return '会话仍在运行'
  if (thread.status === 'waiting' || thread.orchestrator?.pending.length) return '还有待处理的请求'
  const state = threadDraft(thread.id).read()
  if (state.busy) return '消息正在发送'
  if (state.draft.text.trim()) return '还有未发送的草稿'
  return ''
}

export function defaultTitle(threads: Thread[], project: string) {
  const used = new Set(threads.filter((t) => t.project === project).map((t) => t.title))
  let title = '新会话'
  for (let n = 2; used.has(title); n++) title = '新会话 ' + n
  return title
}

export function libraryMatches(query: string, project: Project, thread?: Thread) {
  const fields = [project.name, project.path, project.id, thread?.title, thread?.branch, thread?.workdir,
    thread?.id, thread && (thread.mode === 'worktree' ? '独立 worktree' : '项目目录'),
    ...Object.keys(thread?.agents ?? {})].join(' ').toLowerCase()
  return query.toLowerCase().trim().split(/\s+/).every((term) => fields.includes(term))
}
