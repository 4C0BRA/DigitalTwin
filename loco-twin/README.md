# loco-twin — Visual Digital Twin: KZ8A & ТЭ33А

> **Hackathon:** ТМХ Digital Twin Case · **Track:** Transport  
> **Stack:** React · FastAPI · TimescaleDB · WebSocket/MessagePack · Docker

A fullstack real-time dashboard that transforms locomotive telemetry noise into a single, driver-readable **Health Index** — following the engineering specification in [Whitepaper v2.0](./docs/whitepaper_v2.md) and [Supplement A](./docs/supplement_a.md).

---

## Quick Start

**Three commands from zero to running dashboard:**

```bash
# 1. Clone & configure secrets
git clone https://github.com/your-team/loco-twin.git && cd loco-twin
cp .env.example .env            # Fill in JWT_SECRET, DB_PASSWORD, ADMIN_PASSWORD

# 2. Build & launch all services
docker compose up --build -d

# 3. Open dashboard
open http://localhost:3000      # macOS
# or: xdg-open http://localhost:3000   # Linux
```

**Access points after startup:**

| Service | URL | Notes |
|---------|-----|-------|
| 🖥 Dashboard | http://localhost:3000 | Driver-first UI, dark mode |
| 📖 API Docs (Swagger) | http://localhost:8080/api/docs | OpenAPI 3.0 |
| 🔌 WebSocket | ws://localhost:8765/ws/telemetry | Binary MessagePack |
| ❤️ Health Check | http://localhost:8080/api/v2/health | No auth required |

**Default credentials** (change in `.env` before demo):

