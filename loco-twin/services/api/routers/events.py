"""
routers/events.py — GET /api/v2/events
=======================================
Supplement §1.1 — DTC codes + tagged events from events table.

GET /events
  ?source_id, ?severity (all|warning|critical), ?from_ms, ?limit (max 1000)

If DB unavailable: returns in-memory ring buffer of recent events
(written by the broker WS subscriber in the API process).
"""
import logging
from collections import deque
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from auth import require_auth
from db import fetch_events

log = logging.getLogger("api.events")
router = APIRouter(tags=["Telemetry"])

# In-memory fallback ring buffer (last 500 events)
_memory_events: deque = deque(maxlen=500)


def add_memory_event(event: dict) -> None:
    """Called by broker_subscriber to populate fallback buffer."""
    _memory_events.appendleft(event)


@router.get(
    "/events",
    summary="Event log with DTC codes and tagged events",
    description=(
        "Returns DTC fault events, trend alerts, and manual replay tags. "
        "Falls back to an in-memory ring buffer if TimescaleDB is unavailable. "
        "Supplement §1.1."
    ),
    responses={
        200: {"description": "Array of events"},
    },
)
async def get_events(
    source_id: Optional[str] = Query(None,  description="Filter by locomotive source_id"),
    severity:  str           = Query("all", enum=["all", "warning", "critical"],
                                     description="Severity filter. 'all' includes info-level events."),
    from_ms:   Optional[int] = Query(None,  description="Start timestamp (Unix epoch ms)"),
    limit:     int           = Query(100,   ge=1, le=1000, description="Max number of events to return"),
    claims:    dict          = Depends(require_auth),
):
    """
    **GET /events** — Supplement §1.1

    Returns events in reverse chronological order (newest first).
    Events are persisted by the broker's DB writer on fault detection.
    Includes DTC codes with Russian `recommended_action` strings (§0.3).
    """
    from db import get_pool

    if get_pool() is not None:
        # Preferred: query TimescaleDB events table
        rows = await fetch_events(source_id, severity, from_ms, limit)
        return {
            "source": "database",
            "count": len(rows),
            "events": rows,
        }
    else:
        # Fallback: in-memory ring buffer populated by broker WS subscriber
        events = list(_memory_events)

        # Filter
        if source_id:
            events = [e for e in events if e.get("source_id") == source_id]
        if severity != "all":
            events = [e for e in events if e.get("severity") == severity]
        if from_ms is not None:
            events = [e for e in events if (e.get("event_time_ms") or 0) >= from_ms]

        return {
            "source": "memory_buffer",
            "count":  len(events[:limit]),
            "note":   "TimescaleDB unavailable — showing in-memory events only",
            "events": events[:limit],
        }
