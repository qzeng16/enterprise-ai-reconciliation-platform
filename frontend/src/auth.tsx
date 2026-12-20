import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { createClient, post, type Request } from './api'
import type { LoginResponse, User } from './types'

interface Session { token: string; user: User; expiresAt: number }
interface Auth { user: User | null; api: Request; message: string; login: (email: string, password: string) => Promise<void>; register: (email: string, password: string) => Promise<void>; logout: () => Promise<void>; clearSession: () => void }
const AuthContext = createContext<Auth | null>(null)
const anonymous = createClient()

export function AuthProvider({ children }: { children: ReactNode }) {
  // Deliberately keep access tokens in memory, not localStorage or sessionStorage.
  const [session, setSession] = useState<Session | null>(null)
  const [message, setMessage] = useState('')
  const expire = useCallback((token: string) => {
    setSession(current => current?.token === token ? null : current)
  }, [])
  const api = useMemo(() => session ? createClient(session.token, () => expire(session.token)) : anonymous, [session, expire])
  useEffect(() => {
    if (!session) return
    const timeout = window.setTimeout(() => expire(session.token), Math.max(0, session.expiresAt - Date.now()))
    return () => window.clearTimeout(timeout)
  }, [session, expire])
  const login = async (email: string, password: string) => {
    const result = await anonymous<LoginResponse>('/auth/login', post({ email, password }))
    setMessage('')
    setSession({ token: result.access_token, user: result.user, expiresAt: Date.now() + result.expires_in * 1000 })
  }
  const register = async (email: string, password: string) => {
    await anonymous('/auth/register', post({ email, password }))
  }
  const logout = async () => {
    const token = session?.token
    try { if (token) await api('/auth/logout', post()) }
    catch { setMessage('Signed out locally. Server-side revocation could not be confirmed.') }
    finally { if (token) expire(token) }
  }
  return <AuthContext.Provider value={{ user: session?.user ?? null, api, message, login, register, logout, clearSession: () => { if (session) expire(session.token) } }}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const auth = useContext(AuthContext)
  if (!auth) throw new Error('AuthProvider is required')
  return auth
}
