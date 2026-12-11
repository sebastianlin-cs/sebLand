import { fileURLToPath } from 'node:url'
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'
import { startBackend } from '../electron/backend.ts'
import type {
  Agent, Event, EventsPage, OrchestratorConfig, Project, Request, ResolveRequestBody, ResolveRequestResult, Run, SendResult, Thread,
} from '../src/lib/contracts'

const executable = fileURLToPath(new URL('../mock/sebland-mock', import.meta.url))
const services: ReturnType<typeof startBackend>[] = []

async function start(scenario: string) {
  const service = startBackend(executable, undefined, {
    ...process.env,
    SEBLAND_MOCK_ORCHESTRATOR: scenario,
    SEBLAND_MOCK_ORCHESTRATOR_MS: '160',
    SEBLAND_MOCK_EVENT_MS: '35',
  })
  services.push(service)
  const { port, token } = await service.ready
  return async function call<T>(path: string, status = 200, method = 'GET', body?: unknown): Promise<T> {
    const response = await fetch(`http://127.0.0.1:${port}/api${path}`, {
      method,
      headers: { Authorization: 'Bearer ' + token, ...(body !== undefined && { 'Content-Type': 'application/json' }) },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(4000),
    })
    const data = await response.json()
    expect(response.status, `${method} ${path} ${JSON.stringify(data)}`).toBe(status)
    return data as T
  }
}

type Call = Awaited<ReturnType<typeof start>>
async function makeThread(call: Call) {
  const { projects } = await call<{ projects: Project[] }>('/projects')
  return call<Thread>(`/projects/${projects[0].id}/threads`, 201, 'POST', {})
}
const threadPath = (thread: Thread) => '/threads/' + thread.id

async function send(call: Call, thread: Thread, to?: string[]) {
  return call<SendResult>(threadPath(thread) + '/messages', 202, 'POST', { text: '检查示例项目', to })
}

async function history(call: Call, thread: Thread): Promise<Event[]> {
  return (await call<EventsPage>(threadPath(thread) + '/events')).events
}

async function pendingRequest(call: Call, thread: Thread): Promise<Request> {
  let request: Request | undefined
  await vi.waitFor(async () => {
    const snapshot = await call<Thread>(threadPath(thread))
    request = snapshot.orchestrator?.pending[0]
    expect(snapshot.status).toBe('waiting')
    expect(request).toBeDefined()
  })
  return request!
}

function resolveCard(call: Call, thread: Thread, id: string, body: ResolveRequestBody, status = 200) {
  return call<ResolveRequestResult>(threadPath(thread) + '/orchestrator/requests/' + id, status, 'POST', body)
}

async function waitForReply(call: Call, thread: Thread, text: string) {
  await vi.waitFor(async () => expect(await history(call, thread)).toContainEqual(expect.objectContaining({
    type: 'message.orchestrator', data: expect.objectContaining({ text: expect.stringContaining(text) }),
  })))
}

