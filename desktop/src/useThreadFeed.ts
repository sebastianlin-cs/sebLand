import { useEffect, useRef, useState } from 'react'
import { api, ApiError, authorized, displayError } from './lib/api'
import type { Event, EventsPage, TaskDetail } from './lib/contracts'
import { followStream } from './lib/sse'

export function useThreadFeed(id: string, refreshThread: () => Promise<void>, tasksChanged: () => void) {
  const [events, setEvents] = useState<Event[]>([])
  const [tasks, setTasks] = useState<Record<string, TaskDetail>>({})
  const [taskErrors, setTaskErrors] = useState<Record<string, string>>({})
  const [loading, setLoading] = useState(true)
  const [disconnected, setDisconnected] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const refresh = useRef(refreshThread)
  refresh.current = refreshThread
  const notify = useRef(tasksChanged)
  notify.current = tasksChanged
  const scope = useRef<AbortController | null>(null)

  function acceptTask(task: TaskDetail) {
    setTasks((current) => current[task.id]?.updated_at > task.updated_at ? current : { ...current, [task.id]: task })
    setTaskErrors((current) => {
      if (!current[task.id]) return current
      const next = { ...current }
      delete next[task.id]
      return next
    })
  }

  async function loadTask(taskId: string) {
    const signal = scope.current?.signal
    if (!signal) return
    try {
      const task = await api<TaskDetail>(`/tasks/${taskId}`, 'GET', undefined, signal)
      if (!signal.aborted) acceptTask(task)
    } catch (error) {
      if (!signal.aborted) setTaskErrors((current) => ({ ...current, [taskId]: displayError(error) }))
    }
  }

  useEffect(() => {
    const lifetime = new AbortController()
    const { signal } = lifetime
    scope.current = lifetime
    const knownTasks = new Set<string>()
    setLoading(true)
    setError('')
    setDisconnected(false)

    function register(event: Event) {
      if (event.type === 'task.created') knownTasks.add(event.data.task)
    }

    async function load() {
      const history: Event[] = []
      let cursor = '0'
      for (;;) {
        const page = await api<EventsPage>(`/threads/${id}/events?after=${cursor}`, 'GET', undefined, signal)
        for (const event of page.events) {
          register(event)
          history.push(event)
        }
        if (page.next === cursor) break
        cursor = page.next
      }
      if (signal.aborted) return
      setEvents(history)
      setLoading(false)
      await followStream({
        signal,
        cursor,
        open: (after, streamSignal) => authorized(`/api/threads/${id}/stream?after=${after}`, { signal: streamSignal }),
        connected() {
          setDisconnected(false)
          setError('')
          for (const task of knownTasks) void loadTask(task)
          void refresh.current().catch((error: unknown) => { if (!signal.aborted) setError(displayError(error)) })
        },
        disconnected(error) {
          setDisconnected(true)
          if (error instanceof ApiError) setError(displayError(error))
        },
        frame(frame) {
          if (frame.event === 'task.update' && !frame.id) {
            acceptTask(JSON.parse(frame.data) as TaskDetail)
            notify.current()
            return
          }
          if (!frame.id) return
          const event = JSON.parse(frame.data) as Event
          register(event)
          setEvents((current) => [...current, event])
          if (event.type === 'task.created') {
            notify.current()
            void loadTask(event.data.task)
          }
          if (event.type === 'thread.update' || event.type === 'orchestrator.usage' || event.type === 'orchestrator.status'
            || event.type === 'orchestrator.request' || event.type === 'orchestrator.resolve'
            || (event.type === 'run.status' && event.data.status === 'running')) {
            void refresh.current().catch((error: unknown) => { if (!signal.aborted) setError(displayError(error)) })
          }
        },
      })
    }
    void load().catch((error: unknown) => {
      if (signal.aborted) return
      setLoading(false)
      setError(displayError(error))
    })
    return () => lifetime.abort()
  }, [id, attempt])

  return { events, tasks, taskErrors, loadTask, acceptTask, loading, disconnected, error, retry: () => setAttempt((value) => value + 1) }
}
