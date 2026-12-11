import { randomUUID, timingSafeEqual } from 'node:crypto'
import { createReadStream, readFileSync } from 'node:fs'
import { realpath, stat } from 'node:fs/promises'
import { createServer } from 'node:http'
import type { IncomingMessage, ServerResponse } from 'node:http'
import { basename, extname, isAbsolute, resolve, sep } from 'node:path'
import type {
  Agent, AgentConfig, Delegation, Diff, Event, EventData, EventType, Project, Run, Thread, ThreadMode, ThreadStatus,
} from '../src/lib/contracts.ts'
import { activeRun } from '../src/lib/contracts.ts'
import { AGENT_NAME, isTaskMessage } from '../src/lib/mentions.ts'
import { body, fail, hash, hex, json, list, pace, sendError, string, timestamp, valueOf } from './common.ts'
import { initialOrchestrator, mockOrchestrator, orchestratorConfig } from './orchestrator.ts'
import { mockTasks } from './tasks.ts'

function readArgs([command, ...args]: string[]) {
  if (command !== 'serve') throw new Error('用法：sebland-mock serve [--ui DIR] [--port N]')
  const options: { ui?: string; port: number } = { port: 0 }
  for (let index = 0; index < args.length; index += 2) {
    const value = args[index + 1]
    if (!value) throw new Error(`缺少参数 ${args[index]} 的值。`)
    if (args[index] === '--ui') options.ui = resolve(value)
    else if (args[index] === '--port' && /^\d+$/.test(value) && Number(value) <= 65535) options.port = Number(value)
    else throw new Error(`参数不合法：${args[index]}`)
  }
  return options
}

const options = readArgs(process.argv.slice(2))
const token = hex(32)
const authorization = Buffer.from(`Bearer ${token}`)
const heartbeatMs = pace('SEBLAND_MOCK_HEARTBEAT_MS', 15_000)
const eventMs = pace('SEBLAND_MOCK_EVENT_MS', 50)
const projects = new Map<string, Project>()
const threads = new Map<string, Thread>()
const agents = new Map<string, Agent>()
const runs = new Map<string, Run>()
const logs = new Map<string, { events: Event[]; position: number }>()
const changes = new Map<string, Set<string>>()
const timers = new Map<string, ReturnType<typeof setTimeout>>()
const globalStreams = new Set<ServerResponse>()
const threadStreams = new Map<string, Set<ServerResponse>>()
type ScriptEvent = Event & { delay_after_ms?: number }
const script = Object.fromEntries(['claude', 'codex'].map((runtime) => {
  const name = runtime === 'codex' && process.env.SEBLAND_MOCK_SCENARIO === 'stop-during-tool'
    ? 'codex-stop-during-tool' : runtime
  return [runtime, JSON.parse(readFileSync(new URL(`./scripts/${name}.json`, import.meta.url), 'utf8')) as ScriptEvent[]]
}))
const sampleFiles: Diff['files'] = [
  { path: 'src/index.ts', status: 'M', additions: 1, deletions: 1 },
  { path: 'notes.md', status: '??', additions: 0, deletions: 0 },
]
const samplePatch =
  "diff --git a/src/index.ts b/src/index.ts\n--- a/src/index.ts\n+++ b/src/index.ts\n@@ -1 +1 @@\n-export const title = 'Draft'\n+export const title = 'Workspace'\n"

function addAgent(config: AgentConfig, skills: string[] = []) {
  const agent = { ...config, skills, config_hash: hash({ ...config, skills }) }
  agents.set(agent.name, agent)
  return agent
}

for (const name of ['claude', 'codex'] as const) {
  const read = name === 'claude'
  addAgent({ name, title: read ? 'Claude 架构师' : 'Codex 程序员', runtime: name,
    access: read ? 'read' : 'write', model: '', allowed_tools: [], extra_args: [], env_passthrough: [],
    confirm_write: true, instructions: read ? '阅读项目并提出技术方案。' : '实现改动并说明验证结果。' })
}

if (orchestratorConfig.ready) {
  addAgent({ name: 'committer', title: 'Claude 提交示例', runtime: 'claude', access: 'write', model: '',
    allowed_tools: ['Bash(git add:*)', 'Bash(git commit:*)'], extra_args: [], env_passthrough: [],
    confirm_write: true, instructions: '按分派的指令改动示例项目并提交。' })
}

