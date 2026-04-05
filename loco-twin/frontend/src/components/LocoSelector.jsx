/**
 * LocoSelector.jsx — Locomotive Switcher Tab Bar
 * ================================================
 * Shows one tab per connected locomotive (source_id).
 * Clicking a tab calls store.selectSource(sid).
 * Active tab highlighted; model badge colored by HI grade.
 */
import React from 'react';
import { useLocoStore } from '../store/useLocoStore';
import { gradeColor } from '../lib/hiColors';
import './LocoSelector.css';

/** Shorten source_id to a readable label: "KZ8A-0047-BOGIE-1" → "KZ8A·0047" */
function shortLabel(sid) {
  const parts = sid.split('-');
  return parts.length >= 2 ? `${parts[0]}·${parts[1]}` : sid;
}

/** Extract model name from source_id or frame */
function modelFrom(sid, frame) {
  if (frame?.locomotive?.model) return frame.locomotive.model;
  if (sid.startsWith('KZ8A')) return 'KZ8A';
  if (sid.startsWith('TE33A')) return 'TE33A';
  return sid.split('-')[0] || '?';
}

export default function LocoSelector() {
  const sourceOrder    = useLocoStore(s => s.sourceOrder);
  const sources        = useLocoStore(s => s.sources);
  const activeSourceId = useLocoStore(s => s.activeSourceId);
  const selectSource   = useLocoStore(s => s.selectSource);

  // Don't render if only one (or zero) locos
  if (sourceOrder.length <= 1) return null;

  return (
    <div className="loco-selector" role="tablist" aria-label="Выбор локомотива">
      {sourceOrder.map(sid => {
        const src    = sources[sid];
        const frame  = src?.latestFrame;
        const hi     = frame?.health_index?.hi_value ?? null;
        const grade  = frame?.health_index?.grade ?? 'A';
        const color  = gradeColor(grade);
        const model  = modelFrom(sid, frame);
        const speed  = frame?.locomotive?.position?.speed_kmh?.toFixed(0) ?? '--';
        const isActive = sid === activeSourceId;
        const isStale  = src?.lastFrameAt ? (Date.now() - src.lastFrameAt) > 5000 : true;

        return (
          <button
            key={sid}
            role="tab"
            aria-selected={isActive}
            className={`loco-selector__tab ${isActive ? 'loco-selector__tab--active' : ''} ${isStale ? 'loco-selector__tab--stale' : ''}`}
            onClick={() => selectSource(sid)}
            title={sid}
          >
            {/* Grade dot */}
            <span
              className="loco-selector__grade-dot"
              style={{ background: color }}
              aria-label={`Grade ${grade}`}
            />

            {/* Model + unit */}
            <span className="loco-selector__model">{model}</span>

            {/* HI value */}
            {hi !== null && (
              <span className="loco-selector__hi" style={{ color }}>
                {Math.round(hi * 100)}
              </span>
            )}

            {/* Speed */}
            <span className="loco-selector__speed">{speed} км/ч</span>

            {/* Active indicator */}
            {isActive && <span className="loco-selector__active-bar" />}
          </button>
        );
      })}
    </div>
  );
}
