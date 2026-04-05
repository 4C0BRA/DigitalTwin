"""
loco-twin — WebSocket Broker + Health Index Engine
====================================================
Stack: Python 3.11 + websockets + asyncio

Endpoints:
  /ws/ingest    — simulator → broker (raw sensor frames)
  /ws/telemetry — broker → frontend clients (enriched + batched frames)
  HTTP :8700/health — Docker health check

Pipeline per incoming frame:
  1. Parse JSON frame from simulator (§5.2 schema)
  2. Run HI Engine (hi_engine.py → §3.1–3.7)
  3. Run Trend Engine (trend_engine.py → §3.6)
  4. Detect faults + apply 30s debounce (dtc_registry.py → §0.3, §PARTIAL#4)
  5. Buffer frame in per-source_id ingest buffer
  6. Every 250ms: merge buffer, broadcast enriched frame to subscribed clients

Batching merge rules (250ms window):
  - Numbers: last value wins
  - active_faults arrays: union by code (deduplication)

Heartbeat (Supplement §6.2): ping every 15s, disconnect if no pong in 10s.

Rooms: clients subscribe to specific source_ids or ALL ("*").
"""

from __future__ import annotations
import asyncio
import collections
import json
import logging
import os
import time
from typing import Optional

import websockets
from websockets.exceptions import ConnectionClosed

from hi_engine import compute_kz8a_hi, compute_te33a_hi
from trend_engine import TrendRegistry
from dtc_registry import DTCDebouncer, detect_faults
from threshold_watcher import ThresholdWatcher
import db_writer  # TimescaleDB batch writer (optional — no-ops if DB not configured)


# ─────────────────────────────────────────────────────────────────────────────
# Structured JSON Logging — §7.3 (every DTC, reconnect, threshold event)
# ─────────────────────────────────────────────────────────────────────────────

class JsonFormatter(logging.Formatter):
    """
    Emits every log record as a single JSON line.
    Enables: grep '"dtc_code"' broker.log  or  jq 'select(.event=="DTC")'
    """
    def format(self, record: logging.LogRecord) -> str:
        base: dict = {
            "ts":      self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level":   record.levelname,
            "logger":  record.name,
            "msg":     record.getMessage(),
        }
        # Attach any extra structured fields set via `extra={...}`
        for key in ("event", "dtc_code", "source_id", "hi", "grade",
                    "peer", "threshold_key", "old_val", "new_val",
                    "ws_clients", "queue_size"):
            if hasattr(record, key):
                base[key] = getattr(record, key)
        if record.exc_info:
            base["exc"] = self.formatException(record.exc_info)
        return json.dumps(base, ensure_ascii=False)


def setup_logging():
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)


log = logging.getLogger("broker.gateway")


# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

BATCH_INTERVAL_MS  = 250         # Supplement: 250ms batch window
HEARTBEAT_INTERVAL = 15          # Supplement §6.2: server ping interval (s)
HEARTBEAT_TIMEOUT  = 10          # Client pong timeout (s)
WS_PORT            = 8765
HTTP_PORT          = 8700


# ─────────────────────────────────────────────────────────────────────────────
# Frame Merge (250ms window)
# ─────────────────────────────────────────────────────────────────────────────

def merge_frames(frames: list[dict]) -> dict:
    """
    Merge a batch of frames received within the 250ms window.
    Rule: numbers → last value | active_faults arrays → union by code.
    """
    if not frames:
        return {}
    if len(frames) == 1:
        return frames[0]

    # Base = last frame (all scalar values are the most recent)
    merged = json.loads(json.dumps(frames[-1]))  # deep copy

    # Union active_faults across all frames in the window
    seen_codes: set[str] = {f["code"] for f in merged.get("active_faults", [])}
    for frame in frames[:-1]:
        for fault in frame.get("active_faults", []):
            if fault["code"] not in seen_codes:
                merged.setdefault("active_faults", []).append(fault)
                seen_codes.add(fault["code"])

    return merged


# ─────────────────────────────────────────────────────────────────────────────
# Broker — core state machine
# ─────────────────────────────────────────────────────────────────────────────

