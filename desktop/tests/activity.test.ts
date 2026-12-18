import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { activityRows, destination, filterActivity } from '../src/lib/activity'
import type { Project, Request, TaskSummary, Thread } from '../src/lib/contracts'
import { ActivityReads } from '../src/useActivity'
import { RequestCard } from '../src/OrchestratorCards'

const time = '2026-12-18T10:00:00-05:00'
const one: Project = {
  id: 'one', name: '前端', path: '/demo/web', created_at: time, base: 'main', accept: null,
}
const two = { ...one, id: 'two', name: '后端', path: '/demo/api' }
const confirm: Request = {
  kind: 'confirm', id: 'c1', agent: 'writer', access: 'write', created_at: time, attach: [],
  workdir: 'project', instructions: '合并已验收的修改',
}
const question: Request = { id: 'q2', kind: 'question', question: '用哪种配色？', created_at: time }
const thread: Thread = {
  id: 'abc', title: '主题切换', project: one.id, created_at: time, updated_at: time, agents: {}, mode: 'worktree',
  branch: 'sebland/t-abc', workdir: '/demo/isolated', status: 'waiting',
  orchestrator: { pending: [confirm, question], status: 'idle', cost_usd: 0, error: null },
}
function task(id: string, status: TaskSummary['status']): TaskSummary {
  return { id, status, stage: 'implement', title: '独立验收', updated_at: time, interrupted: false }
}

describe('工作台', () => {
  it('两个项目同名卡片分开定位，运行中不会盖住待处理请求', () => {
    const rows = activityRows([one, two], [thread, {
      ...thread, id: 'def', status: 'running', project: two.id,
      orchestrator: { ...thread.orchestrator!, pending: [confirm] },
    }], {})
    expect(filterActivity(rows, 'attention', '').map((row) => row.id)).toEqual(['abc/c1', 'abc/q2', 'def/c1'])
    expect(filterActivity(rows, 'running', '').map((row) => row.id)).toEqual(['def'])
    expect(rows.map((row) => row.label)).toEqual(['待确认', '待回答', '待确认', '运行中'])
  })

  it('会话等流水线时只计一次，覆盖终端任务、中断、验收和失败，忽略已关闭任务', () => {
    const rows = activityRows([one], [{ ...thread, orchestrator: null }], { one: [
      task('a', 'waiting_user'), task('b', 'failed'), task('c', 'review'), { ...task('d', 'running'), interrupted: true },
      task('e', 'created'), task('f', 'accepted'), task('g', 'rejected'), task('h', 'running'),
    ] })
    expect(filterActivity(rows, 'attention', '').map((row) => row.label)).toEqual(['等你', '失败', '待验收', '中断'])
    expect(filterActivity(rows, 'running', '').map((row) => row.id)).toEqual(['task/h'])
    expect(filterActivity(rows, 'tasks', '')).toHaveLength(6)
    expect(filterActivity(rows, 'all', '主题')).toHaveLength(1)
    expect(rows).toHaveLength(7)
  })

  it('分组优先，组内使用含时区的真实时间', () => {
    const rows = activityRows([one], [{ ...thread, status: 'idle',
      orchestrator: { ...thread.orchestrator!, pending: [], error: '超出费用上限' } }], {
      one: [{ ...task('a', 'failed'), updated_at: '2026-12-18T18:00:00+08:00' },
        { ...task('b', 'running'), updated_at: '2026-12-19T13:00:00Z' }],
    })
    expect(rows.map((row) => row.label)).toEqual(['中控出错', '失败', '运行中'])
  })

  it('跨字段组合搜索项目、路径、分支、分派、编号和阶段，不把输入当正则表达式', () => {
    const rows = activityRows([one, two], [thread], { two: [task('261218-01', 'review')] })
    expect(filterActivity(rows, 'all', ' 前端   WEB 主题 @Writer 合并 ')[0].id).toBe('abc/c1')
    expect(filterActivity(rows, 'attention', 'T-ABC 配色')[0].id).toBe('abc/q2')
    expect(filterActivity(rows, 'tasks', '后端 261218 实现')[0].id).toBe('task/261218-01')
    expect(filterActivity(rows, 'running', '独立')).toEqual([])
    expect(filterActivity(rows, 'all', '[.*')).toEqual([])
    expect(activityRows([], [], {})).toEqual([])
  })

  it('在独立会话中明确指向项目的可写分派，显示项目路径并定位对应卡片', () => {
    const target = destination(one, thread, confirm.workdir)
    const card = renderToStaticMarkup(createElement(RequestCard, {
      thread: thread.id, target, entry: { kind: 'request', key: '200', request: confirm },
    }))
    expect(card).toContain('id="request-c1"')
    expect(card).toContain('项目目录')
    expect(card).toContain('/demo/web')
    expect(card).not.toContain('/demo/isolated')
    expect(destination(one, thread, 'thread')).toEqual({ label: '独立 worktree', path: '/demo/isolated' })
    expect(destination(one, { ...thread, mode: 'project' }, 'thread')).toEqual(target)
  })

  it('较慢的项目列表不能覆盖更新的卡片或任务，其余会话仍可接收', () => {
    const reads = new ActivityReads()
    const startup = reads.start()
    const updated = reads.start()
    expect(reads.accept('abc', updated)).toBe(true)
    expect(reads.accept('one/tasks', updated)).toBe(true)
    expect(reads.accept('abc', startup)).toBe(false)
    expect(reads.accept('one/tasks', startup)).toBe(false)
    expect(reads.accept('def', startup)).toBe(true)
    expect(reads.accept('abc', reads.start())).toBe(true)
  })
})