| Role | Username | Password |
|------|----------|----------|
| Admin (can edit thresholds) | `admin` | set in `.env` |
| Dispatcher (read-only) | `dispatcher01` | set in `.env` |

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│                        loco-twin stack                               │
│                                                                      │
│  ┌───────────────┐    telemetry     ┌────────────────────────────┐   │
│  │  simulator    │──── WS ingest ──►│        broker              │   │
│  │               │    (binary MP)   │  ┌──────────────────────┐  │   │
│  │ KZ8A-0047     │                  │  │  HI Engine           │  │   │
│  │ TE33A-0012    │                  │  │  OLS trend (N=600)   │  │   │
│  │ 1Hz / loco    │                  │  │  Kill switch         │  │   │
│  │ x10 burst     │                  │  │  Penalty (if-else)   │  │   │
│  └───────────────┘                  │  └──────────────────────┘  │   │
│                                     │  thresholds.json hot-reload │   │
│                                     └──────────┬─────────────────┘   │
│                                                │ WS broadcast         │
│  ┌───────────────┐                  ┌──────────▼─────────────────┐   │
│  │  TimescaleDB  │◄── REST write ───│        api                 │   │
│  │               │                  │  FastAPI + Swagger          │   │
│  │  telemetry_   │──── REST read ──►│  JWT auth (Bearer)         │   │
│  │  frames       │                  │  PATCH /thresholds         │   │
│  │  (72h, gzip   │                  │  GET  /export (PDF/CSV)    │   │
│  │   hypertable) │                  └──────────┬─────────────────┘   │
│  └───────────────┘                             │                      │
│                                     ┌──────────▼─────────────────┐   │
│                                     │       frontend (React)     │   │
│                                     │                            │   │
│                                     │  HI Widget (Glance Test)   │   │
│                                     │  900-frame replay buffer   │   │
│                                     │  Top-5 factor bars         │   │
│                                     │  Route map (Leaflet)       │   │
│                                     │  Reconnect backoff client  │   │
│                                     └────────────────────────────┘   │
└──────────────────────────────────────────────────────────────────────┘
```

**Data flow:** `Simulator → broker (WS ingest) → HI Engine → WS broadcast → frontend`  
**History:** `broker → api → TimescaleDB` (written async, queried for replay/export)

---

## Key Technical Decisions

| Decision | Justification |
|----------|--------------|
| **WebSocket + MessagePack** | 98% less overhead vs HTTP polling; binary frame = 2-14 byte header vs 300-800 byte HTTP header at 1Hz × 10 locos → ~15 KB/s total |
| **HI Kill Switch** | PTE RF Art. 236 + GOST 31652-2012: brake fault = absolute movement prohibition. `brake_trip_event → HI = 0, Grade E` immediately |
| **OLS trend engine N=600** | 10 min window at 1Hz. Welford O(1) incremental update. Competitors likely O(N) full recalc |
| **If-else penalty (not sum)** | Anti-accumulation: Warning + Critical penalties are mutually exclusive. Fixes double-counting defect |
| **EMA α=0.15 (display only)** | τ≈6.2s smoothing for graphs. HI always uses raw values — no alert masking |
| **900-frame ring buffer** | 15 min replay entirely client-side. No extra server state or API calls |
| **thresholds.json hot-reload** | `watchdog` file watcher — PATCH `/thresholds` + write → new values in <1s, no restart |
| **Driver-first UX** | HI widget passes "Glance Test": color + number + one plain-Russian sentence in 0.5s |

---

## Project Structure

```
loco-twin/
├── services/
│   ├── simulator/          # Synthetic telemetry generator
│   │   ├── Dockerfile
│   │   ├── requirements.txt
│   │   ├── main.py         # Entry point — emits KZ8A + TE33A frames
│   │   ├── kz8a.py         # KZ8A parameter simulation model
│   │   ├── te33a.py        # TE33A parameter simulation model
│   │   └── scenarios.py    # Fault injection: brake trip, thermal ramp, highload
│   │
│   ├── broker/             # WebSocket server + Health Index engine
│   │   ├── Dockerfile
│   │   ├── requirements.txt
│   │   ├── main.py         # WS server: ingest + broadcast
│   │   ├── hi_engine.py    # HI computation: OLS, penalty, kill switch
│   │   ├── threshold_watcher.py  # File watcher for thresholds.json
│   │   └── models.py       # Pydantic frame schemas
│   │
│   └── api/                # REST API + Swagger
│       ├── Dockerfile
│       ├── requirements.txt
│       ├── main.py         # FastAPI app
│       ├── routers/
│       │   ├── auth.py     # POST /auth/token (JWT)
│       │   ├── telemetry.py # GET /telemetry/{id}/history + /export
│       │   ├── thresholds.py # GET+PATCH /thresholds
│       │   └── events.py   # GET /events + POST /events/tags
│       ├── openapi.yaml    # OpenAPI 3.0 spec (Supplement §1.1)
│       └── db.py           # SQLAlchemy + TimescaleDB connection
│
├── frontend/               # React 18 + Vite
│   ├── Dockerfile
│   ├── package.json
│   ├── src/
│   │   ├── components/
│   │   │   ├── HIWidget.jsx      # Glance Test — giant color + number
│   │   │   ├── AlertPanel.jsx    # Priority-ordered, max 3 visible
│   │   │   ├── TrendChart.jsx    # EMA-smoothed, zoom, replay
│   │   │   ├── ReplayBar.jsx     # 900-frame scrubber + event tags
│   │   │   ├── RouteMap.jsx      # Leaflet + speed restrictions
│   │   │   ├── Top5Factors.jsx   # Marginal contribution bars
│   │   │   └── StaleOverlay.jsx  # "НЕТ СВЯЗИ" + reconnect button
│   │   ├── lib/
│   │   │   ├── ResilientWebSocket.js  # Exponential backoff client
│   │   │   ├── CircularBuffer.js      # 900-frame ring buffer
│   │   │   ├── ema.js                 # α=0.15 EMA smoother
│   │   │   └── hiColors.js            # Grade A-E color tokens
│   │   ├── App.jsx
│   │   └── main.jsx
│   └── public/
│       └── route-kz-tkt-001.json  # Static route GeoJSON (Supplement §3.1)
│
├── config/
│   └── thresholds.json     # ← Supplement §5.1 — edit without restart
│
├── db/
│   └── init.sql            # TimescaleDB hypertable + indexes + seed route
│
├── docs/
│   ├── whitepaper_v2.md    # Engineering foundation (Part I-VII)
│   └── supplement_a.md     # Gap resolution (8 critical + 4 partial)
│
├── docker-compose.yml      # ← Supplement §7.1 — 5-service stack
├── .env.example            # ← Supplement §7.2 — copy, fill, never commit
├── .gitignore
└── README.md               # This file
```

---

## API Reference

Full interactive documentation at **http://localhost:8080/api/docs** (Swagger UI).

Quick reference:

```bash
# Get JWT token
curl -X POST http://localhost:8080/api/v2/auth/token \
  -H "Content-Type: application/json" \
  -d '{"username":"dispatcher01","password":"your_password"}'

