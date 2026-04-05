/**
 * App.jsx — Main dashboard assembly (Phase 5)
 *
 * Layout:
 *  Header: connection indicator + locomotive info
 *  Left:   HI Widget + Alert Panel
 *  Center: Charts (Speed/Power, Thermal/HI) + Route Map
 *  Right:  Top-5 Factors + Live params + Export Panel
 *  Bottom: Replay Controls (full-width)
 *  Stale overlay (rendered over everything when disconnected)
 *
 * Phase 5 additions:
 *  - ReplayControls (§2.3) — timeline scrubber + ◄◄ ‖ ► ►► buttons
 *  - RouteMap (§3.2) — SVG track map with moving locomotive marker
 *  - ExportPanel (§4.1) — CSV + PDF browser download
 *  - All components read from displayFrame (live OR replay cursor frame)
 */

import React, { useEffect, useRef, useState, useCallback } from 'react';
import { useLocoStore } from './store/useLocoStore';
import { ResilientWebSocket } from './lib/ResilientWebSocket';
import HIWidget from './components/HIWidget';
import AlertPanel from './components/AlertPanel';
import TrendChart from './components/TrendChart';
import ResourceChart from './components/ResourceChart';
import Top5Factors from './components/Top5Factors';
import { ConnectionIndicator, StaleDataOverlay } from './components/ConnectionIndicator';
import ReplayControls from './components/ReplayControls';
import RouteMap from './components/RouteMap';
import ExportPanel from './components/ExportPanel';
import LocoSelector from './components/LocoSelector';

// WS URL: env var → dev proxy fallback
const WS_URL = import.meta.env.VITE_WS_URL || 'ws://localhost:8765/ws/telemetry';
const STALE_THRESHOLD_MS = 5000;

export default function App() {
  const wsRef = useRef(null);
  const [now, setNow] = useState(Date.now());
  const [selectedParam, setSelectedParam] = useState(null); // §PARTIAL#2: Top5 drill-down

  const ingestFrame        = useLocoStore(s => s.ingestFrame);
  const setConnectionState = useLocoStore(s => s.setConnectionState);
  const activeSourceId     = useLocoStore(s => s.activeSourceId);
  const sources            = useLocoStore(s => s.sources);
  const connectionState    = useLocoStore(s => s.connectionState);

  // Read from the active source slot
  const activeSrc   = activeSourceId ? sources[activeSourceId] : null;
  const displayFrame = activeSrc?.displayFrame ?? null;
  const lastFrameAt  = activeSrc?.lastFrameAt  ?? null;
  const replayMode   = activeSrc?.replayMode   ?? 'live';

  // Tick for staleness detection
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  // Initialize ResilientWebSocket on mount
  useEffect(() => {
    const ws = new ResilientWebSocket(WS_URL, {
      onMessage:     (frame) => ingestFrame(frame),
      onStateChange: (state, retryDelayMs) => setConnectionState(state, retryDelayMs),
    });
    wsRef.current = ws;
    ws.connect();
    return () => ws.close();
  }, []);

  const isStale = lastFrameAt
    ? (now - lastFrameAt) > STALE_THRESHOLD_MS
    : connectionState !== 'CONNECTED';

  // Replay mode dims the connection indicator slightly
  const inReplay = replayMode !== 'live';

  // Extract live params for the status bar (from displayFrame)
  const hi     = displayFrame?.health_index?.hi_value ?? null;
  const grade  = displayFrame?.health_index?.grade ?? '?';
  const speed  = displayFrame?.locomotive?.position?.speed_kmh?.toFixed(1) ?? '--';
  const model  = displayFrame?.locomotive?.model ?? 'KZ8A';
  const unitId = displayFrame?.locomotive?.unit_id ?? '—';
  const seqNo  = displayFrame?.header?.seq_no ?? 0;

  return (
    <div className="app-root">
      {/* ── Header ──────────────────────────────────────────────────────────── */}
      <header className="app-header">
        <div className="app-header__brand">
          <span className="app-header__logo">🚂</span>
          <span className="app-header__title">loco-twin</span>
          <span className="app-header__subtitle">Цифровой двойник локомотива</span>
        </div>

        <div className="app-header__loco-info">
          {unitId !== '—' && (
            <>
              <span className="app-header__model">{model}</span>
              <span className="app-header__unit">{unitId}</span>
              <span className="app-header__speed">{speed} км/ч</span>
              <span className="app-header__seq">seq #{seqNo}</span>
              {inReplay && (
                <span className="app-header__replay-badge">⏮ ВОСПРОИЗВЕДЕНИЕ</span>
              )}
            </>
          )}
        </div>

        {/* Locomotive switcher — shown when multiple locos connected */}
        <LocoSelector />

        <div style={{ display: 'flex', alignItems: 'center', gap: '12px', marginLeft: 'auto' }}>
          <button
            onClick={() => {
              fetch((import.meta.env.VITE_API_URL || 'http://localhost:8080/api/v2') + '/__test_burst', { method: 'POST' })
                .catch(e => console.error(e));
            }}
            style={{
              background: 'rgba(239, 159, 39, 0.15)',
              border: '1px solid #EF9F27',
              color: '#EF9F27',
              padding: '6px 12px',
              borderRadius: '6px',
              cursor: 'pointer',
              fontWeight: 600,
              fontSize: '12px',
              display: 'flex',
              alignItems: 'center',
              gap: '6px'
            }}
            title="Имитация пиковой X10 нагрузки (Hackathon test)"
            onMouseOver={(e) => { e.currentTarget.style.background = 'rgba(239, 159, 39, 0.25)' }}
            onMouseOut={(e) => { e.currentTarget.style.background = 'rgba(239, 159, 39, 0.15)' }}
          >
            ⚡ СТРЕСС-ТЕСТ (x10)
          </button>
          
          <ConnectionIndicator wsRef={wsRef} />
        </div>
      </header>

      {/* ── Main grid ───────────────────────────────────────────────────────── */}
      <main className="app-main">

        {/* LEFT: HI widget + Alerts */}
        <aside className="app-left">
          <HIWidget stale={isStale} />
          <AlertPanel stale={isStale} />
        </aside>

        {/* CENTER: Charts + Route Map */}
        <section className="app-center">
          <TrendChart stale={isStale} highlightParam={selectedParam} />
          <ResourceChart stale={isStale} />
          <RouteMap stale={isStale} />
        </section>

        {/* RIGHT: Top-5 + Live data + Export */}
        <aside className="app-right">
          <Top5Factors stale={isStale} onSelectParam={setSelectedParam} />
          <LiveDataPanel frame={displayFrame} stale={isStale} />
          <ExportPanel stale={isStale} />
        </aside>

      </main>

      {/* ── Replay Controls — full width bottom bar ─────────────────────────── */}
      <ReplayControls />

      {/* ── Stale data overlay — §6.3 ───────────────────────────────────────── */}
      {connectionState !== 'CONNECTED' && (
        <StaleDataOverlay wsRef={wsRef} />
      )}

      {/* ── Footer ─────────────────────────────────────────────────────────── */}
      <footer className="app-footer">
        <span>loco-twin v2.0 — KZ8A · ТЭ33А — JSON Schema v2.0.0</span>
        <span>WS: 8765 · API: 8080/api/v2 · Docs: 8080/api/docs</span>
      </footer>
    </div>
  );
}

