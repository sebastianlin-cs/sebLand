import { afterEach, describe, expect, it, vi } from 'vitest'
import { windowOptions } from '../electron/window-options.ts'
import { displayError, checked } from '../src/lib/api'
import type { Event, EventData, EventType } from '../src/lib/contracts'
import { backspaceMention, editDraft, messagePayload, selectMention, textareaEdit, updateMentionQuery } from '../src/lib/mentions'
import type { Draft } from '../src/lib/mentions'
import { followStream, SseParser } from '../src/lib/sse'
import { runText, timeline, toolStatus, totalUsage } from '../src/lib/timeline'

describe('SSE 解析与重连', () => {
  afterEach(() => vi.useRealTimers())

  it('解析分块、多帧、心跳和无 id 的帧', () => {
    const parser = new SseParser()
    expect(parser.feed('id: 42\r\nevent: text.done\r\ndata: {"text":"片')).toEqual([])
    expect(parser.feed('段"}\r\n\r')).toEqual([])
    expect(parser.feed('\n: ping\n\nevent: task.update\ndata: {}\n\nid: 55\ndata: first\ndata: second\n\n')).toEqual([
      { id: '42', event: 'text.done', data: '{"text":"片段"}' },
      { event: 'task.update', data: '{}' },
      { id: '55', event: 'message', data: 'first\nsecond' },
    ])
  })

  it('按 1、2、5、5 秒重连，从最后一条有 id 的事件继续', async () => {
    vi.useFakeTimers()
    const lifetime = new AbortController()
    const open = vi.fn(async (_cursor: string | undefined, _signal: AbortSignal): Promise<Response> => {
      if (open.mock.calls.length === 1) return new Response('id: 17\nevent: text.done\ndata: {}\n\nevent: task.update\ndata: {}\n\n')
      if (open.mock.calls.length === 5) {
        return new Response('id: 17\ndata: duplicate\n\nid: 38\ndata: later\n\n')
      }
      throw new Error('offline')
    })
    const frame = vi.fn()
    const disconnected = vi.fn()
    const following = followStream({ open, frame, disconnected, signal: lifetime.signal, cursor: '5' })
    await vi.advanceTimersByTimeAsync(0)
    expect(disconnected).toHaveBeenCalledTimes(1)
    for (const [index, interval] of [1000, 2000, 5000, 5000].entries()) {
      await vi.advanceTimersByTimeAsync(interval - 1)
      expect(open).toHaveBeenCalledTimes(index + 1)
      await vi.advanceTimersByTimeAsync(1)
      expect(open).toHaveBeenCalledTimes(index + 2)
    }
    expect(open.mock.calls.map(([after]) => after)).toEqual(['5', '17', '17', '17', '17'])
    expect(frame.mock.calls.map(([message]) => message.id)).toEqual(['17', undefined, '38'])
    lifetime.abort()
    await following
    expect(vi.getTimerCount()).toBe(0)
  })
})

