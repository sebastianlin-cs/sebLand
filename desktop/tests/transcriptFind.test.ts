import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { TranscriptFind } from '../src/TranscriptFind'
import { findText, moveHit, refreshHits } from '../src/lib/transcriptFind'

describe('会话内查找', () => {
  it('粘贴超长日志不会触发正则构造异常', () => {
    expect(findText([[{ data: 'hello' }]], 'a'.repeat(32768))).toEqual([])
  })

  it('入口提供查找快捷键且默认关闭', () => {
    const html = renderToStaticMarkup(createElement(TranscriptFind, { viewport: { current: null }, revision: [] }))
    expect(html).toContain('aria-keyshortcuts="Meta+F Control+F"')
    expect(html).toContain('aria-expanded="false"')
    expect(html).not.toContain('<input')
  })

  it('跨行内格式匹配中文，精确定位到首尾两个节点，不跨段落', () => {
    const title = { data: '调研多' }
    const strong = { data: '会话' }
    const code = { data: '检索功能' }
    const next = { data: '验证' }
    const blocks = [[title, strong, code], [next]]
    expect(findText(blocks, '多会话检索')).toEqual([
      { startContainer: title, startOffset: 2, endContainer: code, endOffset: 2 },
    ])
    expect(findText(blocks, '会话')).toEqual([
      { startContainer: strong, startOffset: 0, endContainer: strong, endOffset: 2 },
    ])
    expect(findText(blocks, '功能验证')).toEqual([])
    expect(findText(blocks, '  ')).toEqual([])
  })

  it('按字面量搜索代码和路径，大小写折叠和 emoji 不改变原始偏移', () => {
    const syntax = '.*[a-z]+(b)?^$|{1}\\'
    const blocks = [[{ data: 'İ🔎CodexCODEX ' + syntax }]]
    expect(findText(blocks, 'codex').map(({ startOffset, endOffset }) => [startOffset, endOffset]))
      .toEqual([[3, 8], [8, 13]])
    expect(findText(blocks, syntax)).toHaveLength(1)
    expect(findText(blocks, '[b]')).toHaveLength(0)
  })

  it('流式回复前后新增匹配时保留同一位置，节点被替换时退回原序号', () => {
    const before = { data: '草' }
    const active = { data: '草稿草稿' }
    const after = { data: '报告' }
    const search = () => findText([[before], [active], [after]], '草稿')
    const current = { hits: search(), index: 1 }
    after.data += '已生成'
    expect(refreshHits(current, search())).toBe(current)
    before.data += '稿'
    after.data += '草稿'
    const updated = refreshHits(current, search())
    expect(updated.hits).toHaveLength(4)
    expect(updated.index).toBe(2)
    expect(updated.hits[updated.index].startContainer).toBe(active)
    expect(updated.hits[updated.index].startOffset).toBe(2)
    const replaced = refreshHits(updated, findText([[{ data: '草稿草稿草稿草稿' }]], '草稿'))
    expect(replaced.index).toBe(2)
    const shortened = refreshHits(replaced, findText([[{ data: '草稿草稿' }]], '草稿'))
    expect(shortened.index).toBe(1)
    expect(refreshHits(shortened, [])).toEqual({ hits: [], index: 0 })
  })

  it('前后循环定位，零或一个结果不会越界', () => {
    expect(moveHit(0, 3, -1)).toBe(2)
    expect(moveHit(2, 3, 1)).toBe(0)
    expect(moveHit(1, 3, 1)).toBe(2)
    expect(moveHit(0, 1, -1)).toBe(0)
    expect(moveHit(0, 0, 1)).toBe(0)
  })
})
