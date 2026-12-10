import { afterEach, describe, expect, it, vi } from 'vitest'
import { windowOptions } from '../electron/window-options.ts'
import { displayError, checked } from '../src/lib/api'
import type { Event, EventData, EventType } from '../src/lib/contracts'
import { mentionAt, mentions } from '../src/lib/mentions'
import { followStream, SseParser } from '../src/lib/sse'
import { runText, timeline, totalUsage } from '../src/lib/timeline'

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
    expect(live.lastAgent).toBe('codex')
    expect(totalUsage(live.runs)).toEqual({ models: ['actual-model'], input_tokens: 3, output_tokens: 8, cache_read_tokens: 2 })
    expect(runText(timeline([events[5]]).runs[0])).toEqual(['复制用的完整正文'])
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

it('按名字格式和前置字符规则解析 @，补全使用同样的边界', () => {
  const max = 'a' + '-1'.repeat(15) + 'b'
  expect(mentions(`@codex a@no 9@no 中@no @@no (@claude), @codex @${max} @${max}x @Z @1 @a-b2 @ding请看`))
    .toEqual(['codex', 'claude', max, 'a-b2', 'ding'])
  expect(mentionAt('看 @codex 文档', 5)).toEqual({ start: 2, end: 8, query: 'co' })
  expect(mentionAt('看@code', 5)).toBeNull()
  expect(mentionAt('你好 @', 4)).toEqual({ start: 3, end: 4, query: '' })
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
