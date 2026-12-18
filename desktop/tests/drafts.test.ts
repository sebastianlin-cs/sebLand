import { describe, expect, it, vi } from 'vitest'
import { draftRecipient, enterAction, threadDraft } from '../src/lib/drafts'
import { messagePayload, selectMention } from '../src/lib/mentions'

describe('会话草稿', () => {
  it('相同的文字按会话保留选中的 @ 标记和手动收件人', () => {
    const plain = { text: '@codex 按 @claude 的方案实现', mentions: [] }
    const selected = selectMention(plain, { start: 0, end: 6 }, 'codex')
    threadDraft('a').edit({ draft: selected })
    threadDraft('b').edit({ draft: plain, recipient: 'claude' })

    const a = threadDraft('a').read()
    const b = threadDraft('b').read()
    expect(messagePayload(a.draft, a.recipient)).toEqual({ text: plain.text, to: ['codex'] })
    expect(messagePayload(b.draft, b.recipient)).toEqual({ text: plain.text, to: ['claude'] })
    expect(threadDraft('c').read().draft.text).toBe('')
  })

  it('发送中切回也无法重发，成功只清空原会话', async () => {
    const first = threadDraft('first')
    first.edit({ draft: { text: '处理', mentions: [] }, recipient: 'codex' })
    const request = Promise.withResolvers<void>()
    const post = vi.fn(() => request.promise)
    const finished = first.send(post)

    const other = threadDraft('other')
    other.edit({ draft: { text: '/task 检查\n保留换行', mentions: [] } })
    const back = threadDraft('first')
    expect(back.read().busy).toBe(true)
    expect(back.hasDraft()).toBe(false)
    await back.send(post)
    expect(post).toHaveBeenCalledOnce()

    request.resolve()
    await finished
    expect(back.read()).toEqual({ draft: { text: '', mentions: [] }, recipient: '', busy: false, error: '' })
    expect(other.read().draft.text).toBe('/task 检查\n保留换行')
    expect(other.hasDraft()).toBe(true)
  })

  it('切走后原请求失败，恢复原稿、收件人和错误，允许重试', async () => {
    const first = threadDraft('failed')
    const draft = selectMention({ text: '写代码', mentions: [] }, { start: 0, end: 0 }, 'codex')
    first.edit({ draft, recipient: 'claude' })
    const request = Promise.withResolvers<void>()
    const finished = first.send(() => request.promise)
    first.edit({ recipient: 'someone' })
    request.reject(new Error('服务不可用'))
    await finished

    const back = threadDraft('failed')
    expect(back.read()).toEqual({ draft, recipient: 'claude', error: '服务不可用', busy: false })
    expect(back.hasDraft()).toBe(true)
    const retry = vi.fn(async () => {})
    await back.send(retry)
    expect(retry).toHaveBeenCalledOnce()
    expect(back.read().error).toBe('')
    expect(back.hasDraft()).toBe(false)
  })

  it('草稿标记忽略空白，仅通知当前会话的活跃订阅者', () => {
    const target = threadDraft('watch')
    const changed = vi.fn()
    const stop = target.subscribe(changed)
    threadDraft('elsewhere').edit({ recipient: 'claude' })
    expect(changed).not.toHaveBeenCalled()
    threadDraft('watch').edit({ draft: { text: ' \n ', mentions: [] } })
    expect(target.hasDraft()).toBe(false)
    expect(target.read().draft.text).toBe(' \n ')
    expect(changed).toHaveBeenCalledOnce()
    stop()
    target.edit({ draft: { text: '下一步', mentions: [] } })
    expect(changed).toHaveBeenCalledOnce()
    expect(target.hasDraft()).toBe(true)
  })
})

describe('草稿的收件人', () => {
  const agents = [{ name: 'claude' }, { name: 'codex' }]

  it('显式收件人被删除时禁止退回上一个 agent，可重新选择或用 @ 指定', () => {
    const handle = threadDraft('deleted')
    const draft = { text: '继续检查', mentions: [] }
    handle.edit({ draft, recipient: 'codex' }, 'claude')
    const back = threadDraft('deleted')
    const remaining = agents.slice(0, 1)
    const { currentRecipient, missing } = draftRecipient(back.read(), remaining, 'claude')
    expect(missing).toBe('codex')
    expect(currentRecipient).toBe('')
    expect(messagePayload(draft, currentRecipient).to).toEqual([])
    const selected = selectMention(draft, { start: 0, end: 0 }, 'claude')
    expect(messagePayload(selected, currentRecipient).to).toEqual(['claude'])
    back.edit({ recipient: 'claude' })
    expect(draftRecipient(back.read(), remaining, 'claude')).toEqual({ currentRecipient: 'claude', missing: '' })
  })

  it('草稿保留开始输入时的默认收件人，清空后跟随最近回复', () => {
    const draft = threadDraft('default')
    draft.edit({ draft: { text: '帮忙', mentions: [] } }, 'claude')
    const back = threadDraft('default')
    back.edit({ draft: { text: '帮忙看一下', mentions: [] } }, 'codex')
    expect(draftRecipient(back.read(), agents, 'codex').currentRecipient).toBe('claude')
    expect(draftRecipient(back.read(), agents.slice(1), 'codex')).toEqual({ currentRecipient: '', missing: 'claude' })
    back.edit({ draft: { text: '', mentions: [] } }, 'codex')
    expect(draftRecipient(back.read(), agents, 'codex').currentRecipient).toBe('codex')
  })
})

it('按住回车切换会话后不自动发送或选中 @，单次回车仍按原规则处理', () => {
  const key = { repeat: false, shiftKey: false, ctrlKey: false, metaKey: false }
  expect(enterAction({ ...key, repeat: true }, false, false)).toBe('ignore')
  expect(enterAction({ ...key, repeat: true }, false, true)).toBe('ignore')
  expect(enterAction({ ...key, repeat: true, metaKey: true }, true, false)).toBe('ignore')
  expect(enterAction(key, false, false)).toBe('send')
  expect(enterAction(key, false, true)).toBe('complete')
  expect(enterAction({ ...key, shiftKey: true }, false, false)).toBe('newline')
  expect(enterAction(key, true, false)).toBe('newline')
  expect(enterAction({ ...key, metaKey: true }, true, false)).toBe('send')
})
