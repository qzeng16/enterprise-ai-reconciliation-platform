"""Deterministic three-way matching of validated purchase, receipt and invoice CSVs."""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from enum import StrEnum

from app.domain.normalization import (
    SCHEMAS,
    SourceRow,
    document_identity,
    normalize_csv,
)
from app.schemas.business import InvoiceRow
from app.schemas.document import DocumentType

ZERO = Decimal("0")
CENT = Decimal("0.01")
EVIDENCE_LIMIT = 20


class ReconciliationInputError(ValueError):
    """Input cannot safely be reconciled."""


class AnomalyCode(StrEnum):
    DUPLICATE_INVOICE = "DUPLICATE_INVOICE"
    MISSING_PO = "MISSING_PO"
    SUPPLIER_MISMATCH = "SUPPLIER_MISMATCH"
    UNEXPECTED_ITEM = "UNEXPECTED_ITEM"
    MISSING_RECEIPT = "MISSING_RECEIPT"
    QUANTITY_MISMATCH = "QUANTITY_MISMATCH"
    PRICE_MISMATCH = "PRICE_MISMATCH"
    AMOUNT_MISMATCH = "AMOUNT_MISMATCH"


@dataclass(frozen=True)
class ReconciliationInput:
    source: str
    document_type: DocumentType
    rows: tuple[SourceRow, ...]

    @classmethod
    def from_csv(cls, source: str, kind: DocumentType, content: bytes):
        result = normalize_csv(content, kind)
        if not result.valid or not result.rows:
            raise ReconciliationInputError(f"{source}: invalid or empty normalized CSV")
        return cls(source, kind, result.rows)


@dataclass(frozen=True)
class EvidenceRef:
    source: str
    record_number: int


@dataclass(frozen=True)
class Anomaly:
    code: AnomalyCode
    field: str
    message: str
    evidence: tuple[EvidenceRef, ...]
    expected: Decimal | str | None = None
    actual: Decimal | str | None = None
    # Difference is actual - expected; never sum unrelated differences.
    difference: Decimal | None = None
    evidence_count: int = 0


@dataclass(frozen=True)
class InvoiceResult:
    source: str
    supplier_code: str
    invoice_number: str
    po_number: str
    anomalies: tuple[Anomaly, ...]

    @property
    def matched(self) -> bool:
        return not self.anomalies


@dataclass(frozen=True)
class ReceiptSeries:
    dates: tuple[date, ...]
    totals: tuple[Decimal, ...]
    refs: tuple[EvidenceRef, ...]

    def as_of(self, day: date) -> tuple[Decimal, tuple[EvidenceRef, ...], int]:
        count = bisect_right(self.dates, day)
        if not count:
            return ZERO, (), 0
        return self.totals[count - 1], self.refs[: min(count, EVIDENCE_LIMIT)], count


def _numeric_issue(code, field, message, refs, expected, actual, count=None):
    return Anomaly(
        code,
        field,
        message,
        tuple(refs),
        expected,
        actual,
        actual - expected,
        len(refs) if count is None else count,
    )


def reconcile(documents: list[ReconciliationInput]) -> tuple[InvoiceResult, ...]:
    """Return one result per supplier/invoice submission, in submission order.

    Call with normalized records. The first submission of an invoice identity
    wins; subsequent submissions are flagged and never counted as billed units.
    """
    # Enough precision for products and sums of normalized NUMERIC(18,4) fields.
    with localcontext() as ctx:
        ctx.prec = 64
        return _reconcile(documents)


