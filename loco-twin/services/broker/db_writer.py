"""
db_writer.py — TimescaleDB batch writer for the broker
========================================================
Requirement: "Broker writes each batch to the database (INSERT INTO telemetry)"

Architecture:
  batch_processor() → DBWriter.enqueue(frames) → background task → asyncpg INSERT

The writer is fully optional — if DATABASE_URL is not set or DB is unreachable,
it logs a warning and all frames are simply dropped (broker continues normally).

Schema insert target: telemetry_frames (see db/init.sql)
Also writes active_faults to events table.
"""
from __future__ import annotations
import asyncio
import json
import logging
import os
from typing import Optional

log = logging.getLogger("broker.db_writer")

_pool = None
_queue: asyncio.Queue = asyncio.Queue(maxsize=10000)
_enabled: bool = False


async def init_db_writer() -> bool:
    """
    Called from broker main() on startup.
    Returns True if DB connection successful, False otherwise.
    """
    global _pool, _enabled

    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        log.info("DATABASE_URL not set — DB persistence disabled (frames not stored)")
        return False

    try:
        import asyncpg
        _pool = await asyncpg.create_pool(
            dsn,
            min_size=1,
            max_size=4,
            command_timeout=10,
        )
        # Smoke test
        async with _pool.acquire() as conn:
            await conn.fetchval("SELECT 1")
        _enabled = True
        log.info(f"✅ DB writer connected: {dsn.split('@')[-1]}")
        return True
    except Exception as e:
        log.warning(f"DB writer init failed: {e} — running without persistence")
        _pool = None
        _enabled = False
        return False


def enqueue_batch(source_id: str, frames: list[dict]) -> None:
    """
    Enqueue a batch of enriched frames for async INSERT.
    Called from batch_processor() in main.py — non-blocking.
    """
    if not _enabled or not frames:
        return
    try:
        _queue.put_nowait((source_id, frames))
    except asyncio.QueueFull:
        log.debug("DB writer queue full — dropping batch")


async def run_writer_loop() -> None:
    """
    Background coroutine — drain queue and INSERT into TimescaleDB.
    Must be started as an asyncio task in broker main().
    """
    global _enabled
    if not _enabled:
        return

    log.info("DB writer loop started")
    while True:
        try:
            source_id, frames = await asyncio.wait_for(_queue.get(), timeout=5.0)
            await _insert_batch(source_id, frames)
            _queue.task_done()
        except asyncio.TimeoutError:
            continue
        except asyncio.CancelledError:
            log.info("DB writer loop cancelled")
            break
        except Exception as e:
            log.error(f"DB writer loop error: {e}", exc_info=True)


