import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, displayError } from './lib/api'
import type { Diff, Run, Thread } from './lib/contracts'
import { activeRun, runLabels } from './lib/contracts'
import { totalUsage } from './lib/timeline'
import type { RunBlock } from './lib/timeline'
import { ErrorLine } from './Dialogs'
import { dollars, UsageList } from './RunCard'

export function Inspector({ thread, runs, close }: { thread: Thread; runs: RunBlock[]; close(): void }) {
  const [tab, setTab] = useState<'diff' | 'runs' | 'usage'>('diff')
  const [diff, setDiff] = useState<Diff | null>(null)
  const [loading, setLoading] = useState(true)
  const [tick, setTick] = useState(0)
  const [checked, setChecked] = useState<string[]>([])
  const [message, setMessage] = useState('')
  const [patch, setPatch] = useState(false)
  const [access, setAccess] = useState<Record<string, Run['access']>>({})
  const [pending, setPending] = useState(false)
  const [sha, setSha] = useState('')
  const [error, setError] = useState('')
  const [diffError, setDiffError] = useState('')
  const activeIds = runs.filter((run) => activeRun(run.status)).map((run) => run.key).join(',')
  const runSignature = runs.map((run) => `${run.key}:${run.status}`).join(',')
  const writable = activeIds ? activeIds.split(',').some((run) => access[run] !== 'read') : false

  useEffect(() => {
    if (!activeIds) return
    const controller = new AbortController()
    for (const id of activeIds.split(',')) {
      void api<Run>(`/runs/${id}`, 'GET', undefined, controller.signal).then((run) => {
        if (!controller.signal.aborted) setAccess((values) => ({ ...values, [id]: run.access }))
      }).catch((failure: unknown) => { if (!controller.signal.aborted) setError(displayError(failure)) })
    }
    return () => controller.abort()
  }, [activeIds])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setDiffError('')
    void api<Diff>(`/threads/${thread.id}/diff`, 'GET', undefined, controller.signal).then((next) => {
      if (controller.signal.aborted) return
      setDiff(next)
      setChecked((paths) => paths.filter((path) => next.files.some((file) => file.path === path)))
    }).catch((failure: unknown) => { if (!controller.signal.aborted) setDiffError(displayError(failure)) })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [thread.id, thread.mode, thread.workdir, runSignature, tick])

  async function commit(event: FormEvent) {
    event.preventDefault()
    if (!diff?.files.length || !message.trim() || writable || pending) return
    setPending(true)
    setError('')
    setSha('')
    try {
      const result = await api<{ sha: string }>(`/threads/${thread.id}/commit`, 'POST', {
        message, ...(checked.length ? { paths: checked } : {}),
      })
      setMessage('')
      setChecked([])
      setSha(result.sha)
      setTick((value) => value + 1)
    } catch (failure) {
      setError(displayError(failure))
    } finally {
      setPending(false)
    }
  }

  return (
    <aside className="inspector" aria-label="会话详情">
      <header className="inspector-heading"><h2>会话详情</h2><button className="quiet" onClick={close}>收起</button></header>
      <div className="inspector-tabs" aria-label="会话详情视图">
        {([['diff', '改动'], ['runs', '运行'], ['usage', '用量']] as const).map(([key, name]) => (
          <button key={key} aria-pressed={tab === key} onClick={() => setTab(key)}>{name}</button>
        ))}
      </div>
      <div className="inspector-body">
        {tab === 'diff' && <>
          <div className="section-line"><h3>工作区改动</h3>
            <button className="quiet" onClick={() => setTick((value) => value + 1)} disabled={loading}>刷新</button></div>
          {diff?.workdir && <p className="path">{diff.workdir}</p>}
          <ErrorLine>{diffError}</ErrorLine>
          {!diff && loading && <p className="muted">正在读取改动…</p>}
          {diff && !diff.files.length && !loading && !diffError && <p className="muted">没有待提交的改动。</p>}
          {diff && diff.files.length > 0 && <>
            <ul className="diff-files">
              {diff.files.map((file) => (
                <li key={file.path}>
                  <label title={file.path}><input type="checkbox" checked={checked.includes(file.path)} onChange={(event) => {
                    setChecked((current) => event.target.checked ? [...current, file.path] : current.filter((path) => path !== file.path))
                  }} /><span><code>{file.path}</code>
                    <small>{file.status === '??' ? '未跟踪' : file.status}</small></span>
                    {file.status !== '??' && <span className="diff-count"><b>+{file.additions}</b> <b>−{file.deletions}</b></span>}
                  </label>
                </li>
              ))}
            </ul>
            {diff.truncated && <p className="warning">Diff 超过 1 MB，已截断。</p>}
            {diff.patch && <details className="event-list" onToggle={(event) => setPatch(event.currentTarget.open)}>
              <summary>查看差异</summary>
              {patch && <pre className="patch">{diff.patch.split('\n').map((line, index) => (
                <span key={index} className={line.startsWith('+') ? 'addition' : line.startsWith('-') ? 'deletion' : undefined}>
                  {line}{'\n'}</span>
              ))}</pre>}
            </details>}
            <form className="form commit" onSubmit={(event) => void commit(event)}>
              <label>提交说明<textarea required rows={2} value={message} onChange={(event) => setMessage(event.target.value)} /></label>
              {writable && <p className="muted">等待可写运行结束后提交。</p>}
              <button className="primary" disabled={pending || loading || !!diffError || writable || !message.trim()}>
                {pending ? '正在提交…' : checked.length ? `提交所选文件（${checked.length}）` : '提交全部改动'}
              </button>
            </form>
          </>}
          {sha && <p className="success" role="status">已提交 <code title={sha}>{sha.slice(0, 12)}</code></p>}
          <ErrorLine>{error}</ErrorLine>
        </>}
        {tab === 'runs' && <>
          <h3>本会话的运行</h3>
          {runs.length ? <ul className="run-list">
            {[...runs].reverse().map((run) => <li key={run.key}>
              <button className="quiet" onClick={() => document.getElementById(`run-${run.key}`)?.scrollIntoView({ block: 'center' })}>
                <strong>@{run.agent}</strong> <span className={`state state-${run.status}`}>{runLabels[run.status]}</span>
                <small>{run.model || run.key}{run.origin === 'orchestrator' && ' · 中控分派'}</small></button>
            </li>)}
          </ul> : <p className="muted">还没有运行。</p>}
        </>}
        {tab === 'usage' && <><h3>用量合计</h3>
          {thread.orchestrator && <dl className="usage total orchestrator-cost">
            <div><dt>中控 <small>（按峰时价估算）</small></dt><dd>{dollars.format(thread.orchestrator.cost_usd)}</dd></div>
          </dl>}
          {runs.some((run) => run.usage) ? <UsageList usage={totalUsage(runs)} total /> : <p className="muted">还没有用量记录。</p>}
        </>}
      </div>
    </aside>
  )
}
