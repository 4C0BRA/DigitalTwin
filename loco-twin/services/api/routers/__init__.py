"""
routers package — Supplement A §1.1 endpoints.
Import each router module explicitly.
"""
from routers import auth_router, health, telemetry, thresholds, events

__all__ = ["auth_router", "health", "telemetry", "thresholds", "events"]
