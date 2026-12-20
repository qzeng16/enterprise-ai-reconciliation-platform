import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { canWrite, jobLink, pageQuery, post } from '../api'
import { useAuth } from '../auth'
import { useAction, useQuery } from '../hooks'
import { date, Empty, Json, Notice, PageTitle, Pager, Panel, pretty, QueryState, Status, Table } from '../components'
import type { Job, JobStatus } from '../types'

const STATUSES: JobStatus[] = ['PENDING','RUNNING','RETRY_WAIT','SUCCEEDED','FAILED']
function JobAction({ job, refresh }: { job: Job; refresh: () => void }) {
  const { api, user } = useAuth()
  const action = useAction()
  const link = jobLink(job)
  return <div className="flex flex-col gap-2 items-start">
    {link && <Link className="link" to={link}>Open result →</Link>}
    {job.status === 'FAILED' && canWrite(user!.role) && <button className="secondary small" disabled={action.busy} onClick={() => void action.run(async () => { await api(`/jobs/${job.id}/retry`, post()); refresh() }, 'Retry queued.')}>Retry job</button>}
    <Notice error={action.error} success={action.success}/>
  </div>
}
function FocusJob({ id }: { id: string }) {
  const query = useQuery<Job>(`/jobs/${id}`, { poll: 3000 })
  const job = query.data
  return <Panel title="Selected job"><QueryState {...query} retry={query.refresh}/>{job && <><div className="detail-grid"><div><span>Operation</span><strong>{pretty(job.kind)}</strong></div><div><span>Status</span><Status value={job.status}/></div><div><span>Attempts</span><strong>{job.attempt_count} / {job.max_attempts}</strong></div><div><span>Updated</span><strong>{date(job.updated_at)}</strong></div></div>{job.error_message && <Notice error={`${job.error_code ?? 'Job error'}: ${job.error_message}`}/>}<details className="my-3"><summary>Job ID and input</summary><p className="text-xs break-all">{job.id}</p><Json value={job.payload}/></details><JobAction job={job} refresh={query.refresh}/></>}</Panel>
}
export function Jobs() {
  const [params, setParams] = useSearchParams()
  const focus = params.get('focus')
  const [status, setStatus] = useState('')
  const [offset, setOffset] = useState(0)
  const query = useQuery<Job[]>(`/jobs${pageQuery(offset, status ? `&status=${status}` : '')}`, { poll: 4000 })
  return <><PageTitle title="Processing jobs" description="Track durable background tasks, results and recoverable failures." action={<span className="live-indicator"><span className="dot"/>Auto-refreshing</span>}/>
    {focus && <FocusJob key={focus} id={focus}/>}
    <Panel title="Job history" action={<label className="inline-filter">Status<select value={status} onChange={event => {setStatus(event.target.value); setOffset(0)}}><option value="">All statuses</option>{STATUSES.map(value => <option key={value} value={value}>{pretty(value)}</option>)}</select></label>}>
      <QueryState {...query} retry={query.refresh}/>{query.data?.length ? <Table columns={['Operation', 'Status', 'Attempts', 'Updated', 'Action']}>{query.data.map(job => <tr key={job.id}><td><button className="link-button" onClick={() => setParams({focus: job.id})}>{pretty(job.kind)} · {job.id.slice(0,8)}</button></td><td><Status value={job.status}/>{job.error_message && <p className="text-xs muted mt-1">{job.error_message}</p>}</td><td>{job.attempt_count}/{job.max_attempts}</td><td>{date(job.updated_at)}</td><td><JobAction job={job} refresh={query.refresh}/></td></tr>)}</Table> : query.data && <Empty>No processing jobs found.</Empty>}{query.data && <Pager offset={offset} count={query.data.length} change={setOffset}/>}
    </Panel></>
}
