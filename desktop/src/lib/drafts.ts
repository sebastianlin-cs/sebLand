import { useMemo, useSyncExternalStore } from 'react'
import { displayError } from './api'
import type { Draft } from './mentions'

interface ComposerState {
  draft: Draft
  recipient: string
  busy: boolean
  error: string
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
    edit(patch: Partial<Pick<ComposerState, 'draft' | 'recipient'>>) {
      const state = read()
      if (!state.busy) save({ ...state, ...patch, error: '' })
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
