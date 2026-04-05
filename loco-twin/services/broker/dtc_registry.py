"""
DTC Registry — Supplement A §0.3 + §PARTIAL#4
===============================================
DTC definitions with recommended_action strings in plain Russian for the driver.
30-second debounce per (code, source_id) pair.
"""

from __future__ import annotations
import time
from typing import Optional

DTC_REGISTRY: dict[str, dict] = {
    "F-0112": {
        "name": "Motor Winding Overtemperature", "severity": "critical",
        "message_tech": "T_stator > 155°C for > 5s on TED. Axis shutdown.",
        "message_driver": "Двигатель перегрет.",
        "recommended_action": "Снизьте скорость до минимума. Остановитесь и сообщите диспетчеру немедленно.",
    },
    "F-0141": {
        "name": "Stator Thermal Aging Alert", "severity": "warning",
        "message_tech": "T_stator 141–154°C for > 2 min. Accelerated insulation aging.",
        "message_driver": "Температура статора повышена.",
        "recommended_action": "Снизьте нагрузку. Проверьте мотор при следующей остановке в депо.",
    },
    "F-0231": {
        "name": "IGBT Overcurrent / dI/dt Fault", "severity": "critical",
        "message_tech": "I_IGBT > 1050A or dI/dt > 2000 A/ms. Inverter blocked.",
        "message_driver": "Неисправность инвертора тяговой системы.",
        "recommended_action": "Прекратите тягу. Сообщите диспетчеру. Не продолжайте маршрут.",
    },
    "F-0445": {
        "name": "Pantograph Arc Flash", "severity": "warning",
        "message_tech": "Contact loss > 200ms at v > 20 km/h.",
        "message_driver": "Кратковременный пропуск тока в пантографе.",
        "recommended_action": "Проверьте пантограф при остановке. Сообщите диспетчеру.",
    },
    "F-0567": {
        "name": "Brake Pipe Rapid Depressurization", "severity": "critical",
        "message_tech": "dP/dt > 0.4 kgf/cm²/s or P_TM < 3.5 kgf/cm². Rupture detected.",
        "message_driver": "Тормозная система неисправна.",
        "recommended_action": "СТОП. Не начинать движение. Немедленно вызовите техническую помощь.",
    },
    "W-0089": {
        "name": "Battery Charger High Current", "severity": "warning",
        "message_tech": "I_charge > 45A for > 10 min.",
        "message_driver": "Повышенный ток заряда аккумулятора.",
        "recommended_action": "Запланируйте проверку зарядного устройства при следующем ТО.",
    },
    "W-0301": {
        "name": "Drive Chain Efficiency Degraded", "severity": "warning",
        "message_tech": "Drive chain η < 85% for > 3 min.",
        "message_driver": "Снижена эффективность тяговой передачи.",
        "recommended_action": "Сообщите диспетчеру. Запланируйте диагностику инвертора.",
    },
    "BS-003": {
        "name": "Low Lube Oil Pressure — EPS", "severity": "critical",
        "message_tech": "P_oil < 2.0 bar at n > 400 RPM. Engine shutdown.",
        "message_driver": "Критически низкое давление масла в двигателе.",
        "recommended_action": "СТОП. Выключите двигатель. Не запускайте до проверки маслосистемы.",
    },
    "BS-015": {
        "name": "High Coolant Temperature", "severity": "warning",
        "message_tech": "T_coolant > 98°C at max fan RPM.",
        "message_driver": "Температура охлаждения повышена.",
        "recommended_action": "Снизьте нагрузку до позиции 4. Следите за температурой.",
    },
    "BS-019": {
        "name": "Coolant Temperature Critical", "severity": "critical",
        "message_tech": "T_coolant > 102°C. Emergency stop required.",
        "message_driver": "Двигатель перегрет — критическая температура охлаждения.",
        "recommended_action": "НЕМЕДЛЕННАЯ ОСТАНОВКА. Выключите двигатель. Ждите помощи.",
    },
    "BS-024": {
        "name": "Turbocharger Surge", "severity": "critical",
        "message_tech": "ΔP_boost > 0.3 bar in 200ms. TC surge detected.",
        "message_driver": "Неисправность турбокомпрессора.",
        "recommended_action": "Снизьте позицию контроллера до 6. Избегайте резких изменений нагрузки.",
    },
    "BS-031": {
        "name": "EGT Overheat", "severity": "critical",
        "message_tech": "EGT > 670°C. Turbine damage risk.",
        "message_driver": "Перегрев выхлопных газов.",
        "recommended_action": "Снизьте нагрузку до позиции 3. Остановитесь при первой возможности.",
    },
    "BS-051": {
        "name": "Battery Undervoltage", "severity": "critical",
        "message_tech": "U_batt < 54V for > 30s with GG running.",
        "message_driver": "Критически низкий заряд аккумулятора.",
        "recommended_action": "Остановитесь. Проверьте генератор и зарядную систему.",
    },
    # §4.5 — Trend TTW alert (exact string from Supplement §0.3)
    "W-TREND-STATOR": {
        "name": "Stator Temperature Rising Trend", "severity": "warning",
        "message_tech": "OLS β > 0 on stator_temp. TTW computed.",
        "message_driver": "Температура статора медленно растёт.",
        "recommended_action": "Температура растёт. Следующая остановка обязательна для осмотра.",
    },
    "W-TREND-COOLANT": {
        "name": "Coolant Temperature Rising Trend", "severity": "warning",
        "message_tech": "OLS β > 0 on coolant_temp. TTW computed.",
        "message_driver": "Температура охлаждения медленно растёт.",
        "recommended_action": "Температура растёт. Следующая остановка обязательна для осмотра.",
    },
    # §4.5 — Oil pressure warning (Supplement §0.3 exact string)
    "W-OIL-LOW": {
        "name": "Low Oil Pressure Warning", "severity": "warning",
        "message_tech": "P_oil < 2.8 bar. Within warning zone.",
        "message_driver": "Давление масла низкое.",
        "recommended_action": "Давление масла низкое. Остановитесь и сообщите диспетчеру.",
    },
    # §4.5 — Grade C status (§0.3 exact string)
    "I-GRADE-C": {
        "name": "Health Index Grade C — Satisfactory", "severity": "info",
        "message_tech": "HI in range 0.55–0.74.",
        "message_driver": "Состояние удовлетворительное.",
        "recommended_action": "Состояние удовлетворительное. Сообщите диспетчеру при следующей остановке.",
    },
    # §2.3 — Brake trip TE33A (separate code for diesel loco)
    "BS-BRAKE": {
        "name": "Brake System Failure — TE33A", "severity": "critical",
        "message_tech": "brake_trip_event=True. Brake pipe pressure lost.",
        "message_driver": "Тормозная система неисправна.",
        "recommended_action": "Тормозная система неисправна. СТОП. Не начинать движение.",
    },
}