describe.skipIf(Boolean(process.env.SEBLAND_TEST_BACKEND))('假服务中控接口', () => {
  let on: Call
  let question: Call
  let noKey: Call

  beforeAll(async () => {
    [on, question, noKey] = await Promise.all([start('on'), start('question'), start('no-key')])
  })
  afterAll(async () => { await Promise.all(services.map((service) => service.stop())) })

  it('读取启用状态，单选直接分派，多选作为提示并按脚本产生事件', async () => {
    expect(await on<OrchestratorConfig>('/orchestrator')).toMatchObject({ enabled: true, ready: true, problem: null })
    const thread = await makeThread(on)
    expect(thread.orchestrator).toEqual({ status: 'idle', cost_usd: 0, error: null, pending: [] })
    expect(await send(on, thread, ['claude', 'claude'])).toMatchObject({ runs: [{ agent: 'claude', origin: 'user' }] })
    const routed = await send(on, thread, ['claude', 'codex'])
    expect(routed).toEqual({ cursor: expect.any(String), runs: [], orchestrator: true })
    const request = await pendingRequest(on, thread)
    expect(request).toMatchObject({ kind: 'confirm', agent: 'committer', access: 'write' })
    const events = await history(on, thread)
    expect(events).toContainEqual(expect.objectContaining({
      cursor: routed.cursor, type: 'message.user', data: { text: '检查示例项目', targets: ['claude', 'codex'], orchestrator: true },
    }))
    expect(events.slice(events.findIndex((event) => event.cursor === routed.cursor))
      .filter(({ type }) => type === 'message.user' || !type.startsWith('run.') && type.includes('orchestrator'))
      .map(({ type, data }) => type === 'orchestrator.status' && 'status' in data ? data.status : type)).toEqual([
      'message.user', 'thinking', 'orchestrator.usage', 'message.orchestrator', 'orchestrator.delegate', 'idle',
      'thinking', 'orchestrator.usage', 'orchestrator.request', 'idle',
    ])
    const delegation = events.find(({ type }) => type === 'orchestrator.delegate')!
    expect(await on<Run>('/runs/' + delegation.run)).toMatchObject({ access: 'read', origin: 'orchestrator', git: null, status: 'done' })
    expect((await on<Thread>(threadPath(thread))).orchestrator!.cost_usd).toBeGreaterThan(0)
  })

  it.each(['run', 'edit'] as const)('处理 %s 卡片并在运行结束后汇总', async (action) => {
    const thread = await makeThread(on)
    expect(await send(on, thread)).toMatchObject({ orchestrator: true, runs: [] })
    const request = await pendingRequest(on, thread)
    const instructions = '安装修改后的示例入口'
    const body = action === 'edit' ? { action, instructions } : { action }
    const result = await resolveCard(on, thread, request.id, body)
    expect(result).toMatchObject({ request: { id: request.id }, run: { access: 'write', origin: 'orchestrator' } })
    expect(await resolveCard(on, thread, request.id, body, 409)).toMatchObject({ error: { code: 'conflict' } })
    await waitForReply(on, thread, '分派已完成')
    const run = await on<Run>('/runs/' + result.run!.id)
    expect(run).toMatchObject({ status: 'done', git: { branch: 'main', commits: [{ sha: expect.stringMatching(/^[a-f0-9]{40}$/), subject: '更新示例项目入口' }] } })
    const events = await history(on, thread)
    expect(events).toContainEqual(expect.objectContaining({
      type: 'orchestrator.resolve', agent: 'committer', run: run.id,
      data: { request: request.id, ...body },
    }))
    expect(events).toContainEqual(expect.objectContaining({
      type: 'message.agent', run: run.id, data: expect.objectContaining({
        text: expect.stringContaining(action === 'edit' ? instructions : '更新示例项目入口并提交。'),
      }),
    }))
  })

  it('权限下降返回 409，卡片可以继续取消并带回原因', async () => {
    const thread = await makeThread(on)
    await send(on, thread)
    const request = await pendingRequest(on, thread)
    const { agents } = await on<{ agents: Agent[] }>('/agents')
    const agent = agents.find(({ name }) => name === 'committer')!
    const path = '/agents/' + agent.name
    await on(path, 200, 'PUT', { ...agent, access: 'read' })
    try {
      expect(await resolveCard(on, thread, request.id, { action: 'run' }, 409)).toMatchObject({
        error: { message: expect.stringContaining('权限已变为只读') },
      })
      expect((await on<Thread>(threadPath(thread))).orchestrator?.pending).toContainEqual(request)
      expect(await resolveCard(on, thread, request.id, { action: 'cancel', reason: '改天再做' })).toEqual({ request })
      expect(await history(on, thread)).toContainEqual(expect.objectContaining({
        type: 'orchestrator.resolve', run: null, agent: null, data: { request: request.id, action: 'cancel', reason: '改天再做' },
      }))
      await waitForReply(on, thread, '取消这次分派')
    } finally {
      await on(path, 200, 'PUT', agent)
    }
  })

  it('关闭 agent 的写入确认后直接分派可写运行', async () => {
    const thread = await makeThread(on)
    const { agents } = await on<{ agents: Agent[] }>('/agents')
    const agent = agents.find(({ name }) => name === 'committer')!
    const path = '/agents/' + agent.name
    expect(await on<Agent>(path, 200, 'PUT', { ...agent, confirm_write: false })).toMatchObject({ confirm_write: false })
    try {
      await send(on, thread)
      await waitForReply(on, thread, '分派已完成')
      const events = await history(on, thread)
      expect(events.some(({ type }) => type === 'orchestrator.request')).toBe(false)
      expect(events).toContainEqual(expect.objectContaining({
        type: 'orchestrator.delegate', agent: 'committer', run: expect.any(String),
        data: expect.objectContaining({ access: 'write' }),
      }))
    } finally {
      await on(path, 200, 'PUT', agent)
    }
  })

  it('可以回答带选项的提问并发回汇总', async () => {
    const thread = await makeThread(question)
    await send(question, thread)
    const request = await pendingRequest(question, thread)
    expect(request).toMatchObject({ id: 'q1', kind: 'question', options: ['main', 'develop'] })
    expect(await resolveCard(question, thread, request.id, { answer: 'feature/demo' })).toEqual({ request })
    await waitForReply(question, thread, 'feature/demo')
    expect(await history(question, thread)).toContainEqual(expect.objectContaining({
      type: 'orchestrator.resolve', data: { request: request.id, action: 'answer', answer: 'feature/demo' },
    }))
  })

  it('停止思考会记估算用量，发新消息可以继续，再停止会取消等待的卡片', async () => {
    const thread = await makeThread(on)
    const stop = () => on<Thread>(threadPath(thread) + '/orchestrator/stop', 200, 'POST')
    await send(on, thread)
    expect(await on<Thread>(threadPath(thread))).toMatchObject({ status: 'running', orchestrator: { status: 'thinking' } })
    expect(await stop()).toMatchObject({ status: 'idle', orchestrator: { status: 'stopped', pending: [] } })
    expect(await history(on, thread)).toContainEqual(expect.objectContaining({
      type: 'orchestrator.usage', data: expect.objectContaining({ estimated: true }),
    }))
    await send(on, thread)
    const request = await pendingRequest(on, thread)
    expect(await stop()).toMatchObject({ orchestrator: { status: 'stopped', pending: [] } })
    expect(await history(on, thread)).toContainEqual(expect.objectContaining({
      type: 'orchestrator.resolve', data: { request: request.id, action: 'cancel', reason: '停止了中控' },
    }))
  })

  it('停止中控不停止已分派的运行，也不因它结束而继续发卡片', async () => {
    const thread = await makeThread(on)
    await send(on, thread)
    let delegation: Event | undefined
    await vi.waitFor(async () => {
      delegation = (await history(on, thread)).find(({ type }) => type === 'orchestrator.delegate')
      expect(delegation).toBeDefined()
    }, { interval: 10 })
    await on(threadPath(thread) + '/orchestrator/stop', 200, 'POST')
    await vi.waitFor(async () => expect(await on<Run>('/runs/' + delegation!.run)).toMatchObject({ status: 'done' }))
    expect(await on<Thread>(threadPath(thread))).toMatchObject({ orchestrator: { status: 'stopped', pending: [] } })
    expect((await history(on, thread)).some(({ type }) => type === 'orchestrator.request')).toBe(false)
  })

  it('缺 key 时仍接收中控消息，单选和 /task 照常工作', async () => {
    expect(await noKey<OrchestratorConfig>('/orchestrator')).toMatchObject({
      enabled: true, ready: false, problem: expect.stringContaining('DEEPSEEK_API_KEY'),
    })
    const thread = await makeThread(noKey)
    expect(await send(noKey, thread)).toMatchObject({ orchestrator: true, runs: [] })
    await vi.waitFor(async () => {
      expect(await noKey<Thread>(threadPath(thread))).toMatchObject({
        orchestrator: { status: 'idle', error: expect.stringContaining('DEEPSEEK_API_KEY'), cost_usd: 0 },
      })
    })
    expect(await send(noKey, thread, ['codex'])).toMatchObject({ runs: [{ agent: 'codex', origin: 'user' }] })
    expect(await noKey(threadPath(thread) + '/messages', 202, 'POST', { text: '/task 检查入口\n确认能构建' }))
      .toMatchObject({ task: { title: '检查入口' } })
  })
})
