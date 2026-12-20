import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, canReview, canWrite, canReport, createClient, jobLink, post, submitJob, uploadFile } from '../api'
import type { Job } from '../types'

afterEach(() => vi.unstubAllGlobals())
const response = (body: unknown, status = 200) => new Response(JSON.stringify(body), {status, headers: {'Content-Type':'application/json'}})
describe('API boundary', () => {
  it('sends JSON, Bearer token and no cookies', async () => {
    const fetcher = vi.fn().mockResolvedValue(response({id: 'job-1'}, 202))
    vi.stubGlobal('fetch', fetcher)
    await submitJob(createClient('test-token'), {kind:'RECONCILE',document_ids:[2,5]})
    const [url, init] = fetcher.mock.calls[0]
    expect(url).toBe('/api/v1/jobs')
    expect(init.method).toBe('POST')
    expect(init.credentials).toBe('omit')
    expect(init.headers.get('Authorization')).toBe('Bearer test-token')
    expect(init.headers.get('Content-Type')).toBe('application/json')
    expect(JSON.parse(init.body)).toEqual({kind:'RECONCILE',document_ids:[2,5]})
  })
  it('lets the browser set the multipart boundary', async () => {
    const fetcher = vi.fn().mockResolvedValue(response({id: 1},201))
    vi.stubGlobal('fetch', fetcher)
    await uploadFile(createClient('t'), new File(['a,b\n1,2'],'test.csv'), 'INVOICE')
    const init = fetcher.mock.calls[0][1]
    expect(init.body).toBeInstanceOf(FormData)
    expect(init.body.get('document_type')).toBe('INVOICE')
    expect(init.headers.has('Content-Type')).toBe(false)
  })
  it('revokes local sessions on authenticated 401 but not login failures', async () => {
    vi.stubGlobal('fetch',vi.fn().mockResolvedValue(response({detail:'Unauthorized'},401)))
    const onUnauthorized = vi.fn()
    await expect(createClient('t',onUnauthorized)('/documents')).rejects.toBeInstanceOf(ApiError)
    expect(onUnauthorized).toHaveBeenCalledOnce()
    await expect(createClient(undefined,onUnauthorized)('/auth/login',post({}))).rejects.toThrow('Invalid credentials')
    expect(onUnauthorized).toHaveBeenCalledOnce()
  })
  it('reports a forbidden operation without clearing the session', async () => {
    vi.stubGlobal('fetch',vi.fn().mockResolvedValue(response({detail:'Forbidden'},403)))
    const onUnauthorized = vi.fn()
    await expect(createClient('t',onUnauthorized)('/users')).rejects.toThrow('You do not have permission')
    expect(onUnauthorized).not.toHaveBeenCalled()
  })
  it('does not echo a server-side error body on 500', async () => {
    vi.stubGlobal('fetch',vi.fn().mockResolvedValue(response({detail:'secret'},500)))
    await expect(createClient()('/documents')).rejects.toThrow('Server error')
  })
  it('formats validation locations without including raw input', async () => {
    vi.stubGlobal('fetch',vi.fn().mockResolvedValue(response({detail:[{loc:['body','password'],msg:'Too short', input:'do-not-show'}]},422)))
    await expect(createClient()('/auth/register',post({}))).rejects.toThrow('password: Too short')
  })
  it('surfaces connection failure', async () => {
    vi.stubGlobal('fetch',vi.fn().mockRejectedValue(new TypeError('fetch failed')))
    await expect(createClient()('/documents')).rejects.toThrow('Cannot reach the API')
  })
  it('accepts 204 without attempting JSON parsing', async () => {
    vi.stubGlobal('fetch',vi.fn().mockResolvedValue(new Response(null,{status:204})))
    await expect(createClient('t')('/auth/logout',post())).resolves.toBeUndefined()
  })
})
describe('workspace permissions and job navigation', () => {
  it.each([
    ['ADMIN',true,true,true],['ANALYST',true,false,true],
    ['REVIEWER',false,true,true],['VIEWER',false,false,false],
  ] as const)('maps %s capabilities', (role,write,review,report) => {
    expect([canWrite(role),canReview(role),canReport(role)]).toEqual([write,review,report])
  })
  it('links successful reconciliation results and not pending jobs', () => {
    const job = {status:'SUCCEEDED',result:{resource_type:'reconciliation',resource_id:42}} as Job
    expect(jobLink(job)).toBe('/runs/42')
    expect(jobLink({...job,status:'PENDING'})).toBeNull()
  })
  it('uses the input document ID for an extraction result', () => {
    const job = {status:'SUCCEEDED',payload:{document_id:7},result:{resource_type:'extraction',resource_id:94}} as unknown as Job
    expect(jobLink(job)).toBe('/documents/7')
  })
})
