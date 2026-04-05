/**
 * HI Widget — Supplement A §0.2 "Glance Test"
 *
 * A driver looking at the screen for 0.5 seconds must know:
 *   1. Is the locomotive OK? (Color — single semantic signal)
 *   2. How OK? (Number 0–100, rendered at ≥ 72px font)
 *   3. What is the most critical thing? (One plain-language Russian sentence)
 *
 * Grade E: Full-width flashing banner "ДВИЖЕНИЕ ЗАПРЕЩЕНО"
 */

import React, { useMemo } from 'react';
import { useLocoStore } from '../store/useLocoStore';
import { getGradeConfig } from '../lib/hiColors';
import './HIWidget.css';

// SVG gauge parameters
const R = 80;        // radius
const CX = 100;      // center x
const CY = 110;      // center y
const START_ANGLE = -220;
const END_ANGLE   =  40;
const TOTAL_ARC   = END_ANGLE - START_ANGLE;

function polarToXY(cx, cy, r, angleDeg) {
  const rad = (angleDeg - 90) * (Math.PI / 180);
  return { x: cx + r * Math.cos(rad), y: cy + r * Math.sin(rad) };
}

function describeArc(cx, cy, r, startDeg, endDeg) {
  const s = polarToXY(cx, cy, r, startDeg);
  const e = polarToXY(cx, cy, r, endDeg);
  const large = endDeg - startDeg > 180 ? 1 : 0;
  return `M ${s.x} ${s.y} A ${r} ${r} 0 ${large} 1 ${e.x} ${e.y}`;
}

export default function HIWidget({ stale = false }) {
  // Read from the active source slot (multi-loco store)
  const activeSourceId  = useLocoStore(s => s.activeSourceId);
  const sources         = useLocoStore(s => s.sources);
  const connectionState = useLocoStore(s => s.connectionState);
  const activeSrc       = activeSourceId ? sources[activeSourceId] : null;
  const latestFrame     = activeSrc?.displayFrame ?? null;
  const alerts          = activeSrc?.alerts ?? [];

  const hi    = latestFrame?.health_index?.hi_value         ?? null;
  const grade = latestFrame?.health_index?.grade             ?? '?';
  const kill  = latestFrame?.health_index?.kill_switch_active ?? false;

  const cfg = useMemo(() => getGradeConfig(grade === '?' ? 'A' : grade), [grade]);

  // First alert's recommended_action for the Glance Test bottom row (§0.3)
  const topAlert  = alerts[0];
  const actionMsg = topAlert?.recommended_action ?? null;

  // HI as 0–100 integer for display
  const hiPct = hi !== null ? Math.round(hi * 100) : '--';

  // SVG arc fill based on HI value
  const arcEndDeg = hi !== null
    ? START_ANGLE + TOTAL_ARC * hi
    : START_ANGLE;
  const arcPath      = describeArc(CX, CY, R, START_ANGLE, arcEndDeg);
  const trackPath    = describeArc(CX, CY, R, START_ANGLE, END_ANGLE);

  const isGradeE = grade === 'E' || kill;

  return (
    <div
      className={`hi-widget ${isGradeE ? 'hi-widget--critical' : ''} ${stale ? 'hi-widget--stale' : ''}`}
      style={{ '--widget-color': cfg.text, '--widget-bg': cfg.bg, '--widget-border': cfg.border }}
      role="region"
      aria-label={`Индекс здоровья: ${hiPct}, Оценка: ${grade}`}
    >
      {/* Grade E: Kill-switch flashing banner — Supplement §0.2 */}
      {isGradeE && (
        <div className="hi-widget__critical-banner" role="alert" aria-live="assertive">
          🚨 ДВИЖЕНИЕ ЗАПРЕЩЕНО
        </div>
      )}

      <div className="hi-widget__body">
        {/* SVG Gauge */}
        <div className="hi-widget__gauge-wrap">
          <svg viewBox="0 0 200 150" className="hi-widget__gauge-svg" aria-hidden="true">
            {/* Track (background arc) */}
            <path d={trackPath} fill="none" stroke="rgba(255,255,255,0.08)" strokeWidth="12" strokeLinecap="round" />
            {/* Value arc */}
            {hi !== null && (
              <path
                d={arcPath}
                fill="none"
                stroke={cfg.text}
                strokeWidth="12"
                strokeLinecap="round"
                style={{ filter: `drop-shadow(0 0 6px ${cfg.text})` }}
              />
            )}
            {/* Center: HI percentage — §0.2 Glance Test: ≥72px */}
            <text
              x={CX} y={CY - 12}
              textAnchor="middle"
              dominantBaseline="middle"
              fill={cfg.text}
              fontSize="80"
              fontWeight="700"
              fontFamily="Inter, sans-serif"
            >
              {hiPct}
            </text>
            {/* Grade letter — §0.2 Glance Test: ≥48px */}
            <text
              x={CX} y={CY + 35}
              textAnchor="middle"
              dominantBaseline="middle"
              fill={cfg.text}
              fontSize="48"
              fontWeight="600"
              fontFamily="Inter, sans-serif"
              opacity="0.9"
            >
              {grade}
            </text>
          </svg>
        </div>

        {/* Status area — Glance Test bottom row */}
        <div className="hi-widget__status">
          {/* Primary status line */}
          <div className="hi-widget__status-primary">
            <span className="hi-widget__icon">{cfg.icon}</span>
            <span className="hi-widget__label" style={{ color: cfg.text }}>
              ЛОКОМОТИВ {cfg.label.toUpperCase()}
            </span>
          </div>

          {/* Recommended action — Supplement §0.3: max one sentence in Russian */}
          {actionMsg && (
            <div className="hi-widget__action">
              <span className="hi-widget__action-label">Действие:</span>
              <span className="hi-widget__action-text">{actionMsg}</span>
            </div>
          )}

          {/* No active issues */}
          {!actionMsg && grade === 'A' && (
            <div className="hi-widget__action hi-widget__action--ok">
              Все системы в норме. Продолжайте движение.
            </div>
          )}
        </div>
      </div>

      {/* Stale overlay badge */}
      {stale && (
        <div className="hi-widget__stale-badge" aria-label="Данные устарели">
          [УСТАРЕЛО]
        </div>
      )}
    </div>
  );
}
