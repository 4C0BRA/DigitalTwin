"""
auth.py — JWT Authentication
=============================
Supplement A §3.3 — verbatim implementation.

JWT_SECRET  → ENV (never hardcoded)
JWT_ALGORITHM  = HS256
JWT_EXPIRE_SECONDS = 3600

Roles: admin | dispatcher | driver
PATCH /thresholds → admin only (HTTP 403 otherwise)
All other protected endpoints → any valid JWT.

Credentials from ENV:
  ADMIN_USERNAME / ADMIN_PASSWORD  → admin role
  (Future: expand with per-user DB table; for hackathon, ENV is sufficient)
"""
from __future__ import annotations
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Annotated, Optional

from fastapi import Depends, Header, HTTPException, status
from jose import JWTError, jwt
from pydantic import BaseModel

log = logging.getLogger("api.auth")

# ─── Config ───────────────────────────────────────────────────────────────────

def _require_env(key: str, default: Optional[str] = None) -> str:
    val = os.environ.get(key, default)
    if val is None:
        raise RuntimeError(f"Required ENV variable {key} is not set")
    return val

JWT_ALGORITHM      = "HS256"
JWT_EXPIRE_SECONDS = 3600

def _get_secret() -> str:
    """§PARTIAL#3: JWT_SECRET MUST come from ENV. No fallback — fail fast if missing."""
    val = os.environ.get("JWT_SECRET")
    if not val:
        raise RuntimeError(
            "JWT_SECRET environment variable is not set. "
            "Set it in .env or via docker-compose:\n"
            "  JWT_SECRET=<at-least-32-random-chars>"
        )
    return val


# ─── Schemas ──────────────────────────────────────────────────────────────────

class TokenRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type:   str = "bearer"
    expires_in:   int = JWT_EXPIRE_SECONDS
    role:         str


# ─── Token creation (§3.3 verbatim) ──────────────────────────────────────────

def create_token(username: str, role: str) -> str:
    """Supplement §3.3 — create_token implementation, verbatim."""
    payload = {
        "sub":  username,
        "role": role,
        "exp":  datetime.now(timezone.utc) + timedelta(seconds=JWT_EXPIRE_SECONDS),
        "iat":  datetime.now(timezone.utc),
    }
    return jwt.encode(payload, _get_secret(), algorithm=JWT_ALGORITHM)


def verify_token(token: str) -> dict:
    """Supplement §3.3 — verify_token. Raises JWTError if invalid/expired."""
    return jwt.decode(token, _get_secret(), algorithms=[JWT_ALGORITHM])


# ─── Credential validation ────────────────────────────────────────────────────

def authenticate(username: str, password: str) -> Optional[str]:
    """
    Returns role string if credentials valid, None otherwise.
    Credentials come from ENV — §3.3 pattern.
    """
    admin_user = os.environ.get("ADMIN_USERNAME", "admin")
    admin_pass = os.environ.get("ADMIN_PASSWORD", "admin")

    if username == admin_user and password == admin_pass:
        return "admin"

    # Additional roles (dispatcher/driver) — for hackathon, single admin credential
    # In production: query users table here
    return None


# ─── FastAPI dependencies ─────────────────────────────────────────────────────

def _extract_token(authorization: str = Header(default="")) -> str:
    if not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer token required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return authorization.split(" ", 1)[1]


def require_auth(authorization: str = Header(default="")) -> dict:
    """FastAPI dependency — any valid JWT. Returns decoded payload."""
    token = _extract_token(authorization)
    try:
        payload = verify_token(token)
        return payload
    except JWTError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired token: {e}",
            headers={"WWW-Authenticate": "Bearer"},
        )


def require_admin(claims: dict = Depends(require_auth)) -> dict:
    """FastAPI dependency — admin role only (for PATCH /thresholds). §3.2."""
    if claims.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role required for this operation",
        )
    return claims
