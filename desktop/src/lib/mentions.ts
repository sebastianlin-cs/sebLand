import type { OrchestratorConfig } from './contracts'

export const AGENT_NAME = /^[a-z][a-z0-9-]{0,31}$/
export const isTaskMessage = (text: string) => /^\/task(?:\s|$)/.test(text)

type TextRange = { start: number; end: number }
export type TextEdit = TextRange & { inserted: string }
export type Mention = TextRange & { name: string }
export type Draft = { text: string; mentions: Mention[] }

export function editDraft(draft: Draft, { start, end, inserted }: TextEdit): Draft {
  if (start === end && !inserted) return draft
  const shift = inserted.length - (end - start)
  return {
    text: draft.text.slice(0, start) + inserted + draft.text.slice(end),
    mentions: draft.mentions.flatMap((mention) => {
      if (mention.end <= start) return [mention]
      if (mention.start >= end) return [{ ...mention, start: mention.start + shift, end: mention.end + shift }]
      return []
    }),
  }
}

export function selectMention(draft: Draft, range: TextRange, name: string): Draft {
  const inserted = '@' + name
  const next = editDraft(draft, { ...range, inserted })
  const mention = { start: range.start, end: range.start + inserted.length, name }
  return { ...next, mentions: [...next.mentions, mention].sort((a, b) => a.start - b.start) }
}

export function backspaceMention(draft: Draft, caret: number): Draft | undefined {
  const mention = draft.mentions.find(({ end }) => end === caret)
  if (mention) return editDraft(draft, { ...mention, inserted: '' })
}

export function orchestratorHint(targets: readonly string[]) {
  return targets.length ? `交给中控（提示：${targets.map((name) => '@' + name).join('、')}）` : '交给中控'
}

type RoutingConfig = Pick<OrchestratorConfig, 'enabled' | 'ready' | 'problem'>
type MessageRoute = { kind: 'agent' | 'default' | 'unaddressed' | 'orchestrator'; to: string[]; label: string; problem?: string }

export function routeMessage(selected: readonly string[], recipient: string, orchestrator?: RoutingConfig | null): MessageRoute {
  const to = [...new Set(selected)]
  if (orchestrator?.enabled && to.length !== 1) {
    return { kind: 'orchestrator', to, label: orchestratorHint(to),
      problem: orchestrator.ready ? undefined : orchestrator.problem ?? undefined }
  }
  if (to.length) return { kind: 'agent', to, label: `收件人　${to.map((name) => '@' + name).join('、')}` }
  if (recipient) return { kind: 'default', to: [recipient], label: '收件人' }
  return { kind: 'unaddressed', to, label: '输入 @ 选择 agent' }
}

export function messagePayload(draft: Draft, recipient: string, orchestrator?: RoutingConfig | null) {
  if (isTaskMessage(draft.text)) return { text: draft.text }
  return { text: draft.text, to: routeMessage(draft.mentions.map(({ name }) => name), recipient, orchestrator).to }
}

export function textareaEdit(text: string, value: string, caret: number, selection?: TextRange): TextEdit {
  const shift = value.length - text.length
  if (selection) {
    let { start, end } = selection
    if (start === end && shift < 0) {
      start = Math.min(start, caret)
      end = start - shift
    }
    const nextEnd = end + shift
    // Native selection disambiguates repeated text. Replacements such as undo can edit a different range.
    if (nextEnd >= start && caret === nextEnd && text.slice(0, start) === value.slice(0, start)
      && text.slice(end) === value.slice(nextEnd)) return { start, end, inserted: value.slice(start, nextEnd) }
  }
  let start = 0
  while (start < caret && start < text.length && text[start] === value[start]) start++
  let end = text.length
  let nextEnd = value.length
  while (end > start && nextEnd > start && text[end - 1] === value[nextEnd - 1]) {
    end--
    nextEnd--
  }
  return { start, end, inserted: value.slice(start, nextEnd) }
}

export function updateMentionQuery(query: TextRange | null, edit: TextEdit, inputType: string): TextRange | null {
  const { start, end, inserted } = edit
  const typing = inputType === 'insertText' || inputType === 'insertCompositionText'
  if (typing && inserted === '@') return { start, end: start + 1 }
  if (query && (typing || inputType.startsWith('delete')) && start > query.start && end <= query.end
    && !/[@\n]/.test(inserted)) return { start: query.start, end: query.end + inserted.length - (end - start) }
  return null
}