describe('对话事件', () => {
  const event = <T extends EventType>(cursor: number, type: T, data: EventData[T], run = '000001') =>
    ({ cursor: String(cursor), ts: '2026-12-10T12:00:00-05:00', type, data, run, agent: 'codex' }) as Event

  it('按 item 用 done 替换 delta，复制回复和正文各用自己的事件', () => {
    const events = [
      event(1, 'run.status', { status: 'running', model: 'actual-model', session: 's', new_session: true }),
      event(2, 'text.delta', { item: 'a', text: '草' }),
      event(3, 'text.delta', { item: 'a', text: '稿' }),
      event(4, 'text.done', { item: 'a', text: '正文' }),
      event(5, 'text.done', { item: 'b', text: '第二段' }),
      event(6, 'message.agent', { text: '复制用的完整正文', truncated: false }),
      event(7, 'usage', { models: ['actual-model'], input_tokens: 3, output_tokens: 8, cache_read_tokens: 2 }),
    ]
    expect(runText(timeline(events.slice(0, 3)).runs[0])).toEqual(['草稿'])
    const live = timeline(events)
    const history = timeline(events.filter((item) => item.type !== 'text.delta'))
    expect(runText(live.runs[0])).toEqual(['正文', '第二段'])
    expect(runText(history.runs[0])).toEqual(['正文', '第二段'])
    expect(live.runs[0].reply?.text).toBe('复制用的完整正文')
    expect(live.runs[0].model).toBe('actual-model')
    expect(live.models.get('codex')).toBe('actual-model')
    expect(live.lastAgent).toBe('codex')
    expect(totalUsage(live.runs)).toEqual({ models: ['actual-model'], input_tokens: 3, output_tokens: 8, cache_read_tokens: 2 })
    expect(runText(timeline([events[5]]).runs[0])).toEqual(['复制用的完整正文'])
  })

  it('用历史事件的收件人和按事件顺序最近运行的模型', () => {
    const result = timeline([
      event(1, 'message.user', { text: '  请参考 @codex\n', targets: ['claude'] }),
      event(2, 'run.status', { status: 'queued' }, 'older'),
      event(3, 'run.status', { status: 'queued' }, 'newer'),
      event(4, 'run.status', { status: 'running', session: 'session', model: 'first', new_session: true }, 'newer'),
      event(5, 'run.status', { status: 'running', session: 'session', model: 'last', new_session: false }, 'older'),
    ])
    expect(result.entries[0]).toMatchObject({ text: '  请参考 @codex\n', targets: ['claude'] })
    expect(result.models.get('codex')).toBe('last')
  })

  it.each(['done', 'failed', 'stopped'] as const)('运行进入 %s 后，未结束的工具显示未完成', (status) => {
    const events = [
      event(1, 'run.status', { status: 'running', session: 'session', model: 'model', new_session: true }),
      event(2, 'tool.start', { item: 'open', name: 'read', input: {} }),
      event(3, 'tool.start', { item: 'completed', name: 'read', input: {} }),
      event(4, 'tool.end', { item: 'completed', ok: true, output: '' }),
    ]
    const [active] = timeline(events).runs
    expect(toolStatus(active.tools.get('open')!, active.status)).toBe('运行中')
    const [ended] = timeline([...events, event(5, 'run.status', { status, duration_s: 1, changed_files: [],
      denials: [{ item: 'denied', name: 'write', input: {} }],
    })]).runs
    expect(toolStatus(ended.tools.get('open')!, ended.status)).toBe('未完成')
    expect(toolStatus(ended.tools.get('completed')!, ended.status)).toBe('完成')
    expect(toolStatus(ended.tools.get('denied')!, ended.status)).toBe('被拒绝')
  })

  it('配对工具开始和结束，绑定拒绝记录，保留停止前的外部文件改动', () => {
    const events = [
      event(1, 'run.status', { status: 'queued' }),
      event(2, 'tool.start', { item: 'tool-a', name: 'shell', input: ' command ' }),
      event(3, 'tool.end', { item: 'tool-a', ok: false, output: '拒绝' }),
      event(4, 'file.change', { path: '/foo', kind: 'edit', outside: true }),
      event(5, 'run.status', { status: 'stopped', duration_s: 0.2, changed_files: [],
        denials: [{ item: 'tool-a', name: 'shell', input: ' command ' }] }),
    ]
    const [run] = timeline(events).runs
    expect(run.status).toBe('stopped')
    expect(run.tools.get('tool-a')).toMatchObject({
      start: { input: ' command ' }, end: { ok: false, output: '拒绝' }, denial: { item: 'tool-a' },
    })
    expect(run.files).toEqual([{ path: '/foo', kind: 'edit', outside: true }])
  })
})

