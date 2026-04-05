"""
Health Index Engine — Whitepaper v2.0 §3.1–3.7
================================================
STRICT RULE: The Health Index math (sections 3.1–3.7) is not subject to change.
Every function references the exact section from the whitepaper it implements.

Architecture:
  Raw sensor value
    → raw_to_health_pct()   → health % [0–100]
    → param_score()         → score ∈ [0.0, 1.0]   § 3.2
    → subsystem_score()     → H_sys ∈ [0.0, 1.0]   § 3.3
    → hi_raw()              → HI_raw                 § 3.4
    → apply_trend_penalty() → HI_trended             § 3.5
    → kill_switch()         → HI_final, grade        § 3.7
"""

from __future__ import annotations
from typing import Optional


# ─────────────────────────────────────────────────────────────────────────────
# §3.2 — Parameter Scoring Function s(v)
# ─────────────────────────────────────────────────────────────────────────────

def param_score(health_pct: float) -> float:
    """
    Whitepaper §3.2 — piecewise linear s(v).

    Input:  health_pct ∈ [0.0, 100.0]  — 100 = perfectly healthy, 0 = critical
    Output: score     ∈ [0.0, 1.0]

         ┌ 1.000                                  if v ≥ 70%     [Normal zone]
         │ 0.500 + (v − 0.50) / 0.20 × 0.500     if 50% ≤ v < 70% [Warning zone]
    s(v)=─┤ (v − 0.20) / 0.30 × 0.500            if 20% ≤ v < 50% [Critical approach]
         │ 0.000                                  if v < 20%     [Critical: system tripped]
         └
    """
    v = max(0.0, min(100.0, health_pct)) / 100.0
    if v >= 0.70:
        return 1.000
    if v >= 0.50:
        return 0.500 + (v - 0.50) / 0.20 * 0.500
    if v >= 0.20:
        return (v - 0.20) / 0.30 * 0.500
    return 0.000


# ─────────────────────────────────────────────────────────────────────────────
# Raw value → health% converters
# ─────────────────────────────────────────────────────────────────────────────

def health_high_bad(val: float, normal_max: float, crit_min: float) -> float:
    """
    Health % for parameters where HIGH values are dangerous (temperatures, currents).
    val ≤ normal_max → 100%  |  val ≥ crit_min → 0%  |  in between → linear
    """
    if val <= normal_max:
        return 100.0
    if val >= crit_min:
        return 0.0
    if crit_min == normal_max:
        return 0.0
    return 100.0 * (crit_min - val) / (crit_min - normal_max)


def health_low_bad(val: float, normal_min: float, crit_min: float) -> float:
    """
    Health % for parameters where LOW values are dangerous (pressures, voltages).
    val ≥ normal_min → 100%  |  val ≤ crit_min → 0%  |  in between → linear
    """
    if val >= normal_min:
        return 100.0
    if val <= crit_min:
        return 0.0
    if normal_min == crit_min:
        return 0.0
    return 100.0 * (val - crit_min) / (normal_min - crit_min)


# ─────────────────────────────────────────────────────────────────────────────
# §3.3 — Subsystem Health Aggregation
# ─────────────────────────────────────────────────────────────────────────────

def subsystem_score(weighted_scores: list[tuple[float, float]]) -> float:
    """
    Whitepaper §3.3 — weighted mean of parameter scores within a subsystem.

    Args:
        weighted_scores: list of (weight, score) tuples where Σweight = 1.0
    Returns:
        H_sys = Σ(w_i × s_i) / Σw_i
    """
    if not weighted_scores:
        return 1.0
    total_w = sum(w for w, _ in weighted_scores)
    if total_w == 0:
        return 1.0
    return sum(w * s for w, s in weighted_scores) / total_w


# ─────────────────────────────────────────────────────────────────────────────
# §3.4 — Raw Health Index
# ─────────────────────────────────────────────────────────────────────────────