def build_fault(code: str, extra: Optional[dict] = None) -> dict:
    """Build a fault dict — always includes recommended_action in Russian (§0.3)."""
    tmpl = DTC_REGISTRY.get(code, {
        "name": code, "severity": "warning",
        "message_tech": "Unknown fault",
        "message_driver": "Неизвестная неисправность.",
        "recommended_action": "Сообщите диспетчеру и запросите технический осмотр.",
    })
    fault = {
        "code":               code,
        "name":               tmpl["name"],
        "severity":           tmpl["severity"],
        "message_tech":       tmpl["message_tech"],
        "message_driver":     tmpl["message_driver"],
        "recommended_action": tmpl["recommended_action"],
        "triggered_at_ms":    int(time.time() * 1000),
    }
    if extra:
        fault.update(extra)
    return fault


DEBOUNCE_WINDOW_S = 30.0


class DTCDebouncer:
    """Supplement §PARTIAL#4 — 30-second debounce per (code, source_id)."""

    def __init__(self, window_s: float = DEBOUNCE_WINDOW_S):
        self.window_s = window_s
        self._last_seen: dict[tuple[str, str], float] = {}

    def should_emit(self, code: str, source_id: str) -> bool:
        key = (code, source_id)
        now = time.monotonic()
        # Sentinel: -(window_s + 1) guarantees first call always emits
        last = self._last_seen.get(key, -(self.window_s + 1.0))
        if now - last >= self.window_s:
            self._last_seen[key] = now
            return True
        return False

    def force_emit(self, code: str, source_id: str) -> None:
        """Reset debounce — kill switch bypasses 30s cooldown."""
        self._last_seen[(code, source_id)] = 0.0

    def cleanup(self, max_age_s: float = 300.0):
        now = time.monotonic()
        stale = [k for k, t in self._last_seen.items() if now - t > max_age_s]
        for k in stale:
            del self._last_seen[k]