class Broker:
    """
    Manages ingestion, pipeline, batching, and broadcast.
    Rooms: dict[source_id → set of connected WebSocket clients]
    """

    def __init__(self):
        # Connected clients: source_id → set of websockets
        self._rooms:  dict[str, set] = {}
        # Ingest buffer: source_id → list of enriched frames (flushed every 250ms)
        self._buffer: dict[str, list[dict]] = {}
        # Per-source DTC debouncer
        self._dtc:    DTCDebouncer = DTCDebouncer()
        # Statistics
        self._ingested    = 0
        self._broadcast   = 0
        self._start_time  = time.monotonic()
        self._last_msg_ms = 0
        # Batch latency ring buffer — last 200 measurements for p95
        self._batch_latencies: collections.deque[float] = collections.deque(maxlen=200)
        # Active DTC codes (for logs)
        self._active_dtc_codes: set[str] = set()

        # Initialized after ThresholdWatcher starts
        self._thresholds: dict = {}
        self._trend_registry: Optional[TrendRegistry] = None

    def set_thresholds(self, thresholds: dict):
        """Called by ThresholdWatcher on load and hot-reload."""
        old = self._thresholds
        self._thresholds = thresholds
        if self._trend_registry is None:
            self._trend_registry = TrendRegistry(thresholds)
        else:
            self._trend_registry.update_thresholds(thresholds)
        # §7.3 structured log — PATCH /thresholds equivalent event
        changed = [
            k for k in thresholds
            if thresholds.get(k) != old.get(k)
        ] if old else ["initial_load"]
        log.info(
            "Thresholds updated",
            extra={"event": "THRESHOLD_UPDATE", "changed_keys": str(changed)}
        )

    def subscribe(self, ws, source_id: str = "*"):
        """Add client to room. source_id='*' → receives all sources."""
        room = self._rooms.setdefault(source_id, set())
        room.add(ws)
        log.info(f"Client subscribed to '{source_id}' (room size: {len(room)})")

    def unsubscribe(self, ws):
        """Remove client from all rooms."""
        for room in self._rooms.values():
            room.discard(ws)

    async def ingest(self, raw_frame: dict):
        """
        Process one raw frame from the simulator:
         1. Run HI engine → override health_index section
         2. Run trend engine → override trend section
         3. Detect faults with debounce → override active_faults
         4. Buffer enriched frame for batch flush
        """
        model     = raw_frame.get("locomotive", {}).get("model", "KZ8A")
        source_id = raw_frame.get("header", {}).get("source_id", "unknown")

        # ── 2. Trend Engine ────────────────────────────────────────────────────
        trend_result = None
        if self._trend_registry:
            trend_result = self._trend_registry.process(raw_frame)
            trend_info = {"penalty": trend_result.penalty}
        else:
            trend_info = {"penalty": 0.0}

        # ── 3. HI Engine (broker is authoritative — overrides simulator HI) ───
        if model == "TE33A":
            hi_result = compute_te33a_hi(raw_frame, self._thresholds, trend_info)
        else:
            hi_result = compute_kz8a_hi(raw_frame, self._thresholds, trend_info)

        # ── 4. Trend section in frame ─────────────────────────────────────────
        if trend_result:
            raw_frame["trend"] = {
                "parameter":      trend_result.parameter,
                "slope_per_min":  trend_result.slope_per_min,
                "predicted_5min": trend_result.predicted_5min,
                "ttw_min":        trend_result.ttw_min,
                "window_size_pts": trend_result.window_size_pts,
            }

        # ── 5. Fault detection + debounce ─────────────────────────────────────
        active_faults = detect_faults(
            raw_frame, hi_result, trend_result,
            self._dtc, self._thresholds
        )

        # ── 6. Assemble enriched frame ─────────────────────────────────────────
        raw_frame["health_index"]  = hi_result
        raw_frame["active_faults"] = active_faults
        raw_frame["_broker"] = {"enriched_at_ms": int(time.time() * 1000)}

        # Kill switch logging (immediate visibility)
        if hi_result.get("kill_switch_active"):
            log.warning(
                "KILL SWITCH ACTIVATED",
                extra={
                    "event":     "KILL_SWITCH",
                    "source_id": source_id,
                    "hi":        0.0,
                    "grade":     "E",
                }
            )

        # DTC structured logging — one JSON line per new fault code
        for fault in active_faults:
            code = fault.get("code", "?")
            if code not in self._active_dtc_codes:
                self._active_dtc_codes.add(code)
                log.warning(
                    f"DTC triggered: {code}",
                    extra={
                        "event":     "DTC",
                        "dtc_code":  code,
                        "source_id": source_id,
                        "severity":  fault.get("severity", "unknown"),
                        "hi":        hi_result.get("hi_value"),
                        "grade":     hi_result.get("grade"),
                    }
                )
        # Clear codes that are no longer active
        active_codes = {f.get("code") for f in active_faults}
        self._active_dtc_codes &= active_codes

        # Track last message timestamp
        self._last_msg_ms = int(time.time() * 1000)

        # ── 7. Buffer for 250ms batch ─────────────────────────────────────────
        self._buffer.setdefault(source_id, []).append(raw_frame)
        self._ingested += 1

    async def flush_and_broadcast(self) -> dict:
        """
        Called every 250ms. Merge buffered frames per source_id,
        broadcast merged payload to all subscribed clients.
        Returns the raw snapshot (pre-merge) for optional DB persistence.
        """
        if not self._buffer:
            return {}

        t_flush_start = time.monotonic()
        snapshot = {}
        for source_id, frames in self._buffer.items():
            if frames:
                snapshot[source_id] = frames[:]
        self._buffer.clear()

        for source_id, frames in snapshot.items():
            merged = merge_frames(frames)
            payload = json.dumps(merged, ensure_ascii=False)

            targets = (
                self._rooms.get(source_id, set()) |
                self._rooms.get("*", set())
            )
            dead = set()
            for ws in targets:
                try:
                    await ws.send(payload)
                    self._broadcast += 1
                except ConnectionClosed:
                    dead.add(ws)
                except Exception as e:
                    log.debug(f"Broadcast error: {e}")
                    dead.add(ws)
            for ws in dead:
                self.unsubscribe(ws)

        # Track batch latency for p95 metric
        latency_ms = (time.monotonic() - t_flush_start) * 1000
        self._batch_latencies.append(latency_ms)

        # Periodic DTC debounce cleanup
        self._dtc.cleanup()
        return snapshot

    def stats(self) -> dict:
        uptime = time.monotonic() - self._start_time
        total_clients = sum(len(r) for r in self._rooms.values())
        # p95 batch latency
        lats = sorted(self._batch_latencies)
        p95 = lats[int(len(lats) * 0.95)] if lats else 0.0
        # queue_size = total frames currently buffered (between flush cycles)
        queue_size = sum(len(v) for v in self._buffer.values())
        return {
            "status":                "ok",
            "uptime_s":             round(uptime),
            "ws_clients":           total_clients,
            "frames_ingested":      self._ingested,
            "frames_broadcast":     self._broadcast,
            "sources_active":       list(k for k in self._rooms if k != "*" and self._rooms[k]),
            "last_message_ms":      self._last_msg_ms,
            "queue_size":           queue_size,
            "batch_latency_p95_ms": round(p95, 2),
        }


