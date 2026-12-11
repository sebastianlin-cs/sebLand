import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { request } from 'node:http'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'
import { startBackend } from '../electron/backend.ts'
import type {
  Agent, AgentConfig, Diff, Event, EventsPage, Project, Run, SendResult, TaskDetail, TaskSummary, Thread,
} from '../src/lib/contracts'
import { followStream, SseParser } from '../src/lib/sse'

const mock = fileURLToPath(new URL('../mock/sebland-mock', import.meta.url))
const overridden = process.env.SEBLAND_TEST_BACKEND
const executable = overridden || mock
let fixture: string
let service: ReturnType<typeof startBackend> | undefined
let host: string
let origin: string
let token: string
const controllers = new Set<AbortController>()

beforeAll(async () => {
  fixture = await mkdtemp(join(tmpdir(), 'sebland-desktop-http-'))
  const ui = join(fixture, 'index.html')
  await writeFile(ui, '<!doctype html><title>Test UI</title>')
  service = startBackend(executable, fixture, {
    ...process.env,
    SEBLAND_HOME: join(fixture, 'state'),
    SEBLAND_MOCK_HEARTBEAT_MS: '50',
    SEBLAND_MOCK_ORCHESTRATOR: 'off',
    SEBLAND_MOCK_TASK_MS: '280',
  })
  const handshake = await service.ready
  host = `127.0.0.1:${handshake.port}`
  origin = 'http://' + host
  token = handshake.token
})

afterAll(async () => {
  for (const controller of controllers) controller.abort()
  await service?.stop()
  if (fixture) await rm(fixture, { recursive: true, force: true })
})

function call(path: string, method = 'GET', data?: unknown, extra?: { origin?: string; authorized?: boolean; signal?: AbortSignal }) {
  const headers = new Headers()
  if (extra?.authorized !== false) headers.set('Authorization', `Bearer ${token}`)
  if (extra?.origin !== undefined) headers.set('Origin', extra.origin)
  if (data !== undefined) headers.set('Content-Type', 'application/json')
  return fetch(`${origin}${path}`, { method, headers, body: data === undefined ? undefined : JSON.stringify(data),
    signal: extra?.signal ?? AbortSignal.timeout(5000) })
}

async function get<T>(path: string, status = 200, method = 'GET', data?: unknown): Promise<T> {
  const response = await call(path, method, data)
  const result = response.status === 204 ? undefined : await response.json()
  expect(response.status, ` ${method} ${path} ${JSON.stringify(result)}`).toBe(status)
  if (status >= 400) expect(result).toMatchObject({ error: { code: expect.any(String), message: expect.any(String) } })
  return result as T
}
const expired = (path: string) => call(path, 'GET', undefined, { authorized: false })
const threadsPath = (id: string) => '/api/threads/' + id
const getProjects = () => get<{ projects: Project[] }>('/api/projects')
const getAgents = () => get<{ agents: Agent[] }>('/api/agents')

async function makeThread() {
  const { projects } = await getProjects()
  return get<Thread>(`/api/projects/${projects[0].id}/threads`, 201, 'POST', { title: '测试会话' })
}

async function waitRun(id: string, status: Run['status']) {
  await vi.waitFor(async () => expect((await get<Run>(`/api/runs/${id}`)).status).toBe(status), { timeout: 4000 })
}

function lifetime() {
  const controller = new AbortController()
  controllers.add(controller)
  return controller
}

