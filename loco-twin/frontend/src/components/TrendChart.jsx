/**
 * TrendChart — Speed + Traction Power
 * Recharts LineChart with isAnimationActive=false (required for performance).
 * Data: last 300 visible points from 900-pt ring buffer.
 * EMA pre-applied in store on ingest.
 */

import React, { useMemo } from 'react';
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer, Legend,
} from 'recharts';
import { useLocoStore } from '../store/useLocoStore';
import { format } from 'date-fns';

const DISPLAY_POINTS = 300;  // Subsample from 900 for rendering performance

function CustomTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="chart-tooltip">
      <div className="chart-tooltip__time">
        {label ? format(label, 'HH:mm:ss') : ''}
      </div>
      {payload.map(p => (
        <div key={p.dataKey} className="chart-tooltip__row" style={{ color: p.color }}>
          {p.name}: <strong>{typeof p.value === 'number' ? p.value.toFixed(1) : p.value}</strong>
        </div>
      ))}
    </div>
  );
}

function timeFormatter(t) {
  if (!t) return '';
  try { return format(t, 'HH:mm:ss'); } catch { return ''; }
}

export default function TrendChart({ stale = false }) {
  const speedHistory = useLocoStore(s => s.activeSourceId && s.sources[s.activeSourceId] ? s.sources[s.activeSourceId].speedHistory : []);
  const powerHistory = useLocoStore(s => s.activeSourceId && s.sources[s.activeSourceId] ? s.sources[s.activeSourceId].powerHistory : []);

  // Subsample for display — last DISPLAY_POINTS from ring buffer
  const speedData = useMemo(() => {
    const src = speedHistory.slice(-DISPLAY_POINTS);
    const step = Math.max(1, Math.floor(src.length / 200)); // max 200 DOM nodes
    return src.filter((_, i) => i % step === 0);
  }, [speedHistory]);

  const powerData = useMemo(() => {
    const src = powerHistory.slice(-DISPLAY_POINTS);
    const step = Math.max(1, Math.floor(src.length / 200));
    return src.filter((_, i) => i % step === 0);
  }, [powerHistory]);

  return (
    <div className={`chart-card card ${stale ? 'stale' : ''}`}>
      <div className="card__title">СКОРОСТЬ И МОЩНОСТЬ ПРИВОДА (EMA α=0.15)</div>

      <div className="chart-row">
        {/* Speed chart */}
        <div className="chart-half">
          <div className="chart-half__label">Скорость (км/ч)</div>
          <ResponsiveContainer width="100%" height={140}>
            <LineChart data={speedData} margin={{ top: 4, right: 8, left: -20, bottom: 0 }}>
              <CartesianGrid stroke="rgba(255,255,255,0.04)" strokeDasharray="3 3" />
              <XAxis
                dataKey="t"
                tickFormatter={timeFormatter}
                tick={{ fill: '#8B97B0', fontSize: 10 }}
                axisLine={false}
                tickLine={false}
                minTickGap={40}
              />
              <YAxis
                domain={[0, 130]}
                tick={{ fill: '#8B97B0', fontSize: 10 }}
                axisLine={false}
                tickLine={false}
              />
              <Tooltip content={<CustomTooltip />} />
              <Line
                type="monotone"
                dataKey="speed"
                stroke="#5DCAA5"
                strokeWidth={1.5}
                dot={false}
                isAnimationActive={false}   // Required: no animation
                name="Скорость"
              />
            </LineChart>
          </ResponsiveContainer>
        </div>

        {/* Power chart */}
        <div className="chart-half">
          <div className="chart-half__label">Мощность привода (кВт)</div>
          <ResponsiveContainer width="100%" height={140}>
            <LineChart data={powerData} margin={{ top: 4, right: 8, left: -20, bottom: 0 }}>
              <CartesianGrid stroke="rgba(255,255,255,0.04)" strokeDasharray="3 3" />
              <XAxis
                dataKey="t"
                tickFormatter={timeFormatter}
                tick={{ fill: '#8B97B0', fontSize: 10 }}
                axisLine={false}
                tickLine={false}
                minTickGap={40}
              />
              <YAxis
                tick={{ fill: '#8B97B0', fontSize: 10 }}
                axisLine={false}
                tickLine={false}
              />
              <Tooltip content={<CustomTooltip />} />
              <Line
                type="monotone"
                dataKey="power"
                stroke="#97C459"
                strokeWidth={1.5}
                dot={false}
                isAnimationActive={false}
                name="Мощность"
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
}
