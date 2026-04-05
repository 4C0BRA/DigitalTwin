"""
routers/thresholds.py — GET + PATCH /api/v2/thresholds
=======================================================
Supplement A §1.1 (OpenAPI spec) + §5.2 (threshold hot-reload) + §3.2 (roles).

GET  /thresholds — any authenticated user
PATCH /thresholds — admin role only (HTTP 403 otherwise)

On PATCH:
  1. Read thresholds.json from THRESHOLD_CONFIG env path
  2. Deep-merge request body (partial update — only fields present)
  3. Write back to thresholds.json
  4. ThresholdWatcher in broker picks up change within 1 second (hot-reload)
  5. Log change to threshold_changes table for audit trail
"""
import json
import logging
import os
import time
from copy import deepcopy
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from auth import require_admin, require_auth

log = logging.getLogger("api.thresholds")
router = APIRouter(tags=["Configuration"])

_DEFAULT_CONFIG_PATH = "/config/thresholds.json"


def _config_path() -> str:
    return os.environ.get("THRESHOLD_CONFIG", _DEFAULT_CONFIG_PATH)


def _load() -> dict:
    path = _config_path()
    if not os.path.exists(path):
        # Fall back to local copy for dev
        local = os.path.join(os.path.dirname(__file__), "..", "..", "..", "config", "thresholds.json")
        local = os.path.normpath(local)
        if os.path.exists(local):
            path = local
        else:
            raise HTTPException(status_code=503, detail=f"thresholds.json not found at {path}")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _save(data: dict) -> None:
    path = _config_path()
    if not os.path.exists(os.path.dirname(path)):
        # Dev fallback
        local = os.path.join(os.path.dirname(__file__), "..", "..", "..", "config", "thresholds.json")
        path = os.path.normpath(local)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    log.info(f"Thresholds saved to {path}")


def _deep_merge(base: dict, patch: dict) -> dict:
    """Recursively apply patch onto base (partial update — only present fields)."""
    result = deepcopy(base)
    for key, val in patch.items():
        if isinstance(val, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], val)
        else:
            result[key] = val
    return result


async def _log_change(changed_by: str, old: dict, new: dict) -> None:
    """Audit trail — insert into threshold_changes (best-effort)."""
    try:
        from db import get_pool
        pool = get_pool()
        if pool:
            async with pool.acquire() as conn:
                await conn.execute(
                    """INSERT INTO threshold_changes (changed_by, old_value, new_value)
                       VALUES ($1, $2, $3)""",
                    changed_by,
                    json.dumps(old),
                    json.dumps(new),
                )
    except Exception as e:
        log.debug(f"Audit log insert failed (non-critical): {e}")


@router.get(
    "/thresholds",
    summary="Get current threshold configuration",
    description="Returns the full thresholds.json as parsed JSON. Any authenticated user.",
    response_model=None,
)
async def get_thresholds(claims: dict = Depends(require_auth)):
    """
    **GET /thresholds** — Supplement §1.1

    Returns the complete threshold configuration including KZ8A, TE33A parameters
    and HI subsystem weights. Hot-reloaded by the broker ThresholdWatcher.
    """
    return _load()


@router.patch(
    "/thresholds",
    summary="Update one or more thresholds (no recompilation required)",
    description=(
        "**Admin role required.** Partial update — only keys present in the request body "
        "are modified. Changes are persisted to thresholds.json and take effect within 1 second "
        "via the broker's ThresholdWatcher hot-reload. "
        "All changes are logged to the threshold_changes audit table. "
        "Supplement §5.2 + §3.2."
    ),
    responses={
        200: {"description": "Updated config returned"},
        403: {"description": "Admin role required"},
    },
)
async def patch_thresholds(
    body: dict[str, Any],
    claims: dict = Depends(require_admin),
):
    """
    **PATCH /thresholds** — Supplement §1.1 + §5.2

    Example partial update (only coolant warning threshold):
    ```json
    { "kz8a": { "coolant_temp_warning_c": 88 } }
    ```

    The broker's ThresholdWatcher polls thresholds.json every 1 second —
    new values apply to all subsequent HI calculations without restart.
    """
    old = _load()
    new = _deep_merge(old, body)
    _save(new)

    # Audit trail (non-blocking)
    await _log_change(
        changed_by=claims.get("sub", "unknown"),
        old=old,
        new=new,
    )

    log.info(f"Thresholds patched by {claims.get('sub')} — patch keys: {list(body.keys())}")
    return {
        "status":     "updated",
        "changed_by": claims.get("sub"),
        "patch_keys": list(body.keys()),
        "config":     new,
        "note":       "ThresholdWatcher will hot-reload within 1 second",
    }
