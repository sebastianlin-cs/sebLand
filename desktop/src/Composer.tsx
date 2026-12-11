import { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent } from 'react'
import { api, displayError } from './lib/api'
import type { Agent, OrchestratorConfig, SendResult } from './lib/contracts'
import { backspaceMention, editDraft, isTaskMessage, messagePayload, routeMessage, selectMention, textareaEdit, updateMentionQuery } from './lib/mentions'
import type { Draft } from './lib/mentions'
import { ErrorLine } from './Dialogs'

const emptyDraft: Draft = { text: '', mentions: [] }

export function Composer({ thread, agents, lastAgent, models, orchestrator }: {
  thread: string; agents: Agent[]; lastAgent?: string; models: ReadonlyMap<string, string>
  orchestrator: OrchestratorConfig | null
}) {
  const [draft, setDraft] = useState(emptyDraft)
  const [recipient, setRecipient] = useState('')
  const [highlight, setHighlight] = useState(0)
  const [query, setQuery] = useState<{ start: number; end: number } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const backdrop = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const selection = useRef<{ start: number; end: number } | undefined>(undefined)
  const nextCaret = useRef<number | null>(null)
  const task = isTaskMessage(draft.text)
  const currentRecipient = [recipient, lastAgent].find((name) => agents.some((agent) => agent.name === name)) ?? ''
  const marks = task ? [] : draft.mentions
  const route = routeMessage(draft.mentions.map(({ name }) => name), currentRecipient, orchestrator)
  const filter = query && !task ? draft.text.slice(query.start + 1, query.end).toLowerCase() : null
  const suggestions = filter === null ? [] : agents.filter(({ name, title }) =>
    name.includes(filter) || title.toLowerCase().includes(filter))
  const selected = suggestions[Math.min(highlight, suggestions.length - 1)]
  const canSend = !!draft.text.trim() && !busy && (task || route.kind !== 'unaddressed')

  useEffect(() => { if (!busy) input.current?.focus({ preventScroll: true }) }, [busy])
  useLayoutEffect(() => {
    if (nextCaret.current !== null) {
      input.current?.focus({ preventScroll: true })
      input.current?.setSelectionRange(nextCaret.current, nextCaret.current)
      nextCaret.current = null
    }
    syncBackdrop()
  }, [draft])
  useEffect(() => {
    const field = input.current!
    function beforeInput() {
      selection.current = { start: field.selectionStart, end: field.selectionEnd }
    }
    field.addEventListener('beforeinput', beforeInput)
    const resize = new ResizeObserver(syncBackdrop)
    resize.observe(field)
    return () => {
      field.removeEventListener('beforeinput', beforeInput)
      resize.disconnect()
    }
  }, [])
  useLayoutEffect(() => {
    const option = list.current?.querySelector('[aria-selected="true"]')
    option?.scrollIntoView({ block: 'nearest' })
  }, [selected])

  function syncBackdrop() {
    const field = input.current
    const mirror = backdrop.current
    if (field && mirror) {
      mirror.style.width = `${field.clientWidth}px`
      mirror.scrollTop = field.scrollTop
    }
  }

  function change(event: FormEvent<HTMLTextAreaElement>) {
    const field = event.currentTarget
    const edit = textareaEdit(draft.text, field.value, field.selectionEnd, selection.current)
    selection.current = undefined
    const next = editDraft(draft, edit)
    setDraft(next)
    setQuery(isTaskMessage(next.text) ? null : updateMentionQuery(query, edit, (event.nativeEvent as InputEvent).inputType ?? ''))
    setHighlight(0)
  }

  function complete(agent: Agent) {
    if (!query) return
    nextCaret.current = query.start + agent.name.length + 1
    setDraft(selectMention(draft, query, agent.name))
    setQuery(null)
  }

  async function send(event?: FormEvent) {
    event?.preventDefault()
    if (!canSend) return
    setBusy(true)
    setError('')
    try {
      await api<SendResult>(`/threads/${thread}/messages`, 'POST', messagePayload(draft, currentRecipient, orchestrator))
      setDraft(emptyDraft)
      setRecipient('')
      setQuery(null)
    } catch (failure) {
      setError(displayError(failure))
    } finally {
      setBusy(false)
    }
  }

  function keyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.nativeEvent.isComposing || event.keyCode === 229) return
    const { selectionStart, selectionEnd } = event.currentTarget
    if (!task && event.key === 'Backspace' && selectionStart === selectionEnd && !event.altKey && !event.metaKey && !event.ctrlKey) {
      const next = backspaceMention(draft, selectionStart)
      if (next) {
        event.preventDefault()
        nextCaret.current = selectionStart - (draft.text.length - next.text.length)
        setDraft(next)
        setQuery(null)
        return
      }
    }
    if (event.key === 'Escape' && query) {
      event.preventDefault()
      setQuery(null)
      return
    }
    if (selected) {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault()
        const index = suggestions.indexOf(selected) + (event.key === 'ArrowDown' ? 1 : -1)
        setHighlight((index + suggestions.length) % suggestions.length)
        return
      }
      if (!event.shiftKey && !event.metaKey && !event.ctrlKey && (event.key === 'Tab' || event.key === 'Enter')) {
        event.preventDefault()
        complete(selected)
        return
      }
    }
    if (event.key === 'Enter' && (!event.shiftKey && (!task || event.metaKey || event.ctrlKey))) {
      event.preventDefault()
      void send()
    }
  }

  return (
    <form className="composer" onSubmit={(event) => void send(event)}>
      <div className="composer-meta">
        {task ? <span><code>/task 标题</code> 写在首行，其余各行填写目标</span>
          : route.kind === 'default' ? <label>{route.label} <select value={currentRecipient} onChange={(event) => setRecipient(event.target.value)}>
                {agents.map(({ name, title }) => <option key={name} value={name}>@{name} · {title}</option>)}
              </select></label>
            : <><span>{route.label}</span>{route.problem && <p className="warning">{route.problem}</p>}</>}
      </div>
      <div className="compose-editor">
        <div className="compose-input">
          <div className="compose-backdrop" ref={backdrop} aria-hidden="true">
            {marks.map(({ start, end }, index) => <Fragment key={start}>
              {draft.text.slice(marks[index - 1]?.end ?? 0, start)}
              <mark>{draft.text.slice(start, end)}</mark>
            </Fragment>)}
            {draft.text.slice(marks.at(-1)?.end ?? 0)}{'\n'}
          </div>
          <textarea ref={input} value={draft.text} rows={3} aria-label="消息"
            aria-autocomplete="list" aria-controls={selected ? 'agent-suggestions' : undefined}
            aria-activedescendant={selected ? `suggestion-${selected.name}` : undefined}
            placeholder="写消息，或用 /task 发起任务"
            disabled={busy} onKeyDown={keyDown} onInput={change} onScroll={syncBackdrop}
            onBlur={() => setQuery(null)}
            onSelect={({ currentTarget: { selectionStart, selectionEnd } }) => {
              if (query && (selectionStart !== selectionEnd || selectionEnd <= query.start || selectionEnd > query.end)) {
                setQuery(null)
              }
            }} />
        </div>
        {selected && <div className="suggestions" ref={list} id="agent-suggestions" role="listbox" aria-label="选择 agent">
          {suggestions.map((agent, index) => <div role="option" aria-selected={agent === selected}
            id={`suggestion-${agent.name}`} key={agent.name}
            onMouseDown={(event) => event.preventDefault()} onMouseMove={() => setHighlight(index)}
            onClick={() => complete(agent)}>
            <strong>@{agent.name}</strong>{' '}<span>{agent.title}</span>
            <small>{agent.runtime === 'claude' ? 'Claude Code' : 'Codex'} · {agent.model || models.get(agent.name) || '默认模型'}</small>
          </div>)}
        </div>}
        <div className="composer-actions"><span>{task ? '⌘ Enter 发送' : 'Shift + Enter 换行'}</span>
          <button className="primary" disabled={!canSend}>{busy ? '发送中…' : '发送'}</button></div>
      </div>
      <ErrorLine>{error}</ErrorLine>
    </form>
  )
}
