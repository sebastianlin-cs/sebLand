import { describe, expect, it } from 'vitest'
import { activityRows } from '../src/lib/activity'
import type { Project, Thread } from '../src/lib/contracts'
import { threadDraft } from '../src/lib/drafts'
import { emptyPrefs } from '../src/lib/preferences'
import { defaultTitle, historyFor, libraryMatches, moveProject, navigate, protectedWork, remember, workspaceIndex } from '../src/lib/workspace'

const created = '2026-12-01T00:00:00Z'
const web: Project = { id: 'web', name: '前端', path: '/demo/site', created_at: created, base: 'main', accept: null }
const api = { ...web, id: 'api', name: '服务', path: '/demo/api' }
const old: Thread = { id: 'old', project: 'web', title: '新会话', status: 'idle', agents: {}, mode: 'project',
  branch: null, workdir: null, orchestrator: null, created_at: created, updated_at: created }
const newer: Thread = { ...old, id: 'new', title: '新会话 2', updated_at: '2026-12-01T03:00:00+01:00' }
const other: Thread = { ...old, id: 'other', project: 'api', mode: 'worktree', branch: 'feature/search',
  workdir: '/dev/repo', agents: { codex: { session: 's', config_hash: 'h', stale: false } } }
const all = [old, other, newer]
const projects = [web, api]

describe('工作区与恢复', () => {
  it('恢复每个项目上次的会话，缺失或跨项目编号退到最近项', () => {
    const prefs = { ...emptyPrefs(), lastProject: api.id, lastThreads: { web: old.id, api: newer.id } }
    const index = workspaceIndex(projects, all, prefs)
    expect(index.resolve(null)).toEqual({ project: 'api', thread: 'other' })
    expect(index.resume(web.id).thread).toBe('old')
    expect(workspaceIndex(projects, all, { ...prefs, lastProject: 'gone', archived: ['old'] }).resolve(null)?.thread).toBe('new')
    expect(workspaceIndex(projects, [], prefs).resolve(null)).toEqual({ project: 'api', thread: null })
  })

  it('归档单独列出；关闭项目仍能恢复它上次的会话，空列表不自动重开', () => {
    const prefs = { ...emptyPrefs(), closed: ['web', 'api'], lastThreads: { web: old.id }, archived: ['new'] }
    const index = workspaceIndex(projects, all, prefs)
    expect(index.resolve(null)).toBeNull()
    expect(index.resume('web')).toEqual({ project: 'web', thread: 'old' })
    expect(index.archived).toEqual([newer])
    expect(index.recent).toEqual([])
    expect(index.valid({ project: 'web', thread: old.id })).toBe(false)
    const restored = remember({ ...prefs, collapsed: ['web', 'api'] }, { project: 'web', thread: 'new' })
    expect(restored).toMatchObject({ closed: ['api'], archived: [], collapsed: ['api'], lastThreads: { web: 'new' } })
    expect(workspaceIndex(projects, all, restored).resolve(null)).toEqual({ project: 'web', thread: 'new' })
  })

  it('排序稳定，移到边缘不会删除项目，存档或缺失编号不影响其他项目', () => {
    expect(moveProject(projects, 'web', -1)).toEqual(['web', 'api'])
    expect(moveProject(projects, 'api', -1)).toEqual(['api', 'web'])
    expect(moveProject(projects, 'gone', 1)).toEqual(['web', 'api'])
    expect(workspaceIndex(projects, all, { ...emptyPrefs(), projectOrder: ['gone', 'api'] }).visible).toEqual([api, web])
    expect(defaultTitle(all, 'web')).toBe('新会话 3')
    expect(defaultTitle([], 'web')).toBe('新会话')
  })

  it('隐藏空闲会话不影响后台运行、待处理卡或流水线', () => {
    const prefs = { ...emptyPrefs(), closed: ['web'], archived: ['other'] }
    const index = workspaceIndex(projects, all, prefs)
    const threads: Thread[] = [old, { ...newer, status: 'running' }, { ...other, status: 'waiting',
      orchestrator: { pending: [{ id: 'q', created_at: created, kind: 'question', question: '继续？' }],
        error: null, status: 'idle', cost_usd: 0 } }]
    const rows = activityRows(projects, threads, { web: [
      { id: 'a', title: '发布', stage: 'implement', status: 'created', updated_at: created, interrupted: false },
    ] })
    expect(rows.filter(index.showActivity).map((row) => row.id)).toEqual(['other/q', 'new', 'task/a'])
  })

  it('不能隐藏运行、等待、草稿或发送中的会话', async () => {
    expect(protectedWork({ ...old, status: 'running' })).toContain('运行')
    expect(protectedWork({ ...old, status: 'waiting' })).toContain('请求')
    const draft = threadDraft(old.id)
    draft.edit({ draft: { text: '未发送', mentions: [] } })
    expect(protectedWork(old)).toContain('草稿')
    const send = draft.send(async () => {})
    expect(protectedWork(old)).toContain('发送')
    await send
    expect(protectedWork(old)).toBe('')
  })

  it('历史不回放确认卡，重复访问不压栈，改走新路径清空前进列表', () => {
    const a = { project: 'web', thread: 'old' }
    const b = { project: 'api', thread: 'other' }
    const first = navigate({ back: [], forward: [] }, { ...a, request: 'c1' }, b)
    expect(first).toEqual({ back: [a], forward: [] })
    expect(navigate(first, b, b)).toBe(first)
    const back = navigate(first, b, a, 'back')
    expect(back).toEqual({ back: [], forward: [b] })
    expect(navigate(back, a, b, 'forward')).toEqual(first)
    expect(navigate(back, a, { ...a, thread: 'new' }).forward).toEqual([])
  })

  it('空项目也会消耗历史记录，不能在同一会话上卡住', () => {
    const a = { project: web.id, thread: old.id }
    const b = { project: api.id, thread: other.id }
    const blank = { project: 'empty', thread: null }
    const history = { back: [b, a], forward: [] }
    expect(navigate(history, blank, b, 'back')).toEqual({ back: [a], forward: [blank] })
  })

  it('会话列表恢复后不把原项目当作空项目，即使另一个项目排在前面', () => {
    const index = workspaceIndex(projects, all, emptyPrefs())
    const blank = { project: api.id, thread: null }
    expect(index.valid(blank)).toBe(false)
    expect(index.resolve(blank)).toEqual({ project: api.id, thread: other.id })
  })

  it('移除历史中间的 B 后跳过重复的 A，前进与后退都能继续', () => {
    const a = { project: 'web', thread: 'new' }
    const b = { project: 'api', thread: 'other' }
    const x = { project: 'web', thread: 'old' }
    const index = workspaceIndex(projects, all, { ...emptyPrefs(), archived: ['other'] })
    expect(historyFor({ back: [b, a, x], forward: [b, a, x, b, x] }, a, index)).toEqual({ back: [x], forward: [x] })
  })

  it('跨字段组合搜索，包含路径、agent 和标识符，按字面匹配特殊字符', () => {
    expect(libraryMatches(' 服务 SEARCH Codex OTHER /dev ', api, other)).toBe(true)
    expect(libraryMatches('前端 SITE', web)).toBe(true)
    expect(libraryMatches('[.*', api, other)).toBe(false)
  })
})
