import { useState } from 'react'
import type { FormEvent } from 'react'
import { displayError, resolveRequest, stopOrchestrator } from './lib/api'
import type { ResolveRequestBody, Thread } from './lib/contracts'
import type { DelegationEntry, RequestEntry } from './lib/timeline'
import { ErrorLine } from './Dialogs'
import { Markdown } from './RunCard'

function RunLink({ run }: { run: string }) {
  return <a href={`#run-${run}`}>查看运行</a>
}

function Attachments({ ids }: { ids: string[] }) {
  if (!ids.length) return null
  return <div className="attachments"><span>附件</span>
    <ul>{ids.map((id) => <li key={id}><a href={id.startsWith('m') ? `#${id}` : `#run-${id}`}><code>{id}</code></a></li>)}</ul>
  </div>
}

export function OrchestratorReply({ text, truncated }: { text: string; truncated: boolean }) {
  return <article className="orchestrator-reply">
    <header>中控</header>
    <Markdown text={text} />
    {truncated && <small className="muted">回复已截断</small>}
  </article>
}

export function DelegationCard({ entry }: { entry: DelegationEntry }) {
  return <section className="orchestrator-delegation">
    <div className="section-line"><h3>中控 → @{entry.agent}（{entry.access === 'write' ? '可写' : '只读'}）</h3>
      {entry.run && <RunLink run={entry.run} />}</div>
    <p className="request-text">{entry.instructions}</p>
    <Attachments ids={entry.attach} />
  </section>
}

export function RequestCard({ entry, thread, target }: {
  entry: RequestEntry; thread: string; target?: { label: string; path: string | null }
}) {
  const { request, resolution } = entry
  const [mode, setMode] = useState<'edit' | 'cancel' | null>(null)
  const [draft, setDraft] = useState('')
  const [answer, setAnswer] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')

  async function submit(body: ResolveRequestBody) {
    if (pending) return
    setPending(true)
    setError('')
    try {
      await resolveRequest(thread, request.id, body)
      // Keep the controls locked until the event arrives, including across SSE reconnects.
    } catch (failure) {
      setError(displayError(failure))
      setPending(false)
    }
  }

  function edit(next: 'edit' | 'cancel') {
    setMode(next)
    setDraft(next === 'edit' && request.kind === 'confirm' ? request.instructions : '')
    setError('')
  }

  function submitEdit(event: FormEvent) {
    event.preventDefault()
    if (mode === 'edit' && draft.trim()) void submit({ action: 'edit', instructions: draft })
    if (mode === 'cancel') void submit({ action: 'cancel', ...(draft.trim() && { reason: draft }) })
  }

  return <section className="orchestrator-request" id={`request-${request.id}`} tabIndex={-1}>
    <h3>{request.kind === 'confirm'
      ? `中控准备让 @${request.agent}（${request.access === 'write' ? '可写' : '只读'}）做`
      : '中控提问'}</h3>
    {request.kind === 'confirm' ? <>
      {target && <p className="request-target">工作目录 · {target.label}
        <span className="path">{target.path ?? '首次运行时创建'}</span></p>}
      {(resolution || mode !== 'edit') &&
        <p className="request-text">{resolution?.action === 'edit' ? resolution.instructions : request.instructions}</p>}
      <Attachments ids={request.attach} />
    </> : <p className="request-text">{request.question}</p>}
    {resolution ? <div className="request-result" role="status">
      {resolution.action === 'cancel' ? <><strong>已取消</strong>{resolution.reason && <p>{resolution.reason}</p>}</>
        : resolution.action === 'answer' ? <><strong>已回答</strong><p>{resolution.answer}</p></>
          : <><strong>已执行</strong>{resolution.run && <RunLink run={resolution.run} />}</>}
    </div> : <>
      {request.kind === 'confirm' && (mode ? <form className="form" onSubmit={submitEdit}>
        <label>{mode === 'edit' ? '分派指令' : '取消原因（选填）'}
          <textarea autoFocus rows={3} value={draft} disabled={pending} onChange={(event) => setDraft(event.target.value)} />
        </label>
        <div className="button-row">
          <button className={mode === 'edit' ? 'primary' : 'danger-button'}
            disabled={pending || (mode === 'edit' && !draft.trim())}>{mode === 'edit' ? '执行修改后的指令' : '确认取消'}</button>
          <button type="button" disabled={pending} onClick={() => { setMode(null); setError('') }}>返回</button>
        </div>
      </form> : <div className="button-row">
        <button className="primary" disabled={pending} onClick={() => void submit({ action: 'run' })}>执行</button>
        <button disabled={pending} onClick={() => edit('edit')}>修改</button>
        <button disabled={pending} onClick={() => edit('cancel')}>取消</button>
      </div>)}
      {request.kind === 'question' && <form className="form" onSubmit={(event) => {
        event.preventDefault()
        if (answer.trim()) void submit({ answer })
      }}>
        {!!request.options?.length && <div className="button-row">
          {request.options.map((option, index) =>
            <button type="button" key={index} disabled={pending} onClick={() => void submit({ answer: option })}>{option}</button>)}
        </div>}
        <label>回答<input value={answer} disabled={pending} onChange={(event) => setAnswer(event.target.value)} /></label>
        <button className="primary fit" disabled={pending || !answer.trim()}>发送回答</button>
      </form>}
      {pending && <p className="muted" role="status">正在处理…</p>}
      <ErrorLine>{error}</ErrorLine>
    </>}
  </section>
}

export function OrchestratorThinking({ thread, update }: { thread: string; update(thread: Thread): void }) {
  const [stopping, setStopping] = useState(false)
  const [stopped, setStopped] = useState(false)
  const [error, setError] = useState('')
  async function stop() {
    setStopping(true)
    setError('')
    try {
      update(await stopOrchestrator(thread))
      setStopped(true)
    } catch (failure) {
      setError(displayError(failure))
      setStopping(false)
    }
  }
  if (stopped) return null
  return <section className="orchestrator-thinking">
    <div className="section-line">
      <span className="state state-running" role="status"><i aria-hidden="true" />中控思考中</span>
      <button className="quiet" disabled={stopping} onClick={() => void stop()}>{stopping ? '正在停止…' : '停止中控'}</button>
    </div>
    <ErrorLine>{error}</ErrorLine>
  </section>
}
