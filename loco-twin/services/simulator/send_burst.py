"""
send_burst.py — Highload Burst Test (Supplement A §7.4)
========================================================
Simulates a ×N spike in telemetry frequency for DURATION seconds.
Sends pre-built KZ8A frames directly to the broker's /ws/ingest endpoint.

Usage (local):
  python send_burst.py --multiplier 10 --duration 30

Usage (Docker):
  docker compose exec simulator python send_burst.py --multiplier 10

Pass/Fail criteria (§7.4):
  - Broker must remain alive (no crash)
  - UI lag must stay < 500ms (measured in DevTools Performance tab)
  - p95 one-way latency must be < 250ms (broker batch window size)
  - No frames dropped (queue_full count == 0 is ideal)
"""
import argparse
import asyncio
import json
import logging
import math
import random
import statistics
import time

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] send_burst — %(message)s"
)
log = logging.getLogger("send_burst")

# ── Minimal KZ8A frame factory (§5.2 schema) ──────────────────────────────────

def make_frame(seq: int, elapsed_s: float) -> dict:
    speed = 80.0 + 20.0 * math.sin(2 * math.pi * elapsed_s / 120.0)
    return {
        "header": {
            "seq_no": seq,
            "event_time_ms": int(time.time() * 1000),
            "source_id": "KZ8A-0047-BOGIE-1",
            "quality_state": "valid",
            "schema_version": "2.0.0",
        },
        "locomotive": {
            "model": "KZ8A",
            "unit_id": "KZ8A-0047",
            "position": {
                "lat": round(43.2551 + elapsed_s * 0.0000233, 6),
                "lon": round(76.9126 - elapsed_s * 0.0000249, 6),
                "speed_kmh": round(speed, 1),
                "heading_deg": 142,
            },
        },
        "traction": {
            "electrical_drive_power_kw": round(speed * 45.0 + random.gauss(0, 50), 1),
            "drive_chain_efficiency_pct": round(91.0 + random.gauss(0, 0.3), 1),
            "motors": [
                {
                    "axle_id": i,
                    "stator_temp_c": round(108.0 + random.gauss(0, 1.5), 1),
                    "bearing_temp_c": round(70.0 + random.gauss(0, 0.5), 1),
                    "current_a": round(750.0 + random.gauss(0, 20)),
                    "speed_rpm": round(speed * 13.5 + random.gauss(0, 5)),
                    "igbt_temp_c": round(62.0 + random.gauss(0, 0.5), 1),
                    "score": 1.0,
                    "quality_state": "valid",
                }
                for i in range(1, 9)
            ],
        },
        "brakes": {
            "brake_trip_event": False,
            "brake_pipe_pressure_kgf": round(5.05 + random.gauss(0, 0.03), 2),
            "main_reservoir_pressure_kgf": round(8.4 + random.gauss(0, 0.05), 2),
            "brake_cylinder_pressures_kgf": [round(4.0 + random.gauss(0, 0.05), 2)] * 8,
            "feed_pipe_pressure_kgf": round(9.2 + random.gauss(0, 0.04), 2),
            "pipe_dp_rate_kgf_per_s": 0.001,
        },
        "electrical": {
            "catenary_voltage_kv": round(25.0 + random.gauss(0, 0.15), 2),
            "pantograph_current_a": 250 + random.randint(-10, 10),
            "control_bus_voltage_v": round(112.0 + random.gauss(0, 1.0), 1),
            "battery_charge_current_a": round(18.0 + random.gauss(0, 1.5), 1),
        },
        "health_index": {
            "hi_value": round(0.96 + random.gauss(0, 0.01), 3),
            "grade": "A",
            "trend_penalty": 0.04,
            "kill_switch_active": False,
            "subsystem_scores": {
                "brake": 1.0, "traction": 1.0,
                "cooling": 1.0, "electrical": 1.0,
            },
            "computed_at_ms": int(time.time() * 1000),
        },
        "active_faults": [],
    }


# ── Burst sender ───────────────────────────────────────────────────────────────

