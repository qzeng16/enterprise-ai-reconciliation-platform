import hashlib
import logging
from pathlib import Path

from sqlalchemy.orm import Session

from app.integrations.storage.local import LocalStorage
from app.models import Document
from app.parsers.csv_parser import iter_csv_rows
from app.schemas.document import DocumentPreview, DocumentType

logger = logging.getLogger(__name__)
MAX_FILE_SIZE = 20 * 1024 * 1024


class DocumentValidationError(ValueError):
    pass


class FileTooLargeError(DocumentValidationError):
    pass


class UnsupportedFileError(DocumentValidationError):
    pass


class DocumentService:
    def __init__(self, db: Session, storage: LocalStorage):
        self.db = db
        self.storage = storage

    def upload(
        self, filename: str, document_type: DocumentType, content: bytes
    ) -> tuple[Document, int]:
        filename = Path(filename.replace("\\", "/")).name
        if not filename or len(filename) > 255 or not filename.isprintable():
            raise DocumentValidationError("Invalid filename")
        if Path(filename).suffix.lower() != ".csv":
            raise UnsupportedFileError("Only CSV files are currently supported")
        if not content:
            raise DocumentValidationError("File is empty")
        if len(content) > MAX_FILE_SIZE:
            raise FileTooLargeError("File exceeds the 20 MiB limit")

        row_count = sum(1 for _ in iter_csv_rows(content))
        document = Document(
            filename=filename,
            document_type=document_type.value,
            content_type="text/csv",
            file_size=len(content),
            checksum=hashlib.sha256(content).hexdigest(),
            status="PARSED",
        )
        key = self.storage.save(content)
        document.storage_key = key
        try:
            self.db.add(document)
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

    def preview(self, document: Document, limit: int) -> DocumentPreview:
        content = self.storage.read(document.storage_key, MAX_FILE_SIZE + 1)
        if (
            len(content) != document.file_size
            or hashlib.sha256(content).hexdigest() != document.checksum
        ):
            raise ValueError("Stored CSV does not match metadata")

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
