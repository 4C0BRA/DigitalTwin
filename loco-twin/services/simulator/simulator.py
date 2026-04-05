#!/usr/bin/env python3
"""
loco-twin — Telemetry Simulator v2.0
======================================
Generates physically-coherent synthetic telemetry for KZ8A and TE33A
locomotives, conforming 100% to JSON Schema v2.0 (Whitepaper §5.2).

Usage:
  python simulator.py --mode normal
  python simulator.py --mode spike
  python simulator.py --mode brake_fail
  python simulator.py --mode normal --model te33a
  python simulator.py --mode normal --ws-url ws://localhost:8765/ws/ingest
  python simulator.py --mode normal --stdout   # print to stdout only (no WS)

Physics (Whitepaper v2.0 §2):
  Speed      v(t) = 80 + 20·sin(2π·t/120)            [km/h, 2-minute sinusoid]
  Coolant T  T(t) = T_base + 1.2·(t_s/60)            [°C, +1.2°C/min drift]
  Brake TM   P(t) = 5.05 + N(0, 0.03)               [kgf/cm², gaussian noise]
  Stator T   T_s = 108 + speed/150 + N(0, 0.5)       [thermally coupled to load]

Modes:
  normal     — 1 Hz, all healthy, gentle sinusoid — steady-state operations
  spike      — 10 Hz burst, same physics (highload test, Supplement §7.4)
  brake_fail — 1 Hz; t < 30s: normal; t >= 30s: rapid pipe drop → brake_trip_event=True

JSON Schema: v2.0 verbatim from Whitepaper §5.2
  All fields present: header.seq_no, quality_state, subsystem_scores,
                      brake_trip_event, trend.ttw_min, active_faults
"""

import argparse
import asyncio
import json
import logging
import math
import random
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from typing import List, Optional

# ── Optional WebSocket import ─────────────────────────────────────────────────
try:
    import websockets
    WS_AVAILABLE = True
except ImportError:
    WS_AVAILABLE = False

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s"
)
log = logging.getLogger("simulator")


# =============================================================================
# CONSTANTS — Whitepaper §2.1 (KZ8A) and §2.2 (TE33A) threshold values
# =============================================================================

KZ8A_THRESHOLDS = {
    "stator_temp":   {"normal_max": 120, "warn_min": 121, "degraded_min": 141, "crit_min": 155},
    "bearing_temp":  {"normal_max": 80,  "warn_min": 81,  "crit_min": 110},
    "ted_current":   {"normal_max": 850, "warn_min": 851, "crit_min": 1050},
    "igbt_temp":     {"normal_max": 70,  "warn_min": 71,  "crit_min": 95},
    "brake_pipe":    {"normal_min": 4.8, "normal_max": 5.2, "warn_min": 4.3, "crit_min": 3.5},
    "main_reservoir":{"normal_min": 7.5, "normal_max": 9.0, "warn_min": 7.0, "crit_min": 6.0},
    "brake_cylinder":{"normal_min": 3.8, "normal_max": 4.2, "warn_crit_max": 4.5},
    "catenary_kv":   {"normal_min": 21.5,"normal_max": 29.0,"warn_min": 19.0,"crit_min": 17.5},
    "pantograph_a":  {"normal_max": 520, "warn_min": 521, "crit_min": 650},
    "control_v":     {"normal_min": 100, "normal_max": 125,"warn_min": 90,  "crit_min": 80},
    "batt_charge_a": {"normal_max": 30,  "warn_min": 31,  "crit_min": 55},
}

TE33A_THRESHOLDS = {
    "oil_pressure":  {"normal_min": 3.8, "normal_max": 6.5, "warn_min": 2.8, "crit_min": 2.0},
    "coolant_temp":  {"normal_max": 91,  "warn_min": 92,   "crit_min": 102},
    "boost_pressure":{"normal_min": 1.6, "normal_max": 2.8, "warn_min": 1.3, "crit_min": 0.9},
    "egt":           {"normal_max": 580, "warn_min": 581,  "crit_min": 671},
    "crankshaft_rpm":{"normal_min": 270, "normal_max": 904,"warn_min": 905, "crit_min": 1010},
    "fuel_consumption":{"normal_max": 420,"warn_min": 460, "crit_min": 510},
    "dc_link_v":     {"normal_min": 450, "normal_max": 870,"warn_max": 920, "crit_max": 960},
    "battery_v":     {"normal_min": 62,  "normal_max": 72, "warn_min": 58,  "crit_min": 54},
    "brake_pipe":    {"normal_min": 5.0, "normal_max": 5.4,"warn_min": 4.4, "crit_min": 3.6},
}

HI_WEIGHTS = {"brake": 0.40, "traction": 0.30, "cooling": 0.18, "electrical": 0.12}

GRADE_TABLE = [
    (0.90, "A"), (0.75, "B"), (0.55, "C"), (0.30, "D"), (0.00, "E")
]

TREND_WINDOW = 600   # OLS regression window (10 min at 1 Hz)


# =============================================================================
# HEALTH INDEX ENGINE — Whitepaper §3.2–§3.8
# =============================================================================

def param_score(health_pct: float) -> float:
    """
    Piecewise linear s(v) from Whitepaper §3.2.
    Input:  health_pct ∈ [0, 100] — 100 = perfectly healthy, 0 = critical
    Output: score ∈ [0.0, 1.0]
    """
    v = health_pct / 100.0
    if v >= 0.70:
        return 1.0
    if v >= 0.50:
        return 0.5 + (v - 0.50) / 0.20 * 0.5
    if v >= 0.20:
        return (v - 0.20) / 0.30 * 0.5
    return 0.0