# ─────────────────────────────────────────────────────────────────────────────
# WebSocket Handlers
# ─────────────────────────────────────────────────────────────────────────────

async def handle_ingest(websocket, broker: Broker):
    """
    /ws/ingest — receives raw frames from simulator(s).
    One connection per simulator process.
    """
    peer = websocket.remote_address
    log.info("Simulator connected", extra={"event": "SIM_CONNECT", "peer": str(peer)})
    try:
        async for message in websocket:
            try:
                frame = json.loads(message)
                await broker.ingest(frame)
            except json.JSONDecodeError as e:
                log.warning(f"Bad JSON from {peer}: {e}")
            except Exception as e:
                log.error(f"Ingest error: {e}", exc_info=True)
    except ConnectionClosed:
        pass
    finally:
        log.info(f"Simulator disconnected: {peer}")


async def handle_client(websocket, broker: Broker):
    """
    /ws/telemetry — frontend dashboard clients.
    Sends enriched+batched telemetry. Implements ping/pong heartbeat (§6.2).
    """
    peer = websocket.remote_address

    # Parse ?source_id= query param — websockets 15.x: path in websocket.request.path
    if hasattr(websocket, 'request') and websocket.request:
        full_path = websocket.request.path
    else:
        full_path = getattr(websocket, "path", "/ws/telemetry")

    source_id = "*"
    if full_path and "?" in full_path:
        qs = full_path.split("?", 1)[1]
        for param in qs.split("&"):
            if param.startswith("source_id="):
                source_id = param.split("=", 1)[1]

    broker.subscribe(websocket, source_id)
    log.info(f"Dashboard connected: {peer} → room='{source_id}'")

    # Send current stats immediately on connect
    try:
        await websocket.send(json.dumps({
            "type": "connected",
            "source_id": source_id,
            "server_time_ms": int(time.time() * 1000),
            "stats": broker.stats(),
        }))
    except ConnectionClosed:
        broker.unsubscribe(websocket)
        return

    # Heartbeat watchdog (Supplement §6.2)
    last_pong = time.monotonic()

    async def heartbeat():
        nonlocal last_pong
        while True:
            await asyncio.sleep(HEARTBEAT_INTERVAL)
            try:
                # websockets handles ping/pong frames at protocol level
                pong_waiter = await websocket.ping()
                try:
                    await asyncio.wait_for(pong_waiter, timeout=HEARTBEAT_TIMEOUT)
                    last_pong = time.monotonic()
                except asyncio.TimeoutError:
                    log.warning(f"Heartbeat timeout for {peer} — closing")
                    await websocket.close(1001, "Heartbeat timeout")
                    return
            except ConnectionClosed:
                return

    hb_task = asyncio.create_task(heartbeat())
    try:
        async for message in websocket:
            # Clients can send {type: "subscribe", source_id: "KZ8A-0047"}
            try:
                msg = json.loads(message)
                if msg.get("type") == "subscribe":
                    broker.unsubscribe(websocket)
                    new_sid = msg.get("source_id", "*")
                    broker.subscribe(websocket, new_sid)
                    await websocket.send(json.dumps({
                        "type": "subscribed",
                        "source_id": new_sid,
                    }))
            except Exception:
                pass
    except ConnectionClosed:
        pass
    finally:
        hb_task.cancel()
        broker.unsubscribe(websocket)
        log.info(f"Dashboard disconnected: {peer}")


