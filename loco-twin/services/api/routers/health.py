"""
routers/health.py — GET /api/v2/health
=======================================
Supplement A §1.1 — no authentication required.

Response enriched with:
  - uptime_s, ws_clients, frames_ingested, frames_broadcast
  - last_message_ms, queue_size, batch_latency_p95_ms   ← §7.3 additions
  - db_status, schema_version
"""
import time
import httpx
import logging
from fastapi import APIRouter

log = logging.getLogger("api.health")
router = APIRouter(tags=["System"])

_START_TIME = time.time()
_BROKER_HEALTH_URL = "http://localhost:8700/health"


async def _broker_stats() -> dict:
    """Query broker's HTTP health endpoint (port 8700) with 2s timeout."""
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            r = await client.get(_BROKER_HEALTH_URL)
            if r.status_code == 200:
                return r.json()
    except Exception as e:
        log.warning("Broker health unreachable", extra={"event": "BROKER_UNREACHABLE", "err": str(e)})
    return {}


@router.get(
    "/health",
    summary="Service health check",
    description=(
        "No authentication required. Returns aggregate status from API process, "
        "WebSocket broker (ws_clients, queue_size, batch_latency_p95_ms), and TimescaleDB."
    ),
    responses={
        200: {
            "description": "Service is up",
            "content": {
                "application/json": {
                    "example": {
                        "status": "ok",
                        "uptime_s": 3842,
                        "ws_clients": 4,
                        "frames_ingested": 12840,
                        "frames_broadcast": 12800,
                        "queue_size": 0,
                        "batch_latency_p95_ms": 1.42,
                        "db_status": "connected",
                        "last_message_ms": 1743785001200,
                        "version": "2.0.0",
                    }
                }
            },
        }
    },
)
async def health():
    """
    **Health Check** — Supplement A §1.1

    Aggregates status from:
    - `uptime_s` — API process lifetime (seconds)
    - `ws_clients` — connected dashboard WebSocket clients (from broker)
    - `frames_ingested` — total telemetry frames received by broker
    - `frames_broadcast` — total frames sent to frontend clients
    - `queue_size` — pending frames in broker batch buffer (should stay near 0)
    - `batch_latency_p95_ms` — p95 of 250ms batch flush time (should stay < 50ms)
    - `last_message_ms` — epoch ms of last frame received by broker
    - `db_status` — TimescaleDB connectivity
    """
    from db import get_pool

    broker = await _broker_stats()
    pool   = get_pool()

    db_status = "unavailable"
    if pool:
        try:
            async with pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
            db_status = "connected"
        except Exception:
            db_status = "error"

    return {
        "status":                "ok",
        "uptime_s":              int(time.time() - _START_TIME),
        "version":               "2.0.0",
        "schema_version":        "2.0.0",
        # ── Broker metrics ────────────────────────────────────────────────────
        "ws_clients":            broker.get("ws_clients", 0),
        "frames_ingested":       broker.get("frames_ingested", 0),
        "frames_broadcast":      broker.get("frames_broadcast", 0),
        "sources_active":        broker.get("sources_active", []),
        "queue_size":            broker.get("queue_size", 0),
        "batch_latency_p95_ms":  broker.get("batch_latency_p95_ms", 0.0),
        "last_message_ms":       broker.get("last_message_ms", 0),
        # ── DB ────────────────────────────────────────────────────────────────
        "db_status":             db_status,
    }
