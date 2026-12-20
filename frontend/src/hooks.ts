import { useEffect, useState } from 'react'
import { ApiError, type Request } from './api'
import { useAuth } from './auth'

export function useQuery<T>(path: string, options: { poll?: number; optional?: boolean } = {}) {
  const { api } = useAuth()
  const { poll = 0, optional = false } = options
  const [version, setVersion] = useState(0)
  const [result, setResult] = useState<{ path: string; data: T | null; error: string; ready: boolean }>({ path: '', data: null, error: '', ready: false })
  useEffect(() => {
    let cancelled = false
    let timeout: ReturnType<typeof setTimeout> | undefined
    const controller = new AbortController()
    const load = async () => {
      try {
        const data = await api<T>(path, { signal: controller.signal })
        if (!cancelled) setResult({ path, data, error: '', ready: true })
      } catch (error) {
        if (cancelled) return
        if (optional && error instanceof ApiError && error.status === 404) {
          setResult({ path, data: null, error: '', ready: true })
        } else {
          setResult(current => ({ path, data: current.path === path ? current.data : null, error: message(error), ready: true }))
        }
      } finally {
        if (!cancelled && poll) timeout = setTimeout(load, poll)
      }
    }
    void load()
    return () => { cancelled = true; controller.abort(); if (timeout) clearTimeout(timeout) }
  }, [api, path, version, poll, optional])
  const current = result.path === path ? result : { data: null, error: '', ready: false }
  return { ...current, refresh: () => setVersion(v => v + 1) }
}
export function message(error: unknown) { return error instanceof Error ? error.message : 'Unexpected error.' }
export function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  async function run(operation: () => Promise<void>, done = '') {
    setBusy(true); setError(''); setSuccess('')
    try { await operation(); setSuccess(done) }
    catch (error) { setError(message(error)) }
    finally { setBusy(false) }
  }
  return { busy, error, success, run }
}
export async function optionalGet<T>(api: Request, path: string) {
  try { return await api<T>(path) }
  catch (error) { if (error instanceof ApiError && error.status === 404) return null; throw error }
}