def health_pct_high_bad(val: float, normal_max: float, crit_min: float) -> float:
    """Health % for parameters where HIGH values are bad (temperature, current, etc.)."""
    if val <= normal_max:
        return 100.0
    if val >= crit_min:
        return 0.0
    return 100.0 * (crit_min - val) / (crit_min - normal_max)


def health_pct_low_bad(val: float, normal_min: float, crit_min: float) -> float:
    """Health % for parameters where LOW values are bad (pressure, voltage, etc.)."""
    if val >= normal_min:
        return 100.0
    if val <= crit_min:
        return 0.0
    return 100.0 * (val - crit_min) / (normal_min - crit_min)


def grade_from_hi(hi: float) -> str:
    """Map HI value to grade letter per Whitepaper §3.8."""
    for threshold, letter in GRADE_TABLE:
        if hi >= threshold:
            return letter
    return "E"


def compute_trend_penalty(
    slope_per_min: float,
    current_val: float,
    warn_min: float,
    crit_min: float
) -> float:
    """
    If-else priority penalty from Whitepaper §3.5.
    Anti-accumulation: exactly one branch fires — never both 0.04 + 0.08.
    """
    if slope_per_min <= 0:
        return 0.0
    predicted_5min  = current_val + slope_per_min * 5
    predicted_15min = current_val + slope_per_min * 15

    if predicted_5min >= crit_min:
        return 0.12          # Priority 1: critical imminent
    elif predicted_5min >= warn_min and current_val < warn_min:
        return 0.04          # Priority 2: entering warning
    elif predicted_15min >= warn_min and current_val < warn_min:
        return 0.02          # Priority 3: slow drift warning
    return 0.0               # Priority 4: no actionable trend


# =============================================================================
# INCREMENTAL OLS (WELFORD) — Whitepaper §3.6
# =============================================================================

class WelfordOLS:
    """
    O(1) per-sample incremental OLS slope estimator over a fixed sliding window.
    Whitepaper §3.6: N=600 points, returns β in units/second.
    """

    def __init__(self, window: int = TREND_WINDOW):
        self.window = window
        self.buf: deque = deque(maxlen=window)
        self._n = 0
        self._sum_x = 0.0
        self._sum_y = 0.0
        self._sum_xx = 0.0
        self._sum_xy = 0.0

    def push(self, y: float) -> float:
        """Add one sample; return current slope β_per_second."""
        x_new = self._n + 1

        if len(self.buf) == self.window:
            # Remove oldest contribution
            x_old = x_new - self.window
            y_old = self.buf[0]
            self._sum_x  -= x_old
            self._sum_y  -= y_old
            self._sum_xx -= x_old * x_old
            self._sum_xy -= x_old * y_old

        self.buf.append(y)
        self._sum_x  += x_new
        self._sum_y  += y
        self._sum_xx += x_new * x_new
        self._sum_xy += x_new * y
        self._n += 1

        n = len(self.buf)
        if n < 2:
            return 0.0

        denom = n * self._sum_xx - self._sum_x ** 2
        if abs(denom) < 1e-9:
            return 0.0
        return (n * self._sum_xy - self._sum_x * self._sum_y) / denom


# =============================================================================
# KZ8A STATE MODEL — Physics per Whitepaper §2.1
# =============================================================================

@dataclass
class KZ8AState:
    """Mutable state for a single KZ8A unit. All physics are causal."""

    unit_id: str = "KZ8A-0047"
    source_id: str = "KZ8A-0047-BOGIE-1"
    lat: float = 43.2551
    lon: float = 76.9126
    heading_deg: int = 142
    elapsed_s: float = 0.0

    # Physics accumulators
    coolant_base_temp: float = 82.0      # °C — will slowly rise at +1.2°C/min
    brake_pipe_kgf: float = 5.05
    prev_brake_pipe: float = 5.05
    brake_trip_active: bool = False

    # OLS trend engine for stator temp (tracked per simulator)
    stator_ols: WelfordOLS = field(default_factory=WelfordOLS)
    stator_current: float = 108.0

    def tick(self, dt_s: float = 1.0):
        """Advance simulation by dt_s seconds."""
        self.elapsed_s += dt_s

    @property
    def speed_kmh(self) -> float:
        """v(t) = 80 + 20·sin(2π·t/120)  — 2-minute sinusoid, Whitepaper §2 physics."""
        return 80.0 + 20.0 * math.sin(2 * math.pi * self.elapsed_s / 120.0)

    @property
    def coolant_temp_c(self) -> float:
        """T(t) = T_base + 1.2·(t/60)  — +1.2 °C/min drift, Supplement §2.4."""
        return self.coolant_base_temp + 1.2 * (self.elapsed_s / 60.0)

    def stator_temp_for_axle(self, axle_id: int) -> float:
        """T_stator ≈ 108 + load_factor + N(0, 0.5) — thermally coupled to drive power."""
        speed = self.speed_kmh
        load_delta = (speed - 60.0) / 150.0 * 10.0   # +10°C at max speed vs 60km/h base
        base = 108.0 + load_delta
        noise = random.gauss(0, 0.5)
        # Axle 3 runs ~2°C hotter (simulates a slightly degraded motor)
        axle_offset = 2.0 if axle_id == 3 else 0.0
        return round(base + axle_offset + noise, 1)

    def bearing_temp_for_axle(self, axle_id: int) -> float:
        return round(70.0 + (self.speed_kmh / 100.0) * 8.0 + random.gauss(0, 0.3), 1)

    def ted_current_for_axle(self, axle_id: int) -> float:
        speed = self.speed_kmh
        # Current is inversely related to speed at constant power: I ≈ P/V_back_emf
        base_current = 800.0 - (speed - 60.0) * 1.5
        return round(max(200.0, base_current + random.gauss(0, 8.0)))

    def igbt_temp_for_axle(self, axle_id: int) -> float:
        return round(62.0 + (self.speed_kmh / 100.0) * 5.0 + random.gauss(0, 0.4), 1)

    def rotor_rpm_for_axle(self, axle_id: int) -> float:
        # n = v / (π · d) · 1000/3.6 — wheel diameter 1.25m
        v_ms = self.speed_kmh / 3.6
        rpm = v_ms / (math.pi * 1.25) * 60.0
        return round(rpm + random.gauss(0, 5.0))

    def elec_drive_power_kw(self) -> float:
        """P_elec = U_DC × I_DC (NOT wheel power — Whitepaper §4.1)."""
        avg_current = sum(self.ted_current_for_axle(i) for i in range(1, 9)) / 8.0
        # U_bus inversely proportional to current (simplified back-EMF model)
        u_bus = 800.0 - avg_current * 0.1
        return round(avg_current * 8 * u_bus / 1000.0, 1)


