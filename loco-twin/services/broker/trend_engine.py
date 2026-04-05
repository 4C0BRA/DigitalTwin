"""
Trend Engine — Whitepaper v2.0 §3.6
=====================================
OLS linear regression on a 600-point sliding window using Welford's
incremental update algorithm — O(1) per sample, not O(N).

Per-source_id state management for multiple simultaneous locomotives.
"""

from __future__ import annotations
from collections import deque
from dataclasses import dataclass, field
from typing import Optional
from hi_engine import compute_trend_penalty


# §3.6 — OLS window size: 600 pts × 1 Hz = 10 minutes of history
TREND_WINDOW = 600


class WelfordOLS:
    """
    Whitepaper §3.6 — Incremental OLS slope estimator.

    Maintains running sums for Σx, Σy, Σx², Σxy over a fixed sliding window.
    Adding a new point and removing the oldest is O(1) — no recalculation over N.

    Formula:
      β = (N·Σxy − Σx·Σy) / (N·Σxx − (Σx)²)    [slope in value/second]
      β_per_min = β × 60
    """

    def __init__(self, window: int = TREND_WINDOW):
        self.window  = window
        self.buf: deque = deque(maxlen=window)
        self._n      = 0       # global sample counter (monotonically increasing)
        self._sum_x  = 0.0
        self._sum_y  = 0.0
        self._sum_xx = 0.0
        self._sum_xy = 0.0

    def push(self, y: float) -> float:
        """
        Add one sample y; return current slope β in value/second.
        Window size is fixed — oldest sample is evicted automatically.
        """
        x_new = self._n + 1

        if len(self.buf) == self.window:
            # Evict oldest — subtract its contribution from running sums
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
        self._n      += 1

        n = len(self.buf)
        if n < 2:
            return 0.0

        denom = n * self._sum_xx - self._sum_x ** 2
        if abs(denom) < 1e-9:
            return 0.0

        return (n * self._sum_xy - self._sum_x * self._sum_y) / denom

    @property
    def window_size(self) -> int:
        return len(self.buf)

    @property
    def current_value(self) -> Optional[float]:
        return self.buf[-1] if self.buf else None


@dataclass
class TrendResult:
    """Structured result from trend analysis for a single parameter."""
    parameter:      str
    slope_per_min:  float       # β × 60 — rate of change per minute
    predicted_5min: float       # current + slope × 5
    ttw_min:        Optional[float]   # Time to Warning (None if not applicable)
    penalty:        float       # δ ∈ {0.00, 0.02, 0.04, 0.12}
    window_size_pts: int


@dataclass
class SourceTrendState:
    """
    Per-source_id trend engine state.
    Tracks the primary parameter for each locomotive model.

    KZ8A:  primary = max stator temperature (axle 3 is hottest by design)
    TE33A: primary = coolant temperature (+1.2°C/min drift by physics)
    """
    source_id:      str
    model:          str                     # "KZ8A" or "TE33A"
    primary_param:  str                     # parameter name for trend.parameter field
    warn_threshold: float                   # T_warn for penalty calculation
    crit_threshold: float                   # T_crit for penalty calculation
    ols:            WelfordOLS = field(default_factory=WelfordOLS)

    def update(self, value: float) -> TrendResult:
        """
        Push one new observation, compute slope and return TrendResult.
        Uses §3.5 if-else penalty (anti-accumulation) via hi_engine.compute_trend_penalty().
        """
        slope_per_s   = self.ols.push(value)
        slope_per_min = round(slope_per_s * 60.0, 4)
        predicted_5   = round(value + slope_per_min * 5.0, 2)

        # §3.6 TTW: (T_warn − T_current) / β_per_min
        # Only meaningful when β > 0 AND T_current < T_warn
        # Guard: use 1e-6 epsilon to prevent ZeroDivisionError on flat trends
        ttw: Optional[float] = None
        if slope_per_min > 1e-6 and value < self.warn_threshold:
            raw_ttw = (self.warn_threshold - value) / slope_per_min  # safe: divisor > 0
            ttw = round(raw_ttw, 1) if raw_ttw > 0 else None
        # If value >= warn_threshold → already in Warning zone → TTW not applicable (None)


        # §3.5 — penalty (if-else, anti-accumulation guaranteed)
        penalty = compute_trend_penalty(
            slope_per_min=slope_per_min,
            current_val=value,
            warn_threshold=self.warn_threshold,
            crit_threshold=self.crit_threshold,
        )

        return TrendResult(
            parameter=       self.primary_param,
            slope_per_min=   slope_per_min,
            predicted_5min=  predicted_5,
            ttw_min=         ttw,
            penalty=         penalty,
            window_size_pts= self.ols.window_size,
        )


class TrendRegistry:
    """
    Manages per-source_id trend engine state across all connected locomotives.
    Thread-safe via asyncio (single-threaded event loop).
    """

    def __init__(self, thresholds: dict):
        self._states: dict[str, SourceTrendState] = {}
        self._thresholds = thresholds

    def update_thresholds(self, new_thresholds: dict):
        """Hot-reload: update threshold values without destroying OLS state."""
        self._thresholds = new_thresholds

    def _create_state(self, source_id: str, model: str) -> SourceTrendState:
        """
        Build a fresh SourceTrendState for a new (source_id, model) pair.
        Uses thresholds.json for warn/crit values.
        """
        if model == "TE33A":
            cool = self._thresholds.get("te33a", {}).get("coolant_temp", {})
            return SourceTrendState(
                source_id=      source_id,
                model=          "TE33A",
                primary_param=  "coolant_temp_c",
                warn_threshold= cool.get("warning_min_c", 92.0),
                crit_threshold= cool.get("critical_min_c", 102.0),
            )
        else:
            # KZ8A — track stator temp (hottest is the leading indicator)
            st = self._thresholds.get("kz8a", {}).get("stator_temp", {})
            return SourceTrendState(
                source_id=      source_id,
                model=          "KZ8A",
                primary_param=  "stator_temp_c_max",
                warn_threshold= st.get("warning_min_c", 121.0),
                crit_threshold= st.get("critical_min_c", 155.0),
            )

    def process(self, frame: dict) -> TrendResult:
        """
        Extract the primary trend parameter from the frame,
        push to the per-source OLS engine, return TrendResult.
        """
        source_id = frame.get("header", {}).get("source_id", "unknown")
        model     = frame.get("locomotive", {}).get("model", "KZ8A")

        if source_id not in self._states:
            self._states[source_id] = self._create_state(source_id, model)

        state = self._states[source_id]

        # Extract primary parameter value from frame
        if model == "TE33A":
            value = frame.get("diesel", {}).get("coolant_temp_c", 85.0)
        else:
            # KZ8A: max stator temp across all 8 motors
            motors = frame.get("traction", {}).get("motors", [])
            if motors:
                value = max(m.get("stator_temp_c") or 100.0 for m in motors)
            else:
                value = 100.0

        return state.update(value)
