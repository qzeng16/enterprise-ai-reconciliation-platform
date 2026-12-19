"""Validate an entire CSV before releasing any typed records to business logic."""

from dataclasses import dataclass

from pydantic import ValidationError

from app.parsers.csv_parser import iter_csv_rows
from app.schemas.business import (
    GoodsReceiptRow,
    InvoiceRow,
    NormalizedRow,
    PurchaseOrderRow,
)
from app.schemas.document import DocumentType

MAX_REPORTED_ERRORS = 100

SCHEMAS = {
    DocumentType.PURCHASE_ORDER: PurchaseOrderRow,
    DocumentType.GOODS_RECEIPT: GoodsReceiptRow,
    DocumentType.INVOICE: InvoiceRow,
}


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    field: str
    record_number: int | None
    message: str


@dataclass(frozen=True)
class SourceRow:
    # One-based logical data-record index, excluding header and blank records.
    record_number: int
    data: NormalizedRow


@dataclass(frozen=True)
class NormalizationResult:
    row_count: int
    rows: tuple[SourceRow, ...]
    error_count: int
    errors: tuple[ValidationIssue, ...]

    @property
    def valid(self) -> bool:
        return self.error_count == 0


def document_identity(row: NormalizedRow) -> tuple[str, ...]:
    if isinstance(row, PurchaseOrderRow):
        return (row.po_number,)
    if isinstance(row, GoodsReceiptRow):
        return (row.receipt_number,)
    return row.supplier_code, row.invoice_number


def header_fields(row: NormalizedRow) -> tuple[str, ...]:
    if isinstance(row, PurchaseOrderRow):
        return ("supplier_code", "supplier_name", "order_date", "currency")
    if isinstance(row, GoodsReceiptRow):
        return ("po_number", "receipt_date")
    return ("supplier_name", "po_number", "invoice_date", "currency", "total_amount")


def normalize_csv(content: bytes, kind: DocumentType) -> NormalizationResult:
    """Validate fields and consistency within one file.

    Keep valid business facts, including unexpected quantities, mismatches and
    missing references. Cross-document reconciliation is a separate operation.
    """
    schema = SCHEMAS[kind]
    records: list[SourceRow] = []
    errors: list[ValidationIssue] = []
    error_count = 0
    row_count = 0
    seen_lines: dict[tuple[tuple[str, ...], int], int] = {}
    headers: dict[tuple[str, ...], SourceRow] = {}
    suppliers: dict[str, str] = {}
    header_valid = True

    def report(code: str, field: str, number: int | None, message: str) -> None:
        nonlocal error_count
        error_count += 1
        if len(errors) < MAX_REPORTED_ERRORS:
            errors.append(ValidationIssue(code, field, number, message))

    for row_count, raw in enumerate(iter_csv_rows(content), start=1):
        if row_count == 1:
            expected = set(schema.model_fields)
            actual = set(raw)
            for name in sorted(expected - actual):
                report("MISSING_COLUMN", name, None, "Required CSV column is missing")
            unknown = actual - expected
            if unknown:
                report(
                    "UNEXPECTED_COLUMNS",
                    "header",
                    None,
                    f"{len(unknown)} unsupported CSV column(s)",
                )
            header_valid = error_count == 0
        if not header_valid:
            continue

        try:
            row = schema.model_validate(raw)
        except ValidationError as exc:
            for error in exc.errors(
                include_input=False, include_context=False, include_url=False
            ):
                report("INVALID_FIELD", str(error["loc"][0]), row_count, error["msg"])
            continue

        key = document_identity(row)
        line_key = key, row.line_number
        if line_key in seen_lines:
            report(
                "DUPLICATE_LINE",
                "line_number",
                row_count,
                f"Document line already appears in record {seen_lines[line_key]}",
            )
        else:
            seen_lines[line_key] = row_count

        first = headers.setdefault(key, SourceRow(row_count, row))
        for field in header_fields(row):
            if getattr(first.data, field) != getattr(row, field):
                report(
                    "INCONSISTENT_HEADER",
                    field,
                    row_count,
                    f"Document header differs from record {first.record_number}",
                )
        if isinstance(row, (PurchaseOrderRow, InvoiceRow)):
            previous = suppliers.setdefault(row.supplier_code, row.supplier_name)
            if previous != row.supplier_name:
                report(
                    "INCONSISTENT_SUPPLIER",
                    "supplier_name",
                    row_count,
                    "One supplier code has conflicting names in this file",
                )

        records.append(SourceRow(row_count, row))

    return NormalizationResult(
        row_count=row_count,
        rows=tuple(records) if error_count == 0 else (),
        error_count=error_count,
        errors=tuple(errors),
    )