# Get last 15 minutes of telemetry (for replay)
curl -H "Authorization: Bearer <token>" \
  "http://localhost:8080/api/v2/telemetry/KZ8A-0047/history?from_ms=1743784800000&to_ms=1743785700000"

# Export PDF report
curl -H "Authorization: Bearer <token>" \
  "http://localhost:8080/api/v2/telemetry/KZ8A-0047/export?format=pdf&from_ms=...&to_ms=..." \
  --output report.pdf

# Patch a threshold (admin only)
curl -X PATCH http://localhost:8080/api/v2/thresholds \
  -H "Authorization: Bearer <admin_token>" \
  -H "Content-Type: application/json" \
  -d '{"coolant_temp_warning_c": 90}'

# Service health (no auth)
curl http://localhost:8080/api/v2/health
```

---

## Demo Scenarios

```bash
# Highload burst: 10× telemetry rate for 30s (UI must not freeze)
docker compose exec simulator python -c "
import scenarios; scenarios.highload_burst(multiplier=10, duration_s=30)"

# Brake trip kill switch (HI → 0, Grade E banner)
docker compose exec simulator python -c "
import scenarios; scenarios.inject_brake_trip(loco_id='KZ8A-0047')"

# Thermal ramp on TE33A (triggers trend detector, TTW countdown)
docker compose exec simulator python -c "
import scenarios; scenarios.thermal_ramp(loco_id='TE33A-0012', rate_c_per_min=1.2)"

# Edit threshold live (no restart needed)
# Change coolant warning from 92°C to 88°C:
curl -X PATCH http://localhost:8080/api/v2/thresholds \
  -H "Authorization: Bearer $(curl -s -X POST http://localhost:8080/api/v2/auth/token \
    -H 'Content-Type: application/json' \
    -d '{"username":"admin","password":"'$ADMIN_PASSWORD'"}' | jq -r .access_token)" \
  -H "Content-Type: application/json" \
  -d '{"te33a": {"coolant_temp": {"warning_min_c": 88}}}'
```

---

## Engineering Foundation

This implementation is backed by two technical documents:

- **[Engineering Whitepaper v2.0](./docs/whitepaper_v2.md)** — Parameter tables (T1/T2/T3 classification), HI algorithm math, kill-switch regulatory basis (PTE RF Art.236 + GOST 31652), terminology corrections, telemetry JSON contract
- **[Supplement A](./docs/supplement_a.md)** — OpenAPI spec, replay architecture, driver-first UX contract, reconnect logic, threshold hot-reload, Docker spec, JWT auth

---

## Screenshot

> *Dashboard screenshot will be added after first successful demo run.*  
> Run `docker compose up --build -d` then open http://localhost:3000

---

## Regulatory Basis for Kill Switch

> _"Локомотив с неисправностью тормозной системы считается непригодным для движения и должен быть немедленно изъят из эксплуатации."_  
> — ПТЭ РФ ст. 236 / ГОСТ 31652-2012

The `brake_trip_event → HI = 0, Grade E` rule is a direct digital implementation of this statutory requirement. It cannot be overridden by any other system state.

---

*Built for the ТМХ Digital Twin Hackathon. Превращаем поток данных в интеллект.*
