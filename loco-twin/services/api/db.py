"""
db.py — asyncpg connection pool for TimescaleDB
================================================
Provides a module-level pool that is initialized on FastAPI startup.
All routers import `get_pool()` to acquire a connection.

Graceful fallback: if DATABASE_URL is not set or DB is unreachable,
pool stays None and endpoints return HTTP 503 with a clear message.

Schema: db/init.sql (TimescaleDB hypertable on event_time)
"""
from __future__ import annotations
import asyncio
import logging
import os
from typing import Optional

import asyncpg

log = logging.getLogger("api.db")

_pool: Optional[asyncpg.Pool] = None

# ─── Pool management ──────────────────────────────────────────────────────────

async def init_pool() -> None:
    """Called from FastAPI lifespan on startup."""
    global _pool
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        log.warning("DATABASE_URL not set — DB features disabled (history/events will return 503)")
        return
    try:
        _pool = await asyncpg.create_pool(
            dsn,
            min_size=2,
            max_size=10,
            command_timeout=30,
            statement_cache_size=50,
        )
        # Smoke test
        async with _pool.acquire() as conn:
            version = await conn.fetchval("SELECT current_setting('server_version')")
        log.info(f"✅ DB pool ready (PostgreSQL {version})")
    except Exception as e:
        log.error(f"DB pool init failed: {e} — history/events endpoints disabled")
        _pool = None


async def close_pool() -> None:
    """Called from FastAPI lifespan on shutdown."""
    global _pool
    if _pool:
        await _pool.close()
        _pool = None
        log.info("DB pool closed")


def get_pool() -> Optional[asyncpg.Pool]:
    return _pool


# ─── Query helpers ────────────────────────────────────────────────────────────

async def fetch_history(
    source_id: str,
    from_ms: int,
    to_ms: int,
    downsample_hz: float = 1.0,
    limit: int = 5000,
) -> list[dict]:
    """
    Query telemetry_frames for a source_id time range.
    If downsample_hz < 1.0, uses time_bucket aggregation (1-min buckets).
    """
    pool = get_pool()
    if pool is None:
        return []

    from_ts = f"to_timestamp({from_ms / 1000.0})"
    to_ts   = f"to_timestamp({to_ms   / 1000.0})"

    if downsample_hz >= 1.0:
        # Raw frames
        query = """
            SELECT
                event_time_ms, source_id, hi_value, grade,
                speed_kmh, score_brake, score_traction,
                score_cooling, score_electrical,
                kz8a_elec_power_kw, kz8a_stator_temp_max_c,
                kz8a_brake_pipe_kgf, te33a_coolant_temp_c,
                te33a_oil_pressure_bar, loco_model, loco_unit_id,
                raw_frame
            FROM telemetry_frames
            WHERE source_id = $1
              AND event_time BETWEEN to_timestamp($2::double precision/1000)
                                  AND to_timestamp($3::double precision/1000)
            ORDER BY event_time ASC
            LIMIT $4
        """
        params = [source_id, float(from_ms), float(to_ms), limit]
    else:
        # 1-minute bucket aggregates from continuous aggregate view
        query = """
            SELECT
                extract(epoch from bucket)*1000 AS event_time_ms,
                source_id,
                hi_avg AS hi_value,
                speed_avg AS speed_kmh,
                stator_temp_avg AS kz8a_stator_temp_max_c,
                coolant_temp_avg AS te33a_coolant_temp_c
            FROM telemetry_1min
            WHERE source_id = $1
              AND bucket BETWEEN to_timestamp($2::double precision/1000)
                             AND to_timestamp($3::double precision/1000)
            ORDER BY bucket ASC
            LIMIT $4
        """
        params = [source_id, float(from_ms), float(to_ms), limit]

    async with pool.acquire() as conn:
        rows = await conn.fetch(query, *params)
    return [dict(r) for r in rows]


async def fetch_events(
    source_id: Optional[str],
    severity: str,
    from_ms: Optional[int],
    limit: int,
) -> list[dict]:
    pool = get_pool()
    if pool is None:
        return []

    conditions = []
    params: list = []
    idx = 1

    if source_id:
        conditions.append(f"source_id = ${idx}")
        params.append(source_id); idx += 1

    if severity != "all":
        conditions.append(f"severity = ${idx}")
        params.append(severity); idx += 1

    if from_ms is not None:
        conditions.append(f"event_time >= to_timestamp(${idx}::double precision/1000)")
        params.append(float(from_ms)); idx += 1

    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    params.append(limit)
    query = f"""
        SELECT id, event_time_ms, source_id, dtc_code, severity,
               message_tech, message_driver, recommended_action,
               auto_resolved, resolved_at, tagged_by, tag_label
        FROM events
        {where}
        ORDER BY event_time DESC
        LIMIT ${idx}
    """
    async with pool.acquire() as conn:
        rows = await conn.fetch(query, *params)
    return [dict(r) for r in rows]


async def insert_event(event: dict) -> None:
    """Insert a DTC event into the events table."""
    pool = get_pool()
    if pool is None:
        return
    try:
        async with pool.acquire() as conn:
            await conn.execute("""
                INSERT INTO events (
                    event_time_ms, source_id, dtc_code, severity,
                    message_tech, message_driver, recommended_action,
                    auto_resolved, debounce_key, raw_context
                ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
            """,
            event.get("event_time_ms"),
            event["source_id"],
            event.get("code"),
            event.get("severity", "info"),
            event.get("message_tech"),
            event.get("message_driver"),
            event.get("recommended_action"),
            False,
            event.get("code", "") + ":" + event["source_id"],
            None,
            )
    except Exception as e:
        log.debug(f"Event insert failed: {e}")