async def ws_router(websocket, broker: Broker):
    """Route incoming connection by path. Compatible with websockets 10–15."""
    # websockets 15.x: path is in websocket.request.path
    # websockets 10-12: path is in websocket.path
    if hasattr(websocket, 'request') and websocket.request:
        full_path = websocket.request.path
    else:
        full_path = getattr(websocket, 'path', '/ws/telemetry')

    path = full_path.split("?")[0] if full_path else '/ws/telemetry'
    log.debug(f"WS route: {path}")

    if path == "/ws/ingest":
        await handle_ingest(websocket, broker)
    elif path == "/ws/telemetry":
        await handle_client(websocket, broker)
    else:
        log.warning(f"Unknown path: {path} — closing")
        await websocket.close(1008, f"Unknown path: {path}")



# ─────────────────────────────────────────────────────────────────────────────
# Batch Processor (250ms loop)
# ─────────────────────────────────────────────────────────────────────────────

async def batch_processor(broker: Broker):
    """Flushes the ingest buffer every 250ms, broadcasts to clients, and persists to TimescaleDB."""
    while True:
        await asyncio.sleep(BATCH_INTERVAL_MS / 1000.0)
        try:
            snapshot = await broker.flush_and_broadcast()
            # Enqueue pre-merge frames to DB writer (non-blocking)
            for source_id, frames in snapshot.items():
                db_writer.enqueue_batch(source_id, frames)
        except Exception as e:
            log.error(f"Batch processor error: {e}", exc_info=True)


# ─────────────────────────────────────────────────────────────────────────────
# HTTP Health Check (:8700/health)
# ─────────────────────────────────────────────────────────────────────────────

async def health_server(broker: Broker):
    """Minimal HTTP server for Docker healthcheck on port 8700."""
    import asyncio

    async def handle(reader, writer):
        try:
            await reader.read(1024)
            body = json.dumps(broker.stats(), ensure_ascii=False).encode()
            response = (
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: application/json\r\n"
                b"Connection: close\r\n"
                b"\r\n" + body
            )
            writer.write(response)
            await writer.drain()
        except Exception:
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "0.0.0.0", HTTP_PORT)
    log.info(f"Health check listening on :{HTTP_PORT}")
    async with server:
        await server.serve_forever()


# ─────────────────────────────────────────────────────────────────────────────
# Entry Point
# ─────────────────────────────────────────────────────────────────────────────

async def main():
    setup_logging()

    broker = Broker()

    # Threshold watcher — calls broker.set_thresholds() on load and hot-reload
    watcher = ThresholdWatcher(on_change=broker.set_thresholds)
    broker.set_thresholds(watcher.current)  # Initial load
    await watcher.start()                   # Start poll loop

    # DB writer — optional TimescaleDB persistence (no-op if DATABASE_URL not set)
    db_ok = await db_writer.init_db_writer()
    if db_ok:
        log.info("DB writer enabled — frames will be persisted to TimescaleDB")
    else:
        log.info("DB writer disabled — running in memory-only mode")

    # Build the ws_router closure with broker
    async def router(websocket):
        await ws_router(websocket, broker)

    log.info(f"Starting WebSocket broker on ws://0.0.0.0:{WS_PORT}")
    log.info(f"  /ws/ingest    ← simulator frames")
    log.info(f"  /ws/telemetry → dashboard clients")

    async with websockets.serve(
        router,
        "0.0.0.0",
        WS_PORT,
        ping_interval=HEARTBEAT_INTERVAL,
        ping_timeout=HEARTBEAT_TIMEOUT,
        max_size=10 * 1024 * 1024,   # 10MB max frame (spike mode safety)
        compression=None,             # Disable permessage-deflate for pure Python perf
    ):
        log.info(f"✅ Broker ready — ws://localhost:{WS_PORT}")
        coroutines = [
            batch_processor(broker),
            health_server(broker),
        ]
        if db_ok:
            coroutines.append(db_writer.run_writer_loop())
        await asyncio.gather(*coroutines)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("Broker stopped by user")
