import type { JobRequest, Job, Role } from './types'

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); this.name = 'ApiError' }
}

function errorMessage(status: number, body: unknown): string {
  if (status === 401) return 'Invalid credentials or session expired.'
  if (status === 403) return 'You do not have permission for this action.'
  if (status === 502 || status === 503) return 'Service temporarily unavailable. Check API, worker and provider configuration.'
  if (status >= 500) return 'Server error. Please try again or contact your administrator.'
  if (body && typeof body === 'object' && 'detail' in body) {
    const detail = body.detail
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      const messages = detail.map((item: { loc?: unknown[]; msg?: string }) =>
        [item.loc?.filter(part => part !== 'body').join('.'), item.msg].filter(Boolean).join(': '))
      if (messages.length) return messages.join('; ')
    }
    if (detail && typeof detail === 'object' && 'message' in detail && typeof detail.message === 'string') {
      return detail.message
    }
  }
  return `Request failed (HTTP ${status}).`
}

export type Request = <T>(path: string, init?: RequestInit) => Promise<T>
export function createClient(token?: string, onUnauthorized?: () => void): Request {
  return async <T>(path: string, init: RequestInit = {}): Promise<T> => {
    const headers = new Headers(init.headers)
    headers.set('Accept', 'application/json')
    if (token) headers.set('Authorization', `Bearer ${token}`)
    if (typeof init.body === 'string') headers.set('Content-Type', 'application/json')
    let response: Response
    try {
      response = await fetch(`/api/v1${path}`, { ...init, headers, credentials: 'omit', cache: 'no-store' })
    } catch (error) {
      if (error instanceof Error && error.name === 'AbortError') throw error
      throw new ApiError(0, 'Cannot reach the API. Verify the backend is running.')
    }
    if (!response.ok) {
      const body: unknown = await response.json().catch(() => null)
      if (token && response.status === 401) onUnauthorized?.()
      throw new ApiError(response.status, errorMessage(response.status, body))
    }
    if (response.status === 204) return undefined as T
    try { return await response.json() as T }
    catch { throw new ApiError(response.status, 'Unexpected response from the API.') }
  }
}
export const post = (body?: unknown): RequestInit => ({ method: 'POST', ...(body === undefined ? {} : { body: JSON.stringify(body) }) })
export const patch = (body: unknown): RequestInit => ({ method: 'PATCH', body: JSON.stringify(body) })
export const PAGE_SIZE = 20
export const pageQuery = (offset: number, extra = '') => `?offset=${offset}&limit=${PAGE_SIZE}${extra}`
export const canWrite = (role: Role) => role === 'ADMIN' || role === 'ANALYST'
export const canReview = (role: Role) => role === 'ADMIN' || role === 'REVIEWER'
export const canReport = (role: Role) => role !== 'VIEWER'
export const submitJob = (api: Request, body: JobRequest) => api<Job>('/jobs', post(body))
export function uploadFile(api: Request, file: File, kind: string) {
  const data = new FormData()
  data.append('file', file)
  data.append('document_type', kind)
  return api('/documents', { method: 'POST', body: data })
}
export const jobLink = (job: Job): string | null => {
  if (!job.result || job.status !== 'SUCCEEDED') return null
  if (job.result.resource_type === 'reconciliation') return `/runs/${job.result.resource_id}`
  if (job.result.resource_type === 'extraction' && typeof job.payload.document_id === 'number') return `/documents/${job.payload.document_id}`
  if (job.result.resource_type === 'explanation' && typeof job.payload.anomaly_id === 'number') return `/anomalies/${job.payload.anomaly_id}`
  return null
}
