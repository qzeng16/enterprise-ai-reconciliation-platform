import logging

from fastapi import FastAPI, HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.observability import RequestTelemetryMiddleware
from app.db.session import engine

logger = logging.getLogger(__name__)

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    debug=settings.debug,
)
app.add_middleware(RequestTelemetryMiddleware)


@app.get("/", tags=["System"])
def root() -> dict:
    return {
        "message": "Enterprise AI Reconciliation Platform API",
        "version": settings.app_version,
    }


@app.get("/health/live", tags=["Health"])
def liveness_check() -> dict:
    return {"status": "alive"}


@app.get("/health/ready", tags=["Health"])
def readiness_check() -> dict:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.warning("Database readiness check failed")
        raise HTTPException(
            status_code=503,
            detail="Database unavailable",
        )

    return {
        "status": "ready",
        "database": "connected",
    }


app.include_router(api_router, prefix="/api/v1")
