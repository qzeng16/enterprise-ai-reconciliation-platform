import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { canReport, canReview, canWrite, pageQuery, post, submitJob } from '../api'
import { useAuth } from '../auth'
import { useAction, useQuery } from '../hooks'
import { Back, Breakdown, date, Empty, Json, Notice, PageTitle, Pager, Panel, pretty, QueryState, RunMetrics, Status, Table, Usage } from '../components'
import type { Anomaly, Explanation, Invoice, Report, Review, Run, RunDetail, Source, SourceRecords, Summary } from '../types'

export function Runs() {
  const { user } = useAuth()
  const [offset, setOffset] = useState(0)
  const query = useQuery<Run[]>(`/reconciliations${pageQuery(offset)}`)
  return <><PageTitle title="Reconciliations" description="Explore completed three-way matching snapshots." action={canWrite(user!.role) && <Link className="primary" to="/documents">New reconciliation</Link>}/>
    <Panel title="Completed runs"><QueryState {...query} retry={query.refresh}/>{query.data?.length ? <Table columns={['Run', 'Created', 'Invoices', 'Matched', 'Exceptions', 'Findings']}>{query.data.map(run => <tr key={run.id}><td><Link className="link" to={`/runs/${run.id}`}>Run #{run.id}</Link><div className="muted text-xs">{run.engine_version}</div></td><td>{date(run.created_at)}</td><td>{run.invoice_count}</td><td>{run.matched_count}</td><td>{run.exception_count}</td><td>{run.anomaly_count}</td></tr>)}</Table> : query.data && <Empty>No completed runs. Submit a matching job from Documents.</Empty>}{query.data && <Pager offset={offset} count={query.data.length} change={setOffset}/>}</Panel></>
}
function InvoiceResults({ runId }: { runId: number }) {
  const [offset, setOffset] = useState(0)
  const [filter, setFilter] = useState('')
  const query = useQuery<Invoice[]>(`/reconciliations/${runId}/results${pageQuery(offset, filter ? `&matched=${filter}` : '')}`)
  return <Panel title="Invoice results" action={<label className="inline-filter">Match status<select value={filter} onChange={e => {setFilter(e.target.value); setOffset(0)}}><option value="">All</option><option value="true">Matched</option><option value="false">Exceptions</option></select></label>}>
    <QueryState {...query} retry={query.refresh}/>{query.data?.length ? <Table columns={['Invoice', 'Supplier', 'Purchase order', 'Status', 'Findings']}>{query.data.map(row => <tr key={row.id}><td>{row.invoice_number}<div className="muted text-xs">Source #{row.source_document_id}</div></td><td>{row.supplier_code}</td><td>{row.po_number}</td><td><Status value={row.matched ? 'MATCHED' : 'EXCEPTION'}/></td><td>{row.anomaly_count}</td></tr>)}</Table> : query.data && <Empty>No matching records.</Empty>}{query.data && <Pager offset={offset} count={query.data.length} change={setOffset}/>}
  </Panel>
}
function EvidenceRecords({ runId, source }: { runId: number; source: Source }) {
  const [offset, setOffset] = useState(0)
  const query = useQuery<SourceRecords>(`/reconciliations/${runId}/sources/${source.document_id}/records${pageQuery(offset)}`)
  return <div className="mt-4"><h3>{source.filename} · {source.row_count} normalized records</h3><QueryState {...query} retry={query.refresh}/>
    {query.data && <><Json value={query.data.records}/><Pager offset={offset} count={query.data.records.length} change={setOffset}/></>}
  </div>
}
function Sources({ run }: { run: RunDetail }) {
  const [selected, setSelected] = useState<Source | null>(null)
  return <Panel title="Source snapshots">
    <Table columns={['Document', 'Type', 'Rows', 'Evidence']}>{run.sources.map(source => <tr key={source.document_id}><td><Link className="link" to={`/documents/${source.document_id}`}>{source.filename}</Link><div className="muted text-xs">#{source.document_id}</div></td><td>{pretty(source.document_type)}</td><td>{source.row_count}</td><td><button className="link-button" onClick={() => setSelected(selected?.document_id === source.document_id ? null : source)}>View normalized records</button></td></tr>)}</Table>{selected && <EvidenceRecords key={selected.document_id} source={selected} runId={run.id}/>}
  </Panel>
}
function ExplanationContent({ explanation }: { explanation: Explanation }) {
  return <><Usage usage={explanation.usage}/>{explanation.suggestions.map((suggestion, index) => <div className="suggestion" key={index}><h3>{suggestion.hypothesis}</h3><p>{suggestion.recommended_action}</p><p className="muted text-xs mt-2">Evidence IDs: {suggestion.evidence_ids.join(', ')}</p></div>)}<details className="mt-3"><summary>View cited evidence</summary><Json value={explanation.evidence}/></details></>
}
function ExplanationPanel({ anomalyId, onExplanation }: { anomalyId: number; onExplanation?: (id: number | null) => void }) {
  const { api, user } = useAuth()
  const navigate = useNavigate()
  const explanation = useQuery<Explanation>(`/anomalies/${anomalyId}/explanation`, { optional: true, poll: 6000 })
  const action = useAction()
  return <Panel title="AI hypotheses" action={<button className="secondary small" onClick={explanation.refresh}>Refresh</button>}>
    <p className="muted text-sm mb-3">Suggestions are hypotheses, not financial decisions. Verify the evidence before accepting a recommendation.</p>
    <Notice error={action.error}/><QueryState {...explanation} retry={explanation.refresh}/>
    {explanation.data ? <><ExplanationContent explanation={explanation.data}/>{onExplanation && <button className="secondary small mt-3" onClick={() => onExplanation(explanation.data!.id)}>Attach explanation to review</button>}</> : explanation.ready && !explanation.error && <><Empty>No explanation has been generated.</Empty>{canWrite(user!.role) && <button className="primary mt-3" disabled={action.busy} onClick={() => void action.run(async () => {
      if (!window.confirm('Request an AI explanation? A configured external provider may incur usage charges.')) return
      const job = await submitJob(api, {kind: 'EXPLAIN', anomaly_id: anomalyId}); navigate(`/jobs?focus=${job.id}`)
    })}>Request explanation</button>}</>}
  </Panel>
}
export function ExplanationPage() {
  const { id } = useParams()
  return <><Back to="/runs">Reconciliations</Back><PageTitle title={`AI explanation for finding #${id}`}/><ExplanationPanel anomalyId={Number(id)}/></>
}
function AnomalyDetail({ anomaly, onReview, runId }: { anomaly: Anomaly; onReview: () => void; runId: number }) {
  const { user, api } = useAuth()
  const review = useQuery<Review>(`/anomalies/${anomaly.id}/review`, { optional: true })
  const action = useAction()
  const [note, setNote] = useState('')
  const [decision, setDecision] = useState<'ACCEPT' | 'REJECT'>('ACCEPT')
  const [explanationId, setExplanationId] = useState<number | null>(null)
  const [confirmed, setConfirmed] = useState(false)
  const [sourceId, setSourceId] = useState<number | null>(null)
  function submit(event: FormEvent) {
    event.preventDefault()
    void action.run(async () => {
      await api(`/anomalies/${anomaly.id}/review`, post({decision, note, explanation_id: explanationId}))
      review.refresh(); onReview()
    }, 'Final review recorded.')
  }
  return <div className="anomaly-detail">
    <Panel title={`Finding #${anomaly.id} · ${pretty(anomaly.code)}`}>
      <p className="mb-4">{anomaly.message}</p><div className="detail-grid"><div><span>Field</span><strong>{anomaly.field || '—'}</strong></div><div><span>Expected</span><strong>{anomaly.expected ?? '—'}</strong></div><div><span>Actual</span><strong>{anomaly.actual ?? '—'}</strong></div><div><span>Difference</span><strong>{anomaly.difference ?? '—'}</strong></div></div>
      <h3 className="mt-4">Source references ({anomaly.evidence_count})</h3>
      <div className="flex flex-wrap gap-2 my-2">{anomaly.evidence.map((evidence, index) => <button key={index} className="secondary small" onClick={() => setSourceId(evidence.document_id)}>Doc #{evidence.document_id} · row {evidence.record_number}</button>)}</div>
      {anomaly.evidence_count > anomaly.evidence.length && <p className="muted text-xs">Evidence references are truncated.</p>}
      {sourceId !== null && <EvidenceBrowser key={sourceId} runId={runId} sourceId={sourceId} evidence={anomaly.evidence.filter(item => item.document_id === sourceId).map(item => item.record_number)}/>}
    </Panel>
    <ExplanationPanel anomalyId={anomaly.id} onExplanation={canReview(user!.role) && !review.data ? setExplanationId : undefined}/>
    <Panel title="Human review">
      <Notice error={action.error} success={action.success}/><QueryState {...review} retry={review.refresh}/>
      {review.data ? <><Status value={review.data.decision}/><p className="my-3 whitespace-pre-wrap">{review.data.note}</p><p className="muted text-sm">Reviewer #{review.data.reviewer_id} · {date(review.data.created_at)}{review.data.explanation_id ? ` · Explanation #${review.data.explanation_id}` : ''}</p></> : review.ready && !review.error && (canReview(user!.role) ? <form className="form-stack" onSubmit={submit}>
        <label>Decision<select value={decision} onChange={e => setDecision(e.target.value as 'ACCEPT' | 'REJECT')}><option value="ACCEPT">Accept finding / recommendation</option><option value="REJECT">Reject finding / recommendation</option></select></label>
        <label>Review note<textarea required maxLength={1000} value={note} onChange={e => setNote(e.target.value)} rows={3}/></label>
        {explanationId && <p>Attached explanation #{explanationId} <button type="button" className="link-button" onClick={() => setExplanationId(null)}>Remove</button></p>}
        <label className="check-label"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)}/>I understand this is a final review, not a payment approval. The original matching result will not change.</label>
        <button className="primary self-start" disabled={action.busy || !confirmed || !note.trim()}>Save final decision</button>
      </form> : <Empty>Awaiting review by an authorized reviewer.</Empty>)}
    </Panel>
  </div>
}
function EvidenceBrowser({ runId, sourceId, evidence }: { runId: number; sourceId: number; evidence: number[] }) {
  const [offset, setOffset] = useState(0)
  const query = useQuery<SourceRecords>(`/reconciliations/${runId}/sources/${sourceId}/records${pageQuery(offset)}`)
  return <div className="mt-4"><h3>Stored source #{sourceId}</h3><p className="muted text-xs">Referenced record numbers: {evidence.join(', ')}. Page through the original normalized snapshot.</p><QueryState {...query} retry={query.refresh}/>{query.data && <><Json value={query.data.records.map(row => ({...row, referenced: evidence.includes(row.record_number)}))}/><Pager offset={offset} count={query.data.records.length} change={setOffset}/></>}</div>
}
function Findings({ runId, refreshSummary }: { runId: number; refreshSummary: () => void }) {
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState<Anomaly | null>(null)
  const query = useQuery<Anomaly[]>(`/reconciliations/${runId}/anomalies${pageQuery(offset)}`)
  return <>
    <Panel title="Detected findings"><QueryState {...query} retry={query.refresh}/>{query.data?.length ? <Table columns={['Finding', 'Message', 'Expected', 'Actual', 'Action']}>{query.data.map(row => <tr key={row.id}><td><strong>{pretty(row.code)}</strong><div className="muted text-xs">#{row.id}</div></td><td>{row.message}</td><td>{row.expected ?? '—'}</td><td>{row.actual ?? '—'}</td><td><button className="secondary small" onClick={() => setSelected(row)}>Review finding</button></td></tr>)}</Table> : query.data && <Empty>No findings in this run.</Empty>}{query.data && <Pager offset={offset} count={query.data.length} change={setOffset}/>}</Panel>
    {selected && <AnomalyDetail key={selected.id} anomaly={selected} onReview={refreshSummary} runId={runId}/>}
  </>
}
function Reports({ runId }: { runId: number }) {
  const { api, user } = useAuth()
  const [offset, setOffset] = useState(0)
  const query = useQuery<Report[]>(`/reconciliations/${runId}/reports${pageQuery(offset)}`)
  const action = useAction()
  return <Panel title="Saved reports" action={canReport(user!.role) && <button className="primary small" disabled={action.busy} onClick={() => void action.run(async () => { await api(`/reconciliations/${runId}/reports`, post()); setOffset(0); query.refresh() }, 'Report snapshot saved.')}>Generate report</button>}>
    <Notice error={action.error} success={action.success}/><QueryState {...query} retry={query.refresh}/>{query.data?.length ? <Table columns={['Report', 'Generated', 'Summary']}>{query.data.map(report => <tr key={report.id}><td><Link className="link" to={`/reports/${report.id}`}>Report #{report.id}</Link></td><td>{date(report.created_at)}</td><td>{report.snapshot.summary}</td></tr>)}</Table> : query.data && <Empty>No saved reports. Reports capture the totals and review state at generation time.</Empty>}{query.data && <Pager offset={offset} count={query.data.length} change={setOffset}/>}
  </Panel>
}
export function RunPage() {
  const { id } = useParams()
  const runId = Number(id)
  const query = useQuery<RunDetail>(`/reconciliations/${runId}`)
  const summary = useQuery<Summary>(`/reconciliations/${runId}/review-summary`, { poll: 15000 })
  const [tab, setTab] = useState('findings')
  const run = query.data
  return <><Back to="/runs">Reconciliations</Back><PageTitle title={`Run #${id}`} description={run && `Completed on ${date(run.created_at)} · engine ${run.engine_version}` || undefined} action={run && <Status value={run.status}/>}/><QueryState {...query} retry={query.refresh}/>{run && <>
    <RunMetrics run={run}/><Panel title="Review overview"><QueryState {...summary} retry={summary.refresh}/>{summary.data && <Breakdown summary={summary.data}/>}</Panel>
    <div className="tabs" role="tablist" aria-label="Run sections">{['findings','invoices','sources','reports'].map(item => <button role="tab" aria-selected={tab === item} key={item} onClick={() => setTab(item)}>{pretty(item)}</button>)}</div>
    {tab === 'findings' && <Findings key={runId} runId={runId} refreshSummary={summary.refresh}/>}
    {tab === 'invoices' && <InvoiceResults key={runId} runId={runId}/>}
    {tab === 'sources' && <Sources key={runId} run={run}/>}
    {tab === 'reports' && <Reports key={runId} runId={runId}/>}
  </>}</>
}
export function ReportPage() {
  const { id } = useParams()
  const query = useQuery<Report>(`/reports/${id}`)
  const report = query.data
  return <><Back to={report ? `/runs/${report.run_id}` : '/runs'}>Reconciliations</Back><PageTitle title={`Report #${id}`} description={report && `Run #${report.run_id} · ${date(report.created_at)} · generated by user #${report.generated_by}` || undefined}/>
    <QueryState {...query} retry={query.refresh}/>{report && <><Panel title="Report summary"><p className="text-lg font-medium">{report.snapshot.summary}</p><p className="muted text-sm mt-2">Immutable deterministic snapshot at the time of generation.</p></Panel><RunMetrics run={report.snapshot}/><Panel title="Findings and review"><Breakdown summary={report.snapshot}/></Panel></>}</>
}
