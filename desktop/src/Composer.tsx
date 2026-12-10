import { useEffect, useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent } from 'react'
import { api, displayError } from './lib/api'
import type { Agent, SendResult } from './lib/contracts'
import { isTaskMessage, mentionAt, mentions } from './lib/mentions'
import { ErrorLine } from './Dialogs'

export function Composer({ thread, agents, lastAgent }: { thread: string; agents: Agent[]; lastAgent?: string }) {
  const [text, setText] = useState('')
  const [recipient, setRecipient] = useState('')
  const [caret, setCaret] = useState(0)
  const [highlight, setHighlight] = useState(0)
  const [suggest, setSuggest] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const task = isTaskMessage(text)
  const targets = task ? [] : mentions(text)
  const currentRecipient = [recipient, lastAgent].find((name) => agents.some((agent) => agent.name === name)) ?? ''
  const active = suggest && !task && mentionAt(text, caret)
  const suggestions = active ? agents.filter((agent) => agent.name.startsWith(active.query)) : []
  const selected = Math.min(highlight, suggestions.length - 1)
  const canSend = !!text.trim() && !busy && (task || !!targets.length || !!currentRecipient)
  useEffect(() => { if (!busy) input.current?.focus({ preventScroll: true }) }, [busy])

  function complete(agent: Agent) {
    if (!active) return
    const before = text.slice(0, active.start) + '@' + agent.name + ' '
    setText(before + text.slice(active.end).replace(/^ /, ''))
    setCaret(before.length)
    setSuggest(false)
    requestAnimationFrame(() => {
      input.current?.focus()
      input.current?.setSelectionRange(before.length, before.length)
    })
  }

  async function send(event?: FormEvent) {
    event?.preventDefault()
    if (!canSend) return
    setBusy(true)
    setError('')
    try {
      await api<SendResult>(`/threads/${thread}/messages`, 'POST', {
        text, ...(!task && !targets.length ? { to: [currentRecipient] } : {}),
      })
      setText('')
      setRecipient('')
      setCaret(0)
      setSuggest(false)
    } catch (failure) {
      setError(displayError(failure))
    } finally {
      setBusy(false)
    }
  }

  function keyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.nativeEvent.isComposing || event.keyCode === 229) return
    if (suggestions.length) {
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault()
        setHighlight((selected + (event.key === 'ArrowDown' ? 1 : -1) + suggestions.length) % suggestions.length)
        return
      }
      if (event.key === 'Escape') {
        setSuggest(false)
        return
      }
      if (event.key === 'Tab' || (event.key === 'Enter' && !event.shiftKey && !event.metaKey && !event.ctrlKey)) {
        event.preventDefault()
        complete(suggestions[selected])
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
          : targets.length ? <span>收件人　{targets.map((name) => '@' + name).join('、')}</span>
            : currentRecipient ? <label>收件人 <select value={currentRecipient} onChange={(event) => setRecipient(event.target.value)}>
                {agents.map(({ name, title }) => <option key={name} value={name}>@{name} · {title}</option>)}
              </select></label>
              : <span>输入 @ 指定 agent</span>}
      </div>
      <div className="compose-editor">
        <textarea ref={input} value={text} rows={3} aria-label="消息"
          aria-autocomplete="list" aria-controls={suggestions.length ? 'agent-suggestions' : undefined}
          aria-activedescendant={suggestions.length ? `suggestion-${suggestions[selected].name}` : undefined}
          placeholder="写消息，或用 /task 发起任务"
          disabled={busy} onKeyDown={keyDown}
          onBlur={() => setSuggest(false)}
          onSelect={(event) => setCaret(event.currentTarget.selectionStart)}
          onChange={(event) => {
            setText(event.target.value)
            setCaret(event.target.selectionStart)
            setSuggest(true)
            setHighlight(0)
          }} />
        {suggestions.length > 0 && <div className="suggestions" id="agent-suggestions" role="listbox" aria-label="Agent 建议">
          {suggestions.map((agent, index) => <div role="option" tabIndex={-1} aria-selected={index === selected}
            id={`suggestion-${agent.name}`} key={agent.name}
            onMouseDown={(event) => event.preventDefault()} onMouseMove={() => setHighlight(index)}
            onClick={() => complete(agent)}>
            <strong>@{agent.name}</strong><span>{agent.title}</span>
            {agent.instructions && <small>{agent.instructions.split(/\r?\n/, 1)[0]}</small>}
          </div>)}
        </div>}
        <div className="composer-actions"><span>{task ? '⌘ Enter 发送' : 'Shift + Enter 换行'}</span>
          <button className="primary" disabled={!canSend}>{busy ? '发送中…' : '发送'}</button></div>
      </div>
      <ErrorLine>{error}</ErrorLine>
    </form>
  )
}
