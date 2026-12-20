import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { PAGE_SIZE } from './api'
import type { AIUsage, Run, Summary } from './types'

export const pretty = (value: string) => value.replaceAll('_', ' ').toLowerCase().replace(/(^| )\w/g, letter => letter.toUpperCase())
export const date = (value: string) => new Date(value).toLocaleString(undefined, { month: 'short', day: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit' })
export function Status({ value }: { value: string }) {
  const tone = ['SUCCEEDED','MATCHED','ACCEPTED','ACCEPT','PARSED','COMPLETED','ACTIVE','VALID'].includes(value) ? 'green'
    : ['FAILED','REJECT','REJECTED','EXCEPTION','INVALID'].includes(value) ? 'red'
    : ['PENDING','PENDING_REVIEW','RETRY_WAIT','UPLOADED','INACTIVE'].includes(value) ? 'amber' : 'blue'
  return <span className={`status ${tone}`}><span className="dot" />{pretty(value)}</span>
}
export function PageTitle({ title, description, action }: { title: string; description?: string; action?: ReactNode }) {
  return <header className="page-title"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>{action}</header>
}
export function Panel({ title, action, children }: { title?: string; action?: ReactNode; children: ReactNode }) {
  return <section className="panel">{(title || action) && <div className="panel-title"><h2>{title}</h2>{action}</div>}{children}</section>
}
export function Notice({ error, success }: { error?: string; success?: string }) {
  return <>{error && <div className="notice error" role="alert">{error}</div>}{success && <div className="notice success" role="status">{success}</div>}</>
}
export function QueryState({ ready, error, retry }: { ready: boolean; error: string; retry?: () => void }) {
  return <>{!ready && <p className="muted py-4" role="status">Loading…</p>}{error && <div className="notice error" role="alert">{error} {retry && <button className="link-button" onClick={retry}>Retry</button>}</div>}</>
}
export function Empty({ children }: { children: ReactNode }) { return <div className="empty">{children}</div> }
export function Pager({ offset, count, change }: { offset: number; count: number; change: (n: number) => void }) {
  return <div className="pager"><span>{count ? `${offset + 1}–${offset + count}` : 'No records on this page'}</span><div className="flex gap-2"><button className="secondary small" disabled={!offset} onClick={() => change(Math.max(0, offset - PAGE_SIZE))}>Previous</button><button className="secondary small" disabled={count < PAGE_SIZE} onClick={() => change(offset + PAGE_SIZE)}>Next</button></div></div>
}
export function Table({ columns, children }: { columns: string[]; children: ReactNode }) {
  return <div className="table-wrap"><table><thead><tr>{columns.map((column, index) => <th scope="col" key={index}>{column}</th>)}</tr></thead><tbody>{children}</tbody></table></div>
}
export function Json({ value }: { value: unknown }) { return <pre className="json">{JSON.stringify(value, null, 2)}</pre> }
export function Metric({ label, value, detail, color }: { label: string; value: number | string; detail?: string; color?: string }) {
  return <div className="metric"><div className="metric-label">{label}</div><div className={`metric-value ${color ?? ''}`}>{value}</div>{detail && <p className="muted text-sm">{detail}</p>}</div>
}
export function RunMetrics({ run }: { run: Run | Summary }) {
  return <div className="metrics"><Metric label="Invoice submissions" value={run.invoice_count}/><Metric label="Matched" value={run.matched_count} color="text-emerald-700"/><Metric label="Exceptions" value={run.exception_count} color="text-amber-700"/><Metric label="Findings" value={run.anomaly_count}/></div>
}
export function Breakdown({ summary }: { summary: Summary }) {
  const max = Math.max(1, ...Object.values(summary.anomaly_counts_by_code))
  return <div className="breakdown"><div><h3>Findings by category</h3>{Object.entries(summary.anomaly_counts_by_code).map(([code, count]) => <div key={code} className="bar-row"><div className="flex justify-between gap-4 text-sm"><span>{pretty(code)}</span><strong>{count}</strong></div><div className="bar-track"><div style={{ width: `${count / max * 100}%` }} /></div></div>)}{!summary.anomaly_count && <p className="muted">No findings detected.</p>}</div><div><h3>Review status</h3>{Object.entries(summary.review_counts).map(([key, count]) => <div className="review-count" key={key}><Status value={key}/><strong>{count}</strong></div>)}</div></div>
}
export function Usage({ usage }: { usage: AIUsage }) {
  return <p className="muted text-xs">{usage.provider} / {usage.model} · {usage.input_tokens} input / {usage.output_tokens} output tokens · {usage.latency_ms} ms</p>
}
export function Back({ to, children }: { to: string; children: ReactNode }) { return <Link className="back-link" to={to}>← {children}</Link> }
