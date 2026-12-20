export type Role = 'ADMIN' | 'ANALYST' | 'REVIEWER' | 'VIEWER'
export interface User {
  id: number; email: string; role: Role; is_active: boolean; created_at: string
}
export interface LoginResponse { access_token: string; token_type: 'bearer'; expires_in: number; user: User }
export type DocumentType = 'PURCHASE_ORDER' | 'GOODS_RECEIPT' | 'INVOICE'
export interface BusinessDocument {
  id: number; filename: string; document_type: DocumentType; content_type: string;
  file_size: number; checksum: string; status: string; created_at: string; archived_at: string | null
}
export interface Preview { document_id: number; row_count: number; columns: string[]; rows: Record<string, string>[] }
export interface Validation {
  valid: boolean; row_count: number; normalized_row_count: number; error_count: number;
  errors: { code: string; field: string; record_number: number | null; message: string }[]; errors_truncated: boolean
}
export type JobKind = 'EXTRACT' | 'RECONCILE' | 'EXPLAIN'
export type JobStatus = 'PENDING' | 'RUNNING' | 'RETRY_WAIT' | 'SUCCEEDED' | 'FAILED'
export type JobRequest = { kind: 'EXTRACT'; document_id: number } | { kind: 'RECONCILE'; document_ids: number[] } | { kind: 'EXPLAIN'; anomaly_id: number }
export interface Job {
  id: string; kind: JobKind; payload: Record<string, unknown>; status: JobStatus;
  attempt_count: number; total_attempts: number; max_attempts: number; manual_retry_count: number;
  result: { resource_type: 'extraction' | 'reconciliation' | 'explanation'; resource_id: number } | null;
  error_code: string | null; error_message: string | null; created_at: string; updated_at: string;
  available_at: string; started_at: string | null; finished_at: string | null
}
export interface Run {
  id: number; engine_version: string; status: 'COMPLETED'; invoice_count: number; matched_count: number;
  exception_count: number; anomaly_count: number; created_at: string
}
export interface Source {
  position: number; document_id: number; filename: string; document_type: DocumentType; checksum: string; row_count: number
}
export interface RunDetail extends Run { sources: Source[] }
export interface Invoice {
  id: number; source_document_id: number; position: number; supplier_code: string; invoice_number: string;
  po_number: string; matched: boolean; anomaly_count: number
}
export interface Anomaly {
  id: number; invoice_result_id: number; code: string; field: string; message: string;
  expected: string | null; actual: string | null; difference: string | null;
  evidence: { document_id: number; record_number: number }[]; evidence_count: number
}
export interface AIUsage {
  provider: string; model: string; prompt_version: string; input_tokens: number; output_tokens: number; latency_ms: number
}
export interface Extraction {
  id: number; document_id: number; status: 'PENDING_REVIEW' | 'ACCEPTED' | 'REJECTED';
  normalized_rows: Record<string, unknown>[]; evidence: Record<string, unknown>[]; usage: AIUsage;
  created_at: string; reviewed_at: string | null; reviewed_by: number | null
}
export interface Explanation {
  id: number; anomaly_id: number; suggestions: { hypothesis: string; evidence_ids: number[]; recommended_action: string }[];
  evidence: Record<string, unknown>[]; usage: AIUsage; created_at: string
}
export interface Review {
  id: number; anomaly_id: number; explanation_id: number | null; reviewer_id: number;
  decision: 'ACCEPT' | 'REJECT'; note: string; created_at: string
}
export interface Summary {
  run_id: number; invoice_count: number; matched_count: number; exception_count: number; anomaly_count: number;
  anomaly_counts_by_code: Record<string, number>; review_counts: { PENDING: number; ACCEPT: number; REJECT: number }
}
export interface Report { id: number; run_id: number; generated_by: number; snapshot: Summary & { summary: string }; created_at: string }
export interface Audit { id: number; actor_id: number | null; action: string; resource_type: string; resource_id: string; details: Record<string, unknown>; created_at: string }
export interface SourceRecords { document_id: number; row_count: number; records: { record_number: number; data: Record<string, unknown> }[] }
