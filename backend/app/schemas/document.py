from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class DocumentType(StrEnum):
    PURCHASE_ORDER = "PURCHASE_ORDER"
    GOODS_RECEIPT = "GOODS_RECEIPT"
    INVOICE = "INVOICE"


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    filename: str
    document_type: DocumentType
    content_type: str
    file_size: int
    checksum: str
    status: str
    created_at: datetime
    archived_at: datetime | None = None


class DocumentUploadResponse(DocumentResponse):
    row_count: int


class DocumentPreview(BaseModel):
    document_id: int
    row_count: int
    columns: list[str]
    rows: list[dict[str, str]]


class ValidationErrorDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    field: str
    record_number: int | None
    message: str


class DocumentValidationResponse(BaseModel):
    document_id: int
    valid: bool
    row_count: int
    normalized_row_count: int
    error_count: int
    errors: list[ValidationErrorDetail]
    errors_truncated: bool
