import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies_auth import Writer
from app.api.v1.documents import DatabaseSession, StorageDependency
from app.domain.reconciliation import AnomalyCode, ReconciliationInputError
from app.models.reconciliation import (
    ReconciliationAnomaly,
    ReconciliationInvoice,
    ReconciliationRun,
    ReconciliationSource,
)
from app.schemas.reconciliation import (
    AnomalyResponse,
    InvoiceResponse,
    ReconciliationRequest,
    RunDetail,
    RunResponse,
    SourceRecordsResponse,
    SourceResponse,
)
from app.services.reconciliation_service import (
    InvalidRunInput,
    MissingDocumentError,
    ReconciliationService,
    SourceIntegrityError,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/reconciliations", tags=["Reconciliations"])
Offset = Annotated[int, Query(ge=0, le=2_147_483_647)]
Limit = Annotated[int, Query(ge=1, le=100)]


@router.post(
    "",
    response_model=RunResponse,
    status_code=201,
    responses={
        200: {"model": RunResponse, "description": "Identical completed input reused"}
    },
)
def create_run(
    body: ReconciliationRequest,
    actor: Writer,
    db: DatabaseSession,
    file_storage: StorageDependency,
    response: Response,
):
    try:
        run, created = ReconciliationService(db, file_storage).create(
            body.document_ids, actor_id=actor.id
        )
    except MissingDocumentError as exc:
        db.rollback()
        raise HTTPException(404, detail=str(exc)) from exc
    except InvalidRunInput as exc:
        db.rollback()
        raise HTTPException(422, detail=exc.detail) from exc
    except ReconciliationInputError as exc:
        db.rollback()
        raise HTTPException(422, detail=str(exc)) from exc
    except (SourceIntegrityError, SQLAlchemyError, RuntimeError) as exc:
        db.rollback()
        logger.error("Reconciliation failed (%s)", type(exc).__name__)
        raise HTTPException(500, detail="Reconciliation failed") from exc
    if not created:
        response.status_code = 200
    return run


def _find_run(run_id: int, db: DatabaseSession) -> ReconciliationRun:
    run = db.get(ReconciliationRun, run_id)
    if run is None:
        raise HTTPException(404, detail="Reconciliation run not found")
    return run


@router.get("", response_model=list[RunResponse])
def list_runs(db: DatabaseSession, offset: Offset = 0, limit: Limit = 20):
    return db.scalars(
        select(ReconciliationRun)
        .order_by(ReconciliationRun.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()


@router.get("/{run_id}", response_model=RunDetail)
def get_run(run_id: int, db: DatabaseSession):
    run = _find_run(run_id, db)
    sources = db.scalars(
        select(ReconciliationSource)
        .where(ReconciliationSource.run_id == run_id)
        .order_by(ReconciliationSource.position)
    ).all()
    return RunDetail(
        **RunResponse.model_validate(run).model_dump(exclude={"exception_count"}),
        sources=[SourceResponse.model_validate(source) for source in sources],
    )


@router.get("/{run_id}/results", response_model=list[InvoiceResponse])
def list_results(
    run_id: int,
    db: DatabaseSession,
    matched: bool | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
):
    _find_run(run_id, db)
    stmt = select(ReconciliationInvoice).where(ReconciliationInvoice.run_id == run_id)
    if matched is not None:
        stmt = stmt.where(ReconciliationInvoice.matched == matched)
    return db.scalars(
        stmt.order_by(ReconciliationInvoice.position).offset(offset).limit(limit)
    ).all()


@router.get("/{run_id}/anomalies", response_model=list[AnomalyResponse])
def list_anomalies(
    run_id: int,
    db: DatabaseSession,
    code: AnomalyCode | None = None,
    invoice_result_id: Annotated[int | None, Query(gt=0)] = None,
    offset: Offset = 0,
    limit: Limit = 20,
):
    _find_run(run_id, db)
    stmt = (
        select(ReconciliationAnomaly)
        .join(ReconciliationInvoice)
        .where(ReconciliationInvoice.run_id == run_id)
    )
    if code is not None:
        stmt = stmt.where(ReconciliationAnomaly.code == code.value)
    if invoice_result_id is not None:
        stmt = stmt.where(ReconciliationAnomaly.invoice_result_id == invoice_result_id)
    return db.scalars(
        stmt.order_by(ReconciliationAnomaly.id).offset(offset).limit(limit)
    ).all()


@router.get(
    "/{run_id}/sources/{document_id}/records", response_model=SourceRecordsResponse
)
def source_records(
    run_id: int,
    document_id: int,
    db: DatabaseSession,
    offset: Offset = 0,
    limit: Limit = 20,
):
    _find_run(run_id, db)
    source = db.scalar(
        select(ReconciliationSource).where(
            ReconciliationSource.run_id == run_id,
            ReconciliationSource.document_id == document_id,
        )
    )
    if source is None:
        raise HTTPException(404, detail="Source not found in this run")
    return SourceRecordsResponse(
        document_id=document_id,
        row_count=source.row_count,
        records=source.normalized_rows[offset : offset + limit],
    )
