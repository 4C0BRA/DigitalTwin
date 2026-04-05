-- =============================================================================
-- loco-twin — TimescaleDB Schema
-- Engineering Whitepaper v2.0 | Supplement A §7.1
-- =============================================================================
-- Executed once on first container start via docker-entrypoint-initdb.d
-- =============================================================================

-- Enable TimescaleDB extension
CREATE EXTENSION IF NOT EXISTS timescaledb CASCADE;

-- =============================================================================
-- TELEMETRY FRAMES
-- One row per WebSocket message (1Hz per locomotive source)
-- Partitioned by event_time_ms for efficient time-range queries (replay, export)
-- =============================================================================
CREATE TABLE IF NOT EXISTS telemetry_frames (
  -- Header (from JSON schema §5.1)
  event_time       TIMESTAMPTZ NOT NULL,          -- Derived from event_time_ms (UTC)
  event_time_ms    BIGINT      NOT NULL,           -- Raw epoch ms for exact replay
  seq_no           BIGINT      NOT NULL,
  source_id        TEXT        NOT NULL,           -- e.g. "KZ8A-0047-BOGIE-1"
  quality_state    TEXT        NOT NULL DEFAULT 'valid',  -- valid|stale|missing|degraded
  schema_version   TEXT        NOT NULL DEFAULT '2.0.0',

  -- Locomotive context
  loco_model       TEXT,                           -- KZ8A | TE33A
  loco_unit_id     TEXT,                           -- e.g. KZ8A-0047
  speed_kmh        DOUBLE PRECISION,
  lat              DOUBLE PRECISION,
  lon              DOUBLE PRECISION,
  heading_deg      SMALLINT,

  -- Health Index (computed by broker HI engine)
  hi_value         DOUBLE PRECISION,               -- 0.000 – 1.000
  grade            CHAR(1),                        -- A|B|C|D|E
  trend_penalty    DOUBLE PRECISION DEFAULT 0,
  kill_switch      BOOLEAN         DEFAULT FALSE,

  -- Subsystem scores (0.000 – 1.000 each)
  score_brake      DOUBLE PRECISION,
  score_traction   DOUBLE PRECISION,
  score_cooling    DOUBLE PRECISION,
  score_electrical DOUBLE PRECISION,

  -- KZ8A traction parameters (NULLable — only populated for KZ8A)
  kz8a_elec_power_kw       DOUBLE PRECISION,
  kz8a_stator_temp_max_c   DOUBLE PRECISION,       -- Max across all 8 TEDs
  kz8a_bearing_temp_max_c  DOUBLE PRECISION,
  kz8a_ted_current_max_a   DOUBLE PRECISION,
  kz8a_igbt_temp_max_c     DOUBLE PRECISION,
  kz8a_catenary_voltage_kv DOUBLE PRECISION,
  kz8a_brake_pipe_kgf      DOUBLE PRECISION,
  kz8a_main_res_kgf        DOUBLE PRECISION,

  -- TE33A diesel parameters (NULLable — only populated for TE33A)
  te33a_oil_pressure_bar    DOUBLE PRECISION,
  te33a_coolant_temp_c      DOUBLE PRECISION,
  te33a_boost_pressure_bar  DOUBLE PRECISION,
  te33a_egt_c               DOUBLE PRECISION,
  te33a_crankshaft_rpm      DOUBLE PRECISION,
  te33a_fuel_consumption_kgh DOUBLE PRECISION,
  te33a_fuel_level_pct      DOUBLE PRECISION,
  te33a_dc_link_voltage_v   DOUBLE PRECISION,
  te33a_battery_voltage_v   DOUBLE PRECISION,
  te33a_brake_pipe_kgf      DOUBLE PRECISION,

  -- Raw JSONB for full frame storage (supports future schema evolution)
  raw_frame        JSONB
);

-- Convert to TimescaleDB hypertable, partitioned by event_time
SELECT create_hypertable(
  'telemetry_frames',
  'event_time',
  chunk_time_interval => INTERVAL '1 hour',
  if_not_exists => TRUE
);

-- Indexes for common query patterns
CREATE INDEX IF NOT EXISTS idx_tf_source_time
  ON telemetry_frames (source_id, event_time DESC);

CREATE INDEX IF NOT EXISTS idx_tf_grade
  ON telemetry_frames (grade, event_time DESC)
  WHERE grade IN ('D', 'E');

CREATE INDEX IF NOT EXISTS idx_tf_kill_switch
  ON telemetry_frames (kill_switch, event_time DESC)
  WHERE kill_switch = TRUE;

-- Compression policy: compress chunks older than 1 hour (reduces disk by ~80%)
ALTER TABLE telemetry_frames SET (
  timescaledb.compress,
  timescaledb.compress_segmentby = 'source_id',
  timescaledb.compress_orderby   = 'event_time DESC'
);

SELECT add_compression_policy('telemetry_frames', INTERVAL '1 hour', if_not_exists => TRUE);

