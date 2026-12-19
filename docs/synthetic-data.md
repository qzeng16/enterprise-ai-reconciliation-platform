# Three-way matching fixtures

From `backend/`, run `python -m scripts.generate_synthetic_data`. The generator
rewrites only its five output files in `data/synthetic/three_way/`. Use
`--batches 2` for two copies with distinct business identifiers. The upper limit
is 833 batches because the primary invoice CSV has 12 rows per batch and the
current parser accepts 10,000. Repetition tests volume, not scenario diversity.

## Inputs and answer key

Load purchase_orders.csv, goods_receipts.csv, invoices.csv, then
resubmissions.csv (also an INVOICE). The last file repeats a supplier and
invoice number already in the primary invoice file. Preserve that submission
as evidence and flag it before inserting a second normalized invoice.

Keep ground_truth.json out of the upload and matching pipeline. Join it to
results by source filename, supplier code and invoice number. Each of the
13 submissions has one entry. Six have no issues and seven have one issue
each. These are authored expectations, not measured detection results.

## First batch

Each order is for ten units at USD 10.00. Compare invoices in date order
against cumulative receipts and the order limit. An unbilled remainder on
an open order is valid. Missing inputs suppress dependent quantity alerts.

| PO suffix | Scenario | Expected outcome |
| --- | --- | --- |
| 01 | Ten received and billed | Match |
| 02 | Six received and billed | Match, four still open |
| 03 | Receipts and bills split into four and six | Both match |
| 04 | Eight received, ten billed | Quantity mismatch |
| 05 | Invoice unit price USD 12.00 | Price mismatch |
| 06 | Receipt and invoice reference an absent PO | Missing PO |
| 07 | No receipt | Missing receipt |
| 08 | Header USD 101.00, line USD 100.00 | Amount mismatch |
| 09 | Identical invoice in a later submission | Only the resubmission is a duplicate |
| 10 | Ten received, then six and five billed | Only the second bill exceeds receipts |

The API test checks file upload and preview only. The business rules and their
evaluation are future work. Generated files are excluded from version control.
