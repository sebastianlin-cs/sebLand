import { useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError, authorized, displayError, getOrchestrator } from './lib/api'
import type { Agent, NotificationFrame, OrchestratorConfig, Project, Thread, ThreadStateFrame } from './lib/contracts'
import { followStream } from './lib/sse'
import { orchestratorHint } from './lib/mentions'
import { timeline } from './lib/timeline'
import { AgentManager, Dialog, ErrorLine, ProjectSettings, ThreadSettings } from './Dialogs'
import { Composer } from './Composer'
import { RunCard } from './RunCard'
import { TaskCard } from './TaskCard'
import { Inspector } from './Inspector'
import { DelegationCard, OrchestratorReply, OrchestratorThinking, RequestCard } from './OrchestratorCards'
import { useThreadFeed } from './useThreadFeed'
import { useActivity } from './useActivity'
import { ActivityButton, ActivityCenter } from './ActivityCenter'
import { destination } from './lib/activity'
import { ProjectList } from './ProjectList'
import { TranscriptFind } from './TranscriptFind'
import { SessionLibrary } from './SessionLibrary'
import { HideItem, RenameThread } from './WorkspaceDialogs'
import { useWorkspace } from './useWorkspace'
import { defaultTitle } from './lib/workspace'
import type { Direction, LibrarySection, View } from './lib/workspace'

type Overlay = { kind: 'add' } | { kind: 'agents' | 'activity' }
  | { kind: 'library'; section: LibrarySection }
  | { kind: 'new' | 'project'; project: Project }
  | { kind: 'rename'; thread: Thread }
  | { kind: 'hide'; item: Project | Thread }

const scrollPositions = new Map<string, number>()

function nearEnd(viewport: HTMLDivElement) {
  return viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight < 72
}

