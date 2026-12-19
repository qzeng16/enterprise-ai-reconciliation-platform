# Business input validation

## Where it runs

Upload checks CSV structure and stores the original bytes and metadata.
GET /api/v1/documents/{document_id}/validation rereads and verifies the
stored file, then uses the same pure Python normalization code that the
future reconciliation and import services can call.

The validation endpoint is read-only. HTTP 200 indicates that a validation
report was produced, including valid=false for invalid inputs. It returns
404 for an unknown document and 500 when the stored bytes cannot be read or
verified. It reports at most 100 error details, plus the total error count
and an errors_truncated flag. Record numbers count data records from one
(excluding the header and empty records); they are not physical line
numbers for CSV files with quoted multiline fields. Header errors have no
record number.

## Accepted input

- Columns must exactly match the schema for the selected document type;
  column order may vary. Use the templates from the synthetic data generator.
- Surrounding whitespace is trimmed. Business identifiers and text preserve
  their case and internal characters. Currency is normalized to USD.
- Dates use YYYY-MM-DD. Line numbers are positive PostgreSQL integers.
- Quantities are positive Decimal values. Unit prices and reported amounts
  are nonnegative. Quantity and unit price must fit NUMERIC(18,4).
  Invoice line and header amounts must fit NUMERIC(18,2).
- CSV numeric strings use plain decimal notation without currency symbols,
  digit separators or scientific notation. The application rejects precision
  that would require rounding before persistence. Insignificant trailing
  zeros are accepted.
- A purchase order is keyed by PO number, a receipt by receipt number, and
  an invoice by supplier code and invoice number. A line number is unique
  within its document. Repeated document headers (dates, references, supplier,
  currency and header total as applicable) must agree within the file.
  One supplier code must have a consistent name within the file.

All normalized fields use typed, immutable Pydantic records. Record indices
are kept alongside each record. If the file has any input errors, the
normalization result exposes no typed rows for further processing.

## Reconciliation boundary

An invoice's line or header amount may disagree with other business facts.
A receipt or invoice may refer to a PO that is absent. Multiple source
documents may submit the same invoice. These data can be valid input for
the rules engine. Preserve them for reconciliation rather than rejecting
them during format validation. Duplicate line keys and inconsistent headers
inside one CSV are ambiguous input errors.

Cross-file matching, supplier checks across files, financial discrepancy
detection, duplicate submissions, and database import remain future work.
No database schema changes or new external dependencies are required here.
No document status is changed by this endpoint.