/** Live parameter snapshot — key values from displayFrame */
function LiveDataPanel({ frame, stale }) {
  if (!frame) return (
    <div className="card live-data-panel">
      <div className="card__title">ЖИВЫЕ ПАРАМЕТРЫ</div>
      <div className="live-data-panel__empty">Ожидание данных...</div>
    </div>
  );

  const model      = frame.locomotive?.model;
  const staleClass = stale ? 'stale-value' : '';

  const rows = model === 'KZ8A' ? [
    { label: 'Скорость',        value: frame.locomotive?.position?.speed_kmh?.toFixed(1), unit: 'км/ч' },
    { label: 'Мощность привода', value: frame.traction?.electrical_drive_power_kw?.toFixed(1), unit: 'кВт' },
    { label: 'КПД привода',     value: frame.traction?.drive_chain_efficiency_pct?.toFixed(1), unit: '%' },
    { label: 'Тормозная маг.',  value: frame.brakes?.brake_pipe_pressure_kgf?.toFixed(2), unit: 'кгс/см²', warn: frame.brakes?.brake_pipe_pressure_kgf < 4.8 },
    { label: 'Гл. резервуар',   value: frame.brakes?.main_reservoir_pressure_kgf?.toFixed(1), unit: 'кгс/см²' },
    { label: 'Напряжение КС',   value: frame.electrical?.catenary_voltage_kv?.toFixed(1), unit: 'кВ' },
    { label: 'Ток пантографа',  value: frame.electrical?.pantograph_current_a, unit: 'А' },
    { label: 'Акб. зарядка',    value: frame.electrical?.battery_charge_current_a?.toFixed(1), unit: 'А' },
  ] : [
    { label: 'Скорость',        value: frame.locomotive?.position?.speed_kmh?.toFixed(1), unit: 'км/ч' },
    { label: 'Позиция контр.',  value: frame.diesel?.notch, unit: '' },
    { label: 'Об/мин двиг.',    value: Math.round(frame.diesel?.crankshaft_rpm ?? 0), unit: 'об/мин' },
    { label: 'T° охлаждения',   value: frame.diesel?.coolant_temp_c?.toFixed(1), unit: '°C', warn: frame.diesel?.coolant_temp_c > 91 },
    { label: 'Давл. масла',     value: frame.diesel?.oil_pressure_bar?.toFixed(2), unit: 'бар', warn: frame.diesel?.oil_pressure_bar < 3.8 },
    { label: 'Наддув',          value: frame.diesel?.boost_pressure_bar?.toFixed(2), unit: 'бар' },
    { label: 'ОГ температура',  value: frame.diesel?.exhaust_gas_temp_c?.toFixed(0), unit: '°C', warn: frame.diesel?.exhaust_gas_temp_c > 580 },
    { label: 'Расход топлива',  value: frame.diesel?.fuel_consumption_kgh?.toFixed(1), unit: 'кг/ч' },
  ];

  return (
    <div className={`card live-data-panel ${stale ? 'stale' : ''}`}>
      <div className="card__title">ЖИВЫЕ ПАРАМЕТРЫ</div>
      <div className="live-data-panel__grid">
        {rows.map(({ label, value, unit, warn }) => (
          <div key={label} className="live-data-panel__row">
            <span className="live-data-panel__label">{label}</span>
            <span
              className={`live-data-panel__value ${staleClass} ${warn ? 'live-data-panel__value--warn' : ''}`}
            >
              {value ?? '--'} {unit}
              {stale && <span className="stale-tag"> [УСТАРЕЛО]</span>}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
