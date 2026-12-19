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


class DocumentUploadResponse(DocumentResponse):
    row_count: int


class DocumentPreview(BaseModel):
    document_id: int
    row_count: int
    columns: list[str]
    rows: list[dict[str, str]]
