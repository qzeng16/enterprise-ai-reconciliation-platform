"""Verify source bytes, reconcile a bounded snapshot and commit it atomically."""

import hashlib
import json
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.domain.reconciliation import ReconciliationInput, reconcile
from app.integrations.storage.base import ObjectStorage
from app.models import Document
from app.models.reconciliation import (
    ReconciliationAnomaly,
    ReconciliationInvoice,
    ReconciliationRun,
    ReconciliationSource,
)
from app.schemas.document import DocumentType
from app.services.audit import record_event
from app.services.document_lifecycle import (
    DocumentLifecycleConflict,
    lock_documents,
    reject_archived,
)
from app.services.document_service import DocumentService, ExtractionRequiredError

ENGINE_VERSION = "three-way-v1"
MAX_RUN_BYTES = 40 * 1024 * 1024
MAX_RUN_ROWS = 20_000


class MissingDocumentError(ValueError):
    pass


class InvalidRunInput(ValueError):
    def __init__(self, detail: dict):
        self.detail = detail
        super().__init__(detail["message"])


class SourceIntegrityError(RuntimeError):
    pass


def _text(value: Decimal | str | None) -> str | None:
    return format(value, "f") if isinstance(value, Decimal) else value


class ReconciliationService:
    def __init__(self, db: Session, storage: ObjectStorage):
        self.db = db
        self.documents = DocumentService(db, storage)

    def create(
        self, ids: list[int], actor_id: int | None = None
    ) -> tuple[ReconciliationRun, bool]:
        docs = {
            doc.id: doc
            for doc in self.db.scalars(select(Document).where(Document.id.in_(ids)))
        }
        try:
            reject_archived(list(docs.values()))
        except DocumentLifecycleConflict as exc:
            raise InvalidRunInput({"message": str(exc)}) from exc
        if len(docs) != len(ids):
            raise MissingDocumentError("One or more input documents do not exist")
        ordered = [docs[doc_id] for doc_id in ids]
        if not any(doc.document_type == DocumentType.INVOICE for doc in ordered):
            raise InvalidRunInput(
                {"message": "At least one invoice document is required"}
            )
        if sum(doc.file_size for doc in ordered) > MAX_RUN_BYTES:
            raise InvalidRunInput(
                {"message": "Combined input exceeds the 40 MiB limit"}
            )

        # Document order matters for the duplicate and equal-date tie policies.
        encoded = json.dumps(
            [ENGINE_VERSION, [[d.id, d.checksum, d.document_type] for d in ordered]],
            separators=(",", ":"),
        ).encode()
        fingerprint = hashlib.sha256(encoded).hexdigest()
        existing = self.db.scalar(
            select(ReconciliationRun).where(
                ReconciliationRun.fingerprint == fingerprint
            )
        )
        if existing:
            return existing, False

        inputs = []
        row_count = 0
        for doc in ordered:
            try:
                normalized = self.documents.validate(doc)
            except ExtractionRequiredError as exc:
                raise InvalidRunInput(
                    {"message": str(exc), "document_id": doc.id}
                ) from exc
            except (OSError, ValueError) as exc:
                raise SourceIntegrityError("Unable to verify stored input") from exc
            if not normalized.valid:
                raise InvalidRunInput(
                    {
                        "message": "Document failed business validation",
                        "document_id": doc.id,
                        "error_count": normalized.error_count,
                        "errors": [
                            {
                                "code": e.code,
                                "field": e.field,
                                "record_number": e.record_number,
                                "message": e.message,
                            }
                            for e in normalized.errors
                        ],
                    }
                )
            row_count += normalized.row_count
            if row_count > MAX_RUN_ROWS:
                raise InvalidRunInput({"message": "Combined input exceeds 20,000 rows"})
            inputs.append(
                ReconciliationInput(
                    str(doc.id), DocumentType(doc.document_type), normalized.rows
                )
            )

        results = reconcile(inputs)
        # Recheck deletion just before writing a run, rather than holding row
        # locks during parsing and matching. Source bytes are immutable.
        try:
            reject_archived(lock_documents(self.db, ids))
        except DocumentLifecycleConflict as exc:
            raise InvalidRunInput({"message": str(exc)}) from exc
        # Under PostgreSQL READ COMMITTED, concurrent identical submissions wait
        # on the unique constraint. A losing request reads the committed run.
        run_id = self.db.scalar(
            insert(ReconciliationRun)
            .values(
                fingerprint=fingerprint,
                engine_version=ENGINE_VERSION,
                invoice_count=len(results),
                matched_count=sum(r.matched for r in results),
                anomaly_count=sum(len(r.anomalies) for r in results),
            )
            .on_conflict_do_nothing(index_elements=["fingerprint"])
            .returning(ReconciliationRun.id)
        )
        if run_id is None:
            existing = self.db.scalar(
                select(ReconciliationRun).where(
                    ReconciliationRun.fingerprint == fingerprint
                )
            )
            if existing is None:
                raise RuntimeError("Conflicting run was not available")
            return existing, False

        self.db.add_all(
            [
                ReconciliationSource(
                    run_id=run_id,
                    position=position,
                    document_id=doc.id,
                    filename=doc.filename,
                    document_type=doc.document_type,
                    checksum=doc.checksum,
                    row_count=len(source.rows),
                    normalized_rows=[
                        {
                            "record_number": r.record_number,
                            "data": r.data.model_dump(mode="json"),
                        }
                        for r in source.rows
                    ],
                )
                for position, (doc, source) in enumerate(
                    zip(ordered, inputs, strict=True)
                )
            ]
        )
        self.db.flush()
        invoice_records = [
            ReconciliationInvoice(
                run_id=run_id,
                source_document_id=int(result.source),
                position=position,
                supplier_code=result.supplier_code,
                invoice_number=result.invoice_number,
                po_number=result.po_number,
                matched=result.matched,
                anomaly_count=len(result.anomalies),
            )
            for position, result in enumerate(results)
        ]
        self.db.add_all(invoice_records)
        self.db.flush()
        self.db.add_all(
            [
                ReconciliationAnomaly(
                    invoice_result_id=record.id,
                    code=anomaly.code.value,
                    field=anomaly.field,
                    message=anomaly.message,
                    expected=_text(anomaly.expected),
                    actual=_text(anomaly.actual),
                    difference=_text(anomaly.difference),
                    evidence=[
                        {
                            "document_id": int(ref.source),
                            "record_number": ref.record_number,
                        }
                        for ref in anomaly.evidence
                    ],
                    evidence_count=anomaly.evidence_count,
                )
                for record, result in zip(invoice_records, results, strict=True)
                for anomaly in result.anomalies
            ]
        )
        # Flush and hydrate before committing so no extra read is needed afterward.
        self.db.flush()
        run = self.db.get_one(ReconciliationRun, run_id)
        if actor_id is not None:
            record_event(
                self.db, actor_id, "RECONCILIATION_CREATED", "reconciliation", run_id
            )
        self.db.commit()
        return run, True
