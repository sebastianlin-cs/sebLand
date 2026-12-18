import type { OrchestratorConfig, ResolveRequestBody, ResolveRequestResult, Thread } from './contracts'
import type { WorkspacePrefs } from './preferences'

declare global {
  interface Window {
    sebland?: {
      token: string | null
      loadWorkspacePrefs(): Promise<WorkspacePrefs>
      saveWorkspacePrefs(value: WorkspacePrefs): Promise<void>
      chooseFolder(): Promise<string | null>
      openExternal(url: string): Promise<void>
      notify(title: string, body: string): void
    }
  }
}

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

export async function checked(response: Response): Promise<Response> {
  if (response.ok) return response
  const data = await response.json().catch(() => null)
  throw new ApiError(response.status, data?.error?.message ?? `请求失败（HTTP ${response.status}）`)
}

export function displayError(error: unknown): string {
  if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
    return `${error.message} 请重启 app。`
  }
  return error instanceof Error ? error.message : String(error)
}

export function authorized(path: string, options: RequestInit = {}) {
  const headers = new Headers(options.headers)
  if (window.sebland?.token) headers.set('Authorization', `Bearer ${window.sebland.token}`)
  return fetch(path, { ...options, headers, cache: 'no-store' }).then(checked)
}

export async function api<T>(path: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await authorized('/api' + path, {
    method,
    signal,
    ...(body === undefined ? {} : {
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  })
  return response.status === 204 ? undefined as T : response.json()
}

export function getOrchestrator(signal?: AbortSignal): Promise<OrchestratorConfig> {
  return api('/orchestrator', 'GET', undefined, signal)
}

export function resolveRequest(thread: string, id: string, body: ResolveRequestBody): Promise<ResolveRequestResult> {
  return api(`/threads/${thread}/orchestrator/requests/${id}`, 'POST', body)
}

export function stopOrchestrator(thread: string): Promise<Thread> {
  return api(`/threads/${thread}/orchestrator/stop`, 'POST')
}
