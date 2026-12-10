export interface Project {
  id: string
  name: string
  path: string
  base: string
  accept: string | null
  created_at: string
}

export type ThreadStatus = 'idle' | 'running' | 'waiting'
export type ThreadMode = 'project' | 'worktree'

export interface Thread {
  id: string
  project: string
  title: string
  mode: ThreadMode
  workdir: string | null
  branch: string | null
  status: ThreadStatus
  created_at: string
  updated_at: string
  agents: Record<string, { session: string; config_hash: string; stale: boolean }>
}

export interface AgentConfig {
  name: string
  title: string
  runtime: 'claude' | 'codex'
  access: 'read' | 'write'
  model: string
  allowed_tools: string[]
  extra_args: string[]
  env_passthrough: string[]
  instructions: string
}

export interface Agent extends AgentConfig {
  skills: string[]
  config_hash: string
}

export type RunStatus = 'queued' | 'running' | 'done' | 'failed' | 'stopped'
export interface Denial { item: string; name: string; input: unknown }
export interface FileChange { path: string; kind: 'edit' | 'create' | 'delete'; outside: boolean }
export interface Usage {
  models: string[]
  input_tokens: number
  output_tokens: number
  cache_read_tokens?: number
  cache_write_tokens?: number
  reasoning_tokens?: number
  cost_usd?: number
}

export interface Run {
  id: string
  thread: string
  agent: string
  runtime: Agent['runtime']
  access: Agent['access']
  status: RunStatus
  session: string | null
  new_session: boolean | null
  workdir: string | null
  created_at: string
  started_at: string | null
  ended_at: string | null
  error: string | null
  changed_files: string[]
  denials: Denial[]
  usage: Usage | null
}

export type RunStatusData =
  | { status: 'queued' }
  | { status: 'running'; session: string; new_session: boolean; model: string }
  | { status: 'done' | 'failed' | 'stopped'; changed_files: string[]; denials: Denial[]; duration_s: number; error?: string }

export interface EventData {
  'message.user': { text: string; targets: string[] } | { text: string; task: string }
  'run.status': RunStatusData
  'text.delta': { item: string; text: string }
  'text.done': { item: string; text: string }
  'tool.start': { item: string; name: string; input: unknown }
  'tool.end': { item: string; ok: boolean; output: unknown }
  'file.change': FileChange
  usage: Usage
  'message.agent': { text: string; truncated: boolean }
  'task.created': { task: string; title: string }
  'thread.update': { title?: string; mode?: ThreadMode; workdir?: string | null; reset_agents?: string[] }
  notice: { level: 'info' | 'warn'; text: string }
}
export type EventType = keyof EventData
export type Event = { [T in EventType]: {
  cursor: string
  ts: string
  type: T
  run: string | null
  agent: string | null
  data: EventData[T]
} }[EventType]

export type TaskStage = 'design' | 'implement' | 'verify'
export type TaskStatus = 'created' | 'running' | 'waiting_user' | 'failed' | 'review' | 'accepted' | 'rejected'
export interface TaskSummary { id: string; title: string; status: TaskStatus; stage: TaskStage; interrupted: boolean; updated_at: string }
export interface Question { id: string; question: string; options?: string[]; default?: string | null }
export interface TaskState extends TaskSummary {
  repo: string
  base: string
  schema: 1
  base_sha: string | null
  branch: string
  worktree: string | null
  gate: 'design_review' | null
  pending_questions: Question[]
  error: { stage: TaskStage; kind: string; message: string; run: number } | null
  verify: { exit_code: number | null; duration_s: number | null }
  runs: unknown[]
  created_at: string
}
export interface TaskDetail extends TaskState {
  validation_errors: string[]
  artifacts: Record<string, string>
  recent_runs: unknown[]
  diffstat?: string
  diffstat_error?: string
}
export type TaskAction = 'run' | 'answer' | 'approve' | 'retry' | 'stop' | 'accept' | 'reject' | 'clean'

export interface Diff {
  workdir: string | null
  files: { path: string; status: string; additions: number; deletions: number }[]
  patch: string
  truncated: boolean
}

export type EventsPage = { events: Event[]; next: string }
export type SendResult = { cursor: string; runs: Run[] } | { cursor: string; task: TaskSummary }
export type ThreadStateFrame = { thread: string; project: string; status: ThreadStatus }
export type NotificationFrame = { thread: string; title: string; body: string }

export const stageLabels: Record<TaskStage, string> = { design: '设计', implement: '实现', verify: '验收' }
export const threadLabels: Record<ThreadStatus, string> = { idle: '空闲', running: '运行中', waiting: '等你' }
export const runLabels: Record<RunStatus, string> = {
  queued: '排队中', running: '运行中', done: '已完成', failed: '失败', stopped: '已停止',
}
export const taskLabels: Record<TaskStatus, string> = {
  created: '待开始', running: '运行中', waiting_user: '等你', failed: '失败',
  review: '待验收', accepted: '已接受', rejected: '已驳回',
}

export function activeRun(status: RunStatus): boolean {
  return status === 'queued' || status === 'running'
}

export function taskActions(task: TaskDetail): TaskAction[] {
  switch (task.status) {
    case 'running': return task.interrupted ? ['run'] : ['stop']
    case 'waiting_user':
      if (task.gate === 'design_review') return ['approve']
      return task.pending_questions.length ? ['answer'] : []
    case 'failed': return ['retry']
    case 'review': return ['accept', 'reject', 'retry']
    case 'accepted':
    case 'rejected': return task.worktree ? ['clean'] : []
    default: return []
  }
}