# =============================================================================
# TE33A STATE MODEL — Physics per Whitepaper §2.2
# =============================================================================

@dataclass
class TE33AState:
    """Mutable state for a single TE33A unit."""

    unit_id: str = "TE33A-0012"
    source_id: str = "TE33A-0012-DIESEL-1"
    lat: float = 43.5924
    lon: float = 74.2151
    heading_deg: int = 295
    elapsed_s: float = 0.0

    # TE33A specific state
    notch: int = 6              # 1-8, GE Evolution notch system
    coolant_drift: float = 0.0  # Slow increasing drift
    brake_trip_active: bool = False
    brake_pipe_kgf: float = 5.2
    prev_brake_pipe: float = 5.2

    coolant_ols: WelfordOLS = field(default_factory=WelfordOLS)

    def tick(self, dt_s: float = 1.0):
        self.elapsed_s += dt_s
        # Coolant drift: +1.2°C/min
        self.coolant_drift += 1.2 * dt_s / 60.0
        # Notch oscillates between 5-7 based on speed demand (simplified)
        if int(self.elapsed_s) % 45 == 0:
            self.notch = random.choice([5, 6, 6, 7])

    @property
    def crankshaft_rpm(self) -> float:
        """n = 270 + (notch-1) × 90.5 — linear interpolation across notch positions."""
        rpm_map = {1: 270, 2: 360, 3: 451, 4: 542, 5: 633, 6: 724, 7: 814, 8: 904}
        return float(rpm_map.get(self.notch, 724)) + random.gauss(0, 2.0)

    @property
    def coolant_temp_c(self) -> float:
        """Thermal coupling to notch + slow drift. Normal range 74–91°C."""
        base = 74.0 + self.notch * 2.0
        return round(base + self.coolant_drift + random.gauss(0, 0.4), 1)

    @property
    def oil_pressure_bar(self) -> float:
        """Oil pressure: 3.8–6.5 bar, inversely coupled to notch (pump load)."""
        return round(6.5 - self.notch * 0.3 + random.gauss(0, 0.05), 2)

    @property
    def boost_pressure_bar(self) -> float:
        """Turbocharger boost: 1.6–2.8 bar, coupled to notch."""
        return round(1.2 + self.notch * 0.2 + random.gauss(0, 0.03), 2)

    @property
    def egt_c(self) -> float:
        """EGT: 420–580°C normal, thermally coupled to notch."""
        return round(380.0 + self.notch * 25.0 + random.gauss(0, 3.0), 1)

    @property
    def fuel_consumption_kgh(self) -> float:
        """Fuel flow per notch: 28–420 kg/h (BSFC ≈ 220 g/kWh model)."""
        notch_power_kw = [0, 180, 540, 900, 1350, 1800, 2430, 2970, 3283]
        power = notch_power_kw[min(self.notch, 8)]
        # kg/h = kW × BSFC / 1000
        return round(power * 0.220 + random.gauss(0, 2.0), 1)

    @property
    def dc_link_voltage_v(self) -> float:
        """DC link bus voltage after rectifier: 450–870V DC."""
        return round(450.0 + self.notch * 52.5 + random.gauss(0, 2.0), 1)

    @property
    def elec_drive_power_kw(self) -> float:
        """P_elec = U_DC × I_DC — TE33A rated 3283 kW at notch 8."""
        u = self.dc_link_voltage_v
        notch_current = [0, 200, 400, 600, 800, 1200, 1600, 2000, 2400]
        i = notch_current[min(self.notch, 8)] + random.gauss(0, 10.0)
        return round(u * i / 1000.0, 1)

    @property
    def speed_kmh(self) -> float:
        """TE33A speed: sinusoid around 70 km/h baseline."""
        return 70.0 + 15.0 * math.sin(2 * math.pi * self.elapsed_s / 150.0)


# =============================================================================
# FRAME BUILDERS — JSON Schema v2.0 verbatim (Whitepaper §5.2)
# =============================================================================

