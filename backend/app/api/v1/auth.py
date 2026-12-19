from fastapi import APIRouter, HTTPException, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy import select

from app.api.dependencies_auth import Admin, AuthConfig, CurrentUser, unauthorized
from app.api.v1.documents import DatabaseSession
from app.api.v1.reconciliations import Limit, Offset
from app.core.security import AuthNotConfigured, create_access_token, signing_key
from app.models.auth import User
from app.schemas.auth import (
    LoginRequest,
    PasswordChange,
    RegisterRequest,
    TokenResponse,
    UserResponse,
    UserUpdate,
)
from app.services import auth_service


class SensitiveRoute(APIRoute):
    def get_route_handler(self):
        route_handler = super().get_route_handler()

        async def handler(request):
            try:
                return await route_handler(request)
            except RequestValidationError as exc:
                # Never serialize raw password input from validation errors.
                errors = [
                    {key: error[key] for key in ("type", "loc", "msg")}
                    for error in exc.errors()
                ]
                return JSONResponse(status_code=422, content={"detail": errors})

        return handler


router = APIRouter(tags=["Authentication"], route_class=SensitiveRoute)


@router.post("/auth/register", status_code=202)
def register(body: RegisterRequest, db: DatabaseSession):
    auth_service.register(db, body)
    # Identical response for new and existing email addresses.
    return {"message": "If eligible, the account awaits administrator approval"}


@router.post("/auth/login", response_model=TokenResponse)
def login(
    body: LoginRequest, db: DatabaseSession, config: AuthConfig, response: Response
):
    try:
        signing_key(config)
        user = auth_service.authenticate(
            db, str(body.email), body.password.get_secret_value()
        )
        token = create_access_token(user, config)
    except AuthNotConfigured as exc:
        raise HTTPException(503, detail="Authentication is not configured") from exc
    except auth_service.InvalidCredentials as exc:
        raise unauthorized() from exc
    response.headers["Cache-Control"] = "no-store"
    return TokenResponse(
        access_token=token,
        expires_in=config.jwt_access_minutes * 60,
        user=UserResponse.model_validate(user),
    )


@router.get("/auth/me", response_model=UserResponse)
def me(user: CurrentUser, db: DatabaseSession):
    return db.get_one(User, user.id)


@router.post("/auth/logout", status_code=204)
def logout(user: CurrentUser, db: DatabaseSession):
    try:
        auth_service.revoke_tokens(db, user.id, user.token_version)
    except auth_service.InvalidCredentials as exc:
        raise unauthorized() from exc
    return Response(status_code=204)


@router.post("/auth/change-password", status_code=204)
def change_password(body: PasswordChange, user: CurrentUser, db: DatabaseSession):
    try:
        auth_service.change_password(
            db,
            user.id,
            user.token_version,
            body.current_password.get_secret_value(),
            body.new_password.get_secret_value(),
        )
    except auth_service.InvalidCredentials as exc:
        raise unauthorized() from exc
    return Response(status_code=204)


@router.get("/users", response_model=list[UserResponse])
def users(admin: Admin, db: DatabaseSession, offset: Offset = 0, limit: Limit = 20):
    return db.scalars(
        select(User).order_by(User.id.desc()).offset(offset).limit(limit)
    ).all()


@router.patch("/users/{user_id}", response_model=UserResponse)
def update_user(user_id: int, body: UserUpdate, admin: Admin, db: DatabaseSession):
    try:
        return auth_service.update_user(db, admin.id, user_id, body)
    except auth_service.UserNotFound as exc:
        db.rollback()
        raise HTTPException(404, detail=str(exc)) from exc
    except auth_service.UserConflict as exc:
        db.rollback()
        raise HTTPException(409, detail=str(exc)) from exc
