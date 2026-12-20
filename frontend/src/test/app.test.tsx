/// <reference types="vitest/jsdom" />
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import App from '../App'
import type { Role } from '../types'

const json = (body: unknown, status=200) => new Response(JSON.stringify(body),{status,headers:{'Content-Type':'application/json'}})
beforeEach(() => {
  vi.stubGlobal('localStorage', jsdom.window.localStorage)
  vi.stubGlobal('sessionStorage', jsdom.window.sessionStorage)
  localStorage.clear()
  sessionStorage.clear()
  window.location.hash = '/'
})
afterEach(() => {cleanup(); vi.unstubAllGlobals()})
function mock(role: Role, loginStatus=200) {
  const user = {id:1,email:'demo@example.com',role,is_active:true,created_at:'2026-12-01T00:00:00Z'}
  const fetcher = vi.fn(async (path: string) => {
    if (path === '/api/v1/auth/login') return loginStatus===200 ? json({user,access_token:'mock-token',token_type:'bearer',expires_in:1800}) : json({detail:'Invalid credentials'},401)
    if (path === '/api/v1/auth/logout') return new Response(null,{status:204})
    if (path === '/api/v1/auth/register') return json({message:'Pending'},202)
    if (path.startsWith('/api/v1/')) return json([])
    throw new Error('Unexpected URL')
  })
  vi.stubGlobal('fetch',fetcher)
  return fetcher
}
function signIn() {
  fireEvent.change(screen.getByLabelText('Email'),{target:{value:'demo@example.com'}})
  fireEvent.change(screen.getByLabelText('Password'),{target:{value:'long-test-password'}})
  fireEvent.click(screen.getByRole('button',{name:'Sign in'}))
}
it('signs in, shows admin navigation and signs out without storing tokens',async () => {
  const fetcher = mock('ADMIN')
  render(<App/>); signIn()
  await screen.findByRole('heading',{name:'Workspace overview'})
  expect(screen.getByRole('link',{name:'Users'})).toBeTruthy()
  expect(localStorage.getItem('access_token')).toBeNull()
  expect(sessionStorage.getItem('access_token')).toBeNull()
  fireEvent.click(screen.getByRole('button',{name:'Sign out'}))
  await screen.findByRole('heading',{name:'Welcome back'})
  expect(fetcher.mock.calls.some(([path]) => path==='/api/v1/auth/logout')).toBe(true)
})
it('does not show viewer write actions or admin navigation',async () => {
  mock('VIEWER')
  render(<App/>); signIn()
  await screen.findByRole('heading',{name:'Workspace overview'})
  expect(screen.queryByRole('link',{name:'Users'})).toBeNull()
  fireEvent.click(screen.getByRole('link',{name:'Documents'}))
  await screen.findByRole('heading',{name:'Documents'})
  expect(screen.queryByRole('heading',{name:'Upload document'})).toBeNull()
  expect(screen.queryByRole('button',{name:'Start reconciliation'})).toBeNull()
})
it('keeps failed login on the login screen', async () => {
  mock('ADMIN',401)
  render(<App/>); signIn()
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('Invalid credentials'))
  expect(screen.queryByRole('heading',{name:'Workspace overview'})).toBeNull()
})
it('registration requires approval and does not open the dashboard',async () => {
  mock('VIEWER')
  render(<App/>)
  fireEvent.click(screen.getByRole('button',{name:'Request a new account'}))
  fireEvent.change(screen.getByLabelText('Email'),{target:{value:'demo@example.com'}})
  fireEvent.change(screen.getByLabelText('Password'),{target:{value:'long-test-password'}})
  fireEvent.click(screen.getByRole('button',{name:'Request access'}))
  await waitFor(() => expect(screen.getByRole('status').textContent).toContain('administrator must approve'))
  expect(screen.queryByRole('heading',{name:'Workspace overview'})).toBeNull()
})
