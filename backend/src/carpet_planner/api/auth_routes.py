"""Authentication endpoints: login, logout, and current-user profile."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response

from carpet_planner.api.auth_deps import (
    CsrfProtectedPrincipal,
    CurrentPrincipal,
    DbSession,
    get_auth_settings,
    get_rate_limiter,
)
from carpet_planner.api.auth_schemas import (
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    MeResponse,
    UserSummaryResponse,
)
from carpet_planner.auth.rate_limiter import RateLimitExceededError
from carpet_planner.auth.rbac import Principal, get_role_permissions
from carpet_planner.auth.service import (
    InvalidCredentialsError,
    authenticate_and_create_session,
    revoke_session,
)
from carpet_planner.auth.tokens import derive_csrf_token

router = APIRouter(prefix="/api/v1", tags=["auth"])


def _build_user_summary(principal: Principal) -> UserSummaryResponse:
    return UserSummaryResponse(
        user_id=principal.user_id,
        company_id=principal.company_id,
        email=principal.email,
        full_name=principal.full_name,
        role=str(principal.role),
        site_ids=sorted(principal.allowed_site_ids, key=str),
        permissions=sorted(str(p) for p in get_role_permissions(principal.role)),
    )


@router.post("/auth/login", response_model=LoginResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DbSession,
) -> LoginResponse:
    """Verify credentials, enforce rate limiting, and set HttpOnly session cookie."""
    settings = get_auth_settings(request)
    rate_limiter = get_rate_limiter(request)
    client_ip = request.client.host if request.client is not None else "unknown"
    normalized_email = payload.email.strip().lower()

    try:
        rate_limiter.check(client_ip, normalized_email)
    except RateLimitExceededError as exc:
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts",
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc

    try:
        result = authenticate_and_create_session(
            db,
            email=payload.email,
            password=payload.password,
            settings=settings,
            company_id=payload.company_id,
        )
    except InvalidCredentialsError as exc:
        rate_limiter.record_failure(client_ip, normalized_email)
        raise HTTPException(status_code=401, detail="Invalid credentials") from exc

    rate_limiter.record_success(client_ip, normalized_email)
    response.set_cookie(
        key=settings.cookie_name,
        value=result.raw_session_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
        max_age=settings.session_ttl_seconds,
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=result.csrf_token,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
        max_age=settings.session_ttl_seconds,
    )
    return LoginResponse(
        user=_build_user_summary(result.principal),
        csrf_token=result.csrf_token,
        expires_at=result.expires_at,
    )


@router.post("/auth/logout", response_model=LogoutResponse)
def logout(
    request: Request,
    response: Response,
    principal: CsrfProtectedPrincipal,
    db: DbSession,
) -> LogoutResponse:
    """Revoke server-side session token, record audit log, and clear cookies."""
    settings = get_auth_settings(request)
    revoke_session(db, principal=principal)
    response.delete_cookie(
        key=settings.cookie_name,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )
    response.delete_cookie(
        key=settings.csrf_cookie_name,
        path="/",
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
    )
    return LogoutResponse(status="logged_out")


@router.get("/me", response_model=MeResponse)
def me(
    request: Request,
    principal: CurrentPrincipal,
) -> MeResponse:
    """Return authenticated principal scope, permissions, and derived CSRF token."""
    settings = get_auth_settings(request)
    csrf_token = derive_csrf_token(settings.csrf_secret, principal.session_token_hash)
    return MeResponse(
        user=_build_user_summary(principal),
        csrf_token=csrf_token,
    )
