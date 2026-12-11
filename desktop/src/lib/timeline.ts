import { activeRun } from './contracts'
import type {
  Denial, Event, EventData, FileChange, Git, Request, ResolveRequestData, RunOrigin, RunStatus, Usage,
} from './contracts'

type Tool = { item: string; start?: Extract<Event, { type: 'tool.start' }>['data']
  end?: Extract<Event, { type: 'tool.end' }>['data']; denial?: Denial }
export interface RunBlock {
  kind: 'run'
  key: string
  agent: string
  status: RunStatus
  origin: RunOrigin
  git?: Git | null
  model?: string
  text: Map<string, { done: boolean; text: string }>
  tools: Map<string, Tool>
  files: FileChange[]
  changedFiles: string[]
  reply?: { text: string; truncated: boolean }
  usage?: Usage
  error?: string
}
export type DelegationEntry = { kind: 'delegation'; key: string; run: string | null } & EventData['orchestrator.delegate']
export type RequestEntry = {
  kind: 'request'; key: string; request: Request
  resolution?: ResolveRequestData & { run: string | null }
}

type TimelineEntry = RunBlock | DelegationEntry | RequestEntry
  | { kind: 'user'; key: string; text: string; targets?: string[]; orchestrator?: true }
  | { kind: 'orchestrator'; key: string; text: string; truncated: boolean }
  | { kind: 'orchestrator-error'; key: string; text: string }
  | { kind: 'task'; key: string; id: string; title: string }
  | { kind: 'notice'; key: string; text: string; level: 'info' | 'warn' }

export function timeline(events: Event[]) {
  const entries: TimelineEntry[] = []
  const runs = new Map<string, RunBlock>()
  const models = new Map<string, string>()
  const requests = new Map<string, RequestEntry>()
  let orchestratorStatus: (EventData['orchestrator.status'] & { key: string }) | undefined
  let lastAgent: string | undefined
  for (const event of events) {
    switch (event.type) {
      case 'message.user':
        entries.push({ kind: 'user', key: event.cursor, ...event.data })
        break
      case 'message.orchestrator':
        entries.push({ kind: 'orchestrator', key: event.cursor, ...event.data })
        break
      case 'orchestrator.status':
        orchestratorStatus = { ...event.data, key: event.cursor }
        if (event.data.error) entries.push({ kind: 'orchestrator-error', key: event.cursor, text: event.data.error })
        break
      case 'orchestrator.delegate':
        entries.push({ kind: 'delegation', key: event.cursor, run: event.run, ...event.data })
        break
      case 'orchestrator.request': {
        const entry: RequestEntry = { kind: 'request', key: event.cursor, request: event.data.request }
        requests.set(entry.request.id, entry)
        entries.push(entry)
        break
      }
      case 'orchestrator.resolve': {
        const entry = requests.get(event.data.request)
        if (entry) entry.resolution = { ...event.data, run: event.run }
        break
      }
      case 'orchestrator.usage':
        break
      case 'task.created':
        entries.push({ kind: 'task', key: event.cursor, id: event.data.task, title: event.data.title })
        break
      case 'notice':
        entries.push({ kind: 'notice', key: event.cursor, ...event.data })
        break
      case 'thread.update': break
      default: {
        if (!event.run || !event.agent) break
        let run = runs.get(event.run)
        if (!run) {
          run = { kind: 'run', key: event.run, agent: event.agent, status: 'queued', origin: 'user',
            text: new Map(), tools: new Map(), files: [], changedFiles: [] }
          runs.set(event.run, run)
          entries.push(run)
        }
        switch (event.type) {
          case 'run.status': {
            run.status = event.data.status
            if (event.data.status === 'queued') run.origin = event.data.origin ?? 'user'
            if (event.data.status === 'running') {
              run.model = event.data.model
              models.set(event.agent, run.model)
            }
            if ('denials' in event.data) {
              run.changedFiles = event.data.changed_files
              run.error = event.data.error
              run.git = event.data.git
              for (const denial of event.data.denials) {
                run.tools.set(denial.item, { ...run.tools.get(denial.item), item: denial.item, denial })
              }
            }
            break
          }
          case 'text.delta': {
            const previous = run.text.get(event.data.item)
            if (!previous?.done) run.text.set(event.data.item, { done: false, text: (previous?.text ?? '') + event.data.text })
            break
          }
          case 'text.done':
            run.text.set(event.data.item, { done: true, text: event.data.text })
            break
          case 'tool.start':
            run.tools.set(event.data.item, { ...run.tools.get(event.data.item), item: event.data.item, start: event.data })
            break
          case 'tool.end':
            run.tools.set(event.data.item, { ...run.tools.get(event.data.item), item: event.data.item, end: event.data })
            break
          case 'file.change': run.files.push(event.data); break
          case 'usage': run.usage = event.data; break
          case 'message.agent':
            run.reply = event.data
            lastAgent = event.agent
            break
        }
      }
    }
  }
  return { entries, runs: [...runs.values()], lastAgent, models, orchestratorStatus }
}

export function toolStatus(tool: Tool, status: RunStatus): string {
  if (tool.denial) return '被拒绝'
  if (tool.end) return tool.end.ok ? '完成' : '失败'
  return activeRun(status) ? '运行中' : '未完成'
}

export function runText(run: RunBlock): string[] {
  if (run.text.size) return [...run.text.values()].map(({ text }) => text)
  return run.reply ? [run.reply.text] : []
}

export function totalUsage(runs: RunBlock[]): Usage {
  const total: Usage = { models: [], input_tokens: 0, output_tokens: 0 }
  const models = new Set<string>()
  for (const { usage } of runs) {
    if (!usage) continue
    for (const model of usage.models) models.add(model)
    total.input_tokens += usage.input_tokens
    total.output_tokens += usage.output_tokens
    for (const key of ['cache_read_tokens', 'cache_write_tokens', 'reasoning_tokens', 'cost_usd'] as const) {
      if (usage[key] !== undefined) total[key] = (total[key] ?? 0) + usage[key]
    }
  }
  return { ...total, models: [...models] }
}