def build_kz8a_frame(state: KZ8AState, seq_no: int, brake_trip: bool = False) -> dict:
    """
    Build a complete JSON Schema v2.0 frame for KZ8A.
    ALL fields from §5.2 are present — no simplification.
    """
    now_ms = int(time.time() * 1000)
    speed = state.speed_kmh

    # ── Motor array (8 TEDs) ─────────────────────────────────────────────────
    motors = []
    stator_temps = []
    for axle_id in range(1, 9):
        st = state.stator_temp_for_axle(axle_id)
        stator_temps.append(st)
        bt = state.bearing_temp_for_axle(axle_id)
        curr = state.ted_current_for_axle(axle_id)
        igbt = state.igbt_temp_for_axle(axle_id)
        rpm = state.rotor_rpm_for_axle(axle_id)

        # Per-motor score (feeds subsystem_scores.traction)
        st_health = health_pct_high_bad(st, 120.0, 155.0)
        bt_health = health_pct_high_bad(bt, 80.0, 110.0)
        i_health  = health_pct_high_bad(curr, 850.0, 1050.0)
        motor_score = round(
            (param_score(st_health) * 0.5 + param_score(bt_health) * 0.3 + param_score(i_health) * 0.2),
            3
        )
        motors.append({
            "axle_id": axle_id,
            "stator_temp_c": st,
            "bearing_temp_c": bt,
            "current_a": curr,
            "speed_rpm": rpm,
            "igbt_temp_c": igbt,
            "score": motor_score,
            "quality_state": "valid"
        })

    # ── Brake pressures ───────────────────────────────────────────────────────
    prev_bp = state.brake_pipe_kgf
    if brake_trip:
        # Rapid depressurization: >0.4 kgf/cm²/s — triggers F-0567 (Whitepaper §2.1.2)
        state.brake_pipe_kgf = max(1.0, state.brake_pipe_kgf - random.uniform(0.5, 0.9))
        dp_rate = round(prev_bp - state.brake_pipe_kgf, 3)
    else:
        state.brake_pipe_kgf = round(5.05 + random.gauss(0, 0.03), 2)
        dp_rate = round(abs(state.brake_pipe_kgf - prev_bp), 3)

    brake_trip_event = brake_trip and (
        state.brake_pipe_kgf < 3.5 or dp_rate > 0.4
    )

    brake_cyl = [round(4.0 + random.gauss(0, 0.07), 2) for _ in range(8)]
    main_res   = round(8.4 + random.gauss(0, 0.08), 2)
    feed_pipe  = round(9.2 + random.gauss(0, 0.05), 2)

    # ── Electrical ────────────────────────────────────────────────────────────
    catenary_kv    = round(25.0 + random.gauss(0, 0.2), 2)
    pantograph_a   = round(6240.0 / (catenary_kv * 1000.0) * 1000.0 + random.gauss(0, 5), 0)
    control_bus_v  = round(112.0 + random.gauss(0, 1.5), 1)
    batt_charge_a  = round(max(2.0, 18.0 + random.gauss(0, 2.0)), 1)

    # ── Health Index ──────────────────────────────────────────────────────────
    # Brake subsystem score
    bp_health  = health_pct_low_bad(state.brake_pipe_kgf, 4.8, 3.5)
    mr_health  = health_pct_low_bad(main_res, 7.5, 6.0)
    score_brake = round(
        (param_score(bp_health) * 0.6 + param_score(mr_health) * 0.4),
        3
    )

    # Traction subsystem score (mean of all motor scores + efficiency)
    motor_scores = [m["score"] for m in motors]
    efficiency_pct = round(91.0 + random.gauss(0, 0.5), 1)
    eff_health = max(0.0, (efficiency_pct - 82.0) / (89.0 - 82.0) * 100.0)
    score_traction = round(
        sum(motor_scores) / len(motor_scores) * 0.85 + param_score(eff_health) * 0.15,
        3
    )

    # Cooling subsystem — stator temps drive this
    max_stator = max(stator_temps)
    cool_health = health_pct_high_bad(max_stator, 120.0, 155.0)
    score_cooling = round(param_score(cool_health), 3)

    # Electrical subsystem
    cat_health  = health_pct_low_bad(catenary_kv, 21.5, 17.5) if catenary_kv < 21.5 else 100.0
    ctrl_health = health_pct_low_bad(control_bus_v, 100.0, 80.0)
    batt_health = health_pct_high_bad(batt_charge_a, 30.0, 55.0)
    score_electrical = round(
        (param_score(cat_health) * 0.5 + param_score(ctrl_health) * 0.3 + param_score(batt_health) * 0.2),
        3
    )

    # OLS trend on stator temp (axle 3 — hottest)
    stator_slope_per_s = state.stator_ols.push(stator_temps[2])
    slope_per_min = round(stator_slope_per_s * 60.0, 3)

    # Trend penalty (if-else, anti-accumulation — Whitepaper §3.5)
    trend_penalty = compute_trend_penalty(
        slope_per_min, max_stator,
        warn_min=121.0, crit_min=155.0
    )
    # Coolant trend penalty (also relevant)
    coolant_temp = state.coolant_temp_c
    coolant_slope_per_min = 1.2  # Known drift rate from physics
    coolant_penalty = compute_trend_penalty(
        coolant_slope_per_min, coolant_temp,
        warn_min=92.0, crit_min=102.0
    )
    # Take the higher of the two (but still one at a time — not summed)
    trend_penalty = max(trend_penalty, coolant_penalty)

    # Raw HI (Whitepaper §3.4)
    hi_raw = (
        HI_WEIGHTS["brake"]      * score_brake      +
        HI_WEIGHTS["traction"]   * score_traction   +
        HI_WEIGHTS["cooling"]    * score_cooling     +
        HI_WEIGHTS["electrical"] * score_electrical
    )

    # Apply trend penalty (Whitepaper §3.5)
    hi_trended = max(0.0, hi_raw - trend_penalty)

    # Kill switch (Whitepaper §3.7 — absolute override)
    kill_switch_active = False
    if brake_trip_event:
        hi_final = 0.0
        kill_switch_active = True
    elif score_traction == 0.0 or score_cooling == 0.0 or score_electrical == 0.0:
        hi_final = min(hi_trended, 0.290)
    else:
        hi_final = hi_trended

    hi_final = round(hi_final, 3)
    grade = grade_from_hi(hi_final)

    # ── TTW calculation ────────────────────────────────────────────────────────
    if coolant_slope_per_min > 0 and coolant_temp < 92.0:
        ttw_min = round((92.0 - coolant_temp) / coolant_slope_per_min, 1)
    else:
        ttw_min = None

    # ── Active faults ─────────────────────────────────────────────────────────
    active_faults = []
    if brake_trip_event:
        active_faults.append({
            "code": "F-0567",
            "name": "Brake Pipe Rapid Depressurization",
            "severity": "critical",
            "message_driver": "Тормозная система неисправна. СТОП. Не начинать движение.",
            "recommended_action": "STOP. Do not attempt to move. Contact dispatch immediately.",
            "triggered_at_ms": now_ms
        })
    if max_stator >= 141.0:
        active_faults.append({
            "code": "F-0141",
            "name": "Stator Thermal Aging Alert",
            "severity": "warning",
            "message_driver": "Температура статора повышена. Проверьте при следующей остановке.",
            "recommended_action": "Reduce traction load. Inspect at next depot.",
            "triggered_at_ms": now_ms
        })
    if coolant_penalty > 0:
        ttw_str = f"{ttw_min} мин" if ttw_min else "скоро"
        active_faults.append({
            "code": "W-TREND",
            "name": "Coolant Temperature Rising Trend",
            "severity": "warning",
            "message_driver": f"Температура охлаждения растёт. Вход в Warning через ~{ttw_str}.",
            "recommended_action": "Monitor coolant. Reduce speed if temp continues rising.",
            "triggered_at_ms": now_ms
        })

    # ── Assemble frame (100% §5.2 schema) ─────────────────────────────────────
    return {
        "header": {
            "seq_no": seq_no,
            "event_time_ms": now_ms,
            "source_id": state.source_id,
            "quality_state": "valid",
            "schema_version": "2.0.0"
        },
        "locomotive": {
            "model": "KZ8A",
            "unit_id": state.unit_id,
            "position": {
                # Route: Алматы-1 (76.91°E) → Шу (73.14°E) — westward, ~417 km
                # At 90 km/h avg → ~4.2 hrs → 15120 s for 3.77° lon → 0.0000249°/s
                # lat Алматы→Шу: 43.255 → 43.608 (+0.353°) over same 15120 s → +0.0000233°/s
                "lat": round(state.lat + state.elapsed_s * 0.0000233, 6),
                "lon": round(state.lon - state.elapsed_s * 0.0000249, 6),
                "speed_kmh": round(speed, 1),
                "heading_deg": state.heading_deg
            }
        },
        "traction": {
            "electrical_drive_power_kw": state.elec_drive_power_kw(),
            "drive_chain_efficiency_pct": efficiency_pct,
            "motors": motors
        },
        "brakes": {
            "brake_trip_event": brake_trip_event,
            "brake_pipe_pressure_kgf": round(state.brake_pipe_kgf, 2),
            "main_reservoir_pressure_kgf": main_res,
            "brake_cylinder_pressures_kgf": brake_cyl,
            "feed_pipe_pressure_kgf": feed_pipe,
            "pipe_dp_rate_kgf_per_s": dp_rate
        },
        "electrical": {
            "catenary_voltage_kv": catenary_kv,
            "pantograph_current_a": int(pantograph_a),
            "control_bus_voltage_v": control_bus_v,
            "battery_charge_current_a": batt_charge_a
        },
        "health_index": {
            "hi_value": hi_final,
            "grade": grade,
            "trend_penalty": round(trend_penalty, 3),
            "kill_switch_active": kill_switch_active,
            "subsystem_scores": {
                "brake":      score_brake,
                "traction":   score_traction,
                "cooling":    score_cooling,
                "electrical": score_electrical
            },
            "computed_at_ms": now_ms
        },
        "active_faults": active_faults,
        "trend": {
            "parameter": "stator_temp_c_axle3",
            "slope_per_min": slope_per_min,
            "predicted_5min": round(max_stator + slope_per_min * 5, 1),
            "ttw_min": ttw_min,
            "window_size_pts": TREND_WINDOW
        }
    }


