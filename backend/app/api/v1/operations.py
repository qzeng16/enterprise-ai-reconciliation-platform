from fastapi import APIRouter, HTTPException, Response
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies_auth import Admin
from app.api.v1.documents import DatabaseSession
from app.core.observability import event
from app.services.operations import operations_snapshot

router = APIRouter(prefix="/ops", tags=["Operations"])


@router.get("/metrics")
def metrics(admin: Admin, db: DatabaseSession, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    try:
        return operations_snapshot(db)
    except SQLAlchemyError as exc:
        event("metrics_unavailable", error_type=type(exc).__name__)
        raise HTTPException(503, detail="Metrics unavailable") from exc
