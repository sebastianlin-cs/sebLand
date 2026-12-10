export const AGENT_NAME = /^[a-z][a-z0-9-]{0,31}$/

export function mentions(text: string): string[] {
  const matches = text.matchAll(/(?<![\p{L}\p{N}@])@([a-z][a-z0-9-]{0,31})(?![A-Za-z0-9-])/gu)
  return [...new Set(Array.from(matches, (match) => match[1]))]
}

export function mentionAt(text: string, caret: number) {
  const match = text.slice(0, caret).match(/(?<![\p{L}\p{N}@])@([a-z][a-z0-9-]{0,31}|)$/u)
  if (!match || match.index === undefined) return null
  const suffix = text.slice(caret).match(/^[a-z0-9-]*/)?.[0] ?? ''
  return { start: match.index, end: caret + suffix.length, query: match[1] }
}

export const isTaskMessage = (text: string) => /^\/task(?:\s|$)/.test(text)
