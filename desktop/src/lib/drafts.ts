import { useMemo, useSyncExternalStore } from 'react'
import { displayError } from './api'
import type { Draft } from './mentions'

interface ComposerState {
  draft: Draft
  recipient: string
  defaultRecipient?: string
  busy: boolean
  error: string
}

export function draftRecipient(state: ComposerState, agents: readonly { name: string }[], lastAgent?: string) {
  const saved = state.recipient || state.defaultRecipient || ''
  const target = saved || lastAgent || ''
  const currentRecipient = agents.some(({ name }) => name === target) ? target : ''
  return { currentRecipient, missing: currentRecipient ? '' : saved }
}

export function enterAction(key: Pick<KeyboardEvent, 'repeat' | 'shiftKey' | 'ctrlKey' | 'metaKey'>,
  task: boolean, hasSuggestion: boolean) {
  // Holding Enter to switch threads must not send the newly focused draft.
  if (key.repeat) return 'ignore'
  if (key.shiftKey) return 'newline'
  if (key.metaKey || key.ctrlKey) return 'send'
  if (hasSuggestion) return 'complete'
  return task ? 'newline' : 'send'
}

// A send can outlive its Composer. Keep drafts and in-flight state in this window only.
const empty: ComposerState = { draft: { text: '', mentions: [] }, recipient: '', busy: false, error: '' }
const drafts = new Map<string, ComposerState>()
const changes = new EventTarget()

export function threadDraft(thread: string) {
  const read = () => drafts.get(thread) ?? empty

  function save(state: ComposerState) {
    if (state.draft.text || state.recipient) drafts.set(thread, state)
    else drafts.delete(thread)
    changes.dispatchEvent(new Event(thread))
  }

  return {
    read,
    subscribe(notify: () => void) {
      changes.addEventListener(thread, notify)
      return () => changes.removeEventListener(thread, notify)
    },
    hasDraft() {
      const { draft, busy } = read()
      return !busy && !!draft.text.trim()
    },
    edit(patch: Partial<Pick<ComposerState, 'draft' | 'recipient'>>, defaultRecipient?: string) {
      const state = read()
      if (state.busy) return
      const next = { ...state, ...patch, error: '' }
      // A later reply must not silently reroute a message already being written.
      if (!next.draft.text.trim()) delete next.defaultRecipient
      else if (defaultRecipient) next.defaultRecipient ??= defaultRecipient
      save(next)
    },
    async send(post: () => Promise<unknown>) {
      const state = read()
      if (state.busy || !state.draft.text.trim()) return
      save({ ...state, busy: true, error: '' })
      try {
        await post()
        save(empty)
      } catch (failure) {
        save({ ...state, error: displayError(failure) })
      }
    },
  }
}

export function useThreadDraft(thread: string) {
  const store = useMemo(() => threadDraft(thread), [thread])
  const state = useSyncExternalStore(store.subscribe, store.read)
  return { ...state, edit: store.edit, send: store.send }
}

export function useHasDraft(thread: string): boolean {
  const store = useMemo(() => threadDraft(thread), [thread])
  return useSyncExternalStore(store.subscribe, store.hasDraft)
}
