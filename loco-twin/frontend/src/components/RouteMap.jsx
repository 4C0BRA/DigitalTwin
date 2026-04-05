/**
 * RouteMap.jsx — Supplement A §3.2
 * ==================================
 * SVG route map showing:
 *  1. Track line (with grid segments at km ticks)
 *  2. Speed restriction zones (orange/amber) — §3.1
 *  3. Moving locomotive marker (🚂) with km position + speed
 *  4. ETA to next station
 *  5. Speed violation flash when current speed > zone limit
 *
 * Position binding — §3.3 interpolateKmFromLatLon()
 */

import React, { useMemo } from 'react';
import { useLocoStore } from '../store/useLocoStore';
import {
  ROUTE,
  interpolateKmFromLatLon,
  getActiveRestriction,
  getNextStation,
} from '../lib/routeData';
import './RouteMap.css';

const DISPLAY_KM = 416;  // Show first 416 km (3 sections fully)

const SVG_W          = 800;
const SVG_H          = 120;
const TRACK_Y        = 62;
const TRACK_X0       = 48;
const TRACK_X1       = SVG_W - 40;
const TRACK_LEN      = TRACK_X1 - TRACK_X0;

function kmToX(km) {
  return TRACK_X0 + (km / DISPLAY_KM) * TRACK_LEN;
}

function fmtEta(distKm, speedKmh) {
  if (!speedKmh || speedKmh < 1) return '—';
  const mins = Math.round((distKm / speedKmh) * 60);
  if (mins < 1) return '< 1 мин';
  if (mins > 999) return '> 16 ч';
  return `~${mins} мин`;
}

