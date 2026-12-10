import { createHash, randomBytes } from 'node:crypto'
import type { IncomingMessage, ServerResponse } from 'node:http'

export const timestamp = () => new Date().toISOString()
export const hex = (bytes: number) => randomBytes(bytes).toString('hex')
export const hash = (value: unknown) => createHash('sha256').update(JSON.stringify(value)).digest('hex')

const errorCodes: Record<number, string> = {
  400: 'bad_request', 401: 'unauthorized', 403: 'forbidden', 404: 'not_found',
  409: 'conflict', 422: 'invalid', 500: 'internal',
}

export class HttpError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export function fail(status: number, message: string): never {
  throw new HttpError(status, message)
}

export function json(response: ServerResponse, status: number, data?: unknown) {
  response.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' })
  response.end(status === 204 ? undefined : JSON.stringify(data))
}

export function sendError(response: ServerResponse, error: unknown) {
  if (response.headersSent) {
    response.destroy()
    return
  }
  if (error instanceof HttpError) {
    json(response, error.status, { error: { code: errorCodes[error.status], message: error.message } })
    return
  }
  console.error(error)
  json(response, 500, { error: { code: 'internal', message: '本地服务发生错误。' } })
}

export async function body(request: IncomingMessage): Promise<Record<string, unknown>> {
  const chunks: Buffer[] = []
  let length = 0
  for await (const chunk of request) {
    length += chunk.length
    if (length <= 1_048_576) chunks.push(chunk)
  }
  if (length > 1_048_576) fail(400, '请求体超过 1 MB。')
  if (!chunks.length) return {}
  try {
    const value: unknown = JSON.parse(Buffer.concat(chunks).toString('utf8'))
    if (value && typeof value === 'object' && !Array.isArray(value)) return value as Record<string, unknown>
  } catch {
    // The client receives the same error for malformed JSON and non-object bodies.
  }
  return fail(400, '请求体必须是 JSON 对象。')
}

export function valueOf<T>(map: Map<string, T>, id: string, entity: string): T {
  return map.get(id) ?? fail(404, `找不到${entity}：${id}`)
}

export function string(value: unknown, key: string, allowEmpty = false): string {
  if (value === undefined) fail(400, `缺少字段 ${key}。`)
  if (typeof value !== 'string' || (!allowEmpty && !value.trim())) fail(422, `字段 ${key} 不合法。`)
  return value
}

export function list(value: unknown, key: string) {
  if (!Array.isArray(value) || value.some((entry) => typeof entry !== 'string')) fail(422, `字段 ${key} 必须是字符串数组。`)
  return value as string[]
}

export function pace(key: string, fallback: number) {
  const interval = Number(process.env[key])
  return Number.isSafeInteger(interval) && interval > 0 && interval < 2 ** 31 ? interval : fallback
}
