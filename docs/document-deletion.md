# Document deletion and evidence retention

Administrators and analysts can delete a document from the active document
library using `DELETE /api/v1/documents/{document_id}`. The endpoint returns
204, including on repeated deletion, 404 for unknown IDs, and 409 when a
pending, running or retry-wait job references the document.

Deletion is logical: PostgreSQL records `archived_at` and a
`DOCUMENT_DELETED` audit event in one transaction. Original file bytes,
metadata, completed reconciliation snapshots and extraction evidence are
retained. Direct detail and preview links remain readable to authenticated
users; list results omit deleted documents. Newly submitted jobs, manual job
retries, synchronous reconciliation and PDF extraction/review reject archived
inputs. Reconciliation explanations can still use historical snapshots.

Document row locks coordinate deletion with job submission and manual retry.
Synchronous reconciliation rechecks archive state under row locks before
writing a run. Direct AI extraction releases its database transaction during provider calls
and rechecks the document before saving. A concurrent deletion can therefore
discard an in-flight direct extraction result after provider usage.

Permanent purge, restore UI and retention policies are intentionally deferred.
This is not a privacy erasure mechanism. Deletion does not reclaim local or S3
storage.
