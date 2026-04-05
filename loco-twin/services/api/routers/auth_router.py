"""
routers/auth_router.py — POST /api/v2/auth/token
==================================================
Supplement A §3.3 — JWT token issuance.

POST /auth/token
  Body: { username, password }
  Returns: { access_token, token_type, expires_in, role }
  401 on invalid credentials

No auth required on this endpoint (security: []).
"""
import logging
from fastapi import APIRouter, HTTPException, status

from auth import TokenRequest, TokenResponse, authenticate, create_token

log = logging.getLogger("api.auth_router")
router = APIRouter(tags=["Auth"])


@router.post(
    "/auth/token",
    response_model=TokenResponse,
    summary="Obtain JWT access token",
    description=(
        "Supplement A §3.3. Credentials validated against ENV variables "
        "(ADMIN_USERNAME / ADMIN_PASSWORD). Returns HS256 Bearer token valid for 1 hour."
    ),
    responses={
        200: {
            "description": "Token issued",
            "content": {
                "application/json": {
                    "example": {
                        "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
                        "token_type": "bearer",
                        "expires_in": 3600,
                        "role": "admin",
                    }
                }
            },
        },
        401: {"description": "Invalid credentials"},
    },
)
async def get_token(body: TokenRequest):
    """
    **POST /auth/token** — Supplement §3.3

    Issues a JWT Bearer token. Role is embedded in the token payload.
    Only the `admin` role can PATCH /thresholds.

    ```json
    POST /api/v2/auth/token
    { "username": "admin", "password": "••••••••" }
    ```
    """
    role = authenticate(body.username, body.password)
    if role is None:
        log.warning(f"Failed login attempt for user: {body.username}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = create_token(username=body.username, role=role)
    log.info(f"Token issued: user={body.username} role={role}")
    return TokenResponse(access_token=token, role=role)
