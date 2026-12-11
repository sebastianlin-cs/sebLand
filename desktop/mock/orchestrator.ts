import type {
  Agent, Delegation, EventData, EventType, Orchestrator, OrchestratorConfig, Request, ResolveRequestResult, Run, Thread,
} from '../src/lib/contracts.ts'
import { fail, pace, string, timestamp } from './common.ts'

const scenario = process.env.SEBLAND_MOCK_ORCHESTRATOR
const enabled = scenario === 'on' || scenario === 'no-key' || scenario === 'question'
export const orchestratorConfig: OrchestratorConfig = {
  enabled, provider: enabled ? 'deepseek' : null, model: enabled ? 'deepseek-v4-pro' : null,
  ready: enabled && scenario !== 'no-key',
  problem: scenario === 'no-key' ? '未找到 DeepSeek API key。请设置 DEEPSEEK_API_KEY 或在钥匙串中保存 key。' : null,
  max_cost_usd_per_thread: 1,
}

export function initialOrchestrator(): Orchestrator | null {
  return enabled ? { status: 'idle', error: null, pending: [], cost_usd: 0 } : null
}

interface Host {
  agents: Map<string, Agent>
  makeRun(thread: Thread, agent: Agent, delegation: Delegation): Run
  start(run: Run, thread: Thread): void
  emit<T extends EventType>(thread: Thread, type: T, data: EventData[T], run?: Run): unknown
  updateStatus(thread: Thread): void
  notify(thread: Thread, title: string, content: string): void
}

type ScriptState = {
  messages: string[]
  nextRequest: number
  handled: Set<string>
  active: boolean
  timer?: ReturnType<typeof setTimeout>
  run?: { id: string; complete(run: Run): void }
}

