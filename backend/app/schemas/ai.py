"""Strict provider contracts; business validation is performed separately."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict


class StrictOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ExtractedField(StrictOutput):
    name: str
    value: str
    page_number: int
    quote: str


class ExtractedRow(StrictOutput):
    fields: list[ExtractedField]


class ExtractionOutput(StrictOutput):
    rows: list[ExtractedRow]


class Hypothesis(StrictOutput):
    hypothesis: str
    evidence_ids: list[int]
    recommended_action: str


class ExplanationOutput(StrictOutput):
    suggestions: list[Hypothesis]


class ExtractionReview(StrictOutput):
    decision: Literal["ACCEPT", "REJECT"]


class AIUsage(BaseModel):
    provider: str
    model: str
    prompt_version: str
    response_id: str
    input_tokens: int
    output_tokens: int
    latency_ms: int


class ExtractionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    document_id: int
    status: Literal["PENDING_REVIEW", "ACCEPTED", "REJECTED"]
    normalized_rows: list[dict]
    evidence: list[dict]
    usage: AIUsage
    created_at: datetime
    reviewed_at: datetime | None
    reviewed_by: int | None


class ExplanationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    anomaly_id: int
    suggestions: list[Hypothesis]
    evidence: list[dict]
    usage: AIUsage
    created_at: datetime


class PDFTextResponse(BaseModel):
    document_id: int
    pages: list[str]