def build_te33a_frame(state: TE33AState, seq_no: int, brake_trip: bool = False) -> dict:
    """
    Build a complete JSON Schema v2.0 frame for TE33A.
    Extends base schema with 'diesel' section (model-specific).
    """
    now_ms = int(time.time() * 1000)

    state.tick(1.0)
    speed = state.speed_kmh
    coolant = state.coolant_temp_c
    oil_p = state.oil_pressure_bar
    boost = state.boost_pressure_bar
    egt = state.egt_c
    rpm = state.crankshaft_rpm
    fuel = state.fuel_consumption_kgh
    dc_v = state.dc_link_voltage_v
    batt_v = round(67.0 + random.gauss(0, 0.3), 1)

    # ── Brake ─────────────────────────────────────────────────────────────────
    prev_bp = state.brake_pipe_kgf
    if brake_trip:
        state.brake_pipe_kgf = max(1.0, state.brake_pipe_kgf - random.uniform(0.5, 0.9))
        dp_rate = round(prev_bp - state.brake_pipe_kgf, 3)
    else:
        state.brake_pipe_kgf = round(5.2 + random.gauss(0, 0.04), 2)
        dp_rate = round(abs(state.brake_pipe_kgf - prev_bp), 3)

    brake_trip_event = brake_trip and (
        state.brake_pipe_kgf < 3.6 or dp_rate > 0.4
    )

    # ── Health scores ─────────────────────────────────────────────────────────
    bp_health      = health_pct_low_bad(state.brake_pipe_kgf, 5.0, 3.6)
    score_brake    = round(param_score(bp_health), 3)

    oil_health     = health_pct_low_bad(oil_p, 3.8, 2.0)
    egt_health     = health_pct_high_bad(egt, 580.0, 671.0)
    rpm_health     = 100.0 if rpm <= 904 else health_pct_high_bad(rpm, 904.0, 1010.0)
    score_traction = round(
        (param_score(oil_health) * 0.35 + param_score(egt_health) * 0.35 + param_score(rpm_health) * 0.30),
        3
    )

    cool_health    = health_pct_high_bad(coolant, 91.0, 102.0)
    score_cooling  = round(param_score(cool_health), 3)

    dcv_health     = health_pct_high_bad(dc_v, 870.0, 960.0)
    batt_health    = health_pct_low_bad(batt_v, 62.0, 54.0)
    score_electrical = round(
        param_score(dcv_health) * 0.5 + param_score(batt_health) * 0.5,
        3
    )

    # OLS trend on coolant
    coolant_slope_per_s = state.coolant_ols.push(coolant)
    slope_per_min = round(coolant_slope_per_s * 60.0, 3)

    trend_penalty = compute_trend_penalty(
        slope_per_min, coolant, warn_min=92.0, crit_min=102.0
    )

    hi_raw = (
        HI_WEIGHTS["brake"]      * score_brake      +
        HI_WEIGHTS["traction"]   * score_traction   +
        HI_WEIGHTS["cooling"]    * score_cooling     +
        HI_WEIGHTS["electrical"] * score_electrical
    )
    hi_trended = max(0.0, hi_raw - trend_penalty)

    kill_switch_active = False
    if brake_trip_event:
        hi_final = 0.0
        kill_switch_active = True
    elif score_traction == 0.0 or score_cooling == 0.0:
        hi_final = min(hi_trended, 0.290)
    else:
        hi_final = hi_trended

    hi_final = round(hi_final, 3)
    grade = grade_from_hi(hi_final)

    if slope_per_min > 0 and coolant < 92.0:
        ttw_min = round((92.0 - coolant) / slope_per_min, 1) if slope_per_min > 0 else None
    else:
        ttw_min = None

    active_faults = []
    if brake_trip_event:
        active_faults.append({
            "code": "BS-BRAKE",
            "name": "Brake System Critical — Pipe Depressurization",
            "severity": "critical",
            "message_driver": "Тормоза неисправны. СТОП. Не двигаться.",
            "recommended_action": "STOP. Emergency brake applied. Contact dispatch.",
            "triggered_at_ms": now_ms
        })
    if coolant >= 92.0:
        active_faults.append({
            "code": "BS-015",
            "name": "High Coolant Temperature",
            "severity": "warning",
            "message_driver": "Температура охлаждения повышена. Снизьте нагрузку до позиции 4.",
            "recommended_action": "Reduce notch to 4 or below. Monitor coolant.",
            "triggered_at_ms": now_ms
        })

    return {
        "header": {
            "seq_no": seq_no,
            "event_time_ms": now_ms,
            "source_id": state.source_id,
            "quality_state": "valid",
            "schema_version": "2.0.0"
        },
        "locomotive": {
            "model": "TE33A",
            "unit_id": state.unit_id,
            "position": {
                # Route: Отар (74.22°E) → Жамбыл (71.47°E) — westward, ~184 km  
                # At 75 km/h avg → ~2.45 hrs → 8820 s for 2.75° lon → 0.0000312°/s
                # lat Отар→Жамбыл: 43.592 → 42.903 (−0.689°) → −0.0000781°/s
                "lat": round(state.lat - state.elapsed_s * 0.0000781, 6),
                "lon": round(state.lon - state.elapsed_s * 0.0000312, 6),
                "speed_kmh": round(speed, 1),
                "heading_deg": state.heading_deg
            }
        },
        "traction": {
            "electrical_drive_power_kw": state.elec_drive_power_kw,
            "drive_chain_efficiency_pct": round(89.0 + random.gauss(0, 0.4), 1),
            "motors": [
                {
                    "axle_id": i,
                    "stator_temp_c": None,       # TE33A has DC series motors, no stator windings
                    "bearing_temp_c": round(72.0 + random.gauss(0, 0.5), 1),
                    "current_a": round(dc_v * 0.45 / 6 + random.gauss(0, 5)),
                    "speed_rpm": round(rpm * 0.42 + random.gauss(0, 3)),   # Gear ratio ~0.42
                    "igbt_temp_c": None,         # TE33A has thyristors, not IGBTs
                    "score": score_traction,
                    "quality_state": "valid"
                } for i in range(1, 7)
            ]
        },
        "brakes": {
            "brake_trip_event": brake_trip_event,
            "brake_pipe_pressure_kgf": round(state.brake_pipe_kgf, 2),
            "main_reservoir_pressure_kgf": round(8.5 + random.gauss(0, 0.1), 2),
            "brake_cylinder_pressures_kgf": [round(3.9 + random.gauss(0, 0.06), 2) for _ in range(6)],
            "feed_pipe_pressure_kgf": None,      # Not present on TE33A (different compressor system)
            "pipe_dp_rate_kgf_per_s": dp_rate
        },
        "electrical": {
            "catenary_voltage_kv": None,         # Diesel-electric — no catenary
            "pantograph_current_a": None,
            "control_bus_voltage_v": batt_v,    # For TE33A: battery bus voltage (64V)
            "battery_charge_current_a": round(25.0 + random.gauss(0, 3.0), 1)
        },
        # ── TE33A-specific diesel section (model extension) ───────────────────
        "diesel": {
            "engine_model": "GEVO-12 (12V250GEVO)",
            "notch": state.notch,
            "crankshaft_rpm": round(rpm, 0),
            "oil_pressure_bar": oil_p,
            "coolant_temp_c": coolant,
            "boost_pressure_bar": boost,
            "exhaust_gas_temp_c": egt,
            "fuel_consumption_kgh": fuel,
            "fuel_level_pct": round(max(15.0, 72.0 - state.elapsed_s * 0.001), 1),
            "dc_link_voltage_v": dc_v,
            "ac_alternator_voltage_v": round(dc_v * 0.88 + random.gauss(0, 5.0), 1)
        },
        "health_index": {
            "hi_value": hi_final,
            "grade": grade,
            "trend_penalty": round(trend_penalty, 3),
            "kill_switch_active": kill_switch_active,
            "subsystem_scores": {
                "brake":      score_brake,
                "traction":   score_traction,
                "cooling":    score_cooling,
                "electrical": score_electrical
            },
            "computed_at_ms": now_ms
        },
        "active_faults": active_faults,
        "trend": {
            "parameter": "coolant_temp_c",
            "slope_per_min": slope_per_min,
            "predicted_5min": round(coolant + slope_per_min * 5, 1),
            "ttw_min": ttw_min,
            "window_size_pts": TREND_WINDOW
        }
    }


