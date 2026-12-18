import { describe, expect, it, vi } from 'vitest'
import { threadDraft } from '../src/lib/drafts'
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