# Whitepaper §3.1 — Subsystem weights (must sum to 1.000)
HI_WEIGHTS = {
    "brake":      0.40,   # Absolute safety-critical; ПТЭ prohibits movement with brake fault
    "traction":   0.30,   # Primary propulsion; loss means mission failure
    "cooling":    0.18,   # Thermal cascade failure endangers both engine and TED
    "electrical": 0.12,   # Auxiliary; fault degrades but doesn't immediately halt
}

def hi_raw(scores: dict[str, float]) -> float:
    """
    Whitepaper §3.4 — HI_raw = Σ(w_i × H_sys_i)

    Args:
        scores: {"brake": float, "traction": float, "cooling": float, "electrical": float}
    Returns:
        HI_raw ∈ [0.000, 1.000]
    """
    return (
        HI_WEIGHTS["brake"]      * scores.get("brake",      1.0) +
        HI_WEIGHTS["traction"]   * scores.get("traction",   1.0) +
        HI_WEIGHTS["cooling"]    * scores.get("cooling",    1.0) +
        HI_WEIGHTS["electrical"] * scores.get("electrical", 1.0)
    )


# ─────────────────────────────────────────────────────────────────────────────
# §3.5 — Trend Penalty (anti-accumulation if-else chain)
# ─────────────────────────────────────────────────────────────────────────────

def compute_trend_penalty(
    slope_per_min: float,
    current_val: float,
    warn_threshold: float,
    crit_threshold: float,
) -> float:
    """
    Whitepaper §3.5 — compute_penalty(β) — PRIORITY-ORDERED if-else.

    ANTI-ACCUMULATION RULE: Cases are mutually exclusive via if-elif-else.
    It is IMPOSSIBLE for both 0.04 and 0.12 to apply simultaneously.
    This resolves the defect where additive penalties summed to incorrect values.

    Args:
        slope_per_min: β — OLS regression slope (units/minute, positive = rising)
        current_val:   Current observed sensor reading
        warn_threshold: T_warn — Warning threshold value
        crit_threshold: T_crit — Critical threshold value

    Returns:
        δ ∈ {0.00, 0.02, 0.04, 0.12} — exactly one value
    """
    if slope_per_min <= 0.0:
        return 0.00

    predicted_5min  = current_val + slope_per_min * 5.0
    predicted_15min = current_val + slope_per_min * 15.0

    # PRIORITY 1: Critical trajectory — imminent critical event within 5 minutes
    if predicted_5min >= crit_threshold:
        return 0.12

    # PRIORITY 2: Warning entry imminent — entering warning zone within 5 minutes
    elif predicted_5min >= warn_threshold and current_val < warn_threshold:
        return 0.04

    # PRIORITY 3: Early warning drift — slow approach to warning zone within 15 minutes
    elif predicted_15min >= warn_threshold and current_val < warn_threshold:
        return 0.02

    # PRIORITY 4: No actionable trend
    else:
        return 0.00


def apply_trend_penalty(hi_value: float, delta: float) -> float:
    """
    Whitepaper §3.5 — HI_trended = max(0.000, HI_raw − δ)
    """
    return max(0.000, hi_value - delta)


# ─────────────────────────────────────────────────────────────────────────────
# §3.7 — Kill Switch (Brake System — Absolute Precedence)
# ─────────────────────────────────────────────────────────────────────────────

def apply_kill_switch(
    hi_trended: float,
    scores: dict[str, float],
    brake_trip_event: bool,
) -> tuple[float, bool]:
    """
    Whitepaper §3.7 — compute_final_HI().

    REGULATORY BASIS: ПТЭ РФ Art. 236, ГОСТ 31652-2012:
    "A locomotive with brake fault is unfit for movement."
    This is a direct digital implementation of a statutory requirement.

    Returns:
        (hi_final: float, kill_switch_active: bool)
    """
    # ABSOLUTE OVERRIDE: brake_trip_event → HI = 0.000 regardless of all other scores
    if brake_trip_event:
        return 0.000, True

    # Secondary protection: any non-brake subsystem reaches score 0
    if any(scores.get(s, 1.0) == 0.0 for s in ["traction", "cooling", "electrical"]):
        return min(hi_trended, 0.290), False

    return hi_trended, False


