// Only rendered content is searchable. Leave buttons, form values and empty-state hints out.
const content = [
  '.user-message p', '.markdown', '.request-text', '.request-result p', '.request-target .path',
  '.event-item summary code', '.event-item pre', '.event-list .file-list code', '.run-commits code',
  '.run-commits li span', '.notice', '.error', '.task-card h3', '.task-card .mono',
  '.task-card > p.warning', '.task-card .form label',
].join(',')

export function textBlocks(viewport: HTMLElement) {
  const blocks: Text[][] = []
  let block: Text[] = []
  function split() {
    if (block.length) blocks.push(block)
    block = []
  }
  function walk(node: Node) {
    if (node instanceof Text) {
      if (node.length) block.push(node)
      return
    }
    if (!(node instanceof Element) || node.matches('input, textarea, datalist, button, [hidden]')) return
    // Join words separated by Markdown emphasis or an inline code span, never separate paragraphs.
    const inline = node.matches('strong, em, del, code, a, span, sup, sub')
    if (!inline) split()
    node.childNodes.forEach(walk)
    if (!inline) split()
  }
  for (const root of viewport.querySelectorAll(content)) {
    walk(root)
    split()
  }
  return blocks
}

type Hit<T> = { startContainer: T; startOffset: number; endContainer: T; endOffset: number }

// Keep the original UTF-16 offsets. Lowercasing the string can change its length (e.g. İ).
export const maxFindLength = 4096

export function findText<T extends Pick<Text, 'data'>>(blocks: T[][], query: string) {
  const hits: Hit<T>[] = []
  if (query.length > maxFindLength || !query.trim()) return hits
  const literal = new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'giu')
  for (const nodes of blocks) {
    const text = nodes.map((node) => node.data).join('')
    let index = 0
    let base = 0
    for (const match of text.matchAll(literal)) {
      const end = match.index + match[0].length
      while (base + nodes[index].data.length <= match.index) base += nodes[index++].data.length
      const startContainer = nodes[index]
      const startOffset = match.index - base
      while (base + nodes[index].data.length < end) base += nodes[index++].data.length
      hits.push({ startContainer, startOffset, endContainer: nodes[index], endOffset: end - base })
    }
  }
  return hits
}

export function refreshHits<T>(previous: { hits: Hit<T>[]; index: number }, hits: Hit<T>[]) {
  // Most streaming chunks do not affect the result. Reuse the highlight ranges in that case.
  if (hits.length === previous.hits.length && hits.every((hit, i) => {
    const old = previous.hits[i]
    return hit.startContainer === old.startContainer && hit.startOffset === old.startOffset &&
      hit.endContainer === old.endContainer && hit.endOffset === old.endOffset
  })) return previous
  const active = previous.hits[previous.index]
  if (!active) return { hits, index: 0 }
  const kept = hits.findIndex((hit) =>
    hit.startContainer === active.startContainer && hit.startOffset === active.startOffset)
  const index = kept >= 0 ? kept : Math.max(0, Math.min(previous.index, hits.length - 1))
  return { hits, index }
}

export function moveHit(index: number, count: number, delta: 1 | -1) {
  return count ? (index + count + delta) % count : 0
}
