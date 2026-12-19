from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.reconciliation import DocumentId, ReconciliationRequest


class JobKind(StrEnum):
    EXTRACT = "EXTRACT"
    RECONCILE = "RECONCILE"
    EXPLAIN = "EXPLAIN"


class JobStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    RETRY_WAIT = "RETRY_WAIT"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class ExtractJob(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["EXTRACT"]
    document_id: DocumentId


class ReconcileJob(ReconciliationRequest):
    kind: Literal["RECONCILE"]


class ExplainJob(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["EXPLAIN"]
    anomaly_id: DocumentId


JobRequest = Annotated[
    ExtractJob | ReconcileJob | ExplainJob, Field(discriminator="kind")
]


class JobResult(BaseModel):
    resource_type: Literal["extraction", "reconciliation", "explanation"]
    resource_id: int


class JobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    created_by: int | None
    requested_by: int | None
    kind: JobKind
    payload: dict
    status: JobStatus
    attempt_count: int
    total_attempts: int
    max_attempts: int
    manual_retry_count: int
    result: JobResult | None
    error_code: str | None
    error_message: str | None
    available_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime
