import { useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { api, displayError } from './lib/api'
import { activeRun, runLabels } from './lib/contracts'
import type { Agent, Usage } from './lib/contracts'
import { runText, toolStatus } from './lib/timeline'
import type { RunBlock } from './lib/timeline'
import { ErrorLine } from './Dialogs'

const count = new Intl.NumberFormat('zh-CN')
export const dollars = new Intl.NumberFormat('en-US', {
  style: 'currency', currency: 'USD', maximumFractionDigits: 6,
})

export function UsageList({ usage, total = false }: { usage: Usage; total?: boolean }) {
  const items = [
    ['输入', usage.input_tokens],
    ['输出', usage.output_tokens],
    ['缓存读取', usage.cache_read_tokens],
    ['缓存写入', usage.cache_write_tokens],
    ['推理', usage.reasoning_tokens],
  ] as const
  return (
    <dl className={total ? 'usage total' : 'usage'} aria-label={total ? '用量合计' : '本次用量'}>
      {items.map(([label, value]) => value === undefined ? null
        : <div key={label}><dt>{label}</dt><dd>{count.format(value)}</dd></div>)}
      {usage.cost_usd !== undefined && <div><dt>API 价格估算</dt><dd>{dollars.format(usage.cost_usd)}</dd></div>}
    </dl>
  )
}

export function Markdown({ text }: { text: string }) {
  return (
    <div className="markdown">
      <ReactMarkdown skipHtml remarkPlugins={[remarkGfm]} components={{
        img: ({ alt }) => alt ? <span>{alt}</span> : null,
        a: ({ href, children }) => {
          if (!href || !/^https?:\/\//i.test(href)) return <span>{children}</span>
          return <a href={href} target="_blank" rel="noreferrer" onClick={(event) => {
            if (!window.sebland) return
            event.preventDefault()
            void window.sebland.openExternal(href)
          }}>{children}</a>
        },
      }}>{text}</ReactMarkdown>
    </div>
  )
}

function Raw({ data }: { data: unknown }) {
  if (data === undefined || data === null || data === '') return null
  return <pre>{typeof data === 'string' ? data : JSON.stringify(data, null, 2)}</pre>
}

export function RunCard({ run, agent }: { run: RunBlock; agent?: Agent }) {
  const [error, setError] = useState('')
  const [stopping, setStopping] = useState(false)
  const [copied, setCopied] = useState(false)
  const reported = new Set(run.files.map((file) => file.path))
  const otherFiles = run.changedFiles.filter((path) => !reported.has(path))

  async function stop() {
    setStopping(true)
    setError('')
    try {
      await api(`/runs/${run.key}/stop`, 'POST')
    } catch (failure) {
      setError(displayError(failure))
    } finally {
      setStopping(false)
    }
  }
  async function copy() {
    if (!run.reply) return
    try {
      await navigator.clipboard.writeText(run.reply.text)
      setCopied(true)
    } catch (failure) {
      setError(displayError(failure))
    }
  }

  return (
    <article className="run" id={`run-${run.key}`} tabIndex={-1}>
      <header className="run-header">
        <span className="avatar" aria-hidden="true">{run.agent.slice(0, 1).toUpperCase()}</span>
        <div className="run-identity"><strong>{agent?.title || '@' + run.agent}</strong>
          <small>{[agent && '@' + run.agent, run.model, run.origin === 'orchestrator' && '中控分派'].filter(Boolean).join(' · ')}</small></div>
        <span className={`state state-${run.status}`}><i aria-hidden="true" />{runLabels[run.status]}</span>
        {activeRun(run.status) && <button className="quiet" disabled={stopping} onClick={() => void stop()}>
          {stopping ? '正在停止…' : '停止'}
        </button>}
      </header>
      <ErrorLine>{run.error}</ErrorLine>
      <ErrorLine>{error}</ErrorLine>
      {runText(run).map((text, index) => <Markdown text={text} key={index} />)}
      {run.tools.size > 0 && <details className="event-list">
        <summary>工具调用 <span className="muted">({run.tools.size})</span>
          {[...run.tools.values()].some((tool) => tool.denial) && <span className="warning summary-note">有操作被拒绝</span>}
        </summary>
        {[...run.tools.values()].map((tool) => (
          <details className="event-item" key={tool.item}>
            <summary><code>{tool.start?.name ?? tool.denial?.name ?? tool.item}</code>
              <span className={tool.denial ? 'warning' : 'muted'}>{toolStatus(tool, run.status)}</span>
            </summary>
            <Raw data={tool.start?.input ?? tool.denial?.input} />
            <Raw data={tool.end?.output} />
          </details>
        ))}
      </details>}
      {!!(run.files.length || otherFiles.length) && <details className="event-list">
        <summary>文件改动 <span className="muted">({run.files.length + otherFiles.length})</span>
          {run.files.some((file) => file.outside) && <span className="warning summary-note">工作目录之外</span>}
        </summary>
        <ul className="file-list">
          {run.files.map((file, index) => <li key={`${file.path}-${index}`}>
            <span className="muted">{{ edit: '修改', create: '新增', delete: '删除' }[file.kind]}</span><code>{file.path}</code>
            {file.outside && <span className="warning">工作目录之外</span>}
          </li>)}
          {otherFiles.map((path) => <li key={path}><code>{path}</code></li>)}
        </ul>
      </details>}
      {!!run.git?.commits.length && <section className="run-commits" aria-label="Git 提交">
        <h3>提交 <code>{run.git.branch ?? '分离 HEAD'}</code></h3>
        <ul className="file-list">
          {run.git.commits.map(({ sha, subject }) => <li key={sha}><code title={sha}>{sha.slice(0, 7)}</code><span>{subject}</span></li>)}
        </ul>
      </section>}
      {(run.reply || run.usage) && <footer className="run-footer">
        {run.usage && <UsageList usage={run.usage} />}
        {run.reply && <button className="quiet" title={run.reply.truncated ? '服务提供的回复已截断' : undefined}
          onClick={() => void copy()}>{copied ? '已复制' : '复制回复'}</button>}
      </footer>}
    </article>
  )
}