function Workbench({
  project, thread, agents, orchestrator, update, globallyDisconnected, toggleSidebar, view, sync, tasksChanged,
}: {
  project: Project; thread: Thread; agents: Agent[]; update(thread: Thread): void
  view: View; sync(): Promise<void>; tasksChanged(): void
  orchestrator: OrchestratorConfig | null; globallyDisconnected: boolean; toggleSidebar(): void
}) {
  const [settings, setSettings] = useState(false)
  const [inspector, setInspector] = useState(() => window.innerWidth >= 1100)
  const scroll = useRef<HTMLDivElement>(null)
  const atEnd = useRef(true)
  const feed = useThreadFeed(thread.id, sync, tasksChanged)
  const jumped = useRef<View | null>(null)
  const transcript = useMemo(() => timeline(feed.events), [feed.events])
  const thinking = (transcript.orchestratorStatus?.status ?? thread.orchestrator?.status) === 'thinking'

  useLayoutEffect(() => {
    const element = scroll.current
    if (!element || feed.loading) return
    if (scrollPositions.has(thread.id)) {
      element.scrollTop = scrollPositions.get(thread.id)!
      scrollPositions.delete(thread.id)
      atEnd.current = nearEnd(element)
    } else if (atEnd.current && !element.closest('.conversation')?.querySelector('.transcript-find')) {
      element.scrollTop = element.scrollHeight
    }
  }, [feed.events, feed.loading, thread.id])

  useLayoutEffect(() => {
    const element = scroll.current
    return () => {
      if (element && !nearEnd(element)) scrollPositions.set(thread.id, element.scrollTop)
    }
  }, [thread.id])

  useEffect(() => {
    if (feed.loading || !view.request || jumped.current === view) return
    const card = document.getElementById('request-' + view.request)
    if (!card) return
    jumped.current = view
    card.focus({ preventScroll: true })
    card.scrollIntoView({ block: 'center' })
    if (scroll.current) atEnd.current = nearEnd(scroll.current)
  }, [view, feed.loading, feed.events])

  return (
    <div className={`workbench ${inspector ? 'with-inspector' : ''}`}>
      <main className="conversation" aria-label="对话">
        <header className="workbench-header">
          <button className="quiet sidebar-toggle" onClick={toggleSidebar}>项目</button>
          <div className="thread-heading">
            <h1 title={thread.title}>{thread.title}</h1>
            <span>{project.name} <span aria-hidden="true">/</span> {thread.mode === 'worktree' ? '独立 worktree' : '项目目录'}</span>
          </div>
          <div className="workbench-actions">
            {(feed.disconnected || globallyDisconnected) && <span className="lost" role="status">已断开</span>}
            <TranscriptFind viewport={scroll} revision={feed.events} />
            <button className="quiet" onClick={() => setSettings(true)}>会话设置</button>
            {!inspector && <button className="quiet" onClick={() => setInspector(true)}>会话详情</button>}
          </div>
        </header>
        <ErrorLine>{feed.error}</ErrorLine>
        <div className="transcript" ref={scroll} onScroll={(event) => {
          atEnd.current = nearEnd(event.currentTarget)
        }}>
          <div className="transcript-inner">
            {feed.loading && <p className="muted" role="status">正在读取对话…</p>}
            {!feed.loading && !transcript.entries.length && (feed.error
              ? <button onClick={feed.retry}>重新读取对话</button>
              : <div className="conversation-empty"><h2>开始对话</h2>
                  {orchestrator?.enabled ? <p>直接发消息给中控，或输入 <code>@</code> 选择 agent。</p>
                    : <p>输入 <code>@</code>，选择 Codex 实现改动，或选择 Claude 讨论方案。</p>}
                  <p>用 <code>/task</code> 发起需要独立验收的任务。</p>
                </div>)}
            {transcript.entries.map((entry) => {
              switch (entry.kind) {
                case 'user':
                  return <div className="user-message" key={entry.key} id={`m${entry.key}`} tabIndex={-1}>
                    <small>你{entry.orchestrator ? ` · ${orchestratorHint(entry.targets ?? [])}`
                      : !!entry.targets?.length && ` · 发给 ${entry.targets.map((name) => `@${name}`).join('、')}`}</small>
                    <p>{entry.text}</p>
                  </div>
                case 'orchestrator':
                  return <OrchestratorReply key={entry.key} text={entry.text} truncated={entry.truncated} />
                case 'orchestrator-error':
                  return <ErrorLine key={entry.key}>{entry.text}</ErrorLine>
                case 'delegation':
                  return <DelegationCard key={entry.key} entry={entry} />
                case 'request': {
                  const request = entry.request
                  const target = !entry.resolution && request.kind === 'confirm'
                    ? destination(project, thread, request.workdir) : undefined
                  return <RequestCard key={entry.key} entry={entry} thread={thread.id} target={target} />
                }
                case 'run':
                  return <RunCard key={entry.key} run={entry} agent={agents.find((agent) => agent.name === entry.agent)} />
                case 'notice':
                  return <p className={entry.level === 'warn' ? 'notice warning' : 'notice'} key={entry.key}>{entry.text}</p>
                case 'task':
                  return <TaskCard key={entry.key} id={entry.id} title={entry.title} task={feed.tasks[entry.id]}
                    load={() => feed.loadTask(entry.id)} update={feed.acceptTask} loadError={feed.taskErrors[entry.id]} />
              }
            })}
            {!transcript.orchestratorStatus && <ErrorLine>{thread.orchestrator?.error ?? undefined}</ErrorLine>}
            {thinking && <OrchestratorThinking key={transcript.orchestratorStatus?.key} thread={thread.id} update={update} />}
          </div>
        </div>
        <Composer thread={thread.id} agents={agents} lastAgent={transcript.lastAgent} models={transcript.models}
          orchestrator={orchestrator} />
      </main>
      {inspector && <Inspector thread={thread} runs={transcript.runs} close={() => setInspector(false)} />}
      {settings && <ThreadSettings thread={thread} agents={agents} saved={update} close={() => setSettings(false)} />}
    </div>
  )
}

