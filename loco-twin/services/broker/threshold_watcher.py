"""
Threshold File Watcher — Supplement A §5.2
==========================================
Hot-reloads thresholds.json without broker restart.
Changes apply to the NEXT HI evaluation cycle (< 1 second latency).

Uses watchdog for inotify-based file change detection.
Fallback: manual poll every 5 seconds if watchdog unavailable.
"""

from __future__ import annotations
import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger("threshold_watcher")

DEFAULT_THRESHOLDS: dict = {
    "_meta": {"version": "2.0.0"},
    "hi_weights": {"brake": 0.40, "traction": 0.30, "cooling": 0.18, "electrical": 0.12},
    "kz8a": {
        "stator_temp":    {"normal_max_c": 120, "warning_min_c": 121, "degraded_min_c": 141, "critical_min_c": 155},
        "bearing_temp":   {"normal_max_c": 80,  "critical_min_c": 110},
        "ted_current":    {"normal_max_a": 850,  "critical_min_a": 1050},
        "igbt_temp":      {"normal_max_c": 70,   "critical_min_c": 95},
        "brake_pipe":     {"normal_min_kgf": 4.8, "critical_min_kgf": 3.5, "rupture_rate_kgf_per_s": 0.4},
        "main_reservoir": {"normal_min_kgf": 7.5, "critical_min_kgf": 6.0},
        "catenary_voltage":    {"normal_min_kv": 21.5, "critical_min_kv": 17.5},
        "control_bus_voltage": {"normal_min_v": 100,   "critical_min_v": 80},
        "battery_charge_a":   {"normal_max_a": 30,    "critical_min_a": 55},
    },
    "te33a": {
        "oil_pressure":   {"normal_min_bar": 3.8, "critical_min_bar": 2.0},
        "coolant_temp":   {"normal_max_c": 91, "warning_min_c": 92, "critical_min_c": 102},
        "boost_pressure": {"normal_min_bar": 1.6, "critical_min_bar": 0.9},
        "egt":            {"normal_max_c": 580, "warning_min_c": 581, "critical_min_c": 671},
        "crankshaft_rpm": {"normal_max_rpm": 904, "critical_min_rpm": 1010},
        "dc_link_voltage":{"normal_max_v": 870, "critical_max_v": 960},
        "battery_voltage":{"normal_min_v": 62,  "critical_min_v": 54},
        "brake_pipe":     {"normal_min_kgf": 5.0, "critical_min_kgf": 3.6, "rupture_rate_kgf_per_s": 0.4},
    },
    "grades": {
        "A": {"hi_min": 0.90}, "B": {"hi_min": 0.75},
        "C": {"hi_min": 0.55}, "D": {"hi_min": 0.30}, "E": {"hi_min": 0.00},
    },
}


def _resolve_config_path() -> Optional[Path]:
    """Find thresholds.json — Docker mount first, then local dev path."""
    candidates = [
        Path("/config/thresholds.json"),                                    # Docker
        Path(__file__).parent.parent.parent / "config" / "thresholds.json",  # Local dev
    ]
    for p in candidates:
        if p.exists():
            return p
    return None


def load_thresholds(path: Optional[Path] = None) -> dict:
    """Load and return thresholds.json, falling back to DEFAULT_THRESHOLDS."""
    p = path or _resolve_config_path()
    if p is None:
        log.warning("thresholds.json not found — using built-in defaults")
        return DEFAULT_THRESHOLDS.copy()
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        log.info(f"Thresholds loaded: {p} (v{data.get('_meta', {}).get('version', '?')})")
        return data
    except Exception as e:
        log.error(f"Failed to load thresholds from {p}: {e} — using defaults")
        return DEFAULT_THRESHOLDS.copy()


class ThresholdWatcher:
    """
    Supplement §5.2 — hot-reload thresholds.json without restart.

    Uses watchdog when available, falls back to async poll.
    Calls on_change(new_config) whenever the file changes.
    """

    def __init__(self, on_change: Callable[[dict], None]):
        self._on_change    = on_change
        self._config_path  = _resolve_config_path()
        self._last_mtime   = 0.0
        self._current      = load_thresholds(self._config_path)
        self._loop         = None
        self._task         = None

    @property
    def current(self) -> dict:
        return self._current

    async def start(self):
        """Start async poll loop (1s interval — effectively instant for hackathon)."""
        self._loop = asyncio.get_running_loop()
        self._task = asyncio.create_task(self._poll_loop())
        log.info(f"ThresholdWatcher started — watching: {self._config_path}")

    async def _poll_loop(self):
        while True:
            await asyncio.sleep(1.0)
            if self._config_path and self._config_path.exists():
                try:
                    mtime = os.path.getmtime(self._config_path)
                    if mtime != self._last_mtime:
                        self._last_mtime = mtime
                        new_config = load_thresholds(self._config_path)
                        self._current = new_config
                        self._on_change(new_config)
                        log.info(
                            f"✅ Thresholds hot-reloaded (v{new_config.get('_meta',{}).get('version','?')}) "
                            f"— changes active within 1s"
                        )
                except Exception as e:
                    log.error(f"Threshold reload error: {e}")

    def stop(self):
        if self._task:
            self._task.cancel()
