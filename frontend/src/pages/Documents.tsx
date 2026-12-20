import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { useAuth } from '../auth'
import { canReview, canWrite, PAGE_SIZE, pageQuery, post, submitJob, uploadFile } from '../api'
import { useAction, useQuery } from '../hooks'
import { Back, date, Empty, Json, Notice, PageTitle, Pager, Panel, pretty, QueryState, Status, Table, Usage } from '../components'
import type { BusinessDocument, DocumentType, Extraction, Preview, Validation } from '../types'

const TYPES: DocumentType[] = ['PURCHASE_ORDER', 'GOODS_RECEIPT', 'INVOICE']
export function Documents() {
  const { api, user } = useAuth()
  const navigate = useNavigate()
  const write = canWrite(user!.role)
  const [offset, setOffset] = useState(0)
  const [selected, setSelected] = useState<number[]>([])
  const [kind, setKind] = useState<DocumentType | ''>('')
  const [file, setFile] = useState<File | null>(null)
  const [inputKey, setInputKey] = useState(0)
  const docs = useQuery<BusinessDocument[]>(`/documents${pageQuery(offset)}`)
  const upload = useAction()
  const reconcile = useAction()
  const deletion = useAction()
  function remove(doc: BusinessDocument) {
    if (!window.confirm(`Delete "${doc.filename}" (#${doc.id}) from the document library? Historical evidence will be retained.`)) return
    void deletion.run(async () => {
      await api(`/documents/${doc.id}`, { method: 'DELETE' })
      setSelected(current => current.filter(id => id !== doc.id))
      if (docs.data?.length === 1 && offset > 0) setOffset(current => Math.max(0, current - PAGE_SIZE))
      docs.refresh()
    }, 'Document deleted from the library.')
  }
  function send(event: FormEvent) {
    event.preventDefault()
    if (!file || !kind) return
    void upload.run(async () => {
      if (file.size > 20 * 1024 * 1024) throw new Error('The file exceeds 20 MiB.')
      await uploadFile(api, file, kind)
      setFile(null); setKind(''); setInputKey(k => k + 1); setOffset(0); docs.refresh()
    }, 'Document uploaded.')
  }
  function toggle(id: number) {
    setSelected(current => current.includes(id) ? current.filter(item => item !== id) : current.length < 20 ? [...current, id] : current)
  }
  return <>
    <PageTitle title="Documents" description="Upload and validate CSV or digital-text PDF business files."/>
    {write && <Panel title="Upload document"><Notice error={upload.error} success={upload.success}/><form onSubmit={send} className="upload-form">
      <label>Document type<select required value={kind} onChange={e => setKind(e.target.value as DocumentType | '')}><option value="" disabled>Choose document type</option>{TYPES.map(type => <option value={type} key={type}>{pretty(type)}</option>)}</select></label>
      <label>File<input key={inputKey} type="file" accept=".csv,.pdf,text/csv,application/pdf" required onChange={e => setFile(e.target.files?.[0] ?? null)}/></label>
      <button className="primary" disabled={upload.busy || !file || !kind}>{upload.busy ? 'Uploading…' : 'Upload'}</button>
    </form><p className="muted text-xs mt-3">Maximum 20 MiB per document. PDFs need AI extraction and reviewer approval before matching.</p></Panel>}
    <Panel title="Document library" action={<button className="secondary small" onClick={docs.refresh}>Refresh</button>}>
      {write && <div className="selection-bar"><div><strong>{selected.length} selected</strong><p className="muted text-xs">Select up to 20 approved or CSV documents for a matching run.</p></div><div className="flex gap-2 flex-wrap"><button className="secondary small" onClick={() => setSelected([])} disabled={!selected.length}>Clear</button><button className="primary small" disabled={!selected.length || reconcile.busy || deletion.busy} onClick={() => void reconcile.run(async () => {
        const job = await submitJob(api, { kind: 'RECONCILE', document_ids: selected })
        navigate(`/jobs?focus=${job.id}`)
      })}>Start reconciliation</button></div></div>}
      <Notice error={reconcile.error}/><Notice error={deletion.error} success={deletion.success}/><QueryState {...docs} retry={docs.refresh}/>
      {docs.data?.length ? <Table columns={[...(write ? ['Select'] : []), 'File name', 'Type', 'Status', 'Uploaded', ...(write ? ['Action'] : [])]}>
        {docs.data.map(doc => <tr key={doc.id}>
          {write && <td><input aria-label={`Select ${doc.filename}`} type="checkbox" checked={selected.includes(doc.id)} onChange={() => toggle(doc.id)} disabled={!selected.includes(doc.id) && selected.length >= 20}/></td>}
          <td><Link to={`/documents/${doc.id}`} className="link">{doc.filename}</Link><div className="muted text-xs">#{doc.id} · {Math.max(1, Math.ceil(doc.file_size / 1024))} KB</div></td><td>{pretty(doc.document_type)}</td><td><Status value={doc.status}/></td><td>{date(doc.created_at)}</td>
          {write && <td><button type="button" className="secondary danger small" aria-label={`Delete ${doc.filename} (#${doc.id})`} disabled={deletion.busy || reconcile.busy} onClick={() => remove(doc)}>Delete</button></td>}
        </tr>)}
      </Table> : docs.data && <Empty>No documents found.</Empty>}
      {docs.data && <Pager offset={offset} count={docs.data.length} change={setOffset}/>}
    </Panel>
  </>
}

