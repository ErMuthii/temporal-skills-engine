"""Verify Clerk sessions before serving user or admin API routes."""

from typing import Annotated

from clerk_backend_api.security import AuthenticateRequestOptions, authenticate_request
from fastapi import Depends, HTTPException, Request

from skillgap.core.config import settings


def require_user(request: Request) -> str:
    if not settings.clerk_secret_key and not settings.clerk_jwt_key:
        raise HTTPException(503, "Authentication is not configured on the server")
    try:
        state = authenticate_request(
            request,
            AuthenticateRequestOptions(
                secret_key=settings.clerk_secret_key or None,
                jwt_key=settings.clerk_jwt_key or None,
                authorized_parties=settings.clerk_authorized_parties,
                accepts_token=["session_token"],
            ),
        )
    except Exception as error:
        raise HTTPException(503, "Authentication verification is unavailable") from error
    subject = state.payload.get("sub") if state.payload else None
    if not state.is_signed_in or not isinstance(subject, str) or not subject:
        raise HTTPException(401, "Sign in to continue")
    return subject


UserId = Annotated[str, Depends(require_user)]


def require_admin(user_id: UserId) -> str:
    if user_id not in settings.admin_clerk_user_ids:
        raise HTTPException(403, "Administrator access required")
    return user_id
