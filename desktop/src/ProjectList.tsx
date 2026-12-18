import { useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { KeyboardEvent, ReactNode } from 'react'
import { threadLabels, type Project, type Thread } from './lib/contracts'
import { threadDraft, useHasDraft } from './lib/drafts'
import { groupThreads, isRunning, needsAttention, recentThreads } from './lib/projectList'
import './ProjectList.css'

interface Props {
  projects: Project[]
  threads: Thread[]
  pinned: string[]
  collapsed: string[]
  view: { project: string; thread: string | null } | null
  loading: boolean
  pick(project: Project, thread: string | null): void
  toggle(project: Project): void
  create(project: Project): void
  settings(project: Project): void
  move(project: Project, delta: -1 | 1): void
  close(project: Project): void
  pin(thread: Thread): void
  rename(thread: Thread): void
  archive(thread: Thread): void
}

type Action = { label: string; run(): void; disabled?: boolean }

function Row({ className, name, actions, children }: {
  className: string; name: string; actions: Action[]; children: ReactNode
}) {
  const id = useId()
  const trigger = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)

  useLayoutEffect(() => {
    if (open) menu.current?.querySelector<HTMLButtonElement>('button:enabled')?.focus()
  }, [open])

  function dismiss() {
    menu.current?.hidePopover()
    trigger.current?.focus()
  }

  function navigate(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'Tab') return dismiss()
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End', 'Escape'].includes(event.key)) return
    event.preventDefault()
    event.stopPropagation()
    if (event.key === 'Escape') return dismiss()
    const items = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('button:enabled')]
    const index = items.indexOf(document.activeElement as HTMLButtonElement)
    const delta = event.key === 'ArrowDown' ? 1 : -1
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
      : (index + delta + items.length) % items.length
    items[next]?.focus()
  }

  return <div className={`list-row ${className}`} onContextMenu={(event) => {
    event.preventDefault()
    if (!open) trigger.current?.click()
  }} onKeyDown={(event) => {
    if (!open && (event.key === 'ContextMenu' || (event.key === 'F10' && event.shiftKey))) {
      event.preventDefault()
      trigger.current?.click()
    }
  }}>
    {children}
    <button className="list-tool list-menu-button" ref={trigger} title={name} aria-label={name}
      popoverTarget={id} aria-haspopup="menu" aria-expanded={open}
      onKeyDown={(event) => {
        if (event.key === 'ArrowDown' && !open) {
          event.preventDefault()
          event.currentTarget.click()
        }
      }}>
      <svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
        <circle cx="3" cy="8" r="1.2" /><circle cx="8" cy="8" r="1.2" /><circle cx="13" cy="8" r="1.2" />
      </svg>
    </button>
    <div ref={menu} id={id} className="list-menu" role="menu" aria-label={name} popover="auto"
      onToggle={(event) => setOpen(event.newState === 'open')} onKeyDown={navigate}>
      {open && actions.map(({ label, run, disabled }) => <button key={label} role="menuitem"
        tabIndex={-1} disabled={disabled} onClick={() => { dismiss(); run() }}>{label}</button>)}
    </div>
  </div>
}

const clock = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
const day = new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric' })

function ThreadRow({ props, project, thread, pinned = false }: {
  props: Props; project: Project; thread: Thread; pinned?: boolean
}) {
  const selected = props.view?.thread === thread.id
  const draft = useHasDraft(thread.id)
  const running = isRunning(thread)
  const waiting = needsAttention(thread)
  const status = waiting ? 'waiting' : running ? 'running' : 'idle'
  const label = thread.orchestrator?.error ? '中控出错' : threadLabels[status]
  const detail = waiting && running ? `${label} · ${threadLabels.running}` : label
  const time = new Date(thread.updated_at)
  const formatted = Number.isNaN(time.valueOf()) ? '' : time.toDateString() === new Date().toDateString() ? clock.format(time) : day.format(time)
  const mode = thread.mode === 'worktree' ? `独立 worktree · ${thread.branch ?? '首次运行时创建'}` : '项目目录'
  const button = useRef<HTMLButtonElement>(null)

  useLayoutEffect(() => {
    if (selected) button.current?.scrollIntoView({ block: 'nearest' })
  }, [selected])

  return <Row className={`session-row${selected ? ' is-current' : ''}`} name={`${thread.title} 的会话操作`} actions={[
    { label: pinned ? '取消置顶' : '置顶会话', run: () => props.pin(thread) },
    { label: '重命名', run: () => props.rename(thread) },
    { label: '归档会话', run: () => props.archive(thread) },
  ]}>
    <button className="session-open" ref={button} aria-current={selected ? 'page' : undefined}
      title={`${thread.title}\n${project.path}\n${mode}\n${detail} · ${time.toLocaleString()}`}
      onClick={() => props.pick(project, thread.id)}>
      <i className={`dot dot-${status}`} role="img" aria-label={detail} />
      <span className="session-title">
        <span>{thread.title}</span>
        {pinned && <small>{project.name}</small>}
      </span>
      {thread.mode === 'worktree' && <svg viewBox="0 0 16 16" role="img" aria-label="独立 worktree"
        fill="none" stroke="currentColor" strokeWidth="1.4" className="session-branch">
        <circle cx="4" cy="3" r="1.7" /><circle cx="4" cy="13" r="1.7" /><circle cx="12" cy="4" r="1.7" />
        <path d="M4 5v6M12 6c0 3-5 2-8 5" />
      </svg>}
      {draft ? <small className="draft-mark">草稿</small>
        : waiting || running ? <small aria-hidden="true" className={waiting ? 'warning' : 'session-busy'}>{label}</small>
          : <time dateTime={thread.updated_at}>{formatted}</time>}
    </button>
  </Row>
}