-- Retention policy: drop data older than 72 hours (hackathon demo scope)
SELECT add_retention_policy('telemetry_frames', INTERVAL '72 hours', if_not_exists => TRUE);


-- =============================================================================
-- EVENTS / DTC LOG
-- Fault codes, trend alerts, manual tags (from replay event tagging)
-- =============================================================================
CREATE TABLE IF NOT EXISTS events (
  id            BIGSERIAL   PRIMARY KEY,
  event_time    TIMESTAMPTZ NOT NULL DEFAULT now(),
  event_time_ms BIGINT,
  source_id     TEXT        NOT NULL,
  dtc_code      TEXT,                           -- F-0112, BS-003, W-0089, etc.
  severity      TEXT        NOT NULL,            -- critical | warning | info
  message_tech  TEXT,                           -- For IT engineers
  message_driver TEXT,                          -- Plain-Russian driver action
  recommended_action TEXT,                      -- Supplement §0.3
  auto_resolved BOOLEAN     DEFAULT FALSE,
  resolved_at   TIMESTAMPTZ,
  tagged_by     TEXT,                           -- driver:Иванов (manual tags)
  tag_label     TEXT,                           -- Free-text annotation
  debounce_key  TEXT,                           -- dtc_code:source_id:axle_id
  raw_context   JSONB                           -- Snapshot of relevant params
);

CREATE INDEX IF NOT EXISTS idx_events_source_time
  ON events (source_id, event_time DESC);

CREATE INDEX IF NOT EXISTS idx_events_severity
  ON events (severity, event_time DESC)
  WHERE severity IN ('critical', 'warning');

CREATE INDEX IF NOT EXISTS idx_events_dtc
  ON events (dtc_code, event_time DESC);


-- =============================================================================
-- THRESHOLD CHANGE LOG
-- Audit trail for PATCH /thresholds calls
-- =============================================================================
CREATE TABLE IF NOT EXISTS threshold_changes (
  id            BIGSERIAL   PRIMARY KEY,
  changed_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  changed_by    TEXT        NOT NULL,
  old_value     JSONB,
  new_value     JSONB,
  endpoint      TEXT DEFAULT 'PATCH /thresholds'
);


-- =============================================================================
-- CONTINUOUS AGGREGATE — 1-minute averages for fast chart queries
-- Refreshes every 30 seconds, provides pre-aggregated data for long windows
-- =============================================================================
CREATE MATERIALIZED VIEW IF NOT EXISTS telemetry_1min
WITH (timescaledb.continuous) AS
  SELECT
    time_bucket('1 minute', event_time) AS bucket,
    source_id,
    AVG(hi_value)                       AS hi_avg,
    MIN(hi_value)                       AS hi_min,
    AVG(speed_kmh)                      AS speed_avg,
    AVG(kz8a_stator_temp_max_c)         AS stator_temp_avg,
    AVG(te33a_coolant_temp_c)           AS coolant_temp_avg,
    AVG(te33a_oil_pressure_bar)         AS oil_pressure_avg,
    COUNT(*)                            AS sample_count
  FROM telemetry_frames
  GROUP BY bucket, source_id
WITH NO DATA;

SELECT add_continuous_aggregate_policy('telemetry_1min',
  start_offset => INTERVAL '2 hours',
  end_offset   => INTERVAL '30 seconds',
  schedule_interval => INTERVAL '30 seconds',
  if_not_exists => TRUE
);


-- =============================================================================
-- SEED DATA — Route schema (from Supplement §3.1)
-- =============================================================================
CREATE TABLE IF NOT EXISTS routes (
  route_id   TEXT PRIMARY KEY,
  route_name TEXT NOT NULL,
  total_km   INT,
  geojson    JSONB
);

INSERT INTO routes (route_id, route_name, total_km, geojson)
VALUES (
  'KZ-TKT-AKL-001',
  'Турксиб: Алматы → Актобе',
  2231,
  '{
    "type": "FeatureCollection",
    "features": [
      {
        "type": "Feature",
        "properties": { "section_id": "S-001", "name": "Алматы – Шу", "from_km": 0, "to_km": 185, "speed_limit_kmh": 120 },
        "geometry": { "type": "LineString", "coordinates": [[76.9126,43.2551],[74.2151,43.5924],[73.1441,43.6082]] }
      },
      {
        "type": "Feature",
        "properties": { "section_id": "S-002", "name": "Шу – Жамбыл", "from_km": 185, "to_km": 246, "speed_limit_kmh": 80, "restriction": { "type": "SPEED_RESTRICTION", "reason": "Ремонт пути", "active": true } },
        "geometry": { "type": "LineString", "coordinates": [[73.1441,43.6082],[71.4674,42.9029]] }
      }
    ]
  }'::jsonb
)
ON CONFLICT (route_id) DO NOTHING;


-- Signal completion
DO $$ BEGIN
  RAISE NOTICE '✅ loco-twin TimescaleDB schema initialized — v2.0.0';
END $$;
