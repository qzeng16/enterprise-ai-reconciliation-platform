from fastapi import APIRouter, Depends

from app.api.dependencies_auth import get_current_user
from app.api.v1.ai import router as ai_router
from app.api.v1.auth import router as auth_router
from app.api.v1.documents import router as documents_router
from app.api.v1.jobs import router as jobs_router
from app.api.v1.operations import router as operations_router
from app.api.v1.reconciliations import router as reconciliations_router
from app.api.v1.reviews import router as reviews_router
from app.core.config import settings

api_router = APIRouter()


@api_router.get("/info", tags=["System"])
def get_application_info() -> dict:
    return {
        "name": settings.app_name,
        "version": settings.app_version,
        "environment": settings.app_env,
    }


api_router.include_router(documents_router, dependencies=[Depends(get_current_user)])
api_router.include_router(
    reconciliations_router, dependencies=[Depends(get_current_user)]
)
api_router.include_router(ai_router, dependencies=[Depends(get_current_user)])
api_router.include_router(jobs_router, dependencies=[Depends(get_current_user)])
api_router.include_router(auth_router)
api_router.include_router(reviews_router, dependencies=[Depends(get_current_user)])

api_router.include_router(operations_router)
