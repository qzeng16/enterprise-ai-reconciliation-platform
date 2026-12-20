"""Persist accepted, evidence-validated AI artifacts separately from core facts."""

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.domain.ai_workflow import explain, extract
from app.integrations.llm.provider import LLMProvider
from app.integrations.storage.base import ObjectStorage
from app.models import Document
from app.models.ai import AnomalyExplanation, DocumentExtraction
from app.models.reconciliation import (
    ReconciliationAnomaly,
    ReconciliationInvoice,
    ReconciliationSource,
)
from app.parsers.pdf_parser import parse_pdf_text
from app.schemas.document import DocumentType
from app.services.audit import record_event
from app.services.document_lifecycle import (
    DocumentLifecycleConflict,
    lock_documents,
    reject_archived,
)
from app.services.document_service import DocumentService


class AIMissingResource(ValueError):
    pass


class AIConflict(ValueError):
    pass


class AIInputError(ValueError):
    pass


class AIService:
    def __init__(self, db: Session, storage: ObjectStorage, provider: LLMProvider):
        self.db = db
        self.documents = DocumentService(db, storage)
        self.provider = provider

    def pdf_text(self, document_id: int) -> tuple[str, ...]:
        document = self.db.get(Document, document_id)
        if document is None:
            raise AIMissingResource("Document not found")
        if document.content_type != "application/pdf":
            raise AIConflict("Structured PDF extraction requires a PDF")
        return parse_pdf_text(self.documents.read_verified_content(document))

    def extraction(self, document_id: int) -> DocumentExtraction:
        record = self.db.scalar(
            select(DocumentExtraction).where(
                DocumentExtraction.document_id == document_id
            )
        )
        if record is None:
            raise AIMissingResource("Document extraction not found")
        return record

    def _active_document(self, document_id: int) -> Document:
        documents = lock_documents(self.db, [document_id])
        if not documents:
            raise AIMissingResource("Document not found")
        try:
            reject_archived(documents)
        except DocumentLifecycleConflict as exc:
            raise AIConflict(str(exc)) from exc
        return documents[0]

    def create_extraction(
        self, document_id: int, actor_id: int | None = None
    ) -> tuple[DocumentExtraction, bool]:
        document = self._active_document(document_id)
        if document.content_type != "application/pdf":
            raise AIConflict("Structured PDF extraction requires a PDF")
        try:
            return self.extraction(document_id), False
        except AIMissingResource:
            pass
        pages = self.pdf_text(document_id)
        checksum, kind = document.checksum, DocumentType(document.document_type)
        # Release the read transaction before calling a remote provider.
        self.db.rollback()
        validated, result = extract(self.provider, pages, kind)
        self._active_document(document_id)
        record_id = self.db.scalar(
            insert(DocumentExtraction)
            .values(
                document_id=document_id,
                checksum=checksum,
                status="PENDING_REVIEW",
                normalized_rows=[
                    {
                        "record_number": r.record_number,
                        "data": r.data.model_dump(mode="json"),
                    }
                    for r in validated.normalized.rows
                ],
                evidence=validated.evidence,
                usage=result.usage.model_dump(mode="json"),
            )
            .on_conflict_do_nothing(index_elements=["document_id"])
            .returning(DocumentExtraction.id)
        )
        record = self.extraction(document_id)
        if record_id is not None and actor_id is not None:
            record_event(
                self.db, actor_id, "EXTRACTION_CREATED", "extraction", record_id
            )
        self.db.commit()
        return record, record_id is not None

    def review_extraction(
        self, document_id: int, decision: str, actor_id: int
    ) -> DocumentExtraction:
        self._active_document(document_id)
        record = self.db.scalar(
            select(DocumentExtraction)
            .where(DocumentExtraction.document_id == document_id)
            .with_for_update()
        )
        if record is None:
            raise AIMissingResource("Document extraction not found")
        status = "ACCEPTED" if decision == "ACCEPT" else "REJECTED"
        if record.status == status:
            return record
        if record.status != "PENDING_REVIEW":
            raise AIConflict("Extraction has already received a final review decision")
        if status == "ACCEPTED":
            document = self.db.get(Document, document_id)
            if document is None or document.checksum != record.checksum:
                raise AIConflict("Extraction no longer matches its document")
            self.documents.read_verified_content(document)
        record.status = status
        record.reviewed_at = func.now()
        record.reviewed_by = actor_id
        record_event(
            self.db,
            actor_id,
            "EXTRACTION_REVIEWED",
            "extraction",
            record.id,
            {"decision": decision},
        )
        self.db.flush()
        self.db.refresh(record)
        self.db.commit()
        return record

    def explanation(self, anomaly_id: int) -> AnomalyExplanation:
        record = self.db.scalar(
            select(AnomalyExplanation).where(
                AnomalyExplanation.anomaly_id == anomaly_id
            )
        )
        if record is None:
            raise AIMissingResource("Anomaly explanation not found")
        return record

    def create_explanation(
        self, anomaly_id: int, actor_id: int | None = None
    ) -> tuple[AnomalyExplanation, bool]:
        anomaly = self.db.get(ReconciliationAnomaly, anomaly_id)
        if anomaly is None:
            raise AIMissingResource("Anomaly not found")
        try:
            return self.explanation(anomaly_id), False
        except AIMissingResource:
            pass
        invoice = self.db.get_one(ReconciliationInvoice, anomaly.invoice_result_id)
        finding = {
            "code": anomaly.code,
            "field": anomaly.field,
            "message": anomaly.message,
            "expected": anomaly.expected,
            "actual": anomaly.actual,
            "difference": anomaly.difference,
            "invoice_number": invoice.invoice_number,
            "po_number": invoice.po_number,
            "supplier_code": invoice.supplier_code,
            "total_evidence_count": anomaly.evidence_count,
        }
        refs = anomaly.evidence[:12]
        sources = {
            s.document_id: s
            for s in self.db.scalars(
                select(ReconciliationSource).where(
                    ReconciliationSource.run_id == invoice.run_id,
                    ReconciliationSource.document_id.in_(
                        [r["document_id"] for r in refs]
                    ),
                )
            )
        }
        evidence = []
        for index, ref in enumerate(refs, 1):
            source = sources[ref["document_id"]]
            record = source.normalized_rows[ref["record_number"] - 1]
            if record["record_number"] != ref["record_number"]:
                raise AIInputError("Stored evidence reference is inconsistent")
            evidence.append(
                {
                    "evidence_id": index,
                    **ref,
                    "document_type": source.document_type,
                    "data": record["data"],
                }
            )
        self.db.rollback()
        result = explain(self.provider, finding, evidence)
        record_id = self.db.scalar(
            insert(AnomalyExplanation)
            .values(
                anomaly_id=anomaly_id,
                suggestions=[
                    item.model_dump(mode="json") for item in result.output.suggestions
                ],
                evidence=evidence,
                usage=result.usage.model_dump(mode="json"),
            )
            .on_conflict_do_nothing(index_elements=["anomaly_id"])
            .returning(AnomalyExplanation.id)
        )
        record = self.explanation(anomaly_id)
        if record_id is not None and actor_id is not None:
            record_event(
                self.db, actor_id, "EXPLANATION_CREATED", "explanation", record_id
            )
        self.db.commit()
        return record, record_id is not None
