"""Local-development AI endpoints. Provider access requires explicit opt-in."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies_auth import Reviewer, Writer
from app.api.v1.documents import DatabaseSession, StorageDependency
from app.integrations.llm.provider import (
    AIInvalidOutput,
    AIProviderError,
    AIUnavailable,
    LLMProvider,
    build_provider,
)
from app.schemas.ai import (
    ExplanationResponse,
    ExtractionResponse,
    ExtractionReview,
    PDFTextResponse,
)
from app.services.ai_service import (
    AIConflict,
    AIInputError,
    AIMissingResource,
    AIService,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["AI"])


def get_provider() -> LLMProvider:
    return build_provider()


def get_service(
    db: DatabaseSession,
    storage: StorageDependency,
    provider: Annotated[LLMProvider, Depends(get_provider)],
) -> AIService:
    return AIService(db, storage, provider)


Service = Annotated[AIService, Depends(get_service)]


def call(service: AIService, operation, *args):
    try:
        return operation(*args)
    except AIMissingResource as exc:
        service.db.rollback()
        raise HTTPException(404, detail=str(exc)) from exc
    except AIConflict as exc:
        service.db.rollback()
        raise HTTPException(409, detail=str(exc)) from exc
    except AIUnavailable as exc:
        service.db.rollback()
        raise HTTPException(503, detail=str(exc)) from exc
    except (AIProviderError, AIInvalidOutput) as exc:
        service.db.rollback()
        logger.warning("AI request failed (%s)", type(exc).__name__)
        raise HTTPException(502, detail=str(exc)) from exc
    except (
        AIInputError,
        OSError,
        ValueError,
        SQLAlchemyError,
        KeyError,
        IndexError,
    ) as exc:
        service.db.rollback()
        logger.error("AI workflow failed (%s)", type(exc).__name__)
        raise HTTPException(500, detail="AI workflow failed") from exc


@router.get("/documents/{document_id}/pdf-text", response_model=PDFTextResponse)
def pdf_text(document_id: int, service: Service):
    return PDFTextResponse(
        document_id=document_id,
        pages=list(call(service, service.pdf_text, document_id)),
    )


@router.post(
    "/documents/{document_id}/extraction",
    response_model=ExtractionResponse,
    status_code=201,
    responses={200: {"model": ExtractionResponse}},
)
def create_extraction(
    document_id: int, service: Service, response: Response, actor: Writer
):
    record, created = call(service, service.create_extraction, document_id, actor.id)
    if not created:
        response.status_code = 200
    return record


@router.get("/documents/{document_id}/extraction", response_model=ExtractionResponse)
def get_extraction(document_id: int, service: Service):
    return call(service, service.extraction, document_id)


@router.post(
    "/documents/{document_id}/extraction/review", response_model=ExtractionResponse
)
def review_extraction(
    document_id: int, body: ExtractionReview, service: Service, actor: Reviewer
):
    return call(
        service, service.review_extraction, document_id, body.decision, actor.id
    )


@router.post(
    "/anomalies/{anomaly_id}/explanation",
    response_model=ExplanationResponse,
    status_code=201,
    responses={200: {"model": ExplanationResponse}},
)
def create_explanation(
    anomaly_id: int, service: Service, response: Response, actor: Writer
):
    record, created = call(service, service.create_explanation, anomaly_id, actor.id)
    if not created:
        response.status_code = 200
    return record


@router.get("/anomalies/{anomaly_id}/explanation", response_model=ExplanationResponse)
def get_explanation(anomaly_id: int, service: Service):
    return call(service, service.explanation, anomaly_id)