describe('选中的 @ 收件人', () => {
  const empty: Draft = { text: '', mentions: [] }

  it('用中文前的 @ 打开列表并连续过滤，选中后按原文发送', () => {
    const query = updateMentionQuery(null, { start: 1, end: 1, inserted: '@' }, 'insertText')
    expect(query).toEqual({ start: 1, end: 2 })
    const narrowed = updateMentionQuery(query, { start: 2, end: 2, inserted: '程序员' }, 'insertCompositionText')
    expect(narrowed).toEqual({ start: 1, end: 5 })
    const result = selectMention({ text: '请@程序员 原样  ', mentions: [] }, narrowed!, 'codex')
    expect(messagePayload(result, 'claude')).toEqual({ text: '请@codex 原样  ', to: ['codex'] })
  })

  it('手打或粘贴的 @ 只是文本，粘贴不打开列表', () => {
    const typed = editDraft(empty, { start: 0, end: 0, inserted: '@codex' })
    const paste = { start: 7, end: 7, inserted: '@codex' }
    expect(updateMentionQuery(null, paste, 'insertFromPaste')).toBeNull()
    expect(updateMentionQuery(null, { ...paste, inserted: '@' }, 'insertFromPaste')).toBeNull()
    expect(messagePayload(typed, '')).toEqual({ text: '@codex', to: [] })
    expect(messagePayload(editDraft({ ...typed, text: '@codex ' }, paste), 'claude')).toEqual({
      text: '@codex @codex', to: ['claude'],
    })
  })

  it('在标记末尾退格一次删干净，改动标记中间后它变成普通文字', () => {
    const draft = selectMention({ text: '前缀 @ 后缀', mentions: [] }, { start: 3, end: 4 }, 'codex')
    expect(backspaceMention(draft, 9)).toEqual({ text: '前缀  后缀', mentions: [] })
    const changed = editDraft(draft, { start: 7, end: 7, inserted: '!' })
    expect(messagePayload(changed, 'claude')).toEqual({ text: '前缀 @cod!ex 后缀', to: ['claude'] })
  })

  it('按文本位置去重，且编辑时保留没有碰到的标记', () => {
    let draft = selectMention(empty, { start: 0, end: 0 }, 'codex')
    draft = selectMention(draft, { start: 0, end: 0 }, 'claude')
    draft = selectMention(draft, { start: 0, end: 0 }, 'codex')
    expect(messagePayload(draft, '')).toEqual({ text: '@codex@claude@codex', to: ['codex', 'claude'] })
    const erased = backspaceMention(draft, 6)!
    expect(messagePayload(erased, 'other')).toEqual({ text: '@claude@codex', to: ['claude', 'codex'] })
    const task = editDraft(erased, { start: 0, end: 0, inserted: '/task ' })
    expect(messagePayload(task, 'other')).toEqual({ text: '/task @claude@codex' })
  })

  it('在相同文本间插入、删除或粘贴时，使用实际选择范围', () => {
    const draft = selectMention({ text: '@codex', mentions: [] }, { start: 0, end: 0 }, 'codex')
    const edit = textareaEdit(draft.text, '@codex', 0, { start: 0, end: 6 })
    expect(editDraft(draft, edit)).toEqual({ text: '@codex', mentions: [] })
    expect(textareaEdit('xxx', 'xxxx', 2, { start: 1, end: 1 })).toEqual({ start: 1, end: 1, inserted: 'x' })
    expect(textareaEdit('xxx', 'xx', 1, { start: 2, end: 2 })).toEqual({ start: 1, end: 2, inserted: '' })
  })
})

it('保留 error.message，并在 401 和 403 时提示重启', async () => {
  for (const status of [401, 403, 409]) {
    const response = new Response('{"error":{"message":"服务原文"}}', { status })
    const error = await checked(response).catch((error: unknown) => error)
    expect(displayError(error)).toBe(status === 409 ? '服务原文' : '服务原文 请重启 app。')
  }
})

it('Electron 启用隔离、沙箱并关闭 Node 集成', () => {
  expect(windowOptions.webPreferences).toMatchObject({
    contextIsolation: true, sandbox: true, nodeIntegration: false,
  })
})
