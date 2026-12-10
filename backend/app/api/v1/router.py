from fastapi import APIRouter

from app.core.config import settings

api_router = APIRouter()


@api_router.get("/info", tags=["System"])
def get_application_info() -> dict:
    return {
        "name": settings.app_name,
        "version": settings.app_version,
        "environment": settings.app_env,
    }