# =============================================================================
# ASYNC PUBLISHER
# =============================================================================

async def publish_ws(ws_url: str, frames_queue: asyncio.Queue, stop_event: asyncio.Event):
    """
    WebSocket publisher with exponential backoff reconnect.
    Supplement A §6.2: base 500ms, max 30s, ±30% jitter.
    """
    attempt = 0
    while not stop_event.is_set():
        delay = min(0.5 * (2 ** attempt), 30.0) * (1 + random.uniform(-0.3, 0.3))
        if attempt > 0:
            log.warning(f"WS reconnect attempt {attempt}, backoff {delay:.1f}s → {ws_url}")
            await asyncio.sleep(delay)

        try:
            async with websockets.connect(ws_url, ping_interval=15, ping_timeout=10) as ws:
                log.info(f"✅ WS connected → {ws_url}")
                attempt = 0
                while not stop_event.is_set():
                    try:
                        frame = frames_queue.get_nowait()
                        payload = json.dumps(frame, ensure_ascii=False)
                        await ws.send(payload)
                        frames_queue.task_done()
                    except asyncio.QueueEmpty:
                        await asyncio.sleep(0.01)
        except Exception as e:
            log.error(f"WS error: {e}")
            attempt += 1
            if attempt > 20:
                log.critical("Max WS reconnect attempts reached — printing to stdout only")
                break