export function mockOrchestrator(host: Host) {
  const thinkingMs = pace('SEBLAND_MOCK_ORCHESTRATOR_MS', 1_200)
  const states = new Map<string, ScriptState>()

  function stateFor(thread: Thread) {
    let state = states.get(thread.id)
    if (!state) {
      state = { messages: [], nextRequest: 1, handled: new Set(), active: false }
      states.set(thread.id, state)
    }
    return state
  }

  function status(thread: Thread, status: Orchestrator['status'], error?: string) {
    Object.assign(thread.orchestrator!, { status, error: error ?? null })
    host.emit(thread, 'orchestrator.status', { status, ...(error && { error }) })
    host.updateStatus(thread)
  }

  function usage(thread: Thread, estimated = false) {
    const cost_usd = estimated ? 0.0014 : 0.00036
    thread.orchestrator!.cost_usd += cost_usd
    host.emit(thread, 'orchestrator.usage', {
      model: orchestratorConfig.model!, input_tokens: 120, output_tokens: 78,
      cache_read_tokens: 32, reasoning_tokens: 40, cost_usd, estimated,
    })
  }

  function think(thread: Thread, state: ScriptState, then: () => void) {
    status(thread, 'thinking')
    state.timer = setTimeout(() => {
      state.timer = undefined
      if (orchestratorConfig.ready) usage(thread)
      then()
    }, thinkingMs)
  }

  function reply(thread: Thread, text: string) {
    host.emit(thread, 'message.orchestrator', { text, truncated: false })
  }

  function watch(state: ScriptState, run: Run, complete: (run: Run) => void) {
    state.run = { id: run.id, complete }
  }

  function agentFor(delegation: Delegation) {
    const agent = host.agents.get(delegation.agent)
    if (!agent) fail(409, `找不到 @${delegation.agent}，请取消这张卡片。`)
    if (delegation.access === 'write' && agent.access !== 'write') {
      fail(409, `@${agent.name} 的权限已变为只读，请取消这张卡片。`)
    }
    return agent
  }

  function delegate(thread: Thread, delegation: Delegation, agent: Agent, complete: (run: Run) => void, call: string) {
    const run = host.makeRun(thread, agent, delegation)
    host.emit(thread, 'orchestrator.delegate', { call, ...delegation }, run)
    watch(stateFor(thread), run, complete)
    host.start(run, thread)
  }

  function endTurn(thread: Thread, text: string, error?: string) {
    status(thread, 'idle', error)
    host.notify(thread, thread.title, error ?? text)
  }

  function finish(thread: Thread, state: ScriptState, text: string, error?: string) {
    if (!error) reply(thread, text)
    endTurn(thread, text, error)
    state.active = false
    next(thread, state)
  }

  function summarize(thread: Thread, state: ScriptState, text: string) {
    think(thread, state, () => finish(thread, state, text))
  }

  function summarizeRun(thread: Thread, state: ScriptState, run: Run) {
    summarize(thread, state, run.status === 'done' ? '分派已完成，提交记录可在运行卡片中查看。' : '分派的运行已停止。')
  }

  function afterReview(thread: Thread, state: ScriptState, reviewed: Run, message: string) {
    think(thread, state, () => {
      const number = state.nextRequest++
      let request: Request
      if (scenario === 'question') {
        request = { id: `q${number}`, kind: 'question', created_at: timestamp(),
          question: '下一步应该检查哪个分支？', options: ['main', 'develop'] }
      } else {
        const instructions = '更新示例项目入口并提交。'
        const delegation: Delegation = { agent: 'committer', access: 'write', workdir: 'thread', instructions,
          attach: [reviewed.id, message] }
        const agent = host.agents.get(delegation.agent)
        if (agent?.access === 'write' && !agent.confirm_write) {
          const text = `我会请 @${agent.name} 按指令修改并提交。`
          reply(thread, text)
          delegate(thread, delegation, agent, (run) => summarizeRun(thread, state, run), `write-${number}`)
          endTurn(thread, text)
          return
        }
        request = { ...delegation, id: `c${number}`, kind: 'confirm', created_at: timestamp() }
      }
      thread.orchestrator!.pending.push(request)
      host.emit(thread, 'orchestrator.request', { call: `request-${request.id}`, request })
      status(thread, 'idle')
      host.notify(thread, thread.title, request.kind === 'confirm' ? '中控的分派需要你确认。' : request.question)
    })
  }

  function next(thread: Thread, state: ScriptState) {
    if (state.active || thread.orchestrator!.status === 'stopped') return
    const message = state.messages.shift()
    if (!message) return
    state.active = true
    think(thread, state, () => {
      if (!orchestratorConfig.ready) {
        finish(thread, state, '', orchestratorConfig.problem ?? '中控配置有误。')
        return
      }
      const reviewer = host.agents.get('claude')
      if (!reviewer) {
        finish(thread, state, '', '找不到 @claude。')
        return
      }
      const text = '我会先请 @claude 只读检查项目，再决定下一步。'
      reply(thread, text)
      delegate(thread, {
        agent: reviewer.name, access: 'read', workdir: 'thread',
        instructions: '只读检查示例项目的入口和测试。', attach: [message],
      }, reviewer, (run) => afterReview(thread, state, run, message), `review-${message}`)
      endTurn(thread, text)
    })
  }

  function message(thread: Thread, cursor: string) {
    const state = stateFor(thread)
    if (thread.orchestrator!.status === 'stopped') thread.orchestrator!.status = 'idle'
    state.messages.push('m' + cursor)
    next(thread, state)
  }

  function resolve(thread: Thread, id: string, data: Record<string, unknown>): ResolveRequestResult {
    const state = stateFor(thread)
    const requests = thread.orchestrator?.pending ?? []
    const index = requests.findIndex((request) => request.id === id)
    if (index < 0) {
      if (state.handled.has(id)) fail(409, '这张卡片已经处理。')
      fail(404, '找不到这张卡片。')
    }
    const request = requests[index]
    let resolution: EventData['orchestrator.resolve']
    let run: Run | undefined
    if (request.kind === 'question') {
      resolution = { request: id, action: 'answer', answer: string(data.answer, 'answer') }
    } else if (data.action === 'cancel') {
      resolution = { request: id, action: 'cancel',
        ...(data.reason !== undefined && { reason: string(data.reason, 'reason', true) }) }
    } else if (data.action === 'run' || data.action === 'edit') {
      const instructions = data.action === 'edit' ? string(data.instructions, 'instructions') : request.instructions
      if (instructions.length > 8_000) fail(422, '指令不能超过 8000 字符。')
      run = host.makeRun(thread, agentFor(request), { ...request, instructions })
      resolution = data.action === 'edit' ? { request: id, action: 'edit', instructions } : { request: id, action: 'run' }
    } else {
      fail(data.action === undefined ? 400 : 422, '请选择执行、修改或取消。')
    }
    requests.splice(index, 1)
    state.handled.add(id)
    host.emit(thread, 'orchestrator.resolve', resolution, run)
    if (run) {
      watch(state, run, (run) => summarizeRun(thread, state, run))
      host.start(run, thread)
    } else {
      summarize(thread, state, resolution.action === 'answer' ? `收到你的回答：${resolution.answer}。` : '已按你的决定取消这次分派。')
    }
    return { request, ...(run && { run }) }
  }

  function stop(thread: Thread) {
    const snapshot = thread.orchestrator ?? fail(409, '中控未启用。')
    const state = stateFor(thread)
    const wasThinking = snapshot.status === 'thinking'
    clearTimeout(state.timer)
    state.timer = undefined
    state.messages.length = 0
    state.run = undefined
    state.active = false
    status(thread, 'stopped')
    if (wasThinking && orchestratorConfig.ready) usage(thread, true)
    for (const request of snapshot.pending.splice(0)) {
      state.handled.add(request.id)
      host.emit(thread, 'orchestrator.resolve', { request: request.id, action: 'cancel', reason: '停止了中控' })
    }
    host.updateStatus(thread)
  }

  function finishRun(thread: Thread, run: Run) {
    const state = states.get(thread.id)
    if (state?.run?.id !== run.id) return
    const { complete } = state.run
    state.run = undefined
    complete(run)
  }

  function remove(id: string) {
    clearTimeout(states.get(id)?.timer)
    states.delete(id)
  }

  return { message, resolve, stop, finishRun, remove, stopAll: () => { for (const id of states.keys()) remove(id) } }
}