def detect_faults(
    frame: dict, hi_result: dict, trend_result,
    debouncer: DTCDebouncer, thresholds: dict,
) -> list[dict]:
    """Evaluate sensor conditions → list of active faults passing 30s debounce."""
    source_id = frame.get("header", {}).get("source_id", "unknown")
    model     = frame.get("locomotive", {}).get("model", "KZ8A")
    brake     = frame.get("brakes",  {})
    traction  = frame.get("traction", {})
    elec      = frame.get("electrical", {})
    diesel    = frame.get("diesel",  {})
    faults: list[dict] = []

    # PRIORITY 1: Kill switch — bypasses debounce (§2.3)
    # KZ8A → F-0567 (brake pipe); TE33A → BS-BRAKE (dedicated code with correct Russian string)
    if brake.get("brake_trip_event", False):
        code = "F-0567" if model == "KZ8A" else "BS-BRAKE"
        debouncer.force_emit(code, source_id)
        if debouncer.should_emit(code, source_id):
            faults.append(build_fault(code, {
                "brake_pipe_kgf": brake.get("brake_pipe_pressure_kgf"),
                "dp_rate": brake.get("pipe_dp_rate_kgf_per_s"),
            }))

    if model == "KZ8A":
        kz = thresholds.get("kz8a", {})
        motors = traction.get("motors", [])
        if motors:
            max_st = max(m.get("stator_temp_c") or 0 for m in motors)
            st_crit = kz.get("stator_temp", {}).get("critical_min_c", 155.0)
            st_deg  = kz.get("stator_temp", {}).get("degraded_min_c", 141.0)
            if max_st >= st_crit and debouncer.should_emit("F-0112", source_id):
                faults.append(build_fault("F-0112", {"stator_temp_c": max_st}))
            elif max_st >= st_deg and debouncer.should_emit("F-0141", source_id):
                faults.append(build_fault("F-0141", {"stator_temp_c": max_st}))
        bat_a = elec.get("battery_charge_current_a", 0.0)
        if bat_a > 45.0 and debouncer.should_emit("W-0089", source_id):
            faults.append(build_fault("W-0089", {"battery_charge_a": bat_a}))

    elif model == "TE33A":
        te = thresholds.get("te33a", {})
        oil     = diesel.get("oil_pressure_bar", 5.0)
        oil_cfg = te.get("oil_pressure", {})
        if oil < oil_cfg.get("critical_min_bar", 2.0):
            if debouncer.should_emit("BS-003", source_id):
                faults.append(build_fault("BS-003", {"oil_pressure_bar": oil}))
        elif oil < oil_cfg.get("warning_min_bar", 2.8):  # §4.5 — warning threshold
            if debouncer.should_emit("W-OIL-LOW", source_id):
                faults.append(build_fault("W-OIL-LOW", {"oil_pressure_bar": oil}))
        cool     = diesel.get("coolant_temp_c", 85.0)
        cool_cfg = te.get("coolant_temp", {})
        if cool >= cool_cfg.get("critical_min_c", 102.0):
            if debouncer.should_emit("BS-019", source_id):
                faults.append(build_fault("BS-019", {"coolant_temp_c": cool}))
        elif cool >= cool_cfg.get("warning_min_c", 92.0):
            if debouncer.should_emit("BS-015", source_id):
                faults.append(build_fault("BS-015", {"coolant_temp_c": cool}))
        egt = diesel.get("exhaust_gas_temp_c", 500.0)
        if egt >= te.get("egt", {}).get("critical_min_c", 671.0):
            if debouncer.should_emit("BS-031", source_id):
                faults.append(build_fault("BS-031", {"egt_c": egt}))

    # PRIORITY 3: Trend alerts (§4.5 — TTW < 7 min triggers specific Russian string)
    if trend_result and trend_result.penalty > 0.0:
        tc = "W-TREND-COOLANT" if model == "TE33A" else "W-TREND-STATOR"
        if debouncer.should_emit(tc, source_id):
            faults.append(build_fault(tc, {
                "slope_per_min": trend_result.slope_per_min,
                "ttw_min":       trend_result.ttw_min,
                "predicted_5min": trend_result.predicted_5min,
            }))

    # PRIORITY 4: Grade C status info (§4.5)
    hi_value = hi_result.get("hi_value", 1.0)
    if 0.55 <= hi_value < 0.75:
        if debouncer.should_emit("I-GRADE-C", source_id):
            faults.append(build_fault("I-GRADE-C", {"hi_value": hi_value}))

    return faults[:5]  # Max 5 per Supplement §0.4