export default function RouteMap({ stale }) {
  const displayFrame = useLocoStore(s => s.activeSourceId && s.sources[s.activeSourceId] ? s.sources[s.activeSourceId].displayFrame : null);
  const hiHistory    = useLocoStore(s => s.activeSourceId && s.sources[s.activeSourceId] ? s.sources[s.activeSourceId].hiHistory : []);

  const pos   = displayFrame?.locomotive?.position || {};
  const lat   = pos.lat;
  const lon   = pos.lon;
  const speed = pos.speed_kmh ?? 0;

  /**
   * §3.3 km computation — two strategies:
   * 1. Primary: lat/lon → interpolateKmFromLatLon (works once simulator direction is correct)
   * 2. Fallback: dead-reckoning v×t — uses hiHistory.length ≈ elapsed_s at 1 Hz.
   *    This makes the marker move in the first seconds even before GPS accumulates enough distance.
   */
  const km = useMemo(() => {
    if (lat != null && lon != null) {
      const fromGPS = interpolateKmFromLatLon(lat, lon, ROUTE.sections);
      if (fromGPS > 0.05) return fromGPS;   // trust GPS if it gives a real reading
    }
    // Dead-reckoning: speed (km/h) × elapsed_s (approx from history length) / 3600
    const elapsed_s = hiHistory.length;
    if (elapsed_s > 0 && speed > 0) {
      return Math.min((speed * elapsed_s) / 3600, DISPLAY_KM);
    }
    return 0;
  }, [lat, lon, speed, hiHistory.length]);

  // Restrict to display range
  const displayKm = Math.min(km ?? 0, DISPLAY_KM);
  const locoX     = kmToX(displayKm);

  const restriction = getActiveRestriction(displayKm);
  const speedViolation = restriction && speed > restriction.speed_limit_kmh;

  const nextStation = getNextStation(displayKm);
  const distToNext  = nextStation ? nextStation.km - displayKm : null;
  const eta         = distToNext != null ? fmtEta(distToNext, speed) : '—';

  return (
    <div className={`route-map card ${stale ? 'stale' : ''}`}>
      <div className="card__title">
        <span>🗺 КАРТА УЧАСТКА ПУТИ</span>
        <span className="route-map__name">{ROUTE.route_name}</span>
      </div>

      {/* Speed violation banner */}
      {speedViolation && (
        <div className="route-map__violation">
          ⚠ ПРЕВЫШЕНИЕ! {speed.toFixed(1)} км/ч &gt; {restriction.speed_limit_kmh} км/ч ограничение
        </div>
      )}

      {/* SVG track */}
      <svg
        className="route-map__svg"
        viewBox={`0 0 ${SVG_W} ${SVG_H}`}
        preserveAspectRatio="xMidYMid meet"
      >
        {/* ── Section backgrounds ───────────────────────────────────────────── */}
        {ROUTE.sections.map(sec => {
          const x0    = kmToX(sec.from_km);
          const x1    = Math.min(kmToX(sec.to_km), TRACK_X1);
          const isRestriction = sec.restriction?.active;
          return (
            <rect
              key={sec.section_id}
              x={x0}
              y={TRACK_Y - 14}
              width={x1 - x0}
              height={28}
              rx={3}
              fill={isRestriction ? 'rgba(239,159,39,0.10)' : 'rgba(255,255,255,0.02)'}
              stroke={isRestriction ? '#EF9F27' : 'transparent'}
              strokeWidth={isRestriction ? 1 : 0}
              strokeDasharray={isRestriction ? '4 3' : ''}
            />
          );
        })}

        {/* ── Main track line ───────────────────────────────────────────────── */}
        <line
          x1={TRACK_X0} y1={TRACK_Y}
          x2={TRACK_X1} y2={TRACK_Y}
          stroke="var(--text-muted)"
          strokeWidth={2.5}
          strokeLinecap="round"
        />

        {/* ── Km tick marks ─────────────────────────────────────────────────── */}
        {[0, 50, 100, 150, 185, 246, 300, 350, 400].map(tick => {
          if (tick > DISPLAY_KM) return null;
          const x = kmToX(tick);
          return (
            <g key={tick}>
              <line
                x1={x} y1={TRACK_Y - 6}
                x2={x} y2={TRACK_Y + 6}
                stroke="var(--text-muted)"
                strokeWidth={1}
              />
              <text
                x={x} y={TRACK_Y + 18}
                textAnchor="middle"
                fontSize={9}
                fill="var(--text-muted)"
              >
                {tick}
              </text>
            </g>
          );
        })}

        {/* ── Waypoint markers ─────────────────────────────────────────────── */}
        {ROUTE.sections.flatMap(sec =>
          (sec.waypoints || []).map(wp => {
            if (wp.km > DISPLAY_KM) return null;
            const x = kmToX(wp.km);
            return (
              <g key={`${sec.section_id}-${wp.km}`}>
                <circle cx={x} cy={TRACK_Y} r={4} fill="var(--surface-3)" stroke="var(--text-secondary)" strokeWidth={1.5} />
                <text
                  x={x} y={TRACK_Y - 12}
                  textAnchor="middle"
                  fontSize={9}
                  fill="var(--text-secondary)"
                >
                  {wp.name}
                </text>
              </g>
            );
          })
        )}

        {/* ── Speed restriction zone label ─────────────────────────────────── */}
        {ROUTE.sections
          .filter(s => s.restriction?.active && s.to_km <= DISPLAY_KM)
          .map(s => {
            const midX = (kmToX(s.from_km) + Math.min(kmToX(s.to_km), TRACK_X1)) / 2;
            return (
              <g key={`restr-${s.section_id}`}>
                <text
                  x={midX} y={TRACK_Y - 22}
                  textAnchor="middle"
                  fontSize={9}
                  fill="#EF9F27"
                  fontWeight="bold"
                >
                  ⚠ {s.speed_limit_kmh} км/ч
                </text>
                <text
                  x={midX} y={TRACK_Y - 12}
                  textAnchor="middle"
                  fontSize={8}
                  fill="#EF9F27"
                >
                  {s.restriction.reason}
                </text>
              </g>
            );
          })
        }

        {/* ── Locomotive marker ─────────────────────────────────────────────── */}
        {displayKm >= 0 && (
          <g transform={`translate(${locoX}, ${TRACK_Y})`}>
            {/* Glow ring */}
            <circle
              cx={0} cy={0} r={12}
              fill="rgba(0,140,255,0.1)"
              stroke="rgba(0,140,255,0.4)"
              strokeWidth={1}
            />
            {/* Train emoji */}
            <text
              x={0} y={5}
              textAnchor="middle"
              fontSize={16}
              style={{ userSelect: 'none' }}
            >
              🚂
            </text>
            {/* km label */}
            <text
              x={0} y={-16}
              textAnchor="middle"
              fontSize={10}
              fill="var(--accent-primary)"
              fontWeight="bold"
            >
              {displayKm.toFixed(1)} км
            </text>
            {/* Speed label */}
            <text
              x={0} y={-6}
              textAnchor="middle"
              fontSize={9}
              fill={speedViolation ? '#EF9F27' : 'var(--text-secondary)'}
            >
              {speed.toFixed(1)} км/ч
            </text>
          </g>
        )}

        {/* ── "km" label ────────────────────────────────────────────────────── */}
        <text x={TRACK_X0 - 4} y={TRACK_Y + 18} textAnchor="end" fontSize={8} fill="var(--text-muted)">км</text>
      </svg>

      {/* ── Info bar ─────────────────────────────────────────────────────────── */}
      <div className="route-map__info-bar">
        <div className="route-map__info-item">
          <span className="route-map__info-label">Позиция</span>
          <span className="route-map__info-value">{displayKm.toFixed(1)} км</span>
        </div>
        <div className="route-map__info-sep" />
        <div className="route-map__info-item">
          <span className="route-map__info-label">Скорость</span>
          <span className={`route-map__info-value ${speedViolation ? 'route-map__info-value--warn' : ''}`}>
            {speed.toFixed(1)} км/ч
          </span>
        </div>
        {restriction && (
          <>
            <div className="route-map__info-sep" />
            <div className="route-map__info-item route-map__restriction">
              <span>⚠ Ограничение {restriction.speed_limit_kmh} км/ч</span>
              <span className="route-map__info-label">{restriction.restriction.reason}</span>
            </div>
          </>
        )}
        {nextStation && (
          <>
            <div className="route-map__info-sep" />
            <div className="route-map__info-item">
              <span className="route-map__info-label">До {nextStation.name}</span>
              <span className="route-map__info-value">{distToNext?.toFixed(0)} км · {eta}</span>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
