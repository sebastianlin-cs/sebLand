import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { RefObject } from 'react'
import { findText, maxFindLength, moveHit, refreshHits, textBlocks } from './lib/transcriptFind'
import './transcript-find.css'

type Props = { viewport: RefObject<HTMLDivElement | null>; revision: unknown }
type Hits = ReturnType<typeof findText<Text>>

function reveal(viewport: HTMLDivElement, hit: Hits[number]) {
  const { startContainer, startOffset, endContainer, endOffset } = hit
  if (!viewport.contains(startContainer) || !viewport.contains(endContainer)) return
  for (let el = startContainer.parentElement; el && el !== viewport; el = el.parentElement) {
    if (el instanceof HTMLDetailsElement) el.open = true
  }
  const range = document.createRange()
  range.setStart(startContainer, startOffset)
  range.setEnd(endContainer, endOffset)
  const first = range.getClientRects()[0]
  if (!first) return
  viewport.scrollTop += first.top + first.height / 2 - viewport.getBoundingClientRect().top - viewport.clientHeight / 2
  const scroller = startContainer.parentElement?.closest('pre, table')
  if (scroller && scroller.scrollWidth > scroller.clientWidth) {
    scroller.scrollLeft += first.left - scroller.getBoundingClientRect().left - scroller.clientWidth / 3
  }
}

function SearchBar({ viewport, revision, close }: Props & { close(): void }) {
  const [query, setQuery] = useState('')
  const [{ hits, index }, setResults] = useState<{ hits: Hits; index: number }>({ hits: [], index: 0 })
  const active = hits[index]

  useLayoutEffect(() => {
    const root = viewport.current
    if (!root || !query.trim()) return
    const scan = () => {
      const next = findText(textBlocks(root), query)
      setResults((current) => refreshHits(current, next))
    }
    scan()
    // Task updates and edits can replace text without adding a feed event.
    const observer = new MutationObserver(scan)
    observer.observe(root, { childList: true, characterData: true, subtree: true })
    return () => observer.disconnect()
  }, [viewport, revision, query])

  useLayoutEffect(() => {
    if (!hits.length || typeof Highlight === 'undefined') return
    const highlight = new Highlight()
    for (const hit of hits) highlight.add(new StaticRange(hit))
    CSS.highlights.set('transcript-match', highlight)
    return () => { CSS.highlights.delete('transcript-match') }
  }, [hits])

  useLayoutEffect(() => {
    if (!active || typeof Highlight === 'undefined') return
    const current = new Highlight(new StaticRange(active))
    current.priority = 1
    CSS.highlights.set('transcript-current', current)
    return () => { CSS.highlights.delete('transcript-current') }
  }, [active])

  // Incoming chunks update the count without repeatedly scrolling away from what the user is reading.
  useLayoutEffect(() => {
    if (active && viewport.current) reveal(viewport.current, active)
  }, [viewport, active?.startContainer, active?.startOffset])

  function move(delta: 1 | -1) {
    if (!hits.length) return
    const next = moveHit(index, hits.length, delta)
    if (next === index && viewport.current) reveal(viewport.current, hits[next])
    setResults({ hits, index: next })
  }

  return <div className="transcript-find" role="search" aria-label="会话内容">
    <input autoFocus maxLength={maxFindLength} aria-label="在当前会话中查找" placeholder="在当前会话中查找" value={query}
      onChange={(event) => {
        setQuery(event.target.value)
        setResults({ hits: [], index: 0 })
      }} onKeyDown={(event) => {
        if (event.key !== 'Enter' || event.nativeEvent.isComposing || event.keyCode === 229) return
        event.preventDefault()
        move(event.shiftKey ? -1 : 1)
      }} />
    <span role="status">{query.trim() && (hits.length ? `${index + 1} / ${hits.length}` : '无匹配')}</span>
    <button className="quiet" aria-label="上一个匹配项" title="上一个（Shift Enter）"
      disabled={!hits.length} onClick={() => move(-1)}>
      <svg viewBox="0 0 20 20" aria-hidden="true"><path d="m5 12 5-5 5 5" /></svg>
    </button>
    <button className="quiet" aria-label="下一个匹配项" title="下一个（Enter）"
      disabled={!hits.length} onClick={() => move(1)}>
      <svg viewBox="0 0 20 20" aria-hidden="true"><path d="m5 8 5 5 5-5" /></svg>
    </button>
    <button className="quiet" aria-label="关闭查找" title="关闭查找（Esc）" onClick={close}>
      <svg viewBox="0 0 20 20" aria-hidden="true"><path d="m5 5 10 10m0-10L5 15" /></svg>
    </button>
  </div>
}

export function TranscriptFind({ viewport, revision }: Props) {
  const [open, setOpen] = useState(false)
  const trigger = useRef<HTMLButtonElement>(null)
  const previous = useRef<HTMLElement | null>(null)

  function close() {
    setOpen(false)
    const target = previous.current
    if (target?.isConnected && target !== document.body) target.focus({ preventScroll: true })
    else trigger.current?.focus()
  }

  useEffect(() => {
    function keyDown(event: KeyboardEvent) {
      if (event.defaultPrevented || event.isComposing || event.keyCode === 229 || document.querySelector('dialog[open]')) return
      if ((event.metaKey || event.ctrlKey) && !event.shiftKey && !event.altKey && event.key.toLowerCase() === 'f') {
        event.preventDefault()
        if (open) {
          const field = document.querySelector<HTMLInputElement>('.transcript-find input')
          field?.focus()
          field?.select()
        } else {
          previous.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
          setOpen(true)
        }
      } else if (open && event.key === 'Escape') {
        event.preventDefault()
        close()
      }
    }
    window.addEventListener('keydown', keyDown)
    return () => window.removeEventListener('keydown', keyDown)
  }, [open])

  return <>
    <button className="quiet transcript-find-trigger" aria-label="查找会话内容" title="查找会话内容（⌘ F）"
      aria-keyshortcuts="Meta+F Control+F" aria-expanded={open} onClick={() => {
        if (open) close()
        else {
          previous.current = trigger.current
          setOpen(true)
        }
      }}>
      <svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="8.5" cy="8.5" r="5.7" /><path d="m13 13 4.3 4.3" /></svg>
    </button>
    {open && <SearchBar viewport={viewport} revision={revision} close={close} />}
  </>
}
