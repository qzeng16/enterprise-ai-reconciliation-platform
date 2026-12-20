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
  const fetcher = vi.fn(async (path: string, _init?: RequestInit) => {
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

it('requires an explicit document type for each uploaded file', async () => {
  mock('ADMIN')
  render(<App/>); signIn()
  await screen.findByRole('heading',{name:'Workspace overview'})
  fireEvent.click(screen.getByRole('link',{name:'Documents'}))
  await screen.findByRole('heading',{name:'Documents'})
  const type = screen.getByLabelText('Document type') as HTMLSelectElement
  const upload = screen.getByRole('button',{name:'Upload'}) as HTMLButtonElement
  expect(type.value).toBe('')
  fireEvent.change(screen.getByLabelText('File'),{target:{files:[new File(['a,b\n1,2'],'test.csv')]}})
  expect(upload.disabled).toBe(true)
  fireEvent.change(type,{target:{value:'INVOICE'}})
  expect(upload.disabled).toBe(false)
  fireEvent.submit(upload.closest('form')!)
  await screen.findByText('Document uploaded.')
  expect(type.value).toBe('')
  expect(upload.disabled).toBe(true)
})

const uploadedDocument = {
  id: 410, filename: 'wrong-type.csv', document_type: 'PURCHASE_ORDER',
  content_type: 'text/csv', file_size: 200, checksum: 'a'.repeat(64),
  status: 'PARSED', created_at: '2026-12-01T00:00:00Z', archived_at: null,
}

function mockDocumentDeletion(role: Role, status=204) {
  const fetcher = mock(role)
  const fallback = fetcher.getMockImplementation()!
  let deleted = false
  fetcher.mockImplementation(async (path, init) => {
    if (path === '/api/v1/documents/410' && init?.method === 'DELETE') {
      if (status === 204) {
        deleted = true
        return new Response(null, {status:204})
      }
      return json({detail:'This document is in an active processing job.'}, status)
    }
    if (path.startsWith('/api/v1/documents?')) return json(deleted ? [] : [uploadedDocument])
    return fallback(path, init)
  })
  return fetcher
}

async function openDocuments() {
  render(<App/>); signIn()
  await screen.findByRole('heading',{name:'Workspace overview'})
  fireEvent.click(screen.getByRole('link',{name:'Documents'}))
  await screen.findByRole('heading',{name:'Documents'})
  await screen.findByRole('link',{name:'wrong-type.csv'})
}

it('confirms deletion, refreshes the library and clears selected documents', async () => {
  const fetcher = mockDocumentDeletion('ADMIN')
  const confirm = vi.spyOn(window,'confirm').mockReturnValue(false)
  try {
    await openDocuments()
    fireEvent.click(screen.getByRole('checkbox',{name:'Select wrong-type.csv'}))
    fireEvent.click(screen.getByRole('button',{name:'Delete wrong-type.csv (#410)'}))
    expect(fetcher.mock.calls.some(([path,init]) => path.endsWith('/410') && init?.method === 'DELETE')).toBe(false)
    confirm.mockReturnValue(true)
    fireEvent.click(screen.getByRole('button',{name:'Delete wrong-type.csv (#410)'}))
    await screen.findByText('Document deleted from the library.')
    await screen.findByText('No documents found.')
    expect(screen.queryByRole('link',{name:'wrong-type.csv'})).toBeNull()
    expect(screen.getByText('0 selected')).toBeTruthy()
  } finally { confirm.mockRestore() }
})

it('displays a conflict and retains a document if deletion is rejected', async () => {
  mockDocumentDeletion('ANALYST',409)
  const confirm = vi.spyOn(window,'confirm').mockReturnValue(true)
  try {
    await openDocuments()
    fireEvent.click(screen.getByRole('button',{name:'Delete wrong-type.csv (#410)'}))
    await screen.findByText('This document is in an active processing job.')
    expect(screen.getByRole('link',{name:'wrong-type.csv'})).toBeTruthy()
  } finally { confirm.mockRestore() }
})

it('does not offer document deletion to viewers', async () => {
  mockDocumentDeletion('VIEWER')
  await openDocuments()
  expect(screen.queryByRole('button',{name:'Delete wrong-type.csv (#410)'})).toBeNull()
})