async def run_simulator(args):
    """Main async simulation loop."""

    mode = args.mode
    model = args.model.lower()
    ws_url = args.ws_url
    stdout_only = args.stdout or not WS_AVAILABLE or not ws_url

    if not WS_AVAILABLE and ws_url:
        log.warning("websockets not installed — falling back to stdout. Run: pip install websockets")

    log.info(f"▶ Simulator starting | mode={mode} | model={model} | ws={ws_url or 'stdout'}")

    # Rate: 2 Hz normal, 10 Hz spike (updated per request for 500ms chart updates)
    rate_hz = 10.0 if mode == "spike" else 2.0
    interval_s = 1.0 / rate_hz

    # Initialize state
    if model == "kz8a":
        state = KZ8AState()
        builder = build_kz8a_frame
    else:
        state = TE33AState()
        builder = build_te33a_frame

    # WS queue
    frames_queue: asyncio.Queue = asyncio.Queue(maxsize=200)
    stop_event = asyncio.Event()

    tasks = []
    if not stdout_only and ws_url:
        tasks.append(asyncio.create_task(publish_ws(ws_url, frames_queue, stop_event)))

    seq_no = 0
    t_start = time.time()

    try:
        while True:
            seq_no += 1
            elapsed = time.time() - t_start

            # brake_fail: trigger brake failure after 30 seconds
            brake_active = (mode == "brake_fail") and (elapsed >= 30.0)

            if model == "kz8a":
                state.tick(interval_s)
                frame = builder(state, seq_no, brake_trip=brake_active)
            else:
                frame = builder(state, seq_no, brake_trip=brake_active)

            payload = json.dumps(frame, ensure_ascii=False)

            if not stdout_only and ws_url:
                try:
                    frames_queue.put_nowait(frame)
                except asyncio.QueueFull:
                    log.warning(f"Queue full — dropping frame seq={seq_no}")
            else:
                # Pretty print to stdout for verification
                if seq_no <= 3 or seq_no % 10 == 0:
                    compact = {
                        "seq": seq_no,
                        "t": elapsed,
                        "mode": mode,
                        "hi": frame["health_index"]["hi_value"],
                        "grade": frame["health_index"]["grade"],
                        "brake_trip": frame["brakes"]["brake_trip_event"],
                        "scores": frame["health_index"]["subsystem_scores"],
                        "trend_penalty": frame["health_index"]["trend_penalty"],
                        "ttw_min": frame["trend"]["ttw_min"],
                        "slope_per_min": frame["trend"]["slope_per_min"]
                    }
                    if model == "kz8a":
                        compact["speed_kmh"] = frame["locomotive"]["position"]["speed_kmh"]
                        compact["brake_pipe"] = frame["brakes"]["brake_pipe_pressure_kgf"]
                        compact["stator_max"] = max(m["stator_temp_c"] for m in frame["traction"]["motors"])
                    else:
                        compact["coolant_c"] = frame["diesel"]["coolant_temp_c"]
                        compact["notch"] = frame["diesel"]["notch"]
                        compact["egt_c"] = frame["diesel"]["exhaust_gas_temp_c"]
                    print(json.dumps(compact, ensure_ascii=False))
                    sys.stdout.flush()

            # Log key state changes
            if mode == "brake_fail" and elapsed >= 30.0 and frame["brakes"]["brake_trip_event"]:
                if seq_no % 5 == 0:
                    log.warning(
                        f"🚨 BRAKE TRIP EVENT | pipe={frame['brakes']['brake_pipe_pressure_kgf']} kgf "
                        f"| HI={frame['health_index']['hi_value']} | Grade={frame['health_index']['grade']}"
                    )
            elif seq_no % 10 == 0:
                log.info(
                    f"seq={seq_no:06d} | "
                    f"HI={frame['health_index']['hi_value']:.3f} "
                    f"Grade={frame['health_index']['grade']} | "
                    f"brake={frame['brakes']['brake_trip_event']} | "
                    f"trend_penalty={frame['health_index']['trend_penalty']:.3f} | "
                    f"ttw={frame['trend']['ttw_min']} min"
                )

            await asyncio.sleep(interval_s)

    except asyncio.CancelledError:
        pass
    except KeyboardInterrupt:
        log.info("Interrupted by user")
    finally:
        stop_event.set()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        log.info(f"Simulator stopped after {seq_no} frames")


