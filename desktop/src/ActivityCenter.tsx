import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { Dialog, ErrorLine } from './Dialogs'
import { TaskCard } from './TaskCard'
import { api, displayError } from './lib/api'
import { filterActivity } from './lib/activity'
import type { Activity, ActivityFilter } from './lib/activity'
import type { Project, TaskDetail, TaskSummary } from './lib/contracts'
import type { useActivity } from './useActivity'

type Overview = ReturnType<typeof useActivity>

export function ActivityButton({ overview, open }: { overview: Overview; open(): void }) {
  const count = overview.rows.filter((row) => row.group === 'attention').length
  return <button className="activity-button" aria-haspopup="dialog" aria-keyshortcuts="Meta+J Control+J" onClick={open}>
    <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <path strokeLinejoin="round" d="m2 11 3-7h10l3 7v5H2zM2 11h5l1 2h4l1-2h5" />
    </svg>
    工作台
    {!!count && <strong aria-label={`${count} 项待处理`}>{count}</strong>}
    {!!overview.errors.length && <span className="warning" title={overview.errors.join('\n')}>未同步</span>}
    <kbd>⌘ J</kbd>
  </button>
}

const filters = [['all', '全部'], ['attention', '待处理'], ['running', '运行中'], ['tasks', '流水线']] as const
const dateFormat = new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })

export function ActivityCenter({ overview, pick, close, disconnected }: {
  overview: Overview; pick(project: Project, thread: string, request?: string): void; close(): void; disconnected: boolean
}) {
  const { rows, busy, refresh, errors } = overview
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<ActivityFilter>('all')
  const [selected, setSelected] = useState('')
  const [detail, setDetail] = useState<{ project: Project; task: TaskSummary } | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const results = filterActivity(rows, 'all', query)
  const matches = filterActivity(results, filter, '')
  const current = matches.find((row) => row.id === selected) ?? matches[0]
  const activeId = current && 'activity-' + current.id

  useEffect(() => { if (!detail) input.current?.focus() }, [detail])
  useLayoutEffect(() => {
    if (activeId) document.getElementById(activeId)?.scrollIntoView({ block: 'nearest' })
  }, [activeId])

  function open(row: Activity) {
    if ('task' in row) {
      setSelected(row.id)
      setDetail(row)
    } else {
      pick(row.project, row.thread.id, row.request?.id)
      close()
    }
  }

  function keyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (!current || event.nativeEvent.isComposing || event.keyCode === 229) return
    if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
      event.preventDefault()
      const delta = event.key === 'ArrowDown' ? 1 : -1
      setSelected(matches[(matches.indexOf(current) + matches.length + delta) % matches.length].id)
    } else if (event.key === 'Enter') {
      event.preventDefault()
      if (!event.repeat) open(current)
    }
  }

  return <Dialog title="工作台" className="activity" close={close}>
    <div className="activity-search">
      <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
        <circle cx="8" cy="8" r="5.8" /><path d="m12.2 12.2 5.5 5.5" />
      </svg>
      <input ref={input} role="combobox" aria-label="搜索工作台" aria-autocomplete="list" aria-expanded
        aria-controls="activity-results" aria-activedescendant={activeId}
        placeholder="搜索项目、会话、分支或任务" value={query} onKeyDown={keyDown}
        onChange={(event) => { setQuery(event.target.value); setSelected('') }} />
      {query && <button className="quiet" onClick={() => { setQuery(''); setSelected(''); input.current?.focus() }}>清空</button>}
    </div>
    <div className="activity-filters">
      {filters.map(([key, name]) => <button key={key} aria-pressed={filter === key}
        onClick={() => { setFilter(key); setSelected(''); input.current?.focus() }}>
        {name} <span>{filterActivity(results, key, '').length}</span>
      </button>)}
    </div>
    {disconnected && <p className="warning" role="status">实时连接已断开，正在重连。可手动刷新。</p>}
    <ErrorLine>{errors.join('\n')}</ErrorLine>
    <div className="activity-results" role="listbox" aria-label="会话和任务" id="activity-results">
      {matches.map((row) => <div role="option" key={row.id} id={'activity-' + row.id}
        aria-selected={row === current} onClick={() => open(row)} className="activity-row">
        <span className={`activity-label ${row.failed ? 'failure' : row.group}`}>{row.label}</span>
        <span className="activity-context">
          <strong title={row.title}>{row.title}</strong>
          <small title={row.project.path + ' · ' + row.subtitle}>{row.project.name} · {row.subtitle}</small>
        </span>
        <time dateTime={row.time}>{dateFormat.format(new Date(row.time))}</time>
      </div>)}
    </div>
    {!matches.length && <p className="activity-empty muted" role="status">
      {busy ? '正在读取工作台…' : errors.length ? '部分数据未加载，请刷新。' : query.trim() ? '没有匹配的结果，试试更短的关键词。'
        : filter === 'attention' ? '没有待处理的事项。' : filter === 'running' ? '目前没有正在运行的会话或任务。'
          : filter === 'tasks' ? '没有未关闭的流水线任务。' : '从左栏添加项目或新建会话即可开始。'}
    </p>}
    <footer className="activity-footer">
      <span>↑ ↓ 选择　Enter 打开　Esc 返回</span>
      <button className="quiet" onClick={() => void refresh()} disabled={busy}>{busy ? '刷新中…' : '刷新'}</button>
    </footer>
    {detail && <ActivityTask initial={detail.task} project={detail.project} overview={overview} close={() => setDetail(null)} />}
  </Dialog>
}