function CSVDetails({ id }: { id: number }) {
  const preview = useQuery<Preview>(`/documents/${id}/preview?limit=10`)
  const validation = useQuery<Validation>(`/documents/${id}/validation`)
  return <>
    <Panel title="Business validation"><QueryState {...validation} retry={validation.refresh}/>
      {validation.data && <><div className="flex items-center gap-4 flex-wrap"><Status value={validation.data.valid ? 'VALID' : 'INVALID'}/><span>{validation.data.normalized_row_count} normalized / {validation.data.row_count} rows</span><span>{validation.data.error_count} errors</span></div>
      {validation.data.errors.length > 0 && <Table columns={['Record', 'Field', 'Code', 'Message']}>{validation.data.errors.map((error, index) => <tr key={index}><td>{error.record_number ?? '—'}</td><td>{error.field}</td><td>{error.code}</td><td>{error.message}</td></tr>)}</Table>}{validation.data.errors_truncated && <p className="muted text-sm">Additional errors are not shown.</p>}</>}
    </Panel>
    <Panel title="Data preview" action={preview.data && <span className="muted text-sm">First {preview.data.rows.length} of {preview.data.row_count} rows</span>}><QueryState {...preview} retry={preview.refresh}/>{preview.data && <Table columns={preview.data.columns}>{preview.data.rows.map((row, index) => <tr key={index}>{preview.data!.columns.map(column => <td key={column}>{row[column] ?? '—'}</td>)}</tr>)}</Table>}</Panel>
  </>
}
function PDFDetails({ id, archived }: { id: number; archived: boolean }) {
  const { api, user } = useAuth()
  const navigate = useNavigate()
  const result = useQuery<Extraction>(`/documents/${id}/extraction`, { optional: true, poll: 6000 })
  const action = useAction()
  const [decision, setDecision] = useState<'ACCEPT' | 'REJECT'>('ACCEPT')
  const [confirmed, setConfirmed] = useState(false)
  return <>
    <Panel title="AI extraction" action={<button className="secondary small" onClick={result.refresh}>Refresh</button>}>
      <Notice error={action.error} success={action.success}/><QueryState {...result} retry={result.refresh}/>
      {result.ready && !result.error && !result.data && <><Empty>No extracted data yet. The AI task is optional and requires a configured provider.</Empty>{!archived && canWrite(user!.role) && <button className="primary mt-3" disabled={action.busy} onClick={() => void action.run(async () => {
        if (!window.confirm('Submit an AI extraction job? A configured external provider may incur usage charges.')) return
        const job = await submitJob(api, {kind: 'EXTRACT', document_id: id}); navigate(`/jobs?focus=${job.id}`)
      })}>Request extraction</button>}</>}
      {result.data && <>
        <div className="flex items-center gap-4 flex-wrap mb-4"><Status value={result.data.status}/><Usage usage={result.data.usage}/></div>
        <h3>Normalized candidate rows</h3><Json value={result.data.normalized_rows}/><h3>Source evidence</h3><Json value={result.data.evidence}/>
        {!archived && result.data.status === 'PENDING_REVIEW' && canReview(user!.role) && <form className="form-stack mt-4" onSubmit={event => {
          event.preventDefault()
          void action.run(async () => { await api(`/documents/${id}/extraction/review`, post({decision})); setConfirmed(false); result.refresh() }, 'Extraction review saved.')
        }}><label>Review decision<select value={decision} onChange={event => setDecision(event.target.value as 'ACCEPT' | 'REJECT')}><option value="ACCEPT">Accept extracted data</option><option value="REJECT">Reject extracted data</option></select></label><label className="check-label"><input type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)}/>I have checked the candidate values against their source evidence.</label><button className="primary self-start" disabled={!confirmed || action.busy}>Submit extraction decision</button></form>}
        {result.data.reviewed_by && <p className="muted mt-3">Reviewed by user #{result.data.reviewed_by}{result.data.reviewed_at ? ` · ${date(result.data.reviewed_at)}` : ''}</p>}
      </>}
    </Panel>
    {result.data?.status === 'ACCEPTED' && <CSVDetails id={id}/>}
  </>
}
export function DocumentDetail() {
  const { id } = useParams()
  const query = useQuery<BusinessDocument>(`/documents/${id}`)
  const doc = query.data
  return <><Back to="/documents">Documents</Back><PageTitle title={doc?.filename ?? 'Document details'}/><QueryState {...query} retry={query.refresh}/>{doc && <><Panel title="File information"><div className="detail-grid"><div><span>Document type</span><strong>{pretty(doc.document_type)}</strong></div><div><span>Status</span><Status value={doc.status}/></div><div><span>Uploaded</span><strong>{date(doc.created_at)}</strong></div><div><span>Document ID</span><strong>#{doc.id}</strong></div></div>{doc.archived_at && <p className="muted mt-4">Deleted from the active library on {date(doc.archived_at)}. Retained for historical evidence.</p>}<details className="mt-4"><summary>SHA-256 checksum</summary><p className="break-all text-xs mt-2">{doc.checksum}</p></details></Panel>{doc.content_type === 'application/pdf' ? <PDFDetails key={doc.id} id={doc.id} archived={Boolean(doc.archived_at)}/> : <CSVDetails key={doc.id} id={doc.id}/>}</>}</>
}
