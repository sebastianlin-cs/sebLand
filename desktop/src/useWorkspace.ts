import { useEffect, useMemo, useState } from 'react'
import type { Project, Thread } from './lib/contracts'
import { emptyPrefs, loadWorkspacePrefs, saveWorkspacePrefs } from './lib/preferences'
import { historyFor, moveProject, navigate, remember, toggleId, workspaceIndex } from './lib/workspace'
import type { Direction, History, View } from './lib/workspace'

export function useWorkspace(projects: Project[], threads: Thread[], loading: boolean) {
  const [prefs, setPrefs] = useState(emptyPrefs)
  const [storage, setStorage] = useState<'loading' | 'ready' | 'memory'>('loading')
  const [warning, setWarning] = useState('')
  const [selected, select] = useState<View | null>(null)
  const [trail, setTrail] = useState<History>({ back: [], forward: [] })
  const index = useMemo(() => workspaceIndex(projects, threads, prefs), [projects, threads, prefs])
  const ready = !loading && storage !== 'loading'
  const view = ready ? index.resolve(selected) : null
  const history = historyFor(trail, view, index)

  useEffect(() => {
    let live = true
    void loadWorkspacePrefs().then((saved) => {
      if (!live) return
      setPrefs(saved)
      setStorage('ready')
    }, () => {
      if (!live) return
      setStorage('memory')
      setWarning('工作区偏好读取失败。本次更改只保留在窗口内。')
    })
    return () => { live = false }
  }, [])

  // Freeze the startup choice: a refresh changing the sort order must not switch conversations.
  useEffect(() => {
    if (view && view !== selected) select(view)
  }, [view, selected])

  function apply(next: typeof prefs) {
    setPrefs(next)
    if (storage !== 'ready') return
    void saveWorkspacePrefs(next).then(() => setWarning(''),
      () => setWarning('工作区偏好未能保存，下次更改时会重试。'))
  }

  // Preserve the original choice even when the first action is to switch away or reorder.
  const current = view ? { ...prefs, lastProject: view.project, lastThreads: view.thread
    ? { ...prefs.lastThreads, [view.project]: view.thread } : prefs.lastThreads } : prefs

  function open(next: View, direction?: Direction) {
    setTrail(navigate(history, view, next, direction))
    select(next)
    const saved = remember(current, next)
    if (!projects.some((project) => project.id === next.project)) {
      saved.projectOrder = [...index.ordered.map((p) => p.id), next.project]
    }
    apply(saved)
  }

  function hide(target: Project | Thread) {
    const isThread = 'project' in target
    const next = isThread
      ? { ...current, archived: [target.id, ...prefs.archived], pinned: prefs.pinned.filter((id) => id !== target.id) }
      : { ...current, closed: [target.id, ...prefs.closed] }
    const remaining = workspaceIndex(projects, threads, next)
    const back = history.back.filter(remaining.valid)
    const forward = history.forward.filter(remaining.valid)
    if (view && !remaining.valid(view)) {
      const fallback = back[0] ?? remaining.resolve(view)
      select(fallback)
      setTrail({ back: back.slice(1), forward })
      apply(fallback ? remember(next, fallback) : next)
    } else {
      setTrail({ back, forward })
      apply(next)
    }
  }

  return {
    index, prefs, ready, warning, view, history, hide, open,
    toggle: (project: Project) => apply({ ...current, collapsed: toggleId(prefs.collapsed, project.id) }),
    pin: (thread: Thread) => apply({ ...current, pinned: toggleId(prefs.pinned, thread.id) }),
    move(project: Project, delta: -1 | 1) {
      const order = moveProject(index.visible, project.id, delta)
      let i = 0
      apply({ ...current, projectOrder: index.ordered.map((p) => prefs.closed.includes(p.id) ? p.id : order[i++]) })
    },
  }
}
