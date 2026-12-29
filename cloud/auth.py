"""Supabase Auth JWT verification for FlowBack Cloud API."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable, Optional

import httpx
from fastapi import Header, HTTPException, status


@dataclass
class AuthenticatedUser:
    user_id: str
    email: Optional[str] = None
    access_token: str = ""


TokenVerifier = Callable[[str], AuthenticatedUser]


def verify_supabase_token(token: str) -> AuthenticatedUser:
    """Verify a Supabase access JWT via Supabase Auth /auth/v1/user."""
    supabase_url = os.getenv("SUPABASE_URL", "").rstrip("/")
    supabase_anon_key = os.getenv("SUPABASE_ANON_KEY", "").strip()
    if not supabase_url or not supabase_anon_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase Auth environment variables are not configured.",
        )

    try:
        res = httpx.get(
            f"{supabase_url}/auth/v1/user",
            headers={
                "Authorization": f"Bearer {token}",
                "apikey": supabase_anon_key,
            },
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Auth verification failed: {exc}",
        ) from exc

    if res.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Supabase session token.",
        )

    data = res.json()
    return AuthenticatedUser(
        user_id=str(data["id"]),
        email=data.get("email"),
        access_token=token,
    )


def build_auth_dependency(verifier: Optional[TokenVerifier] = None):
    verify_fn = verifier or verify_supabase_token

    def _require_user(authorization: Optional[str] = Header(default=None)) -> AuthenticatedUser:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing Bearer access token.",
            )
        token = authorization[7:].strip()
        if not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Empty Bearer access token.",
            )
        return verify_fn(token)

    return _require_user
