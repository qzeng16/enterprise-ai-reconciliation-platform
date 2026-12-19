from fastapi import APIRouter

from app.api.v1.ai import router as ai_router
from app.api.v1.documents import router as documents_router
from app.api.v1.jobs import router as jobs_router
from app.api.v1.reconciliations import router as reconciliations_router
from app.core.config import settings

api_router = APIRouter()


@api_router.get("/info", tags=["System"])
def get_application_info() -> dict:
    return {
        "name": settings.app_name,
        "version": settings.app_version,
        "environment": settings.app_env,
    }


api_router.include_router(documents_router)
api_router.include_router(reconciliations_router)
api_router.include_router(ai_router)
api_router.include_router(jobs_router)
