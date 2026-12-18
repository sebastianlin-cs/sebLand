import type { Project, Request, TaskSummary, Thread } from './contracts'
import { stageLabels, taskLabels } from './contracts'

export type TaskLists = Record<string, TaskSummary[]>
export type ActivityFilter = 'all' | 'attention' | 'running' | 'tasks'
type Group = 'attention' | 'running' | 'other'
type Source = { thread: Thread; request?: Request } | { task: TaskSummary }
export type Activity = Source & {
  id: string
  project: Project
  group: Group
  label: string
  title: string
  subtitle: string
  time: string
  failed?: boolean
}

export function destination(project: Project, thread: Thread, target: 'project' | 'thread') {
  return target === 'project' || thread.mode === 'project'
    ? { label: '项目目录', path: project.path }
    : { label: '独立 worktree', path: thread.workdir }
}

const priority = { attention: 0, running: 1, other: 2 }

export function activityRows(projects: Project[], threads: Thread[], tasks: TaskLists): Activity[] {
  const rows: Activity[] = []
  const byId = new Map(projects.map((project) => [project.id, project]))
  for (const thread of threads) {
    const project = byId.get(thread.project)
    if (!project) continue
    const pending = thread.orchestrator?.pending ?? []
    for (const request of pending) {
      const confirm = request.kind === 'confirm'
      rows.push({
        id: thread.id + '/' + request.id, thread, request, project, group: 'attention',
        label: confirm ? '待确认' : '待回答', time: request.created_at,
        title: confirm ? request.instructions : request.question,
        subtitle: confirm ? `${thread.title} · @${request.agent} · ${destination(project, thread, request.workdir).label}` : thread.title,
      })
    }
    // A pending card can coexist with another running agent. A waiting task already has its own row.
    const running = thread.status === 'running'
    const error = thread.orchestrator?.error
    if (pending.length && !running) continue
    rows.push({
      id: thread.id, project, thread, group: running ? 'running' : error ? 'attention' : 'other',
      label: running ? '运行中' : error ? '中控出错' : '会话', failed: !!error && !running,
      title: thread.title, time: thread.updated_at,
      subtitle: (!running && error) || thread.branch || destination(project, thread, 'thread').label,
    })
  }
  for (const project of projects) {
    for (const task of tasks[project.id] ?? []) {
      const { status, interrupted } = task
      if (status === 'accepted' || status === 'rejected') continue
      rows.push({
        id: 'task/' + task.id, project, task, title: task.title, time: task.updated_at,
        group: interrupted ? 'attention' : status === 'running' ? 'running' : status === 'created' ? 'other' : 'attention',
        label: interrupted ? '中断' : taskLabels[status], failed: interrupted || status === 'failed',
        subtitle: `流水线 · ${stageLabels[task.stage]} · ${task.id}`,
      })
    }
  }
  return rows.sort((a, b) => priority[a.group] - priority[b.group] ||
    Date.parse(b.time) - Date.parse(a.time) || a.id.localeCompare(b.id))
}

export function filterActivity(rows: Activity[], filter: ActivityFilter, query: string) {
  const terms = query.toLowerCase().trim().split(/\s+/).filter(Boolean)
  if (filter === 'all' && !terms.length) return rows
  return rows.filter((row) => {
    if (filter === 'tasks' ? !('task' in row) : filter !== 'all' && row.group !== filter) return false
    if (!terms.length) return true
    const search = [row.title, row.subtitle, row.project.name, row.project.path, row.label, row.id,
      'thread' in row ? row.thread.branch : row.task.id].join(' ').toLowerCase()
    return terms.every((term) => search.includes(term))
  })
}
