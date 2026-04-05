"""
loco-twin — REST API (FastAPI)
================================
OpenAPI 3.0 spec served at /api/docs (Swagger UI) and /api/redoc.

Endpoints (Supplement A §1.1):
  GET  /api/v2/health                          — No auth
  POST /api/v2/auth/token                      — Returns JWT
  GET  /api/v2/telemetry/{source_id}/history   — Replay data (auth)
  GET  /api/v2/telemetry/{source_id}/export    — PDF or CSV (auth)
  GET  /api/v2/thresholds                      — Read config (auth)
  PATCH /api/v2/thresholds                     — Hot-update (admin only)
  GET  /api/v2/events                          — DTC + tagged events (auth)

Auth: JWT Bearer (HS256). Roles: admin | dispatcher | driver.
Secrets: JWT_SECRET, ADMIN_PASSWORD via ENV — never hardcoded.

See: Supplement A §1 (OpenAPI), §3 (Auth), §4 (Export), §5 (Thresholds)
"""
import logging
import json
import os
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi

from routers import auth_router, health, telemetry, thresholds, events

log = logging.getLogger("api.main")


# ─── Structured JSON Logging — §7.3 ──────────────────────────────────────────

class JsonFormatter(logging.Formatter):
    """Same format as broker — enables: jq 'select(.event==\"DTC\")' across both services."""
    def format(self, record: logging.LogRecord) -> str:
        base = {
            "ts":     self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level":  record.levelname,
            "logger": record.name,
            "msg":    record.getMessage(),
        }
        for key in ("event", "source_id", "user", "endpoint", "status_code",
                    "dtc_code", "threshold_key", "old_val", "new_val"):
            if hasattr(record, key):
                base[key] = getattr(record, key)
        if record.exc_info:
            base["exc"] = self.formatException(record.exc_info)
        return json.dumps(base, ensure_ascii=False)


def setup_logging():
    level = getattr(logging, os.getenv("LOG_LEVEL", "INFO").upper(), logging.INFO)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)


# ─── Lifespan ─────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / Shutdown lifecycle — Supplement §6.1."""
    setup_logging()
    log.info("Starting loco-twin REST API v2.0.0", extra={"event": "API_START"})
    from db import init_pool
    await init_pool()
    log.info("API ready", extra={"event": "API_READY", "swagger": "http://localhost:8080/api/docs"})
    yield
    from db import close_pool
    await close_pool()
    log.info("API shutdown", extra={"event": "API_STOP"})



# ─── Application ──────────────────────────────────────────────────────────────

app = FastAPI(
    title="Digital Twin Locomotive API",
    version="2.0.0",
    description="""
## Digital Twin Locomotive API

REST API for the **loco-twin** digital twin system (KZ8A & TE33A locomotives).
Real-time telemetry is delivered via WebSocket at `ws://{host}:8765/ws/telemetry`.

### Architecture
- **WebSocket Broker** `:8765` — real-time telemetry (250ms batching)
- **REST API** `:8080` — historical queries, threshold management, exports
- **TimescaleDB** — 72h telemetry retention with 1-min continuous aggregates

### Authentication
All endpoints except `/health` and `/auth/token` require a **Bearer JWT**.
Obtain a token via `POST /api/v2/auth/token`.

`PATCH /thresholds` requires the **admin** role.

### Engineering References
- Whitepaper v2.0 — Health Index math (§3.1–3.7)
- Supplement A — OpenAPI spec (§1.1), Auth (§3.3), Export (§4.2)
- JSON Schema v2.0.0 — Telemetry frame contract (Whitepaper §5.2)
    """,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
    contact={
        "name": "loco-twin Engineering Team",
        "url": "https://github.com/loco-twin",
    },
    license_info={
        "name": "MIT",
    },
)

# ─── CORS ─────────────────────────────────────────────────────────────────────

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],          # Restrict in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ─── Routers ──────────────────────────────────────────────────────────────────

PREFIX = "/api/v2"

app.include_router(health.router,       prefix=PREFIX)
app.include_router(auth_router.router,  prefix=PREFIX)
app.include_router(telemetry.router,    prefix=PREFIX)
app.include_router(thresholds.router,   prefix=PREFIX)
app.include_router(events.router,       prefix=PREFIX)

# ─── Custom OpenAPI schema augmentation ───────────────────────────────────────
# Ensures the Swagger UI reflects Supplement §1.1 exactly

def _custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
    )
    # Add BearerAuth security scheme (Supplement §1.1)
    schema.setdefault("components", {}).setdefault("securitySchemes", {})[
        "BearerAuth"
    ] = {
        "type": "http",
        "scheme": "bearer",
        "bearerFormat": "JWT",
        "description": "JWT token issued by POST /api/v2/auth/token. Expires in 3600s.",
    }
    # Mark unprotected endpoints with security: []
    for path, methods in schema.get("paths", {}).items():
        if path.endswith("/health") or path.endswith("/auth/token"):
            for method in methods.values():
                if isinstance(method, dict):
                    method["security"] = []
    schema["servers"] = [
        {"url": "http://localhost:8080", "description": "Local development"},
    ]
    app.openapi_schema = schema
    return schema


app.openapi = _custom_openapi


# ─── Root redirect ────────────────────────────────────────────────────────────

import subprocess

@app.post("/api/v2/__test_burst", include_in_schema=False)
async def trigger_burst():
    """Trigger X10 highload burst test from UI."""
    # using abs path since execution dir varies
    script_path = "digital_twin/loco-twin/services/simulator/send_burst.py"
    subprocess.Popen(["python3", script_path, "--multiplier", "10", "--duration", "10"])
    return {"status": "burst_started"}

@app.get("/", include_in_schema=False)
async def root():
    return {
        "service": "loco-twin REST API",
        "version": "2.0.0",
        "docs":    "/api/docs",
        "redoc":   "/api/redoc",
        "health":  "/api/v2/health",
        "ws":      "ws://localhost:8765/ws/telemetry",
    }
