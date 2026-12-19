# AI Document Processing and Evidence-Grounded Assistance

## Scope and workflow

CSV files remain deterministic. The new digital-PDF path supports purchase
orders, goods receipts and invoices using the same typed business schema. It
accepts one business document per PDF, up to 2 MiB, 10 text pages, 24,000
extracted characters and 20 extracted business rows. Scanned, encrypted,
textless and complex unsupported PDFs are rejected. OCR is deferred.

1. Upload a PDF through the existing document API. The original bytes and
   checksum are retained; the upload returns row_count=0 because the document
   has not yet yielded approved business rows.
2. Request structured extraction. The service verifies the source checksum,
   extracts local page text, and sends bounded text and the allowed schema
   to the configured provider.
3. Validate provider output with strict Pydantic models. Every field must
   include a literal value, exact quote and valid page number. The full
   candidate must pass the existing deterministic CSV normalization contract,
   including amount/quantity type rules and document identity checks.
4. Review the extracted rows and their field-level evidence. Accept or reject
   the candidate. The decision is final for that upload. Only an accepted
   extraction may enter reconciliation; re-upload the original to make a new
   candidate after rejection.
5. Run the existing three-way reconciliation on accepted PDF and/or CSV sources.
   Deterministic outcomes do not depend on an LLM.
6. Request optional anomaly explanations. The provider sees the stored
   deterministic finding and up to 12 referenced normalized evidence records.
   It returns hypothetical causes and suggested checks. References are verified
   against the supplied evidence list. No AI endpoint changes the finding,
   computes the financial decision or approves a payment.

Literal quote/value verification does not establish semantic field association,
   completeness, or hypothesis correctness. A human must review the entire
   source. No generated confidence score claims that these have been proven.

## API contract

All paths are relative to /api/v1.

| Method | Path | Purpose |
|---|---|---|
| GET | /documents/{id}/pdf-text | Inspect bounded page text |
| POST | /documents/{id}/extraction | Create a pending structured candidate |
| GET | /documents/{id}/extraction | Retrieve stored rows and field evidence |
| POST | /documents/{id}/extraction/review | Accept or reject candidate |
| POST | /anomalies/{id}/explanation | Generate suggestions tied to saved evidence |
| GET | /anomalies/{id}/explanation | Retrieve the stored suggestions |

Review body: `{"decision":"ACCEPT"}` or `{"decision":"REJECT"}`.

Create endpoints return 201 for new artifacts and 200 for existing artifacts.
Missing resources return 404, state conflicts 409, provider failures or invalid
outputs 502, and disabled/unconfigured provider 503. PDF preview and business
validation require an accepted extraction. A reconciliation request containing
an unaccepted PDF returns 422. Each artifact records provider/model,
prompt version, provider response ID, input/output token counts and latency.

Revision `bed42acd8a10` creates `document_extractions` and
`anomaly_explanations`. These tables are separate from deterministic findings.
A unique key prevents duplicate persisted artifacts, but concurrent requests may
still each call the LLM before reaching the constraint. Queue-based coordination
and retry policy will be implemented in the next phase. Rejected candidates
are retained for audit. Review actor identity will be added with authentication.

## Provider configuration

The OpenAI Responses REST adapter uses Structured Outputs, explicit timeouts,
`store: false`, strict schema validation and a bounded output token budget.
It does not upload original PDFs or use provider tools. It does not automatically
retry billed requests. Provider response bodies and secrets are excluded from
application logs. Successful usage is persisted; failed call accounting and
cost dashboards are deferred to reliability work.

AI is disabled by default, so installing dependencies and running tests
does not make paid API requests. To opt in, configure these in the ignored
root .env file (use only synthetic data):

```dotenv
AI_ENABLED=true
OPENAI_API_KEY=your_private_key
OPENAI_MODEL=gpt-4.1-mini
```

API usage is billed separately from ChatGPT. Check your provider billing before
enabling it. Do not commit real keys or paste them into chats. Never send
sensitive business documents to a public model provider; use an approved
provider and applicable data policy for production. Set AI_ENABLED=false and
restart the app to disable new model calls. Setting store=false does not imply
zero provider retention.

Before starting services:

```bash
python -m pip install -r requirements-ai.txt
python -m scripts.prepare_ai_migration
python -m ruff check --select I --fix app/models/__init__.py
python -m alembic upgrade head
python -m scripts.generate_synthetic_pdfs
python -m pytest -q --tb=short
```

The PDF parser runs in the application process for local, synthetic-only
development. File/page/text caps are not a complete defense against malicious
PDF decompression or parser resource exhaustion; do not expose this endpoint
publicly until worker isolation and request limits are in place.

## Evaluation

The generated files are wholly synthetic. The separate ground truth defines
three PDFs and an intentional price mismatch. Automated tests use a test
double and HTTPX MockTransport: they validate parsing, provider request/response
handling, evidence constraints, persistence, review gating and integration
with reconciliation. They do not measure live LLM accuracy.

For an explicitly authorized billed evaluation of the configured model:

```bash
python -m scripts.generate_synthetic_pdfs
python -m scripts.evaluate_ai --live
```

This measures field and document exact-match accuracy, the derived anomaly
label match, the number of suggestions with valid references, token usage and
latency. Citation validity is not factual entailment or explanation quality.
The tiny synthetic fixture is a regression/smoke test, not a general benchmark.
The production prompt never receives the answer key.

References: [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs),
[OpenAI quickstart](https://developers.openai.com/api/docs/quickstart),
[pypdf text extraction](https://pypdf.readthedocs.io/en/stable/user/extract-text.html).
