import { join } from 'node:path'
import type { Project, TaskDetail, TaskStage, TaskState, TaskSummary } from '../src/lib/contracts.ts'
import { taskActions } from '../src/lib/contracts.ts'
import { fail, hex, pace, string, timestamp, valueOf } from './common.ts'

interface Entry {
  state: TaskState
  thread: string
  design: boolean
  timer?: ReturnType<typeof setTimeout>
}

const stages: TaskStage[] = ['design', 'implement', 'verify']
const history = ['task.md', 'design.md', 'answers.md', 'result.md', 'verify.log', 'runner.log']

export function summarize(state: TaskState): TaskSummary {
  const { id, title, status, stage, interrupted, updated_at } = state
  return { id, title, status, stage, interrupted, updated_at }
}

export function mockTasks(changed: (thread: string, task: TaskDetail) => void) {
  const entries = new Map<string, Entry>()
  const interval = pace('SEBLAND_MOCK_TASK_MS', 550)
  let sequence = 0

  function detail(entry: Entry): TaskDetail {
    const { state } = entry
    return {
      ...state,
      validation_errors: [],
      artifacts: Object.fromEntries(history.map((name) => [name, join('/example/sebland/tasks', state.id, name)])),
      recent_runs: state.runs.slice(-3),
      ...(state.worktree ? { diffstat: ' src/index.ts | 2 +-\n 1 file changed, 1 insertion(+), 1 deletion(-)' } : {}),
    }
  }

  function update(entry: Entry) {
    entry.state.updated_at = timestamp()
    changed(entry.thread, detail(entry))
  }

  function schedule(entry: Entry, advance: () => void) {
    clearTimeout(entry.timer)
    entry.timer = setTimeout(() => {
      advance()
      update(entry)
    }, interval)
    entry.timer.unref()
  }

  function runStage(entry: Entry) {
    const state = entry.state
    state.status = 'running'
    state.interrupted = false
    switch (state.stage) {
      case 'design':
        schedule(entry, () => {
          state.status = 'waiting_user'
          state.pending_questions = [
            { id: 'Q1', question: '入口需要保留当前的默认行为吗？', options: ['保留', '调整'], default: '保留' },
            { id: 'Q2', question: '应优先验收哪个场景？' },
          ]
        })
        break
      case 'implement':
        state.base_sha ??= hex(20)
        state.worktree ??= join('/example/sebland/worktrees', state.id)
        schedule(entry, () => {
          state.stage = 'verify'
          runStage(entry)
        })
        break
      case 'verify':
        schedule(entry, () => {
          state.verify = { exit_code: 0, duration_s: interval / 1000 }
          state.status = 'review'
        })
        break
    }
  }

  function designGate(entry: Entry) {
    entry.design = true
    entry.state.status = 'waiting_user'
    entry.state.gate = 'design_review'
  }

  return {
    create(project: Project, thread: string, title: string) {
      const time = timestamp()
      const day = time.slice(2, 10).replaceAll('-', '')
      const id = `${day}-${String(++sequence).padStart(2, '0')}`
      const entry: Entry = {
        thread, design: false,
        state: { id, title, repo: project.path, base: project.base, schema: 1, base_sha: null,
          branch: `sebland/${id}`, worktree: null, status: 'created', stage: 'design', interrupted: false,
          gate: null, pending_questions: [], error: null, verify: { exit_code: null, duration_s: null },
          runs: [], created_at: time, updated_at: time },
      }
      entries.set(id, entry)
      runStage(entry)
      return summarize(entry.state)
    },
    list(path: string) {
      return [...entries.values()].filter(({ state }) => state.repo === path)
        .sort((a, b) => b.state.updated_at.localeCompare(a.state.updated_at)).map(({ state }) => summarize(state))
    },
    waiting(thread: string) {
      return [...entries.values()].some((entry) => entry.thread === thread && entry.state.status === 'waiting_user')
    },
    get(id: string) { return detail(valueOf(entries, id, '任务')) },
    interrupt(id: string) {
      const entry = valueOf(entries, id, '任务')
      if (entry.state.status !== 'running') fail(409, '只有运行中的任务可以设为中断。')
      clearTimeout(entry.timer)
      entry.state.interrupted = true
      update(entry)
      return detail(entry)
    },
    act(id: string, action: string, data: Record<string, unknown>) {
      const entry = valueOf(entries, id, '任务')
      const state = entry.state
      const allowed: string[] = taskActions(detail(entry))
      if (!allowed.includes(action)) {
        fail(409, `当前状态 ${state.status} 不允许 ${action}。允许的操作：${allowed.join('、') || '无'}。`)
      }
      switch (action) {
        case 'run':
          runStage(entry)
          break
        case 'answer': {
          const qid = string(data.qid, 'qid')
          string(data.text, 'text')
          if (!state.pending_questions.some((question) => question.id === qid)) fail(422, `未知问题编号 ${qid}。`)
          state.pending_questions = state.pending_questions.filter((question) => question.id !== qid)
          if (!state.pending_questions.length) {
            state.status = 'running'
            schedule(entry, () => designGate(entry))
          }
          break
        }
        case 'approve':
          state.gate = null
          state.stage = 'implement'
          runStage(entry)
          break
        case 'retry': {
          const from = string(data.from, 'from') as TaskStage
          if (!stages.includes(from) || (data.reset !== undefined && typeof data.reset !== 'boolean')) {
            fail(422, '重试参数不合法。')
          }
          if (from === 'implement' && !entry.design) fail(409, '缺少 design.md，可从设计重试。')
          if (from === 'verify' && !state.worktree) fail(409, '从验收重试需要现有 worktree。')
          if (data.reset && (from === 'verify' || !state.worktree || !state.base_sha)) {
            fail(409, '重置需要现有 worktree 和基线提交，只支持从设计或实现重试。')
          }
          if (from === 'design') entry.design = false
          Object.assign(state, { stage: from, error: null, gate: null, pending_questions: [],
            verify: { exit_code: null, duration_s: null } })
          runStage(entry)
          break
        }
        case 'stop':
          clearTimeout(entry.timer)
          state.error = { stage: state.stage, kind: 'stopped', message: '任务已停止。', run: state.runs.length }
          state.status = 'failed'
          break
        case 'accept':
        case 'reject':
          state.status = action === 'accept' ? 'accepted' : 'rejected'
          break
        case 'clean':
          if (data.force !== undefined && typeof data.force !== 'boolean') fail(422, '字段 force 不合法。')
          state.worktree = null
          break
      }
      update(entry)
      return detail(entry)
    },
    stopAll() { for (const entry of entries.values()) clearTimeout(entry.timer) },
  }
}