function ActivityTask({ initial, project, overview, close }: {
  initial: TaskSummary; project: Project; overview: Overview; close(): void
}) {
  const [task, setTask] = useState<TaskDetail>()
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const summary = overview.tasks[project.id]?.find((item) => item.id === initial.id)
  const stale = !!task && !!summary && (Date.parse(task.updated_at) < Date.parse(summary.updated_at) ||
    (task.updated_at === summary.updated_at && (task.status !== summary.status || task.interrupted !== summary.interrupted)))

  useEffect(() => {
    const controller = new AbortController()
    void api<TaskDetail>(`/tasks/${initial.id}`, 'GET', undefined, controller.signal).then((next) => {
      if (controller.signal.aborted) return
      setTask(next)
      setError('')
    }).catch((failure: unknown) => {
      if (!controller.signal.aborted) setError(displayError(failure))
    })
    return () => controller.abort()
  }, [initial.id, summary?.updated_at, summary?.status, summary?.stage, summary?.interrupted, retry])

  return <Dialog title={project.name + ' · 流水线'} close={close} className="activity-task">
    <p className="path">{task?.repo ?? project.path}</p>
    {task?.worktree && <p className="path">{task.worktree}</p>}
    {task?.validation_errors.map((text) => <p key={text} className="warning">{text}</p>)}
    {task?.status === 'created' && <>
      {task.artifacts['task.md'] && <p className="path">{task.artifacts['task.md']}</p>}
      <p className="muted">{task.validation_errors.length > 0 && '先补全 task.md，再'}在终端用 <code>sebland run {initial.id}</code> 启动任务。</p>
    </>}
    {task?.diffstat && <pre>{task.diffstat}</pre>}
    <ErrorLine>{task?.diffstat_error}</ErrorLine>
    <TaskCard id={initial.id} title={task?.title ?? initial.title} task={error || stale ? undefined : task}
      loadError={error} load={async () => { setRetry((count) => count + 1) }}
      update={(next) => {
        setTask((current) => current && Date.parse(current.updated_at) > Date.parse(next.updated_at) ? current : next)
        setError('')
        // A slow POST response can arrive after the runner has already advanced another stage.
        setRetry((count) => count + 1)
        void overview.refreshTasks(project)
      }} />
  </Dialog>
}
