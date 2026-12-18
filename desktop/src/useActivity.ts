import { useEffect, useEffectEvent, useMemo, useRef, useState } from 'react'
import { api, displayError } from './lib/api'
import { activityRows } from './lib/activity'
import type { TaskLists } from './lib/activity'
import type { Project, TaskSummary, Thread, ThreadStateFrame } from './lib/contracts'

// The server can change pending cards and interrupted flags without advancing updated_at.
// Sequence list reads and individual reads together to keep older results from undoing newer ones.
export class ActivityReads {
  private sequence = 0
  private applied = new Map<string, number>()

  start() { return ++this.sequence }
  accept(key: string, ticket: number) {
    if ((this.applied.get(key) ?? 0) > ticket) return false
    this.applied.set(key, ticket)
    return true
  }
}

export function useActivity(projects: Project[], opened: boolean, loading: boolean) {
  const [threads, setThreads] = useState<Thread[]>([])
  const [tasks, setTasks] = useState<TaskLists>({})
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const reads = useRef(new ActivityReads()).current
  const queued = useRef(new Map<string, ThreadStateFrame['status'] | undefined>()).current
  const timer = useRef<number | undefined>(undefined)
  const lifetime = useRef(new AbortController())
  const refreshing = useRef(0)
  const rows = useMemo(() => activityRows(projects, threads, tasks), [projects, threads, tasks])

  function mergeThreads(next: Thread[], ticket = reads.start()) {
    const changes = new Map(next.filter((item) => reads.accept(item.id, ticket)).map((item) => [item.id, item]))
    if (!changes.size) return
    setThreads((current) => [...current.filter((thread) => !changes.has(thread.id)), ...changes.values()])
  }

  async function syncThread(id: string) {
    const ticket = reads.start()
    const thread = await api<Thread>(`/threads/${id}`, 'GET', undefined, lifetime.current.signal)
    mergeThreads([thread], ticket)
  }

  // A cached list may be partial after startup or stale after a background run.
  async function verifyThreads(item: Thread | Project, signal: AbortSignal) {
    const ticket = reads.start()
    const next = 'project' in item
      ? [await api<Thread>(`/threads/${item.id}`, 'GET', undefined, signal)]
      : (await api<{ threads: Thread[] }>(`/projects/${item.id}/threads`, 'GET', undefined, signal)).threads
    if (signal.aborted) throw new Error('已取消检查')
    mergeThreads(next, ticket)
    return next
  }

  async function readList(project: Project, resource: 'tasks' | 'threads') {
    const key = `${project.id}/${resource}`
    const ticket = reads.start()
    const signal = lifetime.current.signal
    try {
      const path = `/projects/${key}`
      if (resource === 'threads') {
        const { threads } = await api<{ threads: Thread[] }>(path, 'GET', undefined, signal)
        if (signal.aborted || !reads.accept(key, ticket)) return
        mergeThreads(threads, ticket)
      } else {
        const { tasks } = await api<{ tasks: TaskSummary[] }>(path, 'GET', undefined, signal)
        if (signal.aborted || !reads.accept(key, ticket)) return
        setTasks((current) => ({ ...current, [project.id]: tasks }))
      }
      setErrors((current) => current[key] ? { ...current, [key]: '' } : current)
    } catch (failure) {
      if (signal.aborted || !reads.accept(key, ticket)) return
      const label = resource === 'threads' ? '会话' : '流水线'
      setErrors((current) => ({ ...current, [key]: `${project.name} 的${label}未刷新，${displayError(failure)}` }))
    }
  }

  async function refresh() {
    const ticket = ++refreshing.current
    setBusy(true)
    await Promise.all(projects.flatMap((project) => [readList(project, 'threads'), readList(project, 'tasks')]))
    if (ticket === refreshing.current) setBusy(false)
  }

  // Coalesce bursts of notifications. Never open a stream or read a transcript for every thread.
  function changed(id: string, status?: ThreadStateFrame['status']) {
    // The first global frames repeat the entire index. Compare after the initial project reads.
    if (status && !loading && threads.find((item) => item.id === id)?.status === status && !queued.has(id)) return
    if (!queued.has(id) || !status) queued.set(id, loading ? status : undefined)
    else if (queued.get(id) !== status) queued.set(id, undefined)
    if (!loading) timer.current ??= window.setTimeout(flush, 150)
  }

  const flush = useEffectEvent(() => {
    timer.current = undefined
    const affected = new Set<string>()
    for (const [id, initialStatus] of queued) {
      const thread = threads.find((item) => item.id === id)
      if (initialStatus && thread?.status === initialStatus) continue
      if (thread) affected.add(thread.project)
      void syncThread(id).catch(() => {
        const project = projects.find((item) => item.id === thread?.project)
        if (project) void readList(project, 'threads')
      })
    }
    queued.clear()
    for (const project of projects) if (affected.has(project.id)) void readList(project, 'tasks')
  })

  useEffect(() => {
    if (!loading && queued.size) flush()
  }, [loading, queued])

  const onFocus = useEffectEvent(() => { void refresh() })
  const poll = useEffectEvent(() => {
    if (!document.hidden) for (const project of projects) void readList(project, 'tasks')
  })

  useEffect(() => {
    lifetime.current = new AbortController()
    window.addEventListener('focus', onFocus)
    return () => {
      lifetime.current.abort()
      window.clearTimeout(timer.current)
      window.removeEventListener('focus', onFocus)
    }
  }, [])

  useEffect(() => {
    if (opened) onFocus()
    else poll()
    // CLI-only tasks and review transitions don't always emit global events.
    const handle = window.setInterval(poll, opened ? 8000 : 45000)
    return () => window.clearInterval(handle)
  }, [opened, projects])

  return {
    rows, threads, tasks, busy, errors: Object.values(errors).filter(Boolean),
    refresh, verifyThreads, syncThread, changed, replaceThread: (next: Thread) => mergeThreads([next]),
    loadThreads: (project: Project) => readList(project, 'threads'),
    refreshTasks: (project: Project) => readList(project, 'tasks'),
  }
}
