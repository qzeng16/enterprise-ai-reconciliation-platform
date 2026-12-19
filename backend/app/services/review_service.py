"""Human-in-the-loop decisions and immutable deterministic report snapshots."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.ai import AnomalyExplanation
from app.models.reconciliation import (
    ReconciliationAnomaly,
    ReconciliationInvoice,
    ReconciliationRun,
)
from app.models.review import AnomalyReview, BusinessReport
from app.schemas.review import ReviewRequest
from app.services.audit import record_event


class ReviewNotFound(ValueError):
    pass


class ReviewConflict(ValueError):
    pass


def get_review(db: Session, anomaly_id: int) -> AnomalyReview:
    review = db.scalar(
        select(AnomalyReview).where(AnomalyReview.anomaly_id == anomaly_id)
    )
    if review is None:
        raise ReviewNotFound("Anomaly review not found")
    return review


def review_anomaly(
    db: Session, anomaly_id: int, actor_id: int, body: ReviewRequest
) -> tuple[AnomalyReview, bool]:
    # Serialize final decisions for this anomaly.
    anomaly = db.scalar(
        select(ReconciliationAnomaly)
        .where(ReconciliationAnomaly.id == anomaly_id)
        .with_for_update()
    )
    if anomaly is None:
        raise ReviewNotFound("Anomaly not found")
    existing = db.scalar(
        select(AnomalyReview).where(AnomalyReview.anomaly_id == anomaly_id)
    )
    if existing is not None:
        if (
            existing.reviewer_id == actor_id
            and existing.decision == body.decision
            and existing.note == body.note
            and existing.explanation_id == body.explanation_id
        ):
            return existing, False
        raise ReviewConflict("Anomaly has already received a final review")
    if body.explanation_id is not None:
        explanation = db.get(AnomalyExplanation, body.explanation_id)
        if explanation is None or explanation.anomaly_id != anomaly_id:
            raise ReviewConflict("Explanation does not belong to this anomaly")
    review = AnomalyReview(
        anomaly_id=anomaly_id, reviewer_id=actor_id, **body.model_dump()
    )
    db.add(review)
    db.flush()
    record_event(
        db,
        actor_id,
        "ANOMALY_REVIEWED",
        "anomaly",
        anomaly_id,
        {
            "review_id": review.id,
            "decision": body.decision,
            "explanation_id": body.explanation_id,
        },
    )
    db.commit()
    return review, True


def find_run(db: Session, run_id: int) -> ReconciliationRun:
    run = db.get(ReconciliationRun, run_id)
    if run is None:
        raise ReviewNotFound("Reconciliation run not found")
    return run


def review_summary(db: Session, run_id: int) -> dict:
    run = find_run(db, run_id)
    # A single SQL statement gives consistent counts and label groups.
    rows = db.execute(
        select(ReconciliationAnomaly.code, AnomalyReview.decision, func.count())
        .select_from(ReconciliationAnomaly)
        .join(
            ReconciliationInvoice,
            ReconciliationInvoice.id == ReconciliationAnomaly.invoice_result_id,
        )
        .outerjoin(AnomalyReview, AnomalyReview.anomaly_id == ReconciliationAnomaly.id)
        .where(ReconciliationInvoice.run_id == run_id)
        .group_by(ReconciliationAnomaly.code, AnomalyReview.decision)
    ).all()
    counts = {"PENDING": 0, "ACCEPT": 0, "REJECT": 0}
    codes = {}
    for code, decision, count in rows:
        counts[decision or "PENDING"] += count
        codes[code] = codes.get(code, 0) + count
    return {
        "run_id": run.id,
        "invoice_count": run.invoice_count,
        "matched_count": run.matched_count,
        "exception_count": run.invoice_count - run.matched_count,
        "anomaly_count": run.anomaly_count,
        "anomaly_counts_by_code": dict(sorted(codes.items())),
        "review_counts": counts,
    }


def create_report(db: Session, run_id: int, actor_id: int) -> BusinessReport:
    summary = review_summary(db, run_id)
    # A bounded summary, not an unbounded export or a model-generated financial claim.
    snapshot = {
        **summary,
        "summary": (
            f"{summary['matched_count']} of {summary['invoice_count']} invoice "
            f"submissions matched. {summary['anomaly_count']} findings were detected; "
            f"{summary['review_counts']['PENDING']} await review."
        ),
    }
    report = BusinessReport(run_id=run_id, generated_by=actor_id, snapshot=snapshot)
    db.add(report)
    db.flush()
    record_event(
        db, actor_id, "REPORT_CREATED", "report", report.id, {"run_id": run_id}
    )
    db.commit()
    return report