function addThread(project: Project, title: string, mode: ThreadMode) {
  const now = timestamp()
  const thread: Thread = { id: hex(4), project: project.id, title, mode, workdir: null,
    branch: null, status: 'idle', created_at: now, updated_at: now, agents: Object.create(null),
    orchestrator: initialOrchestrator() }
  threads.set(thread.id, thread)
  logs.set(thread.id, { events: [], position: 0 })
  threadStreams.set(thread.id, new Set())
  broadcast(globalStreams, 'thread.status', { thread: thread.id, project: thread.project, status: thread.status })
  return thread
}

const example: Project = {
  id: 'a1000001', name: '示例项目', path: '/example/workspace', base: 'main',
  accept: 'npm test', created_at: timestamp(),
}
projects.set(example.id, example)
addThread(example, '项目讨论', 'project')

function frame(response: ServerResponse, event: string, data: unknown, id?: string) {
  response.write(`${id === undefined ? '' : `id: ${id}\n`}event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)
}

function broadcast(streams: Set<ServerResponse>, event: string, data: unknown, cursor?: string) {
  for (const response of streams) frame(response, event, data, cursor)
}

function beginStream(response: ServerResponse, streams: Set<ServerResponse>) {
  response.writeHead(200, { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-store' })
  response.flushHeaders()
  streams.add(response)
  const heartbeat = setInterval(() => response.write(': ping\n\n'), heartbeatMs)
  response.once('close', () => {
    clearInterval(heartbeat)
    streams.delete(response)
  })
  response.once('error', () => response.destroy())
}

function emit<T extends EventType>(thread: Thread, type: T, data: EventData[T], run?: Run): Event {
  const log = logs.get(thread.id)!
  const persisted = { ts: timestamp(), type, run: run?.id ?? null, agent: run?.agent ?? null, data }
  log.position += Buffer.byteLength(JSON.stringify(persisted) + '\n')
  const event = { ...persisted, cursor: String(log.position) } as Event
  log.events.push(event)
  thread.updated_at = event.ts
  broadcast(threadStreams.get(thread.id)!, type, event, event.cursor)
  return event
}

function threadRuns(thread: string) {
  return [...runs.values()].filter((run) => thread === run.thread)
}

function updateStatus(thread: Thread) {
  const status: ThreadStatus = thread.orchestrator?.status === 'thinking' || threadRuns(thread.id).some((run) => activeRun(run.status))
    ? 'running' : thread.orchestrator?.pending.length || tasks.waiting(thread.id) ? 'waiting' : 'idle'
  if (thread.status === status) return
  thread.status = status
  broadcast(globalStreams, 'thread.status', { thread: thread.id, project: thread.project, status })
}

function notify(thread: Thread, title: string, content: string) {
  broadcast(globalStreams, 'notify', { thread: thread.id, title, body: content })
}

const tasks = mockTasks((threadId, task) => {
  const thread = threads.get(threadId)
  if (!thread) return
  broadcast(threadStreams.get(threadId)!, 'task.update', task)
  updateStatus(thread)
  if (task.status === 'waiting_user' || task.status === 'review') notify(thread, task.title, '任务需要你处理。')
})

function finishRun(run: Run, status: 'done' | 'stopped', data?: Extract<EventData['run.status'], { changed_files: string[] }>) {
  clearTimeout(timers.get(run.id))
  timers.delete(run.id)
  const thread = threads.get(run.thread)!
  run.status = status
  run.ended_at = timestamp()
  run.denials = data?.denials ?? []
  if (run.git && status === 'done' && run.agent === 'committer' && run.origin === 'orchestrator') {
    const sha = hex(20)
    run.git.head_after = sha
    run.git.commits.push({ sha, subject: '更新示例项目入口' })
    fakeHeads.set(run.workdir!, sha)
  }
  if (run.access === 'write' && run.workdir && !run.git?.commits.length && (status === 'done' || run.changed_files.length)) {
    const worktreeChanges = changes.get(run.workdir) ?? new Set()
    for (const path of run.changed_files) worktreeChanges.add(path)
    changes.set(run.workdir, worktreeChanges)
  }
  const duration = run.started_at ? (Date.parse(run.ended_at) - Date.parse(run.started_at)) / 1000 : 0
  emit(thread, 'run.status', {
    status, changed_files: run.changed_files, denials: run.denials, duration_s: duration,
    ...(run.access === 'write' && { git: run.git }),
  }, run)
  updateStatus(thread)
  notify(thread, thread.title, `@${run.agent} ${status === 'done' ? '已完成' : '已停止'}`)
  orchestrator.finishRun(thread, run)
  drain()
}

const mockInstructions = new Map<string, string>()
const fakeHeads = new Map<string, string>()
function runScript(run: Run, agent: Agent): ScriptEvent[] {
  const instructions = mockInstructions.get(run.id)
  mockInstructions.delete(run.id)
  if (instructions === undefined) return script[agent.runtime]
  const reply = `收到的指令：${instructions}\n\n${run.access === 'write' ? '已更新示例项目入口。' : '只读检查完成。'}`
  const event = <T extends EventType>(type: T, data: EventData[T]) => ({ type, data }) as ScriptEvent
  return [
    ...(run.access === 'write' ? [event('file.change', { path: 'src/index.ts', kind: 'edit', outside: false })] : []),
    event('message.agent', { text: reply, truncated: false }),
    event('usage', { models: [], input_tokens: 310, output_tokens: 65 }),
    event('run.status', { status: 'done', changed_files: [], denials: [], duration_s: 0 }),
  ]
}

function startRun(run: Run, agent: Agent, thread: Thread) {
  const previous = thread.agents[run.agent]
  run.session = previous?.config_hash === agent.config_hash ? previous.session : randomUUID()
  run.new_session = run.session !== previous?.session
  run.status = 'running'
  run.started_at = timestamp()
  if (run.access === 'write' && run.workdir) {
    const project = projectOf(thread.project)
    const branch = run.workdir === project.path ? project.base : thread.branch
    const head = fakeHeads.get(run.workdir) ?? 'a24de751b16ca52aacaf59ee0aca4d0f9726353f'
    run.git = { branch, head_before: head, head_after: head, commits: [] }
  }
  thread.agents[run.agent] = { session: run.session, config_hash: agent.config_hash, stale: false }
  if (previous?.stale) emit(thread, 'notice', { level: 'info', text: `@${run.agent} 的配置变了，这次新开会话。` })
  const model = agent.model || (agent.runtime === 'codex' ? 'gpt-5' : 'claude-sonnet')
  emit(thread, 'run.status', { status: 'running', session: run.session, new_session: run.new_session, model }, run)
  const entries = runScript(run, agent)
  let index = 0
  function step() {
    const event = entries[index++]
    if (event.type === 'run.status' && 'denials' in event.data) {
      finishRun(run, 'done', event.data)
      return
    }
    if (event.type === 'usage') {
      run.usage = { ...event.data, models: [model] }
      emit(thread, event.type, run.usage, run)
    } else if (event.type === 'file.change') {
      if (run.access === 'write') {
        if (!event.data.outside) run.changed_files.push(event.data.path)
        emit(thread, event.type, event.data, run)
      }
    } else {
      emit(thread, event.type, event.data, run)
    }
    timers.set(run.id, setTimeout(step, event.delay_after_ms ?? eventMs))
  }
  timers.set(run.id, setTimeout(step, eventMs))
}

const runAgents = new Map<string, Agent>()
function drain() {
  const writers = new Set([...runs.values()].filter((run) => run.status === 'running' && run.access === 'write')
    .map((run) => run.workdir))
  for (const run of runs.values()) {
    if (run.status !== 'queued' || (run.access === 'write' && writers.has(run.workdir))) continue
    if (run.access === 'write') writers.add(run.workdir)
    const agent = runAgents.get(run.id)!
    runAgents.delete(run.id)
    startRun(run, agent, threads.get(run.thread)!)
  }
}

function historyAfter(thread: Thread, after: bigint) {
  return logs.get(thread.id)!.events.filter((event) => BigInt(event.cursor) > after &&
    (event.type !== 'text.delta' || activeRun(runs.get(event.run!)!.status)))
}

function afterValue(url: URL) {
  const raw = url.searchParams.get('after') ?? '0'
  if (!/^\d{1,30}$/.test(raw)) fail(422, '游标不合法。')
  return BigInt(raw)
}

type Request = { req: IncomingMessage; res: ServerResponse; url: URL; ids: string[] }
const routes: { method: string; regex: RegExp; handle: (request: Request) => unknown }[] = []
function route(method: string, path: string, handle: (request: Request) => unknown) {
  routes.push({ method, regex: new RegExp('^' + path.replace(/:\w+/g, '([^/]+)') + '$'), handle })
}
const projectOf = (id: string) => valueOf(projects, id, '项目')
const threadOf = (id: string) => valueOf(threads, id, '会话')
const threadMode = (value: unknown): ThreadMode => {
  if (value !== 'worktree' && value !== 'project') fail(422, '会话模式不合法。')
  return value
}
const serializedThread = (thread: Thread): Thread => ({
  ...thread,
  agents: Object.fromEntries(Object.entries(thread.agents).map(([name, session]) => [
    name, { ...session, stale: agents.get(name)?.config_hash !== session.config_hash },
  ])),
})

function ensureWorkdir(thread: Thread) {
  if (thread.workdir) return
  const independent = thread.mode === 'worktree'
  thread.workdir = independent ? `/example/sebland/worktrees/t-${thread.id}` : projectOf(thread.project).path
  thread.branch = independent ? `sebland/t-${thread.id}` : null
  emit(thread, 'thread.update', { workdir: thread.workdir })
}

function makeRun(thread: Thread, agent: Agent, delegation?: Delegation): Run {
  ensureWorkdir(thread)
  const workdir = delegation?.workdir === 'project' ? projectOf(thread.project).path : thread.workdir
  const run: Run = { id: hex(6), thread: thread.id, agent: agent.name, runtime: agent.runtime, workdir,
    access: delegation?.access ?? agent.access, origin: delegation ? 'orchestrator' : 'user', git: null,
    status: 'queued', session: null, new_session: null, created_at: timestamp(),
    started_at: null, ended_at: null, error: null, changed_files: [], denials: [], usage: null }
  runs.set(run.id, run)
  runAgents.set(run.id, agent)
  if (delegation) mockInstructions.set(run.id, delegation.instructions)
  return run
}

const orchestrator = mockOrchestrator({
  agents, emit, updateStatus, notify, makeRun,
  start(run, thread) {
    emit(thread, 'run.status', { status: 'queued', origin: run.origin }, run)
    updateStatus(thread)
    drain()
  },
})

route('GET', '/api/projects', ({ res }) => json(res, 200, { projects: [...projects.values()] }))
route('POST', '/api/projects', async ({ req, res }) => {
  const data = await body(req)
  const requested = string(data.path, 'path')
  const path = isAbsolute(requested) && await realpath(requested).catch(() => '')
  if (!path || !(await stat(path).catch(() => null))?.isDirectory()) fail(422, '路径不存在或不是目录。')
  if ([...projects.values()].some((project) => project.path === path)) fail(409, '这个项目已添加。')
  const project = { id: hex(4), path, name: data.name === undefined ? basename(path) || path : string(data.name, 'name'),
    base: 'main', accept: null, created_at: timestamp() }
  projects.set(project.id, project)
  json(res, 201, project)
})
route('PATCH', '/api/projects/:project', async ({ req, res, ids: [id] }) => {
  const data = await body(req)
  const project = projectOf(id)
  const name = data.name === undefined ? project.name : string(data.name, 'name')
  const base = data.base === undefined ? project.base : string(data.base, 'base')
  const accept = data.accept === undefined ? project.accept
    : data.accept === null ? null : string(data.accept, 'accept', true)
  Object.assign(project, { name, base, accept })
  json(res, 200, project)
})
route('DELETE', '/api/projects/:project', ({ res, ids: [id] }) => {
  projectOf(id)
  const owned = [...threads.values()].filter((thread) => thread.project === id)
  if (owned.some((thread) => thread.status === 'running')) fail(409, '项目仍有未结束的运行或中控正在处理。')
  for (const thread of owned) {
    for (const stream of threadStreams.get(thread.id)!) stream.end()
    for (const run of threadRuns(thread.id)) runs.delete(run.id)
    orchestrator.remove(thread.id)
    threads.delete(thread.id)
    threadStreams.delete(thread.id)
    logs.delete(thread.id)
  }
  projects.delete(id)
  json(res, 204)
})
route('GET', '/api/projects/:project/threads', ({ res, ids: [id] }) => {
  projectOf(id)
  const owned = [...threads.values()].filter((thread) => thread.project === id)
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at)).map(serializedThread)
  json(res, 200, { threads: owned })
})
route('POST', '/api/projects/:project/threads', async ({ req, res, ids: [id] }) => {
  const data = await body(req)
  const thread = addThread(projectOf(id), data.title === undefined ? '新会话' : string(data.title, 'title'),
    data.mode === undefined ? 'project' : threadMode(data.mode))
  json(res, 201, thread)
})
route('GET', '/api/projects/:project/tasks', ({ res, ids: [id] }) => json(res, 200, { tasks: tasks.list(projectOf(id).path) }))
route('GET', '/api/threads/:thread', ({ res, ids: [id] }) => json(res, 200, serializedThread(threadOf(id))))
route('PATCH', '/api/threads/:thread', async ({ req, res, ids: [id] }) => {
  const data = await body(req)
  const thread = threadOf(id)
  const title = data.title === undefined ? thread.title : string(data.title, 'title')
  const mode = data.mode === undefined ? thread.mode : threadMode(data.mode)
  const update: EventData['thread.update'] = {}
  if (mode !== thread.mode) {
    if (mode === 'project' || thread.status === 'running') fail(409, '当前不能切换会话模式。')
    update.mode = mode
    update.reset_agents = Object.keys(thread.agents)
    update.workdir = null
    Object.assign(thread, { mode, workdir: null, branch: null, agents: Object.create(null) })
  }
  if (title !== thread.title) update.title = thread.title = title
  if (Object.keys(update).length) emit(thread, 'thread.update', update)
  json(res, 200, serializedThread(thread))
})
route('POST', '/api/threads/:thread/agents/:agent/reset', ({ res, ids: [id, name] }) => {
  const thread = threadOf(id)
  valueOf(agents, name, 'agent')
  delete thread.agents[name]
  emit(thread, 'thread.update', { reset_agents: [name] })
  json(res, 200, serializedThread(thread))
})
route('GET', '/api/threads/:thread/events', ({ res, url, ids: [id] }) => {
  const thread = threadOf(id)
  const after = afterValue(url)
  const limit = Number(url.searchParams.get('limit') ?? '1000')
  if (!Number.isInteger(limit) || limit < 1 || limit > 5000) fail(422, 'limit 必须在 1 到 5000 之间。')
  const events = historyAfter(thread, after).slice(0, limit)
  const position = logs.get(id)!.position
  const next = events.at(-1)?.cursor ?? (BigInt(position) > after ? String(position) : String(after))
  json(res, 200, { events, next })
})
route('GET', '/api/threads/:thread/stream', ({ res, url, ids: [id] }) => {
  const thread = threadOf(id)
  const events = historyAfter(thread, afterValue(url))
  beginStream(res, threadStreams.get(id)!)
  for (const event of events) frame(res, event.type, event, event.cursor)
})
route('POST', '/api/threads/:thread/messages', async ({ req, res, ids: [id] }) => {
  const data = await body(req)
  const thread = threadOf(id)
  const project = projectOf(thread.project)
  const text = string(data.text, 'text')
  if (isTaskMessage(text)) {
    const [line, ...goal] = text.split(/\r?\n/)
    const title = line.slice('/task'.length).trim()
    if (!title || !goal.join('\n').trim()) fail(422, '请在第一行写 /task 标题，其余行写目标。')
    if (!project.accept?.trim()) fail(422, '请先在项目设置中填写验收命令。')
    const task = tasks.create(project, id, title)
    const { cursor } = emit(thread, 'message.user', { text, task: task.id })
    emit(thread, 'task.created', { task: task.id, title })
    json(res, 202, { cursor, task })
    return
  }
  const targets = data.to === undefined ? [] : [...new Set(list(data.to, 'to'))]
  const recipients = targets.map((name) => agents.get(name) ??
    fail(422, `找不到 @${name}。可用 agent：${[...agents.keys()].map((key) => '@' + key).join('、') || '无'}。`))
  if (thread.orchestrator && targets.length !== 1) {
    const { cursor } = emit(thread, 'message.user', { text, targets, orchestrator: true })
    orchestrator.message(thread, cursor)
    json(res, 202, { cursor, runs: [], orchestrator: true })
    return
  }
  if (!targets.length) fail(422, '请用 @ 选择 agent。')
  ensureWorkdir(thread)
  const { cursor } = emit(thread, 'message.user', { text, targets })
  const queued = recipients.map((agent) => makeRun(thread, agent))
  for (const run of queued) emit(thread, 'run.status', { status: 'queued', origin: run.origin }, run)
  updateStatus(thread)
  json(res, 202, { cursor, runs: queued })
  drain()
})
route('GET', '/api/orchestrator', ({ res }) => json(res, 200, orchestratorConfig))
route('POST', '/api/threads/:thread/orchestrator/requests/:request', async ({ req, res, ids: [id, request] }) => {
  const data = await body(req)
  json(res, 200, orchestrator.resolve(threadOf(id), request, data))
})
route('POST', '/api/threads/:thread/orchestrator/stop', ({ res, ids: [id] }) => {
  const thread = threadOf(id)
  orchestrator.stop(thread)
  json(res, 200, serializedThread(thread))
})
route('GET', '/api/runs/:run', ({ res, ids: [id] }) => json(res, 200, valueOf(runs, id, '运行')))
route('POST', '/api/runs/:run/stop', ({ res, ids: [id] }) => {
  const run = valueOf(runs, id, '运行')
  if (!activeRun(run.status)) fail(409, '这次运行已结束。')
  runAgents.delete(id)
  mockInstructions.delete(id)
  finishRun(run, 'stopped')
  json(res, 202, run)
})

function workingChanges(thread: Thread) {
  return changes.get(thread.workdir ?? projectOf(thread.project).path)
}
route('GET', '/api/threads/:thread/diff', ({ res, ids: [id] }) => {
  const thread = threadOf(id)
  const changed = workingChanges(thread)
  const diff: Diff = { workdir: thread.workdir, files: sampleFiles.filter((file) => changed?.has(file.path)),
    patch: changed?.has('src/index.ts') ? samplePatch : '', truncated: false }
  json(res, 200, diff)
})
route('POST', '/api/threads/:thread/commit', async ({ req, res, ids: [id] }) => {
  const data = await body(req)
  const thread = threadOf(id)
  string(data.message, 'message')
  const workdir = thread.workdir ?? projectOf(thread.project).path
  if ([...runs.values()].some((run) => run.workdir === workdir && run.access === 'write' && activeRun(run.status))) {
    fail(409, '仍有未结束的可写运行。')
  }
  const changed = workingChanges(thread)
  if (!changed?.size) fail(409, '没有可以提交的改动。')
  const paths = data.paths === undefined ? [...changed] : list(data.paths, 'paths')
  if (!paths.length || paths.some((path) => !changed.has(path))) fail(422, '选择的文件没有改动。')
  for (const path of paths) changed.delete(path)
  json(res, 201, { sha: hex(20) })
})

function agentConfig(data: Record<string, unknown>): AgentConfig {
  const name = string(data.name, 'name')
  const title = string(data.title, 'title')
  const runtime = string(data.runtime, 'runtime')
  const access = string(data.access, 'access')
  if (!AGENT_NAME.test(name) || (runtime !== 'claude' && runtime !== 'codex') || (access !== 'read' && access !== 'write')) {
    fail(422, 'agent 名字、运行环境或权限不合法。')
  }
  const confirm = data.confirm_write
  if (confirm !== undefined && typeof confirm !== 'boolean') fail(422, 'confirm_write 必须是布尔值。')
  return { name, title, runtime, access, confirm_write: confirm ?? true, model: string(data.model, 'model', true),
    instructions: string(data.instructions, 'instructions', true),
    allowed_tools: list(data.allowed_tools, 'allowed_tools'), extra_args: list(data.extra_args, 'extra_args'),
    env_passthrough: list(data.env_passthrough, 'env_passthrough') }
}
route('GET', '/api/agents', ({ res }) => json(res, 200, { agents: [...agents.values()] }))
route('POST', '/api/agents', async ({ req, res }) => {
  const config = agentConfig(await body(req))
  if (agents.has(config.name)) fail(409, `@${config.name} 已存在。`)
  json(res, 201, addAgent(config))
})
route('PUT', '/api/agents/:agent', async ({ req, res, ids: [name] }) => {
  const data = await body(req)
  const previous = valueOf(agents, name, 'agent')
  const config = agentConfig(data)
  if (name !== config.name) fail(422, '不能修改 agent 名字。')
  json(res, 200, addAgent(config, previous.skills))
})
route('DELETE', '/api/agents/:agent', ({ res, ids: [name] }) => {
  valueOf(agents, name, 'agent')
  agents.delete(name)
  json(res, 204)
})
route('GET', '/api/tasks/:task', ({ res, ids: [id] }) => json(res, 200, tasks.get(id)))
route('POST', '/api/tasks/:task/:action', async ({ req, res, ids: [id, action] }) => {
  if (!['run', 'answer', 'approve', 'retry', 'stop', 'accept', 'reject', 'clean'].includes(action)) fail(404, '找不到任务操作。')
  json(res, 200, tasks.act(id, action, await body(req)))
})
route('GET', '/api/stream', ({ res }) => {
  beginStream(res, globalStreams)
  for (const thread of threads.values()) frame(res, 'thread.status', {
    thread: thread.id, project: thread.project, status: thread.status,
  })
})

function endStreams() {
  for (const streams of [globalStreams, ...threadStreams.values()]) {
    for (const response of streams) response.end()
  }
}
route('POST', '/__mock/tasks/:task/interrupt', ({ res, ids: [id] }) => {
  json(res, 200, tasks.interrupt(id))
})
route('POST', '/__mock/disconnect', ({ res }) => {
  endStreams()
  json(res, 204)
})

const types: Record<string, string> = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.png': 'image/png', '.svg': 'image/svg+xml', '.woff2': 'font/woff2' }
async function staticFile(req: IncomingMessage, res: ServerResponse, path: string) {
  if (!options.ui || (req.method !== 'GET' && req.method !== 'HEAD')) fail(404, '找不到页面。')
  const root = await realpath(options.ui).catch(() => fail(404, '找不到界面目录。'))
  const file = await realpath(resolve(root, '.' + (path === '/' ? '/index.html' : path)))
    .catch(() => fail(404, '找不到页面。'))
  if (!file.startsWith(root + sep) || !(await stat(file)).isFile()) fail(404, '找不到页面。')
  res.writeHead(200, { 'Content-Type': types[extname(file)] ?? 'application/octet-stream',
    'X-Content-Type-Options': 'nosniff' })
  if (req.method === 'HEAD') res.end()
  else createReadStream(file).on('error', () => res.destroy()).pipe(res)
}

let host: string
const server = createServer((req, res) => {
  void (async () => {
    if (req.headers.host !== host || (req.headers.origin !== undefined && req.headers.origin !== `http://${host}`)) {
      fail(403, '请求的 Host 或 Origin 不合规。')
    }
    const url = new URL(req.url ?? '/', `http://${host}`)
    if (url.origin !== `http://${host}`) fail(403, '请求的地址不合规。')
    if (!/^\/(api|__mock)(\/|$)/.test(url.pathname)) {
      let path
      try { path = decodeURIComponent(url.pathname) } catch { return fail(400, '请求路径不合法。') }
      return staticFile(req, res, path)
    }
    const given = Buffer.from(req.headers.authorization ?? '')
    if (given.length !== authorization.length || !timingSafeEqual(given, authorization)) fail(401, '缺少有效令牌。')
    for (const { method, regex, handle } of routes) {
      const match = method === req.method && regex.exec(url.pathname)
      if (!match) continue
      let ids: string[]
      try { ids = match.slice(1).map(decodeURIComponent) } catch { return fail(400, '请求路径不合法。') }
      return handle({ req, res, ids, url })
    }
    fail(404, '找不到接口。')
  })().catch((error) => sendError(res, error))
})
server.listen(options.port, '127.0.0.1', () => {
  const address = server.address()
  if (!address || typeof address === 'string') throw new Error('无法获取服务端口。')
  host = `127.0.0.1:${address.port}`
  console.log(JSON.stringify({ port: address.port, token }))
})
function stop() {
  endStreams()
  tasks.stopAll()
  orchestrator.stopAll()
  for (const timer of timers.values()) clearTimeout(timer)
  server.close()
  server.closeAllConnections()
}
process.once('SIGINT', stop)
process.once('SIGTERM', stop)
