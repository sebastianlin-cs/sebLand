import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { DelegationCard, RequestCard } from '../src/OrchestratorCards'
import { RunCard } from '../src/RunCard'
import type { Event, EventData, EventType, Request } from '../src/lib/contracts'
import { routeMessage } from '../src/lib/mentions'
import { timeline } from '../src/lib/timeline'

describe('中控收件人', () => {
  const enabled = { enabled: true, ready: true, problem: null }
  const disabled = { ...enabled, enabled: false, ready: false }

  it.each([
    [disabled, [], 'default', ['claude'], '收件人'],
    [disabled, ['codex'], 'agent', ['codex'], '收件人　@codex'],
    [disabled, ['claude', 'codex'], 'agent', ['claude', 'codex'], '收件人　@claude、@codex'],
    [enabled, [], 'orchestrator', [], '交给中控'],
    [enabled, ['codex'], 'agent', ['codex'], '收件人　@codex'],
    [enabled, ['claude', 'codex'], 'orchestrator', ['claude', 'codex'], '交给中控（提示：@claude、@codex）'],
  ] as const)('配置 %j 选中 %j 时使用 %s 路由', (config, selected, kind, to, label) => {
    expect(routeMessage(selected, 'claude', config)).toMatchObject({ kind, to, label })
  })

  it('区分没有默认收件人、重复选择和中控缺 key', () => {
    expect(routeMessage([], '')).toEqual({ kind: 'unaddressed', to: [], label: '输入 @ 选择 agent' })
    const noKey = { ...enabled, ready: false, problem: '请配置 key' }
    expect(routeMessage([], 'claude', noKey)).toMatchObject({ kind: 'orchestrator', to: [], problem: '请配置 key' })
    expect(routeMessage(['codex', 'codex'], 'claude', noKey)).toEqual({ kind: 'agent', to: ['codex'], label: '收件人　@codex' })
    expect(routeMessage(['codex', 'claude'], 'claude', noKey)).toMatchObject({ kind: 'orchestrator', problem: '请配置 key' })
  })
})

describe('中控时间线', () => {
  const reader = '100000000000'
  const writer = '200000000000'
  const ts = '2026-12-10T12:00:00-05:00'
  const confirm: Request = {
    id: 'c1', kind: 'confirm', created_at: ts, agent: 'codex', access: 'write',
    workdir: 'thread', instructions: '实现改动', attach: [reader, 'm1'],
  }
  const sha = '1234567890abcdef1234567890abcdef12345678'
  const event = <T extends EventType>(cursor: number, type: T, data: EventData[T], run: string | null = null, agent: string | null = null) =>
    ({ cursor: String(cursor), ts, type, data, run, agent }) as Event
  const events = [
    event(1, 'message.user', { text: '开始', targets: [], orchestrator: true }),
    event(2, 'orchestrator.status', { status: 'thinking' }),
    event(3, 'message.orchestrator', { text: '我先检查', truncated: false }),
    event(4, 'orchestrator.usage', { model: 'deepseek', input_tokens: 1, output_tokens: 2, cache_read_tokens: 0, cost_usd: 0.01, estimated: false }),
    event(5, 'orchestrator.delegate', { call: 'review', agent: 'claude', access: 'read',
      workdir: 'thread', instructions: '检查', attach: ['m1'] }, reader, 'claude'),
    event(6, 'run.status', { status: 'queued', origin: 'orchestrator' }, reader, 'claude'),
    event(7, 'orchestrator.request', { call: 'request', request: confirm }),
    event(8, 'orchestrator.status', { status: 'idle' }),
  ]

  it('按事件顺序显示气泡、分派、运行和待确认卡片，思考和用量不生成历史条目', () => {
    expect(timeline(events.slice(0, 2)).orchestratorStatus).toMatchObject({ status: 'thinking' })
    const history = timeline(events)
    expect(history.orchestratorStatus).toMatchObject({ status: 'idle' })
    expect(history.entries.map(({ kind, key }) => [kind, key])).toEqual([
      ['user', '1'], ['orchestrator', '3'], ['delegation', '5'], ['run', reader], ['request', '7'],
    ])
    expect(history.entries[1]).toMatchObject({ text: '我先检查' })
    const delegation = history.entries.find((entry) => entry.kind === 'delegation')!
    expect(delegation.run).toBe(reader)
    const markup = renderToStaticMarkup(createElement(DelegationCard, { entry: delegation }))
    expect(markup).toContain(`href="#run-${reader}"`)
    expect(markup).toContain('href="#m1"')
    expect(markup).toContain('中控 → @claude（只读）')
    const pending = history.entries.find((entry) => entry.kind === 'request')!
    expect(pending).toMatchObject({ request: confirm })
    expect(pending.resolution).toBeUndefined()
    expect(renderToStaticMarkup(createElement(RequestCard, { entry: pending, thread: 'thread' }))).toContain('>修改</button>')
  })

  it('在原位置显示已执行、修改后的指令和指向可写运行的链接，并渲染提交短 sha', () => {
    const history = timeline([
      ...events,
      event(9, 'orchestrator.resolve', { request: confirm.id, action: 'edit', instructions: '新指令' }, writer, 'codex'),
      event(10, 'run.status', { status: 'queued', origin: 'orchestrator' }, writer, 'codex'),
      event(11, 'run.status', { status: 'done', changed_files: [], denials: [], duration_s: 1,
        git: { branch: 'main', head_before: 'abcdef', head_after: sha, commits: [{ sha, subject: '更新入口' }] } }, writer, 'codex'),
      event(12, 'orchestrator.status', { status: 'idle', error: '已到上限' }),
    ])
    const resolved = history.entries.find((entry) => entry.kind === 'request')!
    expect(resolved).toMatchObject({ key: '7', resolution: { action: 'edit', run: writer, instructions: '新指令' } })
    expect(history.entries.at(-1)).toEqual({ kind: 'orchestrator-error', key: '12', text: '已到上限' })
    const markup = renderToStaticMarkup(createElement(RequestCard, { entry: resolved, thread: 'thread' }))
    expect(markup).toContain('已执行')
    expect(markup).toContain('新指令')
    expect(markup).toContain(`href="#run-${writer}"`)
    const run = renderToStaticMarkup(createElement(RunCard, { run: history.runs[1] }))
    expect(run).toContain(`id="run-${writer}"`)
    expect(run).toContain('中控分派')
    expect(run).toContain('<code>main</code>')
    expect(run).toContain('更新入口')
    expect(run).toContain(`title="${sha}">${sha.slice(0, 7)}</code>`)
  })

  it('原地显示取消的原因和回答结果', () => {
    const question: Request = { id: 'q2', kind: 'question', created_at: ts, question: '哪个分支？', options: ['main'] }
    const history = timeline([
      ...events,
      event(9, 'orchestrator.request', { call: 'question', request: question }),
      event(10, 'orchestrator.resolve', { request: confirm.id, action: 'cancel', reason: '先暂停' }),
      event(11, 'orchestrator.resolve', { request: question.id, action: 'answer', answer: 'main' }),
      event(12, 'orchestrator.status', { status: 'stopped' }),
    ])
    const requests = history.entries.filter((entry) => entry.kind === 'request')
    const markup = requests.map((entry) => renderToStaticMarkup(createElement(RequestCard, { entry, thread: 'thread' })))
    expect(markup[0]).toContain('已取消')
    expect(markup[0]).toContain('先暂停')
    expect(markup[1]).toContain('已回答')
    expect(markup[1]).toContain('main')
    expect(history.orchestratorStatus).toMatchObject({ status: 'stopped' })
  })
})