# ─────────────────────────────────────────────────────────────────────────────
# §3.8 — Grade Classification
# ─────────────────────────────────────────────────────────────────────────────

GRADE_TABLE = [
    (0.90, "A", "Исправен"),
    (0.75, "B", "Хорошее"),
    (0.55, "C", "Удовлетворит."),
    (0.30, "D", "Плохое"),
    (0.00, "E", "Критично"),
]

def grade_from_hi(hi: float) -> str:
    """Whitepaper §3.8 — map HI_final value to grade letter A–E."""
    for threshold, letter, _ in GRADE_TABLE:
        if hi >= threshold:
            return letter
    return "E"


# ─────────────────────────────────────────────────────────────────────────────
# KZ8A HI Computation (§2.1 thresholds → §3.1-3.7 math)
# ─────────────────────────────────────────────────────────────────────────────

def compute_kz8a_hi(frame: dict, thresholds: dict, trend_info: dict) -> dict:
    """
    Full HI pipeline for KZ8A frame. Reads raw sensor values, applies
    thresholds from thresholds.json (hot-reloadable), returns computed health_index.

    The broker's computation OVERRIDES the simulator's pre-computed health_index.
    The broker is the authoritative HI source.
    """
    kz = thresholds.get("kz8a", {})
    traction_data = frame.get("traction", {})
    brake_data    = frame.get("brakes",   {})
    elec_data     = frame.get("electrical", {})

    motors = traction_data.get("motors", [])

    # ── BRAKE SUBSYSTEM (weight 0.40) ────────────────────────────────────────
    bp  = brake_data.get("brake_pipe_pressure_kgf", 5.05)
    mr  = brake_data.get("main_reservoir_pressure_kgf", 8.4)
    dp  = brake_data.get("pipe_dp_rate_kgf_per_s", 0.0)
    bte = brake_data.get("brake_trip_event", False)

    bp_cfg  = kz.get("brake_pipe",     {"normal_min_kgf": 4.8, "critical_min_kgf": 3.5})
    mr_cfg  = kz.get("main_reservoir", {"normal_min_kgf": 7.5, "critical_min_kgf": 6.0})

    bp_h  = health_low_bad(bp, bp_cfg["normal_min_kgf"],  bp_cfg["critical_min_kgf"])
    mr_h  = health_low_bad(mr, mr_cfg["normal_min_kgf"],  mr_cfg["critical_min_kgf"])
    dp_h  = 0.0 if dp > 0.4 else 100.0   # Rupture rate: >0.4 = critical

    score_brake = subsystem_score([
        (0.55, param_score(bp_h)),
        (0.35, param_score(mr_h)),
        (0.10, param_score(dp_h)),
    ])

    # ── TRACTION SUBSYSTEM (weight 0.30) ─────────────────────────────────────
    st_cfg  = kz.get("stator_temp",  {"normal_max_c": 120, "critical_min_c": 155})
    bt_cfg  = kz.get("bearing_temp", {"normal_max_c": 80,  "critical_min_c": 110})
    cur_cfg = kz.get("ted_current",  {"normal_max_a": 850, "critical_min_a": 1050})
    igt_cfg = kz.get("igbt_temp",    {"normal_max_c": 70,  "critical_min_c": 95})

    motor_scores = []
    for m in motors:
        st  = m.get("stator_temp_c", 100.0)
        bt  = m.get("bearing_temp_c", 72.0)
        cur = m.get("current_a",     800.0)
        igt = m.get("igbt_temp_c",   65.0)

        st_h  = health_high_bad(st,  st_cfg["normal_max_c"],  st_cfg["critical_min_c"])
        bt_h  = health_high_bad(bt,  bt_cfg["normal_max_c"],  bt_cfg["critical_min_c"])
        cur_h = health_high_bad(cur, cur_cfg["normal_max_a"], cur_cfg["critical_min_a"])
        igt_h = health_high_bad(igt, igt_cfg["normal_max_c"], igt_cfg["critical_min_c"])

        ms = subsystem_score([
            (0.40, param_score(st_h)),
            (0.25, param_score(bt_h)),
            (0.25, param_score(cur_h)),
            (0.10, param_score(igt_h)),
        ])
        motor_scores.append(ms)

    score_traction = sum(motor_scores) / len(motor_scores) if motor_scores else 1.0

    # ── COOLING SUBSYSTEM (weight 0.18) — max stator as proxy ────────────────
    if motors:
        max_stator = max(m.get("stator_temp_c", 100.0) for m in motors)
    else:
        max_stator = 100.0
    cool_h  = health_high_bad(max_stator, st_cfg["normal_max_c"], st_cfg["critical_min_c"])
    score_cooling = param_score(cool_h)

    # ── ELECTRICAL SUBSYSTEM (weight 0.12) ───────────────────────────────────
    cat_cfg  = kz.get("catenary_voltage",   {"normal_min_kv": 21.5, "critical_min_kv": 17.5})
    ctrl_cfg = kz.get("control_bus_voltage",{"normal_min_v": 100,   "critical_min_v": 80})
    bat_cfg  = kz.get("battery_charge_a",   {"normal_max_a": 30,    "critical_min_a": 55})

    cat_kv  = elec_data.get("catenary_voltage_kv",     25.0)
    ctrl_v  = elec_data.get("control_bus_voltage_v",  112.0)
    bat_a   = elec_data.get("battery_charge_current_a", 18.0)

    cat_h  = health_low_bad(cat_kv, cat_cfg["normal_min_kv"], cat_cfg["critical_min_kv"])
    ctrl_h = health_low_bad(ctrl_v, ctrl_cfg["normal_min_v"], ctrl_cfg["critical_min_v"])
    bat_h  = health_high_bad(bat_a, bat_cfg["normal_max_a"],  bat_cfg["critical_min_a"])

    score_electrical = subsystem_score([
        (0.50, param_score(cat_h)),
        (0.30, param_score(ctrl_h)),
        (0.20, param_score(bat_h)),
    ])

    scores = {
        "brake":      round(score_brake,      3),
        "traction":   round(score_traction,   3),
        "cooling":    round(score_cooling,    3),
        "electrical": round(score_electrical, 3),
    }

    # §3.4 — Raw HI
    raw = hi_raw(scores)

    # §3.5 — Trend penalty (if-else, anti-accumulation)
    delta   = trend_info.get("penalty", 0.0)
    trended = apply_trend_penalty(raw, delta)

    # §3.7 — Kill switch
    hi_final, kill_active = apply_kill_switch(trended, scores, bte)
    hi_final = round(hi_final, 3)

    return {
        "hi_value":          hi_final,
        "grade":             grade_from_hi(hi_final),
        "trend_penalty":     round(delta, 3),
        "kill_switch_active": kill_active,
        "subsystem_scores":  scores,
        "computed_at_ms":    frame.get("header", {}).get("event_time_ms", 0),
    }


