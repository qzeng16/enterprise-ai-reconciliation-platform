import logging
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
)
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies_auth import Writer
from app.db.session import get_db
from app.integrations.storage.base import ObjectStorage
from app.integrations.storage.factory import storage
from app.models import Document
from app.parsers.csv_parser import CSVValidationError
from app.parsers.pdf_parser import PDFValidationError
from app.schemas.document import (
    DocumentPreview,
    DocumentResponse,
    DocumentType,
    DocumentUploadResponse,
    DocumentValidationResponse,
    ValidationErrorDetail,
)
from app.services.document_lifecycle import (
    DocumentLifecycleConflict,
    DocumentNotFound,
    archive_document,
)
from app.services.document_service import (
    MAX_FILE_SIZE,
    DocumentService,
    DocumentValidationError,
    ExtractionRequiredError,
    FileTooLargeError,
    UnsupportedFileError,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["Documents"])


def get_storage() -> ObjectStorage:
    return storage


DatabaseSession = Annotated[Session, Depends(get_db)]
StorageDependency = Annotated[ObjectStorage, Depends(get_storage)]


@router.post("", response_model=DocumentUploadResponse, status_code=201)
def upload_document(
    actor: Writer,
    db: DatabaseSession,
    file_storage: StorageDependency,
    file: Annotated[UploadFile, File()],
    document_type: Annotated[DocumentType, Form()],
):
    """Check CSV or text PDF structure and store the original file and its metadata."""
    try:
        document, count = DocumentService(db, file_storage).upload(
            filename=file.filename or "",
            document_type=document_type,
            content=file.file.read(MAX_FILE_SIZE + 1),
            actor_id=actor.id,
        )
    except UnsupportedFileError as exc:
        raise HTTPException(415, detail=str(exc)) from exc
    except FileTooLargeError as exc:
        raise HTTPException(413, detail=str(exc)) from exc
    except (DocumentValidationError, CSVValidationError, PDFValidationError) as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    except (OSError, SQLAlchemyError) as exc:
        logger.error("Document upload failed (%s)", type(exc).__name__)
        raise HTTPException(500, detail="Document upload failed") from exc

    result = DocumentResponse.model_validate(document)
    return DocumentUploadResponse(**result.model_dump(), row_count=count)


@router.get("", response_model=list[DocumentResponse])
def list_documents(
    db: DatabaseSession,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    statement = (
        select(Document)
        .where(Document.archived_at.is_(None))
        .order_by(Document.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return db.scalars(statement).all()


def find_document(document_id: int, db: DatabaseSession) -> Document:
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(404, detail="Document not found")
    return document


StoredDocument = Annotated[Document, Depends(find_document)]


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: int, actor: Writer, db: DatabaseSession):
    """Remove from active work without destroying historical evidence."""
    try:
        archive_document(db, document_id, actor.id)
    except DocumentNotFound as exc:
        db.rollback()
        raise HTTPException(404, detail=str(exc)) from exc
    except DocumentLifecycleConflict as exc:
        db.rollback()
        raise HTTPException(409, detail=str(exc)) from exc
    return Response(status_code=204)


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(document: StoredDocument):
    return document


@router.get("/{document_id}/preview", response_model=DocumentPreview)
def preview_document(
    document: StoredDocument,
    db: DatabaseSession,
    file_storage: StorageDependency,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
):
    """Return a bounded sample and the total number of data rows."""
    try:
        return DocumentService(db, file_storage).preview(document, limit)
    except ExtractionRequiredError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except (OSError, ValueError) as exc:
        logger.error("Cannot read document %s (%s)", document.id, type(exc).__name__)
        raise HTTPException(500, detail="Unable to read stored document") from exc


@router.get("/{document_id}/validation", response_model=DocumentValidationResponse)
def validate_document(
    document: StoredDocument,
    db: DatabaseSession,
    file_storage: StorageDependency,
):
    """Check business input fields without changing document state or importing rows."""
    try:
        result = DocumentService(db, file_storage).validate(document)
    except ExtractionRequiredError as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except (OSError, ValueError) as exc:
        logger.error(
            "Cannot validate document %s (%s)", document.id, type(exc).__name__
        )
        raise HTTPException(500, detail="Unable to validate stored document") from exc

    return DocumentValidationResponse(
        document_id=document.id,
        valid=result.valid,
        row_count=result.row_count,
        normalized_row_count=len(result.rows),
        error_count=result.error_count,
        errors=[ValidationErrorDetail.model_validate(issue) for issue in result.errors],
        errors_truncated=result.error_count > len(result.errors),
    )
