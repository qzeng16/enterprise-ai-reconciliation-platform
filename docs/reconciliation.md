# Reconciliation Engine

The pure Python domain layer consumes validated CSV records. Purchase orders
specify authorized quantities and prices, goods receipts record delivered
quantities, and invoices represent supplier claims. There is no LLM or database
dependency in the matching algorithm.

## Rules

- An invoice identity is (supplier code, invoice number). The first submission
  is canonical; a repeated submission returns DUPLICATE_INVOICE and is excluded
  from all further checks and cumulative quantities.
- PO and receipt identities must be unique across input sources. Repeated
  identities are rejected rather than risking double counting. The CSV
  normalizer already rejects duplicate lines within a file.
- Missing purchase orders, mismatched supplier codes, and missing PO lines or
  mismatched SKUs are reported. Dependent line comparisons are skipped.
- Receipt quantities are summed by PO, PO line and SKU, as of the invoice date
  (inclusive). No eligible receipt produces MISSING_RECEIPT.
- Cumulative billed units must not exceed the smaller of ordered and received
  units. Partial invoices are valid. Prior canonical matching-line claims are
  included even if disputed or not yet received. Chronological invoice order
  allocates quantities; submission order breaks ties.
- Invoice prices must match PO prices exactly. Each line amount must equal
  quantity times unit price, rounded to cents using ROUND_HALF_UP. The declared
  invoice total must equal the sum of declared line amounts.
- Calculations use decimal arithmetic. Comparison differences are actual minus
  expected, not a financial loss measure. Multiple issues may overlap.
- Source keys identify input documents. Evidence references contain a source key
  and logical CSV data-record number. Quantity issues include the current invoice,
  PO, up to 20 receipt records and up to 20 prior invoice records; the total
  evidence count indicates truncation. Header totals reference up to 20 lines.
  The full source records remain available for audit.

## Scope and trade-offs

The MVP is USD-only, without taxes, freight, returns, credits, foreign exchange
or configurable tolerances. The engine evaluates invoice submissions, not
standalone unbilled orders or invalid receipt lines. A missing match is limited
to the supplied snapshot, not a statement that a record cannot exist elsewhere.
A new run must include the relevant historical invoices; persistence and API
integration are the next step. The engine does not approve payments.

PO and receipt indices avoid repeated full-table scans. Receipt prefix sums and
binary search support date-aware quantity lookups. Bounded evidence keeps
repeated mismatches from returning unbounded references to historical lines.

## Repeatable evaluation

From the backend directory:

```bash
python -m scripts.generate_synthetic_data
python -m scripts.evaluate_reconciliation
```

The evaluator compares invoice identities and exact sets of anomaly labels
with the separate ground truth. It reports exact-label accuracy, micro-averaged
label precision, recall, F1 and measured parsing/reconciliation duration. The
duration is not API latency. The authored cases are regression fixtures and
do not constitute an independent real-world benchmark. Run with more batches
to exercise larger inputs.
