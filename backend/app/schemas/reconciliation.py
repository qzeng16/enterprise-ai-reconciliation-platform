from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from app.domain.reconciliation import AnomalyCode
from app.schemas.document import DocumentType

MAX_DOCUMENTS_PER_RUN = 20
DocumentId = Annotated[int, Field(strict=True, gt=0, le=2_147_483_647)]


class ReconciliationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_ids: list[DocumentId] = Field(
        min_length=1, max_length=MAX_DOCUMENTS_PER_RUN
    )

    @field_validator("document_ids")
    @classmethod
    def unique_documents(cls, value: list[int]) -> list[int]:
        if len(set(value)) != len(value):
            raise ValueError("Document IDs must be unique")
        return value


class RunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    engine_version: str
    status: Literal["COMPLETED"] = "COMPLETED"
    invoice_count: int
    matched_count: int
    anomaly_count: int
    created_at: datetime

    @computed_field
    @property
    def exception_count(self) -> int:
        return self.invoice_count - self.matched_count


class SourceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    position: int
    document_id: int
    filename: str
    document_type: DocumentType
    checksum: str
    row_count: int


class RunDetail(RunResponse):
    sources: list[SourceResponse]


class SourceRecord(BaseModel):
    record_number: int
    data: dict


class SourceRecordsResponse(BaseModel):
    document_id: int
    row_count: int
    records: list[SourceRecord]


class InvoiceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    source_document_id: int
    position: int
    supplier_code: str
    invoice_number: str
    po_number: str
    matched: bool
    anomaly_count: int


class EvidenceResponse(BaseModel):
    document_id: int
    record_number: int


class AnomalyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    invoice_result_id: int
    code: AnomalyCode
    field: str
    message: str
    expected: str | None
    actual: str | None
    difference: str | None
    evidence: list[EvidenceResponse]
    evidence_count: int
