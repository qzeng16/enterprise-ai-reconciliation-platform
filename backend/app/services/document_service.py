import hashlib
import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.ai_workflow import normalize_candidate
from app.domain.normalization import NormalizationResult, normalize_csv
from app.integrations.storage.base import ObjectStorage
from app.models import Document
from app.models.ai import DocumentExtraction
from app.parsers.csv_parser import iter_csv_rows
from app.parsers.pdf_parser import parse_pdf_text
from app.schemas.document import DocumentPreview, DocumentType
from app.services.audit import record_event

logger = logging.getLogger(__name__)
MAX_FILE_SIZE = 20 * 1024 * 1024


class DocumentValidationError(ValueError):
    pass


class FileTooLargeError(DocumentValidationError):
    pass


class UnsupportedFileError(DocumentValidationError):
    pass


class ExtractionRequiredError(ValueError):
    pass


class DocumentService:
    def __init__(self, db: Session, storage: ObjectStorage):
        self.db = db
        self.storage = storage

    def upload(
        self,
        filename: str,
        document_type: DocumentType,
        content: bytes,
        actor_id: int | None = None,
    ) -> tuple[Document, int]:
        filename = Path(filename.replace("\\", "/")).name
        if not filename or len(filename) > 255 or not filename.isprintable():
            raise DocumentValidationError("Invalid filename")
        suffix = Path(filename).suffix.lower()
        if suffix not in {".csv", ".pdf"}:
            raise UnsupportedFileError("Only CSV and PDF files are supported")
        if not content:
            raise DocumentValidationError("File is empty")
        if len(content) > MAX_FILE_SIZE:
            raise FileTooLargeError("File exceeds the 20 MiB limit")

        if suffix == ".pdf":
            parse_pdf_text(content)
            row_count = 0  # Business rows require an accepted extraction.
        else:
            row_count = sum(1 for _ in iter_csv_rows(content))
        document = Document(
            filename=filename,
            document_type=document_type.value,
            content_type="application/pdf" if suffix == ".pdf" else "text/csv",
            file_size=len(content),
            checksum=hashlib.sha256(content).hexdigest(),
            status="UPLOADED" if suffix == ".pdf" else "PARSED",
        )
        key = self.storage.save(content, suffix=suffix)
        document.storage_key = key
        try:
            self.db.add(document)
            self.db.flush()
            if actor_id is not None:
                record_event(
                    self.db, actor_id, "DOCUMENT_UPLOADED", "document", document.id
                )
                self.db.flush()
        except Exception:
            try:
                self.db.rollback()
            finally:
                try:
                    self.storage.delete(key)
                except OSError:
                    logger.error("Could not remove orphaned upload %s", key)
            raise

        # A lost commit acknowledgement can leave a committed row. Keep the
        # source in that case so a database record never loses its evidence.
        try:
            self.db.commit()
        except Exception:
            self.db.rollback()
            logger.error("Verify upload after commit error for storage key %s", key)
            raise
        return document, row_count

    def read_verified_content(self, document: Document) -> bytes:
        content = self.storage.read(document.storage_key, MAX_FILE_SIZE + 1)
        if (
            len(content) != document.file_size
            or hashlib.sha256(content).hexdigest() != document.checksum
        ):
            raise ValueError("Stored CSV does not match metadata")

        return content

    def validate(self, document: Document) -> NormalizationResult:
        content = self.read_verified_content(document)
        kind = DocumentType(document.document_type)
        if document.content_type == "application/pdf":
            extraction = self.db.scalar(
                select(DocumentExtraction).where(
                    DocumentExtraction.document_id == document.id,
                    DocumentExtraction.status == "ACCEPTED",
                )
            )
            if extraction is None:
                raise ExtractionRequiredError("PDF requires an accepted extraction")
            if extraction.checksum != document.checksum:
                raise ValueError("Extraction does not match the stored PDF")
            return normalize_candidate(
                [r["data"] for r in extraction.normalized_rows], kind
            )
        return normalize_csv(content, kind)

    def preview(self, document: Document, limit: int) -> DocumentPreview:
        if document.content_type == "application/pdf":
            result = self.validate(document)
            rows = [r.data.model_dump(mode="json") for r in result.rows[:limit]]
            return DocumentPreview(
                document_id=document.id,
                row_count=result.row_count,
                columns=list(rows[0]),
                rows=[{k: str(v) for k, v in r.items()} for r in rows],
            )
        content = self.read_verified_content(document)
        rows = []
        count = 0
        for count, row in enumerate(iter_csv_rows(content), start=1):
            if count <= limit:
                rows.append(row)
        return DocumentPreview(
            document_id=document.id,
            row_count=count,
            columns=list(rows[0]),
            rows=rows,
        )
