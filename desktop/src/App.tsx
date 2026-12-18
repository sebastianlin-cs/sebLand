import { useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError, authorized, displayError, getOrchestrator } from './lib/api'
import { threadLabels } from './lib/contracts'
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
import { useHasDraft } from './lib/drafts'

function DraftMark({ thread }: { thread: string }) {
  return useHasDraft(thread) ? <small className="draft-mark">草稿</small> : null
}

type View = { project: string; thread: string | null; request?: string }
type Overlay = 'add' | 'new' | 'project' | 'agents' | 'activity' | null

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
    if (element && atEnd.current) element.scrollTop = element.scrollHeight
  }, [feed.events])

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
            <h1>{thread.title}</h1>
            <span>{project.name} <span aria-hidden="true">/</span> {thread.mode === 'worktree' ? '独立 worktree' : '项目目录'}</span>
          </div>
          <div className="workbench-actions">
            {(feed.disconnected || globallyDisconnected) && <span className="lost" role="status">已断开</span>}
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
  const [open, setOpen] = useState<string[]>([])
  const [view, setView] = useState<View | null>(null)
  const [overlay, setOverlay] = useState<Overlay>(null)
  const [sidebar, setSidebar] = useState(false)
  const [loading, setLoading] = useState(true)
  const [pending, setPending] = useState(false)
  const [disconnected, setDisconnected] = useState(false)
  const [error, setError] = useState('')
  const [formError, setFormError] = useState('')
  const [streamError, setStreamError] = useState('')
  const [reload, setReload] = useState(0)
  const project = projects.find((item) => item.id === view?.project)
  const activity = useActivity(projects, overlay === 'activity', loading)
  const { threads, replaceThread } = activity
  const thread = threads.find((item) => item.id === view?.thread)
  const reconnected = useEffectEvent(() => { void activity.refresh() })
  const changed = useEffectEvent((id: string, status?: ThreadStateFrame['status']) => activity.changed(id, status))

  useEffect(() => {
    function jump(event: KeyboardEvent) {
      if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== 'j' || event.shiftKey ||
          event.altKey || event.isComposing || event.repeat || document.querySelector('dialog[open]')) return
      event.preventDefault()
      setOverlay('activity')
    }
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
        const firstThreads = await Promise.all(projects.map(activity.loadThreads))
        if (signal.aborted) return
        setProjects(projects)
        setAgents(agents)
        setOrchestrator(config)
        if (projects[0]) {
          setOpen([projects[0].id])
          setView((value) => value ?? { project: projects[0].id, thread: firstThreads[0] ?? null })
        }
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
    setView({ project: next.id, thread, request })
    setOpen((ids) => ids.includes(next.id) ? ids : [...ids, next.id])
    setSidebar(false)
  }

  async function addProject(path: string) {
    const next = await api<Project>('/projects', 'POST', { path })
    setProjects((items) => [...items, next])
    pick(next, null)
    setOverlay(null)
  }

  async function chooseProject() {
    setFormError('')
    if (!window.sebland) {
      setOverlay('add')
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
      if (overlay === 'add') await addProject(String(values.get('path') ?? '').trim())
      if (overlay === 'new' && project) {
        const title = String(values.get('title') ?? '').trim()
        const mode = values.has('isolated') ? 'worktree' : 'project'
        const next = await api<Thread>(`/projects/${project.id}/threads`, 'POST', { ...(title && { title }), mode })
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
    if (view?.project !== next.id) pick(next, null)
    setFormError('')
    setOverlay('new')
  }
  const toggleSidebar = () => setSidebar((open) => !open)

  return (
    <div className={`desktop ${sidebar ? 'sidebar-visible' : ''}`}>
      {sidebar && <button className="sidebar-scrim" onClick={toggleSidebar} aria-label="收起项目列表" />}
      <aside className="sidebar" aria-label="项目与会话">
        <header className="brand"><span className="brand-mark" aria-hidden="true"><i /><i /><i /></span><strong>sebLand</strong>
          <button className="quiet sidebar-toggle" onClick={toggleSidebar}>收起</button></header>
        <ActivityButton overview={activity} open={() => setOverlay('activity')} />
        <div className="project-heading"><h2>项目</h2><button className="quiet" onClick={() => void chooseProject()} disabled={pending}>添加项目</button></div>
        <nav className="project-list" aria-label="项目列表">
          {loading && <p className="muted" role="status">正在读取项目…</p>}
          {!loading && !projects.length && !error && <p className="muted">添加一个文件夹即可开始。</p>}
          {projects.map((item) => {
            const expanded = open.includes(item.id)
            const items = threads.filter((thread) => thread.project === item.id)
              .sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at))
            return <section className="project" key={item.id}>
              <div className="project-row">
                <button className="project-name" aria-expanded={expanded} title={item.path} onClick={() => {
                  setOpen((ids) => expanded ? ids.filter((id) => id !== item.id) : [...ids, item.id])
                  if (!expanded && view?.project !== item.id) setView({ project: item.id, thread: items[0]?.id ?? null })
                }}><i className="chevron" aria-hidden="true" />{item.name}</button>
                <button className="quiet project-settings" aria-label={`${item.name}设置`} title="项目设置" onClick={() => {
                  if (view?.project !== item.id) pick(item, items[0]?.id ?? null)
                  setOverlay('project')
                }}>设置</button>
              </div>
              {expanded && <div className="project-threads">
                {items.map((itemThread) => {
                  const status = itemThread.status
                  const active = view?.thread === itemThread.id
                  return <button key={itemThread.id} className={`thread-link ${active ? 'selected' : ''}`}
                    aria-current={active ? 'page' : undefined} onClick={() => pick(item, itemThread.id)}>
                    <i className={`dot dot-${status}`} role="img" aria-label={threadLabels[status]} title={threadLabels[status]} />
                    <span title={itemThread.title}>{itemThread.title}</span><DraftMark thread={itemThread.id} />
                  </button>
                })}
                <button className="quiet new-thread" onClick={() => newThread(item)}>新建会话</button>
              </div>}
            </section>
          })}
        </nav>
        <div className="sidebar-errors"><ErrorLine>{error}</ErrorLine><ErrorLine>{streamError}</ErrorLine>
          {!loading && !projects.length && error && <button onClick={() => setReload((value) => value + 1)}>重试</button>}</div>
        <footer className="sidebar-footer">
          <button className="quiet" onClick={() => setOverlay('agents')}>Agent 管理</button>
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
              {loading ? <p className="muted">正在连接本地服务…</p>
                : project ? <><p className="path">{project.path}</p><button className="primary" onClick={() => newThread(project)}>新建会话</button></>
                  : <button className="primary" onClick={() => void chooseProject()} disabled={pending}>添加项目</button>}</div>
          </main>}
      {(overlay === 'add' || overlay === 'new') &&
        <Dialog title={overlay === 'add' ? '添加项目' : '新建会话'} close={() => setOverlay(null)}>
          <form className="form" onSubmit={(event) => void submit(event)}>
            {overlay === 'add' ? <label>文件夹路径<input autoFocus name="path" required placeholder="/Users/…/项目" /></label>
              : <><label>标题<input autoFocus name="title" placeholder="新会话" /></label>
                <label className="check"><input type="checkbox" name="isolated" aria-describedby="worktree-hint" />使用独立 worktree</label>
                <small id="worktree-hint" className="muted">默认在项目目录工作。勾选后，首次运行从当前 HEAD 创建新分支，不带入未提交的改动。此会话无法切回项目目录。</small>
              </>}
            <ErrorLine>{formError}</ErrorLine>
            <footer className="dialog-actions">
              <button type="button" onClick={() => setOverlay(null)}>取消</button>
              <button className="primary" disabled={pending}>{overlay === 'add' ? '添加' : '创建会话'}</button>
            </footer>
          </form>
        </Dialog>}
      {overlay === 'project' && project && <ProjectSettings project={project} close={() => setOverlay(null)}
        saved={(next) => setProjects((items) => items.map((item) => item.id === next.id ? next : item))} />}
      {overlay === 'activity' && <ActivityCenter overview={activity} disconnected={disconnected} pick={pick} close={() => setOverlay(null)} />}
      {overlay === 'agents' && <AgentManager agents={agents} showConfirmWrite={!!orchestrator?.enabled} update={updateAgents} close={() => setOverlay(null)} />}
    </div>
  )
}