it('握手、静态 UI、缺少令牌、错误 Host 和跨源 Origin', async () => {
  expect(token).toMatch(/^[a-f0-9]{64}$/)
  const page = await fetch(origin, { signal: AbortSignal.timeout(5000) })
  expect(page.status).toBe(200)
  expect(await page.text()).toContain('<title>Test UI</title>')
  const noToken = await expired('/api/projects')
  expect(noToken.status).toBe(401)
  expect(await noToken.json()).toMatchObject({ error: { code: 'unauthorized' } })
  const badOrigin = await call('/api/projects', 'GET', undefined, { origin: 'https://example.org' })
  expect(badOrigin.status).toBe(403)
  expect(await badOrigin.json()).toMatchObject({ error: { code: 'forbidden' } })
  const ownOrigin = await call('/api/projects', 'GET', undefined, { origin })
  expect(ownOrigin.status).toBe(200)
  const wrongHost = await new Promise<number | undefined>((resolve, reject) => {
    request(origin + '/api/projects', { headers: { Host: 'example.org', Authorization: `Bearer ${token}` } }, (response) => {
      response.resume()
      resolve(response.statusCode)
    }).on('error', reject).end()
  })
  expect(wrongHost).toBe(403)
})

it('项目与会话接口支持创建、设置、读取、切换、重开和删除', async () => {
  expect((await getProjects()).projects).toEqual(expect.any(Array))
  const project = await get<Project>('/api/projects', 201, 'POST', { path: fixture })
  expect(project.id).toMatch(/^[a-f0-9]{8}$/)
  await get('/api/projects', 422, 'POST', { path: join(fixture, 'missing') })
  await get('/api/projects', 422, 'POST', { path: join(fixture, 'index.html') })
  await get('/api/projects', 409, 'POST', { path: fixture })
  const path = `/api/projects/${project.id}`
  expect(await get<Project>(path, 200, 'PATCH', { name: '验收夹具', base: 'dev', accept: 'true' }))
    .toMatchObject({ name: '验收夹具', base: 'dev', accept: 'true' })
  await get('/api/projects/missing', 404, 'PATCH', { name: '缺失项目' })
  const thread = await get<Thread>(path + '/threads', 201, 'POST', { title: '旅程' })
  expect(thread).toMatchObject({ workdir: null, mode: 'project', status: 'idle' })
  expect((await get<{ threads: Thread[] }>(path + '/threads')).threads.map((thread) => thread.title)).toEqual(['旅程'])
  expect(await get(path + '/tasks')).toEqual({ tasks: [] })
  for (const suffix of ['/threads', '/tasks']) await get('/api/projects/missing' + suffix, 404)
  await get('/api/projects/missing/threads', 404, 'POST', {})
  const target = threadsPath(thread.id)
  expect(await get<Thread>(target)).toMatchObject({ id: thread.id, project: project.id })
  await get(threadsPath('missing'), 404)
  await get(threadsPath('missing'), 404, 'PATCH', {})
  expect(await get<Thread>(target, 200, 'PATCH', { title: '新标题', mode: 'worktree' }))
    .toMatchObject({ title: '新标题', mode: 'worktree' })
  await get(target, 409, 'PATCH', { mode: 'project' })
  const { agents } = await getAgents()
  if (agents[0]) {
    expect(await get<Thread>(target + `/agents/${agents[0].name}/reset`, 200, 'POST')).toMatchObject({ id: thread.id })
  }
  await get(target + '/agents/missing/reset', 404, 'POST')
  await get(path, 204, 'DELETE')
  await get(path, 404, 'DELETE')
})

it('列出、新建、编辑和删除 agent', async () => {
  expect((await getAgents()).agents).toEqual(expect.any(Array))
  expect((await expired('/api/agents')).status).toBe(401)
  const config: AgentConfig = { name: 'test-agent', title: '验收用 agent', access: 'read', runtime: 'codex',
    model: '', instructions: '模拟角色说明', allowed_tools: [], extra_args: [], env_passthrough: [], confirm_write: true }
  const agent = await get<Agent>('/api/agents', 201, 'POST', config)
  expect(agent).toMatchObject({ name: config.name, skills: [], config_hash: expect.any(String) })
  await get('/api/agents', 409, 'POST', config)
  const path = '/api/agents/' + agent.name
  const revised = await get<Agent>(path, 200, 'PUT', { ...config, title: '新版' })
  expect(revised.title).toBe('新版')
  expect(revised.config_hash).not.toBe(agent.config_hash)
  await get(path, 422, 'PUT', { ...config, name: 'renamed' })
  await get('/api/agents/missing', 404, 'PUT', config)
  await get(path, 204, 'DELETE')
  await get(path, 404, 'DELETE')
})