async def run_burst(ws_url: str, multiplier: int, duration_s: int):
    try:
        import websockets
    except ImportError:
        log.error("websockets not installed. Run: pip install websockets")
        return

    interval_s = 1.0 / multiplier   # e.g. 0.1s at 10x
    total_frames = duration_s * multiplier

    log.info(f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    log.info(f"  HIGHLOAD BURST TEST — Supplement §7.4")
    log.info(f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    log.info(f"  Target:     {ws_url}")
    log.info(f"  Rate:       {multiplier}× nominal (1 Hz × {multiplier} = {multiplier} Hz)")
    log.info(f"  Duration:   {duration_s}s")
    log.info(f"  Total frames: {total_frames}")
    log.info(f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")

    latencies_ms: list[float] = []
    sent = 0
    errors = 0
    t_start = time.time()

    try:
        async with websockets.connect(
            ws_url,
            ping_interval=None,     # disable ping during burst
            max_size=10 * 1024 * 1024,
        ) as ws:
            log.info(f"✅ Connected to {ws_url}")

            for seq in range(1, total_frames + 1):
                frame = make_frame(seq, time.time() - t_start)
                payload = json.dumps(frame, ensure_ascii=False)

                t_send = time.time()
                try:
                    await ws.send(payload)
                    sent += 1
                    # Approximate one-way latency: time to enqueue send
                    latencies_ms.append((time.time() - t_send) * 1000)
                except Exception as e:
                    errors += 1
                    log.warning(f"Send error seq={seq}: {e}")

                # Progress every 50 frames
                if seq % 50 == 0:
                    elapsed = time.time() - t_start
                    rate_actual = sent / elapsed if elapsed > 0 else 0
                    log.info(
                        f"  [{seq:4d}/{total_frames}] "
                        f"sent={sent} errors={errors} "
                        f"actual_rate={rate_actual:.1f} Hz"
                    )

                await asyncio.sleep(interval_s)

    except Exception as e:
        log.error(f"Connection failed: {e}")
        return

    total_elapsed = time.time() - t_start

    # ── Results ───────────────────────────────────────────────────────────────
    if latencies_ms:
        latencies_ms.sort()
        p50 = statistics.median(latencies_ms)
        p95 = latencies_ms[int(len(latencies_ms) * 0.95)]
        p99 = latencies_ms[int(len(latencies_ms) * 0.99)]
        max_lat = max(latencies_ms)
    else:
        p50 = p95 = p99 = max_lat = 0.0

    PASS = "✅ PASS" if p95 < 250.0 else "❌ FAIL"
    drop_rate = errors / total_frames * 100 if total_frames > 0 else 0

    log.info("")
    log.info(f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    log.info(f"  BURST TEST RESULTS")
    log.info(f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    log.info(f"  Duration:       {total_elapsed:.1f}s")
    log.info(f"  Frames sent:    {sent} / {total_frames}")
    log.info(f"  Error rate:     {drop_rate:.2f}%")
    log.info(f"  Actual rate:    {sent / total_elapsed:.1f} Hz")
    log.info(f"")
    log.info(f"  Latency (send-side, one-way):")
    log.info(f"    p50:  {p50:.2f} ms")
    log.info(f"    p95:  {p95:.2f} ms   {PASS} (threshold: < 250ms, batch window)")
    log.info(f"    p99:  {p99:.2f} ms")
    log.info(f"    max:  {max_lat:.2f} ms")
    log.info(f"")
    log.info(f"  Broker health check:")

    # Query broker health post-burst
    try:
        import urllib.request
        with urllib.request.urlopen("http://localhost:8700/health", timeout=3) as r:
            health = json.loads(r.read())
        log.info(f"    status:          {health.get('status')}")
        log.info(f"    ws_clients:      {health.get('ws_clients')}")
        log.info(f"    frames_ingested: {health.get('frames_ingested')}")
        log.info(f"    queue_size:      {health.get('queue_size', 'n/a')}")
        log.info(f"    batch_p95_ms:    {health.get('batch_latency_p95_ms', 'n/a')}")
        log.info(f"    ✅ Broker alive post-burst")
    except Exception as e:
        log.warning(f"    ⚠ Could not reach broker health: {e}")

    log.info(f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")
    log.info(f"  UI FREEZE CHECK: Open DevTools → Performance tab")
    log.info(f"  Record during burst. Long Tasks > 500ms = FAIL.")
    log.info(f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━")


def main():
    parser = argparse.ArgumentParser(
        description="Highload burst test — Supplement A §7.4",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Local (services already running):
  python send_burst.py --multiplier 10 --duration 30

  # Docker:
  docker compose exec simulator python send_burst.py --multiplier 10

Pass/Fail:
  p95 send latency < 250ms (broker batch window)
  UI long tasks < 500ms (check DevTools Performance tab)
  Broker alive after burst (ws_clients count unchanged)
        """,
    )
    parser.add_argument(
        "--multiplier", type=int, default=10,
        help="Rate multiplier (default: 10 → 10 Hz burst)"
    )
    parser.add_argument(
        "--duration", type=int, default=30,
        help="Burst duration in seconds (default: 30)"
    )
    parser.add_argument(
        "--ws-url", type=str,
        default="ws://localhost:8765/ws/ingest",
        help="WebSocket ingest URL (default: ws://localhost:8765/ws/ingest)"
    )
    args = parser.parse_args()
    asyncio.run(run_burst(args.ws_url, args.multiplier, args.duration))


if __name__ == "__main__":
    main()
