import { Link } from 'react-router-dom'
import { useAuth } from '../auth'
import { canWrite } from '../api'
import { useQuery } from '../hooks'
import { date, Empty, PageTitle, Panel, QueryState, RunMetrics, Status, Table, pretty } from '../components'
import type { Run, Summary, Job, BusinessDocument } from '../types'
import { Breakdown } from '../components'

function Latest({ run }: { run: Run }) {
  const summary = useQuery<Summary>(`/reconciliations/${run.id}/review-summary`, { poll: 15000 })
  return <>
    <div className="flex justify-between items-center gap-3 mb-3"><div className="section-label">Latest completed run #{run.id}</div><Link className="link" to={`/runs/${run.id}`}>View results →</Link></div>
    <RunMetrics run={run}/>
    <Panel title="Exception overview" action={<span className="muted text-sm">{date(run.created_at)}</span>}>
      <QueryState {...summary} retry={summary.refresh}/>{summary.data && <Breakdown summary={summary.data}/>}
    </Panel>
  </>
}
export function Dashboard() {
  const { user } = useAuth()
  const runs = useQuery<Run[]>('/reconciliations?limit=1', { poll: 15000 })
  const jobs = useQuery<Job[]>('/jobs?limit=5', { poll: 5000 })
  const docs = useQuery<BusinessDocument[]>('/documents?limit=5')
  return <>
    <PageTitle title="Workspace overview" description="Monitor reconciliation results and active processing." action={canWrite(user!.role) && <Link className="primary" to="/documents">Upload documents</Link>}/>
    <QueryState {...runs} retry={runs.refresh}/>
    {runs.data?.[0] ? <Latest run={runs.data[0]}/> : runs.data && <Panel title="Start your first reconciliation"><Empty>Upload purchase orders, goods receipts and invoices, then select the files to create a reconciliation job. <Link className="link" to="/documents">Go to documents →</Link></Empty></Panel>}
    <div className="dashboard-grid">
      <Panel title="Recent jobs" action={<Link className="link" to="/jobs">All jobs →</Link>}><QueryState {...jobs} retry={jobs.refresh}/>{jobs.data?.length ? <Table columns={['Type', 'Status', 'Updated']}>{jobs.data.map(job => <tr key={job.id}><td>{pretty(job.kind)}</td><td><Status value={job.status}/></td><td>{date(job.updated_at)}</td></tr>)}</Table> : jobs.data && <Empty>No processing jobs.</Empty>}</Panel>
      <Panel title="Recent documents" action={<Link className="link" to="/documents">All documents →</Link>}><QueryState {...docs} retry={docs.refresh}/>{docs.data?.length ? <Table columns={['File', 'Type']}>{docs.data.map(doc => <tr key={doc.id}><td><Link className="link" to={`/documents/${doc.id}`}>{doc.filename}</Link></td><td>{pretty(doc.document_type)}</td></tr>)}</Table> : docs.data && <Empty>No documents uploaded.</Empty>}</Panel>
    </div>
  </>
}
