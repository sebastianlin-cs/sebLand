import { useLayoutEffect, useRef, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { api, displayError } from './lib/api'
import type { Agent, AgentConfig, Project, Thread } from './lib/contracts'
import { AGENT_NAME } from './lib/mentions'

export function Dialog({ title, close, children, className }: { title: string; close(): void; children: ReactNode; className?: string }) {
  const ref = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    // React's autoFocus runs before showModal, while controls are still inert.
    dialog.querySelector<HTMLInputElement>('[data-initial-focus]')?.focus()
    return () => dialog.close()
  }, [])
  return (
    <dialog ref={ref} className={className} aria-label={title} onCancel={(event) => {
      event.preventDefault()
      event.stopPropagation()
      close()
    }}>
      <header className="dialog-heading"><h2>{title}</h2><button className="quiet" onClick={close} aria-label="关闭">关闭</button></header>
      {children}
    </dialog>
  )
}

export function ErrorLine({ children }: { children?: string }) {
  return children ? <p className="error" role="alert">{children}</p> : null
}

export function Confirm({ title, children, confirm, close, label = '确认' }: {
  title: string; children: ReactNode; confirm(): Promise<void>; close(): void; label?: string
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function submit() {
    setBusy(true)
    setError('')
    try {
      await confirm()
      close()
    } catch (failure) {
      setError(displayError(failure))
      setBusy(false)
    }
  }
  return (
    <Dialog title={title} close={close}>
      <div className="confirm-body">{children}</div>
      <ErrorLine>{error}</ErrorLine>
      <footer className="dialog-actions">
        <button onClick={close} disabled={busy}>取消</button>
        <button className="danger-button" onClick={() => void submit()} disabled={busy}>{label}</button>
      </footer>
    </Dialog>
  )
}

export function ProjectSettings({ project, saved, close }: {
  project: Project; saved(project: Project): void; close(): void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    setBusy(true)
    setError('')
    try {
      saved(await api<Project>(`/projects/${project.id}`, 'PATCH', {
        name: values.get('name'), base: values.get('base'), accept: String(values.get('accept')).trim() || null,
      }))
      close()
    } catch (failure) {
      setError(displayError(failure))
      setBusy(false)
    }
  }
  return (
    <Dialog title="项目设置" close={close}>
      <form className="form" onSubmit={(event) => void submit(event)}>
        <p className="path">{project.path}</p>
        <label>项目名称<input name="name" required defaultValue={project.name} /></label>
        <label>基础分支<input name="base" required defaultValue={project.base} /></label>
        <label>验收命令<input name="accept" defaultValue={project.accept ?? ''} placeholder="例如 npm test" /></label>
        <ErrorLine>{error}</ErrorLine>
        <footer className="dialog-actions"><button className="primary" disabled={busy}>保存</button></footer>
      </form>
    </Dialog>
  )
}

export function ThreadSettings({ thread, agents, saved, close }: {
  thread: Thread; agents: Agent[]; saved(thread: Thread): void; close(): void
}) {
  const [title, setTitle] = useState(thread.title)
  const [confirmMode, setConfirmMode] = useState(false)
  const [pending, setPending] = useState('')
  const [error, setError] = useState('')
  async function apply(operation: string, path: string, method: string, data?: unknown) {
    setPending(operation)
    setError('')
    try {
      saved(await api<Thread>(path, method, data))
      if (operation === 'mode') setConfirmMode(false)
      if (operation === 'title') close()
    } catch (failure) {
      setError(displayError(failure))
    } finally {
      setPending('')
    }
  }
  const path = `/threads/${thread.id}`
  return (
    <Dialog title="会话设置" close={close}>
      <form className="form" onSubmit={(event) => { event.preventDefault(); void apply('title', path, 'PATCH', { title }) }}>
        <label>标题<input required value={title} onChange={(event) => setTitle(event.target.value)} /></label>
        <button className="fit" disabled={!!pending || !title.trim() || title === thread.title}>保存标题</button>
      </form>
      <section className="form-section">
        <h3>工作目录</h3>
        <p>{thread.mode === 'worktree' ? '独立 worktree' : '项目目录'}</p>
        {thread.workdir && <p className="path">{thread.workdir}</p>}
        {thread.mode === 'project' && (confirmMode
          ? <div className="confirm-inline">
              <p>切换后，下次运行会创建独立 worktree 并为各 agent 新开会话。切换不可撤销。</p>
              <div className="button-row"><button onClick={() => setConfirmMode(false)} disabled={!!pending}>取消</button>
                <button className="primary" disabled={!!pending || thread.status === 'running'}
                  onClick={() => void apply('mode', path, 'PATCH', { mode: 'worktree' })}>确认切换</button></div>
            </div>
          : <button disabled={!!pending || thread.status === 'running'} onClick={() => setConfirmMode(true)}>切换到独立 worktree</button>)}
      </section>
      <section className="form-section">
        <h3>Agent 会话</h3>
        {agents.length ? agents.map((agent) => (
          <div className="setting-row" key={agent.name}>
            <span><strong>@{agent.name}</strong>
              {thread.agents[agent.name]?.stale && <small className="warning">配置已改，下次新开会话</small>}
              {!thread.agents[agent.name] && <small>下次运行会新开会话</small>}
            </span>
            <button disabled={!!pending || !thread.agents[agent.name]}
              onClick={() => void apply(agent.name, `${path}/agents/${agent.name}/reset`, 'POST')}>新开会话</button>
          </div>
        )) : <p className="muted">暂无 agent</p>}
      </section>
      <ErrorLine>{error}</ErrorLine>
    </Dialog>
  )
}

export function AgentManager({ agents, showConfirmWrite, update, close }: {
  agents: Agent[]; showConfirmWrite: boolean; update(agents: Agent[]): void; close(): void
}) {
  const [editing, setEditing] = useState<Agent | 'new' | null>(null)
  const [deleting, setDeleting] = useState<Agent | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const existing = editing === 'new' ? undefined : editing ?? undefined

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    const text = (key: string) => String(values.get(key) ?? '')
    const lines = (key: string) => text(key).split(/\r?\n/).map((line) => line.trim()).filter(Boolean)
    const name = existing?.name ?? text('name').trim()
    if (!AGENT_NAME.test(name)) {
      setError('名字以小写字母开头，只能包含小写字母、数字和连字符，最多 32 个字符。')
      return
    }
    const config: AgentConfig = { name, title: text('title').trim(),
      runtime: text('runtime') as Agent['runtime'], access: text('access') as Agent['access'],
      model: text('model'), instructions: text('instructions'), allowed_tools: lines('allowed_tools'),
      extra_args: lines('extra_args'), env_passthrough: lines('env_passthrough'),
      confirm_write: showConfirmWrite ? values.has('confirm_write') : existing?.confirm_write ?? true }
    setBusy(true)
    setError('')
    try {
      const agent = await api<Agent>(existing ? `/agents/${existing.name}` : '/agents', existing ? 'PUT' : 'POST', config)
      update([...agents.filter((a) => a.name !== agent.name), agent].sort((a, b) => a.name.localeCompare(b.name)))
      setEditing(null)
    } catch (failure) {
      setError(displayError(failure))
    } finally {
      setBusy(false)
    }
  }

  if (deleting) return (
    <Confirm title="删除 agent" label="删除" close={() => setDeleting(null)} confirm={async () => {
      await api(`/agents/${deleting.name}`, 'DELETE')
      update(agents.filter((agent) => agent.name !== deleting.name))
    }}>
      <p>删除 @{deleting.name}（{deleting.title}）？</p>
    </Confirm>
  )
  return (
    <Dialog title="Agent 管理" close={close}>
      {editing ? (
        <form className="form" key={existing?.name ?? 'new'} onSubmit={(event) => void save(event)}>
          <h3>{existing ? `编辑 @${existing.name}` : '新建 agent'}</h3>
          <div className="form-pair">
            <label>名字<input name="name" readOnly={!!existing} required defaultValue={existing?.name} maxLength={32} /></label>
            <label>显示名<input name="title" required defaultValue={existing?.title} /></label>
            <label>运行环境<select name="runtime" defaultValue={existing?.runtime ?? 'codex'}><option value="codex">Codex</option><option value="claude">Claude</option></select></label>
            <label>权限<select name="access" defaultValue={existing?.access ?? 'read'}><option value="read">只读</option><option value="write">可写</option></select></label>
          </div>
          {showConfirmWrite && <label className="check agent-confirm-write">
            <input type="checkbox" name="confirm_write" defaultChecked={existing?.confirm_write ?? true} />
            以可写方式分派时要我确认
          </label>}
          <label>模型<input name="model" defaultValue={existing?.model} placeholder="使用 CLI 默认模型" /></label>
          <label>角色说明<textarea name="instructions" rows={3} defaultValue={existing?.instructions} /></label>
          <details className="supplement"><summary>CLI 参数</summary>
            <div className="form">
              <label>允许的工具<textarea name="allowed_tools" rows={2} placeholder="每行一项" defaultValue={existing?.allowed_tools.join('\n')} /></label>
              <label>额外参数<textarea name="extra_args" rows={2} placeholder="每行一项" defaultValue={existing?.extra_args.join('\n')} /></label>
              <label>透传环境变量<textarea name="env_passthrough" rows={2} placeholder="每行一个变量名" defaultValue={existing?.env_passthrough.join('\n')} /></label>
            </div>
          </details>
          {existing?.skills.length ? <p className="muted">Skills　{existing.skills.join('、')}</p> : null}
          <ErrorLine>{error}</ErrorLine>
          <footer className="dialog-actions">
            <button type="button" disabled={busy} onClick={() => { setEditing(null); setError('') }}>取消</button>
            <button className="primary" disabled={busy}>保存 agent</button>
          </footer>
        </form>
      ) : (
        <>
          {agents.map((agent) => <div className="setting-row" key={agent.name}>
            <span><strong>{agent.title}</strong><small>@{agent.name} · {agent.access === 'write' ? '可写' : '只读'}</small></span>
            <div className="button-row">
              <button onClick={() => setEditing(agent)}>编辑</button>
              <button className="quiet" onClick={() => setDeleting(agent)}>删除</button>
            </div>
          </div>)}
          {!agents.length && <p className="muted">暂无 agent</p>}
          <footer className="dialog-actions"><button className="primary" onClick={() => setEditing('new')}>新建 agent</button></footer>
        </>
      )}
    </Dialog>
  )
}