# =============================================================================
# ENTRY POINT
# =============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="loco-twin Telemetry Simulator v2.0 — JSON Schema §5.2 compliant",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python simulator.py --mode normal
  python simulator.py --mode spike
  python simulator.py --mode brake_fail
  python simulator.py --mode normal --model te33a
  python simulator.py --mode normal --ws-url ws://localhost:8765/ws/ingest
  python simulator.py --mode normal --stdout
        """
    )
    parser.add_argument(
        "--mode",
        choices=["normal", "spike", "brake_fail"],
        default="normal",
        help="Simulation mode: normal (1Hz), spike (10Hz), brake_fail (brake trip after 30s)"
    )
    parser.add_argument(
        "--model",
        choices=["kz8a", "te33a"],
        default="kz8a",
        help="Locomotive model to simulate (default: kz8a)"
    )
    parser.add_argument(
        "--ws-url",
        default=None,
        help="WebSocket broker URL (e.g. ws://localhost:8765/ws/ingest). If omitted, prints to stdout."
    )
    parser.add_argument(
        "--stdout",
        action="store_true",
        help="Force stdout output even if --ws-url is set (for verification)"
    )
    parser.add_argument(
        "--validate",
        action="store_true",
        help="Generate one frame per mode, print schema validation summary, then exit"
    )

    args = parser.parse_args()

    if args.validate:
        _validate_schemas()
        return

    asyncio.run(run_simulator(args))


def _validate_schemas():
    """Quick smoke test — generate one frame per model, check all §5.2 fields present."""
    print("\n=== Schema v2.0 Validation ===\n")
    required_top = {"header", "locomotive", "traction", "brakes", "electrical", "health_index", "active_faults", "trend"}
    required_header = {"seq_no", "event_time_ms", "source_id", "quality_state", "schema_version"}
    required_hi = {"hi_value", "grade", "trend_penalty", "kill_switch_active", "subsystem_scores", "computed_at_ms"}
    required_scores = {"brake", "traction", "cooling", "electrical"}
    required_motor = {"axle_id", "stator_temp_c", "bearing_temp_c", "current_a", "speed_rpm", "igbt_temp_c", "score", "quality_state"}

    errors = []

    for model_name, StateClass, builder in [("KZ8A", KZ8AState, build_kz8a_frame), ("TE33A", TE33AState, build_te33a_frame)]:
        state = StateClass()
        if model_name == "KZ8A":
            state.tick(1.0)
        else:
            state.tick(1.0)
        frame = builder(state, seq_no=1, brake_trip=False)

        missing_top = required_top - set(frame.keys())
        missing_hdr = required_header - set(frame["header"].keys())
        missing_hi  = required_hi - set(frame["health_index"].keys())
        missing_sc  = required_scores - set(frame["health_index"]["subsystem_scores"].keys())

        motor_errs = []
        for m in frame["traction"]["motors"]:
            missing = required_motor - set(m.keys())
            if missing:
                motor_errs.append(f"axle_{m.get('axle_id','?')}: missing {missing}")

        ok = not (missing_top or missing_hdr or missing_hi or missing_sc or motor_errs)
        status = "✅ PASS" if ok else "❌ FAIL"
        print(f"{status} {model_name}")
        if missing_top:  print(f"  Missing top-level: {missing_top}"); errors.append(model_name)
        if missing_hdr:  print(f"  Missing header:    {missing_hdr}"); errors.append(model_name)
        if missing_hi:   print(f"  Missing HI:        {missing_hi}");  errors.append(model_name)
        if missing_sc:   print(f"  Missing scores:    {missing_sc}");  errors.append(model_name)
        if motor_errs:   print(f"  Motor errors:      {motor_errs}"); errors.append(model_name)

        print(f"  hi_value={frame['health_index']['hi_value']} "
              f"grade={frame['health_index']['grade']} "
              f"brake_trip={frame['brakes']['brake_trip_event']}")
        print(f"  scores={frame['health_index']['subsystem_scores']}")
        print(f"  trend={frame['trend']}")
        print()

    # Brake-fail validation
    kz_state = KZ8AState()
    kz_state.tick(1.0)
    # Simulate 30s elapsed
    kz_state.elapsed_s = 31.0
    kz_state.brake_pipe_kgf = 2.0  # Already below critical
    frame_bf = build_kz8a_frame(kz_state, seq_no=31, brake_trip=True)
    bte = frame_bf["brakes"]["brake_trip_event"]
    hi_bf = frame_bf["health_index"]["hi_value"]
    ks = frame_bf["health_index"]["kill_switch_active"]
    status = "✅ PASS" if (hi_bf == 0.0 and ks and frame_bf["health_index"]["grade"] == "E") else "❌ FAIL"
    print(f"{status} brake_fail kill switch: brake_trip={bte} HI={hi_bf} Kill={ks} Grade={frame_bf['health_index']['grade']}")

    print()
    if errors:
        print(f"❌ Validation FAILED for: {set(errors)}")
        sys.exit(1)
    else:
        print("✅ All schema validations passed — JSON §5.2 conformant")


if __name__ == "__main__":
    main()
