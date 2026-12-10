from fastapi import FastAPI

from app.api.v1.router import api_router
from app.core.config import settings

app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    debug=settings.debug,
)


@app.get("/", tags=["System"])
def root() -> dict:
    return {
        "message": "Enterprise AI Reconciliation Platform API",
        "version": settings.app_version,
    }


@app.get("/health/live", tags=["Health"])
def liveness_check() -> dict:
    return {"status": "alive"}


app.include_router(api_router, prefix="/api/v1")
