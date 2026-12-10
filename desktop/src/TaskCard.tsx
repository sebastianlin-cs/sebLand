import { useId, useState } from 'react'
import type { FormEvent } from 'react'
import { api, displayError } from './lib/api'
import { stageLabels, taskActions, taskLabels } from './lib/contracts'
import type { Question, TaskAction, TaskDetail, TaskStage } from './lib/contracts'
import { Confirm, ErrorLine } from './Dialogs'

function Answer({ question, busy, submit }: { question: Question; busy: boolean; submit(text: string): void }) {
  const list = useId()
  const [text, setText] = useState(question.default ?? '')
  return (
    <form className="form" onSubmit={(event) => { event.preventDefault(); if (text.trim()) submit(text) }}>
      <label>{question.question}<input value={text} onChange={(event) => setText(event.target.value)}
        list={question.options?.length ? list : undefined} required /></label>
      {question.options?.length ? <datalist id={list}>{question.options.map((option) =>
        <option key={option} value={option} />)}</datalist> : null}
      <button className="fit" disabled={busy || !text.trim()}>提交回答</button>
    </form>
  )
}

export function TaskCard({ id, title, task, load, update, loadError }: {
  id: string; title: string; task?: TaskDetail; load(): Promise<void>; update(task: TaskDetail): void; loadError?: string
}) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [from, setFrom] = useState<TaskStage>('design')
  const [reset, setReset] = useState(false)
  const [confirmReset, setConfirmReset] = useState(false)
  const [confirmClean, setConfirmClean] = useState(false)
  const [force, setForce] = useState(false)
  const actions = task ? taskActions(task) : []

  async function act(action: TaskAction, data: unknown = {}) {
    setPending(true)
    setError('')
    try {
      update(await api<TaskDetail>(`/tasks/${id}/${action}`, 'POST', data))
    } finally {
      setPending(false)
    }
  }
  function perform(action: TaskAction, data?: unknown) {
    void act(action, data).catch((failure: unknown) => setError(displayError(failure)))
  }
  function retry(event: FormEvent) {
    event.preventDefault()
    if (reset) setConfirmReset(true)
    else perform('retry', { from })
  }

  const question = task?.pending_questions[0]
  return (
    <article className="task-card">
      <header>
        <div><h3>{title}</h3><span className="mono muted">{id}</span></div>
        {task && <span className={`state state-${task.interrupted ? 'interrupted' : task.status}`}>
          {task.interrupted ? '中断' : taskLabels[task.status]} · {stageLabels[task.stage]}</span>}
      </header>
      {!task && !loadError && <p className="muted">正在读取任务…</p>}
      <ErrorLine>{loadError}</ErrorLine>
      {loadError && <button onClick={() => void load()}>重新读取任务</button>}
      <ErrorLine>{error}</ErrorLine>
      {task?.error && <p className="warning">{task.error.message}</p>}
      {task?.status === 'review' && task.verify.exit_code !== null && (
        <p>验收退出码 <code>{task.verify.exit_code}</code>{task.diffstat && <small className="muted"> · 有文件改动</small>}</p>
      )}
      {actions.includes('answer') && question && <Answer key={question.id} question={question} busy={pending}
        submit={(text) => perform('answer', { qid: question.id, text })} />}
      <div className="button-row">
        {actions.includes('approve') && <button className="primary" disabled={pending} onClick={() => perform('approve')}>批准设计</button>}
        {actions.includes('run') && <button className="primary" disabled={pending} onClick={() => perform('run')}>继续</button>}
        {actions.includes('stop') && <button disabled={pending} onClick={() => perform('stop')}>停止任务</button>}
        {actions.includes('accept') && <button className="primary" disabled={pending} onClick={() => perform('accept')}>接受任务</button>}
        {actions.includes('reject') && <button disabled={pending} onClick={() => perform('reject')}>驳回任务</button>}
        {actions.includes('clean') && <button disabled={pending} onClick={() => setConfirmClean(true)}>清理 worktree</button>}
      </div>
      {task && actions.includes('retry') && (
        <form className="retry-form" onSubmit={retry}>
          <label>重试阶段 <select value={from} onChange={(event) => {
            const stage = event.target.value as TaskStage
            setFrom(stage)
            if (stage === 'verify') setReset(false)
          }}>
            <option value="design">设计</option>
            <option value="implement">实现</option>
            <option value="verify" disabled={!task.worktree}>验收</option>
          </select></label>
          <label className="check"><input type="checkbox" checked={reset} disabled={!task.worktree || !task.base_sha || from === 'verify'}
            onChange={(event) => setReset(event.target.checked)} />重置 worktree</label>
          <button disabled={pending}>重试</button>
        </form>
      )}
      {confirmReset && task?.worktree && task.base_sha &&
        <Confirm title="确认重置并重试" label="重置并重试" close={() => setConfirmReset(false)}
          confirm={() => act('retry', { from, reset: true })}>
          <p>将在以下 worktree 执行命令。未提交的改动和未跟踪文件会被删除。</p>
          <p className="path">{task.worktree}</p>
          <pre>{`git reset --hard ${task.base_sha}\ngit clean -fd`}</pre>
        </Confirm>}
      {confirmClean && task?.worktree &&
        <Confirm title="清理任务 worktree" label="清理" close={() => { setConfirmClean(false); setForce(false) }}
          confirm={() => act('clean', force ? { force: true } : {})}>
          <p className="path">{task.worktree}</p>
          <label className="check"><input type="checkbox" checked={force} onChange={(event) => setForce(event.target.checked)} />
            强制清理并丢弃未提交的改动</label>
        </Confirm>}
    </article>
  )
}
