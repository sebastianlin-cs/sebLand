import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import { ProjectList } from '../src/ProjectList'
import type { Project, Thread } from '../src/lib/contracts'
import { threadDraft } from '../src/lib/drafts'
import { groupThreads, recentThreads } from '../src/lib/projectList'

// The desktop draft hook only subscribes in a browser. Read the same store for the server render.
vi.mock('../src/lib/drafts', async (original) => {
  const drafts = await original<typeof import('../src/lib/drafts')>()
  return { ...drafts, useHasDraft: (id: string) => drafts.threadDraft(id).hasDraft() }
})

const time = '2026-12-18T10:00:00-05:00'
const first: Project = { id: 'a', path: '/demo/a', name: '前端', base: 'main', accept: null, created_at: time }
const second: Project = { ...first, id: 'b', path: '/demo/b', name: '后端' }
function session(id: string, patch: Partial<Thread> = {}): Thread {
  return {
    id, project: first.id, title: `会话-${id}`, mode: 'project', branch: null, workdir: null, status: 'idle',
    created_at: time, updated_at: time, agents: {}, orchestrator: null, ...patch,
  }
}
const empty = () => {}
function render(threads: Thread[], pinned: string[] = [], collapsed: string[] = []) {
  return renderToStaticMarkup(createElement(ProjectList, {
    projects: [first, second], threads, pinned, collapsed, loading: false, view: { project: 'a', thread: 'a1' },
    pick: empty, toggle: empty, create: empty, settings: empty, move: empty, close: empty,
    pin: empty, rename: empty, archive: empty,
  }))
}

describe('项目和会话侧栏', () => {
  it('置顶按偏好顺序展示一次，忽略未知项目和失效 ID，保留项目顺序及空项目', () => {
    const { favorites, groups } = groupThreads([second, first], [
      session('a1'), session('b1', { project: 'b' }), session('a2'), session('c1', { project: 'c' }),
    ], ['b1', 'old', 'c1', 'a1', 'a1'])
    expect(favorites.map(({ project, thread }) => [project.id, thread.id])).toEqual([['b', 'b1'], ['a', 'a1']])
    expect(groups.map(({ project, items }) => [project.id, items.map(({ id }) => id)])).toEqual([['b', []], ['a', ['a2']]])
  })

  it('同一时刻按 id 稳定排序，按实际时间比较不同时区的会话', () => {
    const threads = [session('z'), session('x', { updated_at: '2026-12-18T22:00:00+08:00' }),
      session('a'), session('new', { updated_at: '2026-12-18T16:00:00Z' })]
    const { groups } = groupThreads([first], threads, [])
    expect(groups[0].items.map(({ id }) => id)).toEqual(['new', 'a', 'z', 'x'])
    expect(threads.map(({ id }) => id)).toEqual(['z', 'x', 'a', 'new'])
  })

  it('最近六条以外保留选中、运行、待处理、出错和草稿，不隐藏正在思考的中控', () => {
    const orchestrator = { pending: [], error: null, status: 'idle' as const, cost_usd: 0 }
    const items = [
      ...Array.from({ length: 7 }, (_, i) => session(String(i))),
      session('selected'), session('run', { status: 'running' }), session('ask', { status: 'waiting' }),
      session('draft'), session('problem', { orchestrator: { ...orchestrator, error: '超时' } }),
      session('thinking', { orchestrator: { ...orchestrator, status: 'thinking' } }), session('old'),
    ]
    expect(recentThreads(items, 'selected', (id) => id === 'draft').map(({ id }) => id))
      .toEqual(['0', '1', '2', '3', '4', '5', 'selected', 'run', 'ask', 'draft', 'problem', 'thinking'])
  })

  it('折叠项目仍有待办提示，置顶会话保留归属、选中、草稿和独立分支', () => {
    const draft = threadDraft('a1')
    draft.edit({ draft: { text: '未发送', mentions: [] } })
    try {
      const markup = render([
        session('a1', { mode: 'worktree', branch: 'sebland/t-a1' }), session('a2', { status: 'waiting' }),
      ], ['a1'], ['a'])
      expect(markup.match(/>会话-a1</g)).toHaveLength(1)
      expect(markup).toContain('<small>前端</small>')
      expect(markup).toContain('aria-current="page"')
      expect(markup).toContain('>草稿<')
      expect(markup).not.toContain('未发送')
      expect(markup).toContain('独立 worktree · sebland/t-a1')
      expect(markup).toContain('aria-label="有待处理会话"')
      expect(markup).not.toContain('会话-a2')
    } finally {
      draft.edit({ draft: { text: '', mentions: [] } })
    }
  })

  it('长列表和空项目各有明确入口，行操作使用可聚焦的原生菜单按钮', () => {
    const markup = render(Array.from({ length: 20 }, (_, i) => session(String(i))))
    expect(markup).toContain('显示其余 14 个会话')
    expect(markup).toContain('aria-label="在 后端 新建会话"')
    expect(markup).toContain('>新建会话<')
    expect(markup.match(/aria-haspopup="menu"/g)).toHaveLength(8)
    expect(markup.match(/popover="auto"/g)).toHaveLength(8)
    expect(markup.match(/<button [^>]*popoverTarget=/gi)).toHaveLength(8)
  })
})
