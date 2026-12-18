import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Dialog, ErrorLine } from './Dialogs'
import { libraryMatches } from './lib/workspace'
import type { LibrarySection, WorkspaceIndex } from './lib/workspace'
import type { Project, Thread } from './lib/contracts'
import { threadLabels } from './lib/contracts'
import { useHasDraft } from './lib/drafts'

const sections = [['recent', '最近会话'], ['archived', '已归档'], ['closed', '已关闭项目']] as const
const empty = {
  recent: '新建会话后，可以在这里跨项目查找。',
  archived: '从会话菜单归档后，可以在这里恢复。',
  closed: '关闭的项目会保留在这里，随时可以重新打开。',
}
const date = new Intl.DateTimeFormat('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })

function State({ thread }: { thread: Thread }) {
  const draft = useHasDraft(thread.id)
  return <span className="library-state">
    <i className={`dot dot-${thread.status}`} />
    {draft && thread.status === 'idle' ? '草稿' : threadLabels[thread.status]}
  </span>
}

type Row = { id: string; project: Project; thread?: Thread }

export function SessionLibrary({ index, initial, pick, close, busy, errors }: {
  index: WorkspaceIndex; initial: LibrarySection; pick(project: Project, thread: string | null): void
  close(): void; busy: boolean; errors: string[]
}) {
  const [section, setSection] = useState(initial)
  const [query, setQuery] = useState('')
  const [scope, setScope] = useState('')
  const [selected, setSelected] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const byId = new Map(index.ordered.map((p) => [p.id, p]))
  const rows: Row[] = section === 'closed'
    ? index.closed.filter((p) => libraryMatches(query, p)).map((project) => ({ project, id: project.id }))
    : index[section].flatMap((thread) => {
        const project = byId.get(thread.project)
        return project && (!scope || scope === project.id) && libraryMatches(query, project, thread)
          ? [{ project, thread, id: thread.id }] : []
      })
  const current = rows.find((row) => row.id === selected) ?? rows[0]
  const active = current && 'library-' + current.id
  useEffect(() => { input.current?.focus() }, [section])
  useLayoutEffect(() => {
    if (active) document.getElementById(active)?.scrollIntoView({ block: 'nearest' })
  }, [active])
  function open(row: Row) {
    pick(row.project, row.thread?.id ?? null)
    close()
  }
  return <Dialog title="会话库" className="activity library" close={close}>
    <div className="activity-search">
      <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
        <circle cx="8" cy="8" r="5.8" /><path d="m12.2 12.2 5.5 5.5" />
      </svg>
      <input ref={input} role="combobox" aria-label="搜索会话库" aria-autocomplete="list" aria-expanded
        aria-controls="library-results" aria-activedescendant={active} value={query}
        placeholder={section === 'closed' ? '搜索项目名、路径或编号' : '搜索会话、项目、分支、agent 或编号'}
        onChange={(e) => { setQuery(e.target.value); setSelected('') }}
        onKeyDown={(e) => {
          if (!current || e.nativeEvent.isComposing || e.keyCode === 229) return
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault()
            setSelected(rows[(rows.indexOf(current) + (e.key === 'ArrowDown' ? 1 : -1) + rows.length) % rows.length].id)
          } else if (e.key === 'Enter') {
            e.preventDefault()
            if (!e.repeat) open(current)
          }
        }} />
      {query && <button className="quiet" onClick={() => { setQuery(''); setSelected(''); input.current?.focus() }}>清空</button>}
    </div>
    <div className="activity-filters">
      {sections.map(([key, name]) => <button key={key} aria-pressed={section === key}
        onClick={() => { setSection(key); setSelected(''); setScope(''); input.current?.focus() }}>
        {name} <span>{index[key].length}</span>
      </button>)}
      {section !== 'closed' && <select aria-label="按项目筛选" value={scope}
        onChange={(e) => { setScope(e.target.value); setSelected(''); input.current?.focus() }}>
        <option value="">全部项目</option>
        {(section === 'recent' ? index.visible : index.ordered).map((p) =>
          <option key={p.id} value={p.id}>{p.name} · {p.path}</option>)}
      </select>}
    </div>
    <ErrorLine>{errors.join('\n')}</ErrorLine>
    <div className="activity-results" role="listbox" aria-label="会话库结果" id="library-results">
      {rows.map((row) => {
        const { project, thread } = row
        const detail = thread ? [project.name, thread.branch || (thread.mode === 'worktree' ? '独立 worktree' : '项目目录'),
          thread.id].join(' · ') : project.path
        return <div key={row.id} role="option" id={'library-' + row.id}
          className="activity-row" aria-selected={row === current} onClick={() => open(row)}>
          {thread ? <State thread={thread} /> : <span className="library-state">项目</span>}
          <span className="activity-context">
            <strong>{thread?.title ?? project.name}</strong>
            <small title={project.path}>{detail}</small>
          </span>
          {section === 'recent' && thread ? <time dateTime={thread.updated_at}>{date.format(new Date(thread.updated_at))}</time>
            : <span className="restore-action">{thread ? '恢复会话' : '重新打开'} ↗</span>}
        </div>
      })}
    </div>
    {!rows.length && <p className="activity-empty muted" role="status">
      {busy ? '正在刷新…' : query || scope ? '没有符合条件的结果。' : empty[section]}
    </p>}
    <footer className="activity-footer">
      <span>{section === 'archived' ? '恢复会话时会一并打开所属项目' : '↑ ↓ 选择　Enter 打开　Esc 返回'}</span>
      <span>{rows.length} 项</span>
    </footer>
  </Dialog>
}