def _reconcile(documents: list[ReconciliationInput]) -> tuple[InvoiceResult, ...]:
    orders = {}
    order_headers = {}
    receipt_rows = defaultdict(list)
    invoice_groups = []
    source_keys = set()
    master_keys = set()
    for doc in documents:
        if not doc.source.strip() or doc.source in source_keys:
            raise ReconciliationInputError(
                "Input source keys must be unique and nonempty"
            )
        source_keys.add(doc.source)
        if not doc.rows:
            raise ReconciliationInputError(f"{doc.source}: empty normalized input")
        groups = defaultdict(list)
        seen_lines = set()
        for item in doc.rows:
            row = item.data
            if not isinstance(row, SCHEMAS[doc.document_type]):
                raise ReconciliationInputError(f"{doc.source}: incorrect record type")
            identity = document_identity(row)
            key = (identity, row.line_number)
            if key in seen_lines:
                raise ReconciliationInputError(f"{doc.source}: duplicate line")
            seen_lines.add(key)
            groups[identity].append((row, EvidenceRef(doc.source, item.record_number)))

        for identity, entries in groups.items():
            kind = doc.document_type
            if kind != DocumentType.INVOICE:
                key = (kind, identity)
                if key in master_keys:
                    raise ReconciliationInputError(
                        f"{doc.source}: repeated {kind.value} identity {identity}"
                    )
                master_keys.add(key)

            if kind == DocumentType.PURCHASE_ORDER:
                order_headers[identity[0]] = entries[0]
                for row, ref in entries:
                    orders[(row.po_number, row.line_number)] = (row, ref)
            elif kind == DocumentType.GOODS_RECEIPT:
                for row, ref in entries:
                    key = (row.po_number, row.po_line_number, row.sku)
                    receipt_rows[key].append((row.receipt_date, row.quantity, ref))
            else:
                invoice_groups.append(entries)

    receipts = {}
    for key, entries in receipt_rows.items():
        entries.sort(key=lambda entry: entry[0])
        dates, totals, refs = [], [], []
        total = ZERO
        for day, qty, ref in entries:
            total += qty
            dates.append(day)
            totals.append(total)
            refs.append(ref)
        receipts[key] = ReceiptSeries(tuple(dates), tuple(totals), tuple(refs))

    canonical = {}
    results = {}
    pending = []
    for pos, entries in enumerate(invoice_groups):
        header, ref = entries[0]
        key = document_identity(header)
        if key in canonical:
            original = canonical[key]
            issues = [
                Anomaly(
                    AnomalyCode.DUPLICATE_INVOICE,
                    "invoice_number",
                    "Supplier invoice identity was already submitted.",
                    (original, ref),
                    evidence_count=2,
                )
            ]
            results[pos] = _result(header, ref, issues)
            continue
        canonical[key] = ref
        pending.append((header.invoice_date, pos, entries))

    # Date governs allocation; original submission order breaks equal-date ties.
    pending.sort(key=lambda item: (item[0], item[1]))
    billed = defaultdict(lambda: ZERO)
    billed_refs = defaultdict(list)
    billed_counts = defaultdict(int)
    for day, pos, entries in pending:
        header, header_ref = entries[0]
        issues = []
        order_header = order_headers.get(header.po_number)
        eligible = False
        if order_header is None:
            issues.append(
                Anomaly(
                    AnomalyCode.MISSING_PO,
                    "po_number",
                    "Referenced purchase order does not exist in the inputs.",
                    (header_ref,),
                    actual=header.po_number,
                    evidence_count=1,
                )
            )
        elif order_header[0].supplier_code != header.supplier_code:
            po, po_ref = order_header
            issues.append(
                Anomaly(
                    AnomalyCode.SUPPLIER_MISMATCH,
                    "supplier_code",
                    "Invoice supplier does not match the purchase order.",
                    (po_ref, header_ref),
                    po.supplier_code,
                    header.supplier_code,
                    evidence_count=2,
                )
            )
        else:
            eligible = True

        line_total = ZERO
        for row, ref in sorted(entries, key=lambda entry: entry[0].line_number):
            line_total += row.line_amount
            calculated = (row.quantity * row.unit_price).quantize(
                CENT, rounding=ROUND_HALF_UP
            )
            if calculated != row.line_amount:
                issues.append(
                    _numeric_issue(
                        AnomalyCode.AMOUNT_MISMATCH,
                        "line_amount",
                        "Declared line amount differs from quantity times unit price.",
                        (ref,),
                        calculated,
                        row.line_amount,
                    )
                )
            if not eligible:
                continue
            key = (row.po_number, row.po_line_number)
            target = orders.get(key)
            if target is None or target[0].sku != row.sku:
                refs = (target[1], ref) if target else (order_header[1], ref)
                issues.append(
                    Anomaly(
                        AnomalyCode.UNEXPECTED_ITEM,
                        "po_line_number",
                        "Invoice line has no matching purchase order line and SKU.",
                        refs,
                        target[0].sku if target else None,
                        row.sku,
                        evidence_count=len(refs),
                    )
                )
                continue
            po, po_ref = target
            if row.unit_price != po.unit_price:
                issues.append(
                    _numeric_issue(
                        AnomalyCode.PRICE_MISMATCH,
                        "unit_price",
                        "Invoice unit price differs from the purchase order.",
                        (po_ref, ref),
                        po.unit_price,
                        row.unit_price,
                    )
                )
            billed[key] += row.quantity
            prior_refs = tuple(billed_refs[key])
            prior_count = billed_counts[key]
            if prior_count < EVIDENCE_LIMIT:
                billed_refs[key].append(ref)
            billed_counts[key] += 1
            series = receipts.get((*key, row.sku))
            received, receipt_refs, count = (
                series.as_of(day) if series else (ZERO, (), 0)
            )
            if not count:
                issues.append(
                    Anomaly(
                        AnomalyCode.MISSING_RECEIPT,
                        "po_line_number",
                        "No matching receipt dated on or before the invoice date.",
                        (po_ref, ref),
                        evidence_count=2,
                    )
                )
                continue
            allowed = min(po.quantity, received)
            if billed[key] > allowed:
                issues.append(
                    _numeric_issue(
                        AnomalyCode.QUANTITY_MISMATCH,
                        "cumulative_quantity",
                        "Cumulative billed quantity exceeds ordered or received units.",
                        (po_ref, ref, *receipt_refs, *prior_refs),
                        allowed,
                        billed[key],
                        count + 2 + prior_count,
                    )
                )
        if line_total != header.total_amount:
            refs = tuple(ref for _, ref in entries[:EVIDENCE_LIMIT])
            issues.append(
                _numeric_issue(
                    AnomalyCode.AMOUNT_MISMATCH,
                    "total_amount",
                    "Declared invoice total differs from the sum of line amounts.",
                    refs,
                    line_total,
                    header.total_amount,
                    len(entries),
                )
            )
        results[pos] = _result(header, header_ref, issues)

    return tuple(results[pos] for pos in range(len(invoice_groups)))


def _result(
    row: InvoiceRow,
    ref: EvidenceRef,
    issues: list[Anomaly],
) -> InvoiceResult:
    return InvoiceResult(
        ref.source, row.supplier_code, row.invoice_number, row.po_number, tuple(issues)
    )