export function App() {
  const [projects, setProjects] = useState<Project[]>([])
  const [agents, setAgents] = useState<Agent[]>([])
  const [orchestrator, setOrchestrator] = useState<OrchestratorConfig | null>(null)
  const [overlay, setOverlay] = useState<Overlay | null>(null)
  const [sidebar, setSidebar] = useState(false)
  const [loading, setLoading] = useState(true)
  const [pending, setPending] = useState(false)
  const [disconnected, setDisconnected] = useState(false)
  const [error, setError] = useState('')
  const [formError, setFormError] = useState('')
  const [streamError, setStreamError] = useState('')
  const [reload, setReload] = useState(0)
  const activity = useActivity(projects, overlay?.kind === 'activity' || overlay?.kind === 'library', loading)
  const { threads, replaceThread } = activity
  const workspace = useWorkspace(projects, threads, loading)
  const { view, index, prefs, history, ready } = workspace
  const project = projects.find((item) => item.id === view?.project)
  const thread = threads.find((item) => item.id === view?.thread)
  const overview = { ...activity, rows: activity.rows.filter(index.showActivity) }
  const reconnected = useEffectEvent(() => { void activity.refresh() })
  const changed = useEffectEvent((id: string, status?: ThreadStateFrame['status']) => activity.changed(id, status))

  const shortcut = useEffectEvent((event: KeyboardEvent) => {
    if (!ready || overlay || pending || !(event.metaKey || event.ctrlKey) || event.isComposing ||
        event.defaultPrevented || document.querySelector('dialog[open], :popover-open, .transcript-find')) return
    const key = event.code
    let action: (() => void) | undefined
    if (!event.altKey && !event.shiftKey) {
      if (key === 'KeyJ') action = () => setOverlay({ kind: 'activity' })
      if (key === 'KeyK') action = () => library('recent')
      if (key === 'KeyN' && project) action = () => newThread(project)
      if (key === 'BracketLeft') action = () => travel('back')
      if (key === 'BracketRight') action = () => travel('forward')
    } else if (thread && event.altKey && !event.shiftKey) {
      if (key === 'KeyP') action = () => workspace.pin(thread)
      if (key === 'KeyR') action = () => setOverlay({ kind: 'rename', thread })
    } else if (thread && event.shiftKey && !event.altKey && key === 'KeyA') {
      action = () => setOverlay({ kind: 'hide', item: thread })
    }
    if (action) {
      event.preventDefault()
      if (!event.repeat) action()
    }
  })
  useEffect(() => {
    function jump(event: KeyboardEvent) { shortcut(event) }
    window.addEventListener('keydown', jump)
    return () => window.removeEventListener('keydown', jump)
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    const get = <T,>(path: string) => api<T>(path, 'GET', undefined, signal)
    async function initialize() {
      setLoading(true)
      setError('')
      try {
        const [{ projects }, { agents }, config] = await Promise.all([
          get<{ projects: Project[] }>('/projects'), get<{ agents: Agent[] }>('/agents'),
          getOrchestrator(signal).catch((failure: unknown) => {
            if (failure instanceof ApiError && failure.status === 404) return null
            throw failure
          }),
        ])
        await Promise.all(projects.map(activity.loadThreads))
        if (signal.aborted) return
        setProjects(projects)
        setAgents(agents)
        setOrchestrator(config)
      } catch (failure) {
        if (!signal.aborted) setError(displayError(failure))
      } finally {
        if (!signal.aborted) setLoading(false)
      }
    }
    let connected = false
    void initialize()
    void followStream({
      signal,
      open: (_cursor, signal) => authorized('/api/stream', { signal }),
      connected() {
        setDisconnected(false)
        setStreamError('')
        if (connected) reconnected()
        connected = true
      },
      disconnected(error) {
        setDisconnected(true)
        if (error instanceof ApiError) setStreamError(displayError(error))
      },
      frame(frame) {
        if (frame.event === 'thread.status') {
          const data: ThreadStateFrame = JSON.parse(frame.data)
          changed(data.thread, data.status)
        }
        if (frame.event === 'notify') {
          const data: NotificationFrame = JSON.parse(frame.data)
          changed(data.thread)
          window.sebland?.notify(data.title, data.body)
        }
      },
    })
    return () => controller.abort()
  }, [reload])

  function pick(next: Project, thread: string | null, request?: string) {
    workspace.open(thread ? { project: next.id, thread, request } : index.resume(next.id))
    setSidebar(false)
  }

  function travel(direction: Direction) {
    const target = history[direction][0]
    if (target) {
      workspace.open(target, direction)
      setSidebar(false)
    }
  }

  function library(section: LibrarySection) { setOverlay({ kind: 'library', section }) }
  function dismiss() { setOverlay(null) }

  async function addProject(path: string) {
    const existing = projects.find((p) => p.path === path.replace(/\/+$/, '') || p.path === path)
    if (existing) pick(existing, null)
    else {
      const next = await api<Project>('/projects', 'POST', { path })
      setProjects((items) => [...items, next])
      pick(next, null)
    }
    dismiss()
  }

  async function chooseProject() {
    setFormError('')
    if (!window.sebland) {
      setOverlay({ kind: 'add' })
      return
    }
    setPending(true)
    setError('')
    try {
      const path = await window.sebland.chooseFolder()
      if (path) await addProject(path)
    } catch (failure) {
      setError(displayError(failure))
    } finally {
      setPending(false)
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    setPending(true)
    setFormError('')
    try {
      if (overlay?.kind === 'add') await addProject(String(values.get('path') ?? '').trim())
      if (overlay?.kind === 'new') {
        const project = overlay.project
        const title = String(values.get('title') ?? '').trim()
        const mode = values.has('isolated') ? 'worktree' : 'project'
        const next = await api<Thread>(`/projects/${project.id}/threads`, 'POST', { title: title || defaultTitle(threads, project.id), mode })
        replaceThread(next)
        pick(project, next.id)
        setOverlay(null)
      }
    } catch (failure) {
      setFormError(displayError(failure))
    } finally {
      setPending(false)
    }
  }

  function updateAgents(next: Agent[]) {
    setAgents(next)
    if (thread) void activity.syncThread(thread.id).catch((error: unknown) => setError(displayError(error)))
  }

  const newThread = (next: Project) => {
    setFormError('')
    setOverlay({ kind: 'new', project: next })
  }
  const toggleSidebar = () => setSidebar((open) => !open)

  return (
    <div className={`desktop ${sidebar ? 'sidebar-visible' : ''}`}>
      {sidebar && <button className="sidebar-scrim" onClick={toggleSidebar} aria-label="收起项目列表" />}
      <aside className="sidebar" aria-label="项目与会话">
        <header className="brand"><span className="brand-mark" aria-hidden="true"><i /><i /><i /></span><strong>sebLand</strong>
          <div className="history-buttons">
            {(['back', 'forward'] as const).map((direction) => {
              const back = direction === 'back'
              const label = back ? '后退 (⌘ [)' : '前进 (⌘ ])'
              return <button key={direction} className="quiet" title={label} aria-label={label}
                disabled={!history[direction].length} onClick={() => travel(direction)}>
                <svg viewBox="0 0 20 20" stroke="currentColor" strokeWidth="1.7" fill="none" aria-hidden="true">
                  <path d={back ? 'M12 4 6 10l6 6' : 'M8 4l6 6-6 6'} />
                </svg>
              </button>
            })}
          </div>
          <button className="quiet sidebar-toggle" onClick={toggleSidebar}>收起</button>
        </header>
        <div className="workspace-links">
          <ActivityButton overview={overview} open={() => setOverlay({ kind: 'activity' })} />
          <button className="activity-button" aria-haspopup="dialog" aria-keyshortcuts="Meta+K Control+K"
            disabled={!ready} onClick={() => library('recent')}>
            <svg viewBox="0 0 20 20" stroke="currentColor" strokeWidth="1.6" fill="none" aria-hidden="true">
              <rect x="2.5" y="3" width="15" height="11" rx="2" /><path d="M5.5 17h9M6 7h8M6 10h4" />
            </svg>
            会话库<kbd>⌘ K</kbd>
          </button>
        </div>
        <div className="project-heading"><h2>项目</h2><button className="quiet" onClick={() => void chooseProject()} disabled={pending || !ready}>添加项目</button></div>
        <ProjectList projects={ready ? index.visible : []} threads={index.recent} pinned={prefs.pinned}
          collapsed={prefs.collapsed} view={view} loading={!ready} pick={pick} toggle={workspace.toggle}
          move={workspace.move} create={newThread} settings={(project) => setOverlay({ kind: 'project', project })}
          pin={workspace.pin} rename={(thread) => setOverlay({ kind: 'rename', thread })}
          close={(item) => setOverlay({ kind: 'hide', item })} archive={(item) => setOverlay({ kind: 'hide', item })} />
        <div className="sidebar-errors"><ErrorLine>{error}</ErrorLine><ErrorLine>{streamError}</ErrorLine>
          <ErrorLine>{workspace.warning}</ErrorLine>
          {!loading && !projects.length && error && <button onClick={() => setReload((value) => value + 1)}>重试</button>}</div>
        <footer className="sidebar-footer">
          <button className="quiet" onClick={() => setOverlay({ kind: 'agents' })}>Agent 管理</button>
          <span className={disconnected ? 'lost' : 'connection'}>
            <i className={`dot dot-${disconnected ? 'waiting' : 'running'}`} aria-hidden="true" />
            {disconnected ? '已断开' : '本地服务'}
          </span>
        </footer>
      </aside>
      {view && thread && project ? <Workbench key={thread.id} project={project} thread={thread} agents={agents} orchestrator={orchestrator}
        view={view} sync={() => activity.syncThread(thread.id)} tasksChanged={() => activity.changed(thread.id)}
        update={replaceThread} globallyDisconnected={disconnected} toggleSidebar={toggleSidebar} />
        : <main className="no-thread">
            <button className="quiet sidebar-toggle" onClick={toggleSidebar}>项目</button>
            <div><h1>{project?.name ?? '项目与会话'}</h1>
              {!ready ? <p className="muted">正在连接本地服务…</p>
                : project ? <><p className="path">{project.path}</p><button className="primary" onClick={() => newThread(project)}>新建会话</button>
                    {index.archived.some((t) => t.project === project.id) &&
                      <button className="quiet" onClick={() => library('archived')}>查看已归档会话</button>}</>
                  : <><button className="primary" onClick={() => void chooseProject()} disabled={pending}>添加项目</button>
                      {!!index.closed.length && <button onClick={() => library('closed')}>重新打开项目 ({index.closed.length})</button>}</>}</div>
          </main>}
      {(overlay?.kind === 'add' || overlay?.kind === 'new') &&
        <Dialog title={overlay.kind === 'add' ? '添加项目' : '新建会话'} close={() => { if (!pending) dismiss() }}>
          <form className="form" onSubmit={(event) => void submit(event)}>
            {overlay.kind === 'add' ? <label>文件夹路径<input data-initial-focus name="path" required placeholder="/Users/…/项目" /></label>
              : <><p className="path" title={overlay.project.path}>{overlay.project.name} · {overlay.project.path}</p>
                <label>标题<input data-initial-focus name="title" placeholder={defaultTitle(threads, overlay.project.id)} /></label>
                <label className="check"><input type="checkbox" name="isolated" aria-describedby="worktree-hint" />使用独立 worktree</label>
                <small id="worktree-hint" className="muted">默认在项目目录工作。勾选后，首次运行从当前 HEAD 创建新分支，不带入未提交的改动。此会话无法切回项目目录。</small>
              </>}
            <ErrorLine>{formError}</ErrorLine>
            <footer className="dialog-actions">
              <button type="button" disabled={pending} onClick={dismiss}>取消</button>
              <button className="primary" disabled={pending}>{overlay.kind === 'add' ? '添加' : '创建会话'}</button>
            </footer>
          </form>
        </Dialog>}
      {overlay?.kind === 'library' && <SessionLibrary index={index} initial={overlay.section} pick={pick}
        close={dismiss} busy={activity.busy} errors={activity.errors} />}
      {overlay?.kind === 'hide' && <HideItem item={overlay.item} verify={activity.verifyThreads} hide={workspace.hide} close={dismiss} />}
      {overlay?.kind === 'rename' && <RenameThread thread={overlay.thread} saved={replaceThread} close={dismiss} />}
      {overlay?.kind === 'project' && <ProjectSettings project={overlay.project} close={dismiss}
        saved={(next) => setProjects((items) => items.map((item) => item.id === next.id ? next : item))} />}
      {overlay?.kind === 'activity' && <ActivityCenter overview={overview} disconnected={disconnected} pick={pick} close={() => setOverlay(null)} />}
      {overlay?.kind === 'agents' && <AgentManager agents={agents} showConfirmWrite={!!orchestrator?.enabled} update={updateAgents} close={() => setOverlay(null)} />}
    </div>
  )
}