describe.skipIf(Boolean(overridden))('假服务的可重复运行场景', () => {
  async function send(path: string, text: string, to: string[]) {
    const result = await get<SendResult>(path + '/messages', 202, 'POST', { text, to })
    if (!('runs' in result)) throw new Error('Expected runs')
    return result.runs
  }

  it('只按 to 选择收件人，保留文本和历史的实际收件人', async () => {
    const thread = await makeThread()
    const path = threadsPath(thread.id)
    const text = '  请查看 @codex 的方案。\n'
    await get(path + '/messages', 422, 'POST', { text, to: [] })
    await get(path + '/messages', 422, 'POST', { text })
    await get(path + '/messages', 422, 'POST', { text, to: ['missing'] })
    const runs = await send(path, text, ['claude'])
    expect(runs.map(({ agent }) => agent)).toEqual(['claude'])
    const { events } = await get<EventsPage>(path + '/events')
    expect(events.filter((event) => event.type === 'message.user').map((event) => event.data))
      .toEqual([{ text, targets: ['claude'] }])
    await waitRun(runs[0].id, 'done')
  })

  it('处理消息路由、写锁排队、停止、历史、stale 和部分提交', async () => {
    const thread = await makeThread()
    const path = threadsPath(thread.id)
    expect(await get<Diff>(path + '/diff')).toMatchObject({ files: [] })
    await get('/api/threads/missing/diff', 404)
    await get(path + '/commit', 409, 'POST', { message: '空白提交' })
    await get(path + '/messages', 400, 'POST', {})
    await get(path + '/messages', 422, 'POST', { text: '未指定收件人' })
    await get(path + '/messages', 422, 'POST', { text: '@missing 测试' })
    const [writer, reader] = await send(path, '@codex 和 @claude，@codex 只运行一次', ['codex', 'claude', 'codex'])
    expect([writer.agent, reader.agent]).toEqual(['codex', 'claude'])
    const [queued] = await send(path, 'Email address x@unknown', ['codex'])
    expect(await get<Run>(`/api/runs/${queued.id}`)).toMatchObject({ status: 'queued' })
    await get('/api/runs/missing', 404)
    await get(`/api/projects/${thread.project}`, 409, 'DELETE')
    await get(path, 409, 'PATCH', { mode: 'worktree' })
    await get(path + '/commit', 409, 'POST', { message: '等待写锁' })
    expect((await get<Run>(`/api/runs/${queued.id}/stop`, 202, 'POST')).status).toBe('stopped')
    await get(`/api/runs/${queued.id}/stop`, 409, 'POST')
    await waitRun(writer.id, 'done')
    await waitRun(reader.id, 'done')
    const history = await get<EventsPage>(path + '/events')
    expect(history.events.some((event) => event.type === 'text.delta')).toBe(false)
    expect(history.events).toEqual(expect.arrayContaining([
      expect.objectContaining({ type: 'text.done', run: writer.id }),
      expect.objectContaining({ type: 'file.change', data: expect.objectContaining({ outside: true }) }),
    ]))
    expect(history.next).toBe(history.events.at(-1)?.cursor)
    const page = await get<EventsPage>(path + `/events?after=${history.events[0].cursor}&limit=1`)
    expect(page.events).toEqual([history.events[1]])
    await get('/api/threads/missing/events', 404)
    await get(path + '/events?after=bad', 422)
    const diff = await get<Diff>(path + '/diff')
    expect(diff.files.map((file) => file.path)).toEqual(['src/index.ts', 'notes.md'])
    expect(diff.patch).not.toContain('notes.md')
    const commit = await get<{ sha: string }>(path + '/commit', 201, 'POST', {
      message: '只提交入口', paths: ['src/index.ts'],
    })
    expect(commit.sha).toMatch(/^[0-9a-f]{40}$/)
    expect((await get<Diff>(path + '/diff')).files.map((file) => file.path)).toEqual(['notes.md'])
    await get(path + '/commit', 201, 'POST', { message: '提交剩余文件' })
    await get(path + '/commit', 409, 'POST', { message: '无改动' })

    const existing = (await getAgents()).agents.find((agent) => agent.name === 'codex')!
    const { skills: _skills, config_hash: _hash, ...config } = existing
    await get('/api/agents/codex', 200, 'PUT', { ...config, instructions: '已修改说明' })
    expect((await get<Thread>(path)).agents.codex.stale).toBe(true)
    await get(path + '/agents/codex/reset', 200, 'POST')
    const [next] = await send(path, '@codex 再试一次', ['codex'])
    expect((await get<Run>(`/api/runs/${next.id}`)).new_session).toBe(true)
    expect((await get<Run>(`/api/runs/${next.id}/stop`, 202, 'POST')).status).toBe('stopped')
  })

  it('通过 HTTP 完成每个任务 action，并对状态冲突返回 409', async () => {
    const thread = await makeThread()
    const path = threadsPath(thread.id)
    const create = async (title: string) => {
      const result = await get<SendResult>(path + '/messages', 202, 'POST', { text: `/task ${title}\n目标` })
      if (!('task' in result)) throw new Error('Expected task')
      return '/api/tasks/' + result.task.id
    }
    const status = async (task: string, matches: Partial<TaskDetail>) => {
      await vi.waitFor(async () => expect(await get<TaskDetail>(task)).toMatchObject(matches), { timeout: 3500 })
    }
    const action = (task: string, name: string, status = 200, body: unknown = {}) =>
      get<TaskDetail>(`${task}/${name}`, status, 'POST', body)
    await get('/api/tasks/missing', 404)

    const task = await create('任务验收')
    const running = await get<TaskDetail>(task)
    expect(running).toMatchObject({ schema: 1, status: 'running', interrupted: false, gate: null, validation_errors: [],
      artifacts: expect.objectContaining({ 'task.md': expect.any(String) }), recent_runs: [] })
    await action(task, 'answer', 409, { qid: 'Q1', text: '保留' })
    await action(task, 'approve', 409)
    await action(task, 'retry', 409, { from: 'design' })
    await action(task, 'accept', 409)
    await action(task, 'reject', 409)
    await action(task, 'clean', 409)
    await action(task, 'run', 409)
    const interrupted = await get<TaskDetail>(`/__mock/tasks/${running.id}/interrupt`, 200, 'POST')
    expect(interrupted).toMatchObject({ status: 'running', stage: 'design', interrupted: true })
    expect(await get<TaskDetail>(task)).toEqual(interrupted)
    const list = await get<{ tasks: TaskSummary[] }>(`/api/projects/${thread.project}/tasks`)
    expect(list.tasks).toContainEqual(expect.objectContaining({ id: running.id, interrupted: true }))
    await action(task, 'stop', 409)
    const resumed = await action(task, 'run')
    expect(resumed).toMatchObject({ status: 'running', stage: 'design', interrupted: false,
      artifacts: interrupted.artifacts, recent_runs: [], validation_errors: [] })
    expect(await get<TaskDetail>(task)).toEqual(resumed)
    await action(task, 'run', 409)
    expect((await action(task, 'stop')).status).toBe('failed')
    await action(task, 'stop', 409)
    expect((await action(task, 'retry', 200, { from: 'design' })).status).toBe('running')

    async function complete(task: string) {
      await status(task, { status: 'waiting_user', gate: null })
      const answer = (qid: string) => action(task, 'answer', 200, { qid, text: '验收答案' })
      expect((await answer('Q1')).pending_questions).toHaveLength(1)
      expect((await answer('Q2')).pending_questions).toHaveLength(0)
      await status(task, { status: 'waiting_user', gate: 'design_review' })
      expect((await action(task, 'approve')).stage).toBe('implement')
      await status(task, { status: 'review', stage: 'verify' })
    }

    await complete(task)
    const projectTasks = await get<{ tasks: { id: string }[] }>(`/api/projects/${thread.project}/tasks`)
    expect(projectTasks.tasks.map((item) => item.id)).toContain(running.id)
    expect((await action(task, 'retry', 200, { from: 'implement', reset: true })).status).toBe('running')
    await status(task, { status: 'review' })
    expect((await action(task, 'accept')).status).toBe('accepted')
    expect((await action(task, 'clean')).worktree).toBeNull()
    await action(task, 'clean', 409)

    const rejected = await create('驳回任务')
    await complete(rejected)
    expect((await action(rejected, 'reject')).status).toBe('rejected')
    expect((await action(rejected, 'clean')).worktree).toBeNull()
  })

  it('SSE 补发、心跳和断线续接保留事件，不重复接收', async () => {
    const thread = await makeThread()
    const path = threadsPath(thread.id)
    await get('/api/threads/missing/stream', 404)
    expect((await expired('/api/stream')).status).toBe(401)
    expect((await expired('/__mock/disconnect')).status).toBe(401)
    const global = lifetime()
    const globalResponse = await call('/api/stream', 'GET', undefined, { signal: global.signal })
    expect(globalResponse.status).toBe(200)
    expect(globalResponse.headers.get('cache-control')).toBe('no-store')
    const globalReader = globalResponse.body!.getReader()
    let raw = ''
    const decoder = new TextDecoder()
    await vi.waitFor(async () => {
      if (!raw.includes(': ping')) raw += decoder.decode((await globalReader.read()).value)
      expect(raw).toContain(': ping')
    }, { timeout: 2500 })
    const globalFrames = new SseParser().feed(raw)
    expect(globalFrames).toContainEqual({ event: 'thread.status',
      data: JSON.stringify({ thread: thread.id, project: thread.project, status: 'idle' }) })
    global.abort()

    const [run] = await send(path, '@codex 流式测试', ['codex'])
    const history = await get<EventsPage>(path + '/events')
    expect(history.events.length).toBeGreaterThan(0)
    const controller = lifetime()
    const received: Event[] = []
    const cursors: string[] = []
    const disconnected = vi.fn()
    const following = followStream({
      signal: controller.signal, cursor: history.events[0].cursor,
      open: async (after, signal) => {
        cursors.push(after ?? '')
        const response = await call(path + `/stream?after=${after}`, 'GET', undefined, { signal })
        expect(response.headers.get('content-type')).toContain('text/event-stream')
        return response
      },
      frame(frame) { if (frame.id) received.push(JSON.parse(frame.data) as Event) },
      disconnected,
    })
    try {
      await vi.waitFor(() => expect(received).toEqual(expect.arrayContaining([
        expect.objectContaining({ type: 'tool.start', run: run.id }),
      ])), { timeout: 2500 })
      const lastBefore = received.at(-1)!.cursor
      await get('/__mock/disconnect', 204, 'POST')
      await vi.waitFor(() => expect(disconnected).toHaveBeenCalled())
      await vi.waitFor(() => expect(received.at(-1)).toMatchObject({
        type: 'run.status', data: { status: 'done' },
      }), { timeout: 4000 })
      expect(BigInt(cursors[1])).toBeGreaterThanOrEqual(BigInt(lastBefore))
      expect(new Set(received.map((event) => event.cursor)).size).toBe(received.length)
      const expected = await get<EventsPage>(path + `/events?after=${history.events[0].cursor}`)
      expect(received.filter((event) => event.type !== 'text.delta')).toEqual(expected.events)
    } finally {
      controller.abort()
      await following
    }
  })
})
