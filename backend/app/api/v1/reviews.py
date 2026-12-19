from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import select

from app.api.dependencies_auth import Admin, CurrentUser, Reporter, Reviewer
from app.api.v1.documents import DatabaseSession
from app.api.v1.reconciliations import Limit, Offset
from app.models.auth import AuditEvent
from app.models.reconciliation import ReconciliationAnomaly, ReconciliationInvoice
from app.models.review import AnomalyReview, BusinessReport
from app.schemas.review import (
    AuditResponse,
    ReportResponse,
    ReviewRequest,
    ReviewResponse,
)
from app.services import review_service

router = APIRouter(tags=["Reviews and Reports"])


def call(db, operation, *args):
    try:
        return operation(db, *args)
    except review_service.ReviewNotFound as exc:
        db.rollback()
        raise HTTPException(404, detail=str(exc)) from exc
    except review_service.ReviewConflict as exc:
        db.rollback()
        raise HTTPException(409, detail=str(exc)) from exc


@router.post(
    "/anomalies/{anomaly_id}/review", response_model=ReviewResponse, status_code=201
)
def review(
    anomaly_id: int,
    body: ReviewRequest,
    actor: Reviewer,
    db: DatabaseSession,
    response: Response,
):
    record, created = call(
        db, review_service.review_anomaly, anomaly_id, actor.id, body
    )
    if not created:
        response.status_code = 200
    return record


@router.get("/anomalies/{anomaly_id}/review", response_model=ReviewResponse)
def get_review(anomaly_id: int, actor: CurrentUser, db: DatabaseSession):
    return call(db, review_service.get_review, anomaly_id)


@router.get("/reconciliations/{run_id}/reviews", response_model=list[ReviewResponse])
def list_reviews(
    run_id: int,
    actor: CurrentUser,
    db: DatabaseSession,
    offset: Offset = 0,
    limit: Limit = 20,
):
    call(db, review_service.find_run, run_id)
    return db.scalars(
        select(AnomalyReview)
        .join(ReconciliationAnomaly)
        .join(ReconciliationInvoice)
        .where(ReconciliationInvoice.run_id == run_id)
        .order_by(AnomalyReview.id)
        .offset(offset)
        .limit(limit)
    ).all()


@router.get("/reconciliations/{run_id}/review-summary")
def summary(run_id: int, actor: CurrentUser, db: DatabaseSession):
    return call(db, review_service.review_summary, run_id)


@router.post(
    "/reconciliations/{run_id}/reports", response_model=ReportResponse, status_code=201
)
def create_report(run_id: int, actor: Reporter, db: DatabaseSession):
    return call(db, review_service.create_report, run_id, actor.id)


@router.get("/reconciliations/{run_id}/reports", response_model=list[ReportResponse])
def list_reports(
    run_id: int,
    actor: CurrentUser,
    db: DatabaseSession,
    offset: Offset = 0,
    limit: Limit = 20,
):
    call(db, review_service.find_run, run_id)
    return db.scalars(
        select(BusinessReport)
        .where(BusinessReport.run_id == run_id)
        .order_by(BusinessReport.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()


@router.get("/reports/{report_id}", response_model=ReportResponse)
def get_report(report_id: int, actor: CurrentUser, db: DatabaseSession):
    report = db.get(BusinessReport, report_id)
    if report is None:
        raise HTTPException(404, detail="Report not found")
    return report


@router.get("/audit-events", response_model=list[AuditResponse])
def audit_events(
    actor: Admin,
    db: DatabaseSession,
    action: str | None = None,
    offset: Offset = 0,
    limit: Limit = 20,
):
    stmt = select(AuditEvent)
    if action is not None:
        stmt = stmt.where(AuditEvent.action == action)
    return db.scalars(
        stmt.order_by(AuditEvent.id.desc()).offset(offset).limit(limit)
    ).all()