function ProjectGroup({ props, project, items, index }: {
  props: Props; project: Project; items: Thread[]; index: number
}) {
  const [all, setAll] = useState(false)
  const expanded = !props.collapsed.includes(project.id)
  const current = props.view?.project === project.id
  // A send can fail after a switch. Keep its row mounted until the draft has actually cleared.
  const recent = expanded ? recentThreads(items, props.view?.thread ?? null,
    (id) => !!threadDraft(id).read().draft.text.trim()) : []
  const collapsedStatus = !expanded && (items.some(needsAttention) ? 'waiting' : items.some(isRunning) && 'running')
  const toggle = `${expanded ? '折叠' : '展开'} ${project.name}`
  const create = `在 ${project.name} 新建会话`
  return <section className="project-group" aria-label={project.name}>
    <Row className={`folder-row${current ? ' is-current' : ''}`} name={`${project.name} 的项目操作`} actions={[
      { label: '项目设置', run: () => props.settings(project) },
      { label: '上移项目', disabled: index === 0, run: () => props.move(project, -1) },
      { label: '下移项目', disabled: index === props.projects.length - 1, run: () => props.move(project, 1) },
      { label: '关闭项目', run: () => props.close(project) },
    ]}>
      <button className="list-tool list-toggle" aria-expanded={expanded} aria-label={toggle} title={toggle}
        onClick={() => props.toggle(project)}>
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round"
          strokeLinejoin="round" aria-hidden="true"><path d="m6 4 4 4-4 4" /></svg>
      </button>
      <button className="folder-name" title={project.path} onClick={() => props.pick(project, null)}>
        <span>{project.name}</span>
        {collapsedStatus && <i className={`dot dot-${collapsedStatus}`} role="img"
          aria-label={collapsedStatus === 'waiting' ? '有待处理会话' : '有运行中的会话'} />}
      </button>
      <button className="list-tool" aria-label={create} title={create} onClick={() => props.create(project)}>
        <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round"
          aria-hidden="true"><path d="M8 3v10M3 8h10" /></svg>
      </button>
    </Row>
    {expanded && <div className="folder-sessions">
      {(all ? items : recent).map((thread) => <ThreadRow key={thread.id} props={props} project={project} thread={thread} />)}
      {!items.length && <button className="folder-more" onClick={() => props.create(project)}>新建会话</button>}
      {recent.length < items.length && <button className="folder-more" aria-expanded={all} onClick={() => setAll(!all)}>
        {all ? '收起较早会话' : `显示其余 ${items.length - recent.length} 个会话`}
      </button>}
    </div>}
  </section>
}

export function ProjectList(props: Props) {
  const { projects, threads, pinned, loading } = props
  const { groups, favorites } = useMemo(() => groupThreads(projects, threads, pinned), [projects, threads, pinned])
  return <nav className="project-list" aria-label="项目列表">
    {loading && <p className="muted" role="status">正在读取项目…</p>}
    {!loading && !projects.length && <p className="muted">添加或重新打开项目即可开始。</p>}
    {!!favorites.length && <section className="pinned-sessions" aria-label="置顶会话">
      <h3><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round"
        strokeLinejoin="round" aria-hidden="true"><path d="M9 2l5 5M10 3 6 6H3l7 7v-3l3-4M6.5 9.5 2 14" /></svg>置顶</h3>
      {favorites.map(({ project, thread }) =>
        <ThreadRow key={thread.id} props={props} project={project} thread={thread} pinned />)}
    </section>}
    {groups.map(({ project, items }, index) =>
      <ProjectGroup key={project.id} project={project} items={items} index={index} props={props} />)}
  </nav>
}