def compute_te33a_hi(frame: dict, thresholds: dict, trend_info: dict) -> dict:
    """
    Full HI pipeline for TE33A frame. Reads raw sensor values from the
    diesel section (model-specific extension) and base sections.
    """
    te = thresholds.get("te33a", {})
    brake_data  = frame.get("brakes",  {})
    diesel_data = frame.get("diesel",  {})
    elec_data   = frame.get("electrical", {})

    bte = brake_data.get("brake_trip_event", False)

    # ── BRAKE SUBSYSTEM (weight 0.40) ────────────────────────────────────────
    bp_cfg = te.get("brake_pipe", {"normal_min_kgf": 5.0, "critical_min_kgf": 3.6})
    bp     = brake_data.get("brake_pipe_pressure_kgf", 5.2)
    dp     = brake_data.get("pipe_dp_rate_kgf_per_s", 0.0)

    bp_h = health_low_bad(bp, bp_cfg["normal_min_kgf"], bp_cfg["critical_min_kgf"])
    dp_h = 0.0 if dp > 0.4 else 100.0

    score_brake = subsystem_score([
        (0.75, param_score(bp_h)),
        (0.25, param_score(dp_h)),
    ])

    # ── TRACTION SUBSYSTEM (weight 0.30) ─────────────────────────────────────
    oil_cfg = te.get("oil_pressure",  {"normal_min_bar": 3.8, "critical_min_bar": 2.0})
    egt_cfg = te.get("egt",           {"normal_max_c": 580,   "critical_min_c": 671})
    rpm_cfg = te.get("crankshaft_rpm",{"normal_max_rpm": 904, "critical_min_rpm": 1010})

    oil = diesel_data.get("oil_pressure_bar",    5.0)
    egt = diesel_data.get("exhaust_gas_temp_c", 520.0)
    rpm = diesel_data.get("crankshaft_rpm",     724.0)

    oil_h = health_low_bad(oil,  oil_cfg["normal_min_bar"],   oil_cfg["critical_min_bar"])
    egt_h = health_high_bad(egt, egt_cfg["normal_max_c"],     egt_cfg["critical_min_c"])
    rpm_h = health_high_bad(rpm, rpm_cfg["normal_max_rpm"],   rpm_cfg["critical_min_rpm"])

    score_traction = subsystem_score([
        (0.40, param_score(oil_h)),
        (0.35, param_score(egt_h)),
        (0.25, param_score(rpm_h)),
    ])

    # ── COOLING SUBSYSTEM (weight 0.18) ──────────────────────────────────────
    cool_cfg = te.get("coolant_temp", {"normal_max_c": 91, "critical_min_c": 102})
    coolant  = diesel_data.get("coolant_temp_c", 85.0)
    cool_h   = health_high_bad(coolant, cool_cfg["normal_max_c"], cool_cfg["critical_min_c"])
    score_cooling = param_score(cool_h)

    # ── ELECTRICAL SUBSYSTEM (weight 0.12) ───────────────────────────────────
    dcv_cfg  = te.get("dc_link_voltage", {"normal_max_v": 870,  "critical_max_v": 960})
    batt_cfg = te.get("battery_voltage", {"normal_min_v": 62,   "critical_min_v": 54})

    dc_v   = diesel_data.get("dc_link_voltage_v", 700.0)
    batt_v = elec_data.get("control_bus_voltage_v", 67.0)  # 64V bus for TE33A

    dcv_h  = health_high_bad(dc_v,   dcv_cfg["normal_max_v"],   dcv_cfg["critical_max_v"])
    batt_h = health_low_bad(batt_v,  batt_cfg["normal_min_v"],  batt_cfg["critical_min_v"])

    score_electrical = subsystem_score([
        (0.55, param_score(dcv_h)),
        (0.45, param_score(batt_h)),
    ])

    scores = {
        "brake":      round(score_brake,      3),
        "traction":   round(score_traction,   3),
        "cooling":    round(score_cooling,    3),
        "electrical": round(score_electrical, 3),
    }

    raw     = hi_raw(scores)
    delta   = trend_info.get("penalty", 0.0)
    trended = apply_trend_penalty(raw, delta)
    hi_final, kill_active = apply_kill_switch(trended, scores, bte)
    hi_final = round(hi_final, 3)

    return {
        "hi_value":           hi_final,
        "grade":              grade_from_hi(hi_final),
        "trend_penalty":      round(delta, 3),
        "kill_switch_active": kill_active,
        "subsystem_scores":   scores,
        "computed_at_ms":     frame.get("header", {}).get("event_time_ms", 0),
    }
