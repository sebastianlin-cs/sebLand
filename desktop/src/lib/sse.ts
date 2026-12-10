export interface Frame { id?: string; event: string; data: string }

export class SseParser {
  private buffer = ''
  private frame: Frame = { event: 'message', data: '' }
  private dataLines: string[] = []

  feed(chunk: string): Frame[] {
    this.buffer += chunk
    const frames: Frame[] = []
    const newline = /\r\n|\r(?!$)|\n/g
    let offset = 0
    for (const match of this.buffer.matchAll(newline)) {
      const line = this.buffer.slice(offset, match.index)
      offset = match.index + match[0].length
      if (!line) {
        if (this.dataLines.length) frames.push({ ...this.frame, data: this.dataLines.join('\n') })
        this.frame = { event: 'message', data: '' }
        this.dataLines = []
        continue
      }
      if (line.startsWith(':')) continue
      const colon = line.indexOf(':')
      const field = colon < 0 ? line : line.slice(0, colon)
      const value = colon < 0 ? '' : line.slice(colon + 1).replace(/^ /, '')
      if (field === 'id' && !value.includes('\0')) this.frame.id = value
      if (field === 'event') this.frame.event = value
      if (field === 'data') this.dataLines.push(value)
    }
    this.buffer = this.buffer.slice(offset)
    return frames
  }
}

function delay(ms: number, signal: AbortSignal) {
  if (signal.aborted) return Promise.resolve()
  return new Promise<void>((resolve) => {
    const timer = setTimeout(finish, ms)
    signal.addEventListener('abort', finish, { once: true })
    function finish() {
      clearTimeout(timer)
      signal.removeEventListener('abort', finish)
      resolve()
    }
  })
}

export async function followStream(options: {
  open(cursor: string | undefined, signal: AbortSignal): Promise<Response>
  signal: AbortSignal
  cursor?: string
  frame(frame: Frame): void
  connected?(): void
  disconnected(error?: unknown): void
}) {
  const { signal } = options
  let cursor = options.cursor
  let failures = 0
  while (!signal.aborted) {
    try {
      const response = await options.open(cursor, signal)
      if (!response.body) throw new Error('实时连接没有响应体。')
      const reader = response.body.getReader()
      const cancel = () => { void reader.cancel().catch(() => {}) }
      signal.addEventListener('abort', cancel, { once: true })
      const parser = new SseParser()
      const decoder = new TextDecoder()
      const opened = Date.now()
      try {
        if (signal.aborted) return
        options.connected?.()
        for (;;) {
          const { value, done } = await reader.read()
          if (done || signal.aborted) break
          for (const frame of parser.feed(decoder.decode(value, { stream: true }))) {
            if (cursor !== undefined && frame.id && BigInt(frame.id) <= BigInt(cursor)) continue
            options.frame(frame)
            if (cursor !== undefined && frame.id) cursor = frame.id
            failures = 0
          }
          if (Date.now() - opened >= 10_000) failures = 0
        }
        if (!signal.aborted) options.disconnected()
      } finally {
        signal.removeEventListener('abort', cancel)
        await reader.cancel().catch(() => {})
      }
    } catch (error) {
      if (!signal.aborted) options.disconnected(error)
    }
    if (!signal.aborted) {
      await delay([1000, 2000][failures] ?? 5000, signal)
      failures += 1
    }
  }
}
