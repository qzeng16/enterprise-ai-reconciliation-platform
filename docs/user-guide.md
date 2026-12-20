# LedgerWorks User Guide

## Access

Open the deployed HTTPS URL or local http://localhost:8080. Sign in to an
approved workspace account. Registration submits a request; an administrator
must activate the account and choose its role. Do not share a real password
or production finance data. Session tokens are in memory; refreshing may
require signing in again.

## Prepare and upload synthetic input

From the activated backend environment:

```bash
python -m scripts.generate_synthetic_data
python -m scripts.generate_synthetic_pdfs
```

The CSV fixtures are created under `data/synthetic/three_way/`.
Choose the corresponding type when uploading:

| File | Document type |
|---|---|
| purchase_orders.csv | PURCHASE_ORDER |
| goods_receipts.csv | GOODS_RECEIPT |
| invoices.csv | INVOICE |
| resubmissions.csv | INVOICE |

In Documents, choose the file and type, upload, and click its name to inspect
the preview. Invalid business inputs may be rejected before reconciliation.
The synthetic PDF fixture directory is for the optional AI extraction workflow;
live AI is disabled in the cloud demo.

## Run reconciliation

In Documents, select all four related CSV uploads and click **Start
reconciliation**. In Processing jobs, observe queued, running, succeeded or
failed state. Open the successful result in Reconciliations. The default
synthetic fixture is designed to contain 13 invoice submissions, six matched
and seven exceptions.

Click Findings to view quantity, price, amount, missing-reference and duplicate
issues. Open a finding to inspect its expected and actual values and source
evidence. A matching result is not a payment authorization.

## Review and report

A reviewer or administrator can accept or reject a finding and record a note.
For a demo, use a note explicitly identifying the synthetic scenario. Acceptance
or rejection does not silently rewrite deterministic financial calculations.
Open Reports to generate and inspect a saved report snapshot. Use Audit trail
as an administrator to inspect recorded operations.

Documents removed from the active library are archived; existing reconciliation
evidence is preserved. An active job can block deletion. If a job failed due to
invalid data, fix the input and submit a new valid job rather than repeatedly
retrying permanent validation errors.

## Troubleshooting

- Cannot sign in: check account approval, correct workspace and password.
  Repeated failures may temporarily lock the account.
- Job stuck: examine Processing jobs and the [operations runbook](reliability.md).
- PDF needs approval: configure an authorized provider first, extract, verify and
  approve the proposed records before matching.
- Cloud unavailable: inspect HTTPS and the latest CI/CD deployment. Do not
  bypass certificate verification.