async def _insert_batch(source_id: str, frames: list[dict]) -> None:
    """INSERT telemetry_frames rows for each enriched frame in the batch."""
    if not _pool or not frames:
        return

    records = []
    event_records = []

    for frame in frames:
        try:
            hdr    = frame.get("header", {})
            loco   = frame.get("locomotive", {})
            bk     = frame.get("brakes", {})
            el     = frame.get("electrical", {})
            hi     = frame.get("health_index", {})
            sc     = hi.get("subsystem_scores", {})
            pos    = loco.get("position", {})
            model  = loco.get("model", "KZ8A")
            tr     = frame.get("traction", {})
            motors = tr.get("motors", [])
            di     = frame.get("diesel", {})  # TE33A only

            ts_ms  = hdr.get("event_time_ms", 0)

            # KZ8A: max motor temps
            stator_max  = max((m.get("stator_temp_c",  0) for m in motors), default=None) if motors else None
            bearing_max = max((m.get("bearing_temp_c", 0) for m in motors), default=None) if motors else None
            current_max = max((m.get("current_a",      0) for m in motors), default=None) if motors else None
            igbt_max    = max((m.get("igbt_temp_c",    0) for m in motors), default=None) if motors else None

            records.append((
                ts_ms,                                  # event_time_ms
                hdr.get("source_id", source_id),        # source_id
                hdr.get("seq_no"),                      # seq_no
                hdr.get("quality_state", "valid"),      # quality_state
                hdr.get("schema_version", "2.0.0"),     # schema_version
                model,                                  # loco_model
                loco.get("unit_id"),                    # loco_unit_id
                pos.get("speed_kmh"),                   # speed_kmh
                pos.get("lat"),                         # lat
                pos.get("lon"),                         # lon
                pos.get("heading_deg"),                 # heading_deg
                hi.get("hi_value"),                     # hi_value
                hi.get("grade"),                        # grade
                hi.get("trend_penalty", 0),             # trend_penalty
                bool(hi.get("kill_switch_active", False)), # kill_switch
                sc.get("brake"),                        # score_brake
                sc.get("traction"),                     # score_traction
                sc.get("cooling"),                      # score_cooling
                sc.get("electrical"),                   # score_electrical
                # KZ8A params
                tr.get("electrical_drive_power_kw"),    # kz8a_elec_power_kw
                stator_max,                             # kz8a_stator_temp_max_c
                bearing_max,                            # kz8a_bearing_temp_max_c
                current_max,                            # kz8a_ted_current_max_a
                igbt_max,                               # kz8a_igbt_temp_max_c
                el.get("catenary_voltage_kv"),          # kz8a_catenary_voltage_kv
                bk.get("brake_pipe_pressure_kgf"),      # kz8a_brake_pipe_kgf  (KZ8A)
                bk.get("main_reservoir_pressure_kgf"),  # kz8a_main_res_kgf
                # TE33A params
                di.get("oil_pressure_bar"),             # te33a_oil_pressure_bar
                di.get("coolant_temp_c"),               # te33a_coolant_temp_c
                di.get("boost_pressure_bar"),           # te33a_boost_pressure_bar
                di.get("exhaust_gas_temp_c"),           # te33a_egt_c
                di.get("crankshaft_rpm"),               # te33a_crankshaft_rpm
                di.get("fuel_consumption_kgh"),         # te33a_fuel_consumption_kgh
                di.get("fuel_level_pct"),               # te33a_fuel_level_pct
                None,                                   # te33a_dc_link_voltage_v
                el.get("battery_voltage_v") or el.get("control_bus_voltage_v"),   # te33a_battery_voltage_v
                bk.get("brake_pipe_pressure_kgf"),      # te33a_brake_pipe_kgf (TE33A)
                json.dumps(frame, ensure_ascii=False),  # raw_frame JSONB
            ))

            # Events (faults) — only active ones
            for fault in frame.get("active_faults", []):
                event_records.append((
                    ts_ms,
                    hdr.get("source_id", source_id),
                    fault.get("code"),
                    fault.get("severity", "warning"),
                    fault.get("message_tech"),
                    fault.get("message_driver"),
                    fault.get("recommended_action"),
                    fault.get("code", "") + ":" + hdr.get("source_id", source_id),
                    json.dumps({"hi": hi.get("hi_value"), "grade": hi.get("grade")})
                ))

        except Exception as e:
            log.debug(f"Row build error for {source_id}: {e}")
            continue

    if not records:
        return

    try:
        async with _pool.acquire() as conn:
            await conn.executemany("""
                INSERT INTO telemetry_frames (
                    event_time, event_time_ms,
                    seq_no, source_id, quality_state, schema_version,
                    loco_model, loco_unit_id, speed_kmh, lat, lon, heading_deg,
                    hi_value, grade, trend_penalty, kill_switch,
                    score_brake, score_traction, score_cooling, score_electrical,
                    kz8a_elec_power_kw, kz8a_stator_temp_max_c,
                    kz8a_bearing_temp_max_c, kz8a_ted_current_max_a,
                    kz8a_igbt_temp_max_c, kz8a_catenary_voltage_kv,
                    kz8a_brake_pipe_kgf, kz8a_main_res_kgf,
                    te33a_oil_pressure_bar, te33a_coolant_temp_c,
                    te33a_boost_pressure_bar, te33a_egt_c,
                    te33a_crankshaft_rpm, te33a_fuel_consumption_kgh,
                    te33a_fuel_level_pct, te33a_dc_link_voltage_v,
                    te33a_battery_voltage_v, te33a_brake_pipe_kgf,
                    raw_frame
                ) VALUES (
                    to_timestamp($1::double precision/1000), $1,
                    $2, $3, $4, $5,
                    $6, $7, $8, $9, $10, $11,
                    $12, $13, $14, $15,
                    $16, $17, $18, $19,
                    $20, $21, $22, $23, $24, $25, $26, $27,
                    $28, $29, $30, $31, $32, $33, $34, $35, $36, $37,
                    $38::jsonb
                )
                ON CONFLICT DO NOTHING
            """, records)

            if event_records:
                await conn.executemany("""
                    INSERT INTO events (
                        event_time_ms, source_id, dtc_code, severity,
                        message_tech, message_driver, recommended_action,
                        debounce_key, raw_context
                    ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9::jsonb)
                    ON CONFLICT DO NOTHING
                """, event_records)

        log.debug(f"DB: inserted {len(records)} frames, {len(event_records)} events for {source_id}")

    except Exception as e:
        log.error(f"DB insert failed for {source_id}: {e}")
