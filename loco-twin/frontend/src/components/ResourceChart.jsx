/**
 * ResourceChart — Thermal + HI History
 * Shows temperature trends (EMA-smoothed) and HI over time.
 * Recharts with isAnimationActive=false.
 */

import React, { useMemo } from 'react';
import {
  ComposedChart, Line, Area, XAxis, YAxis, CartesianGrid,
  Tooltip, ResponsiveContainer, ReferenceLine,
} from 'recharts';
import { useLocoStore } from '../store/useLocoStore';
import { format } from 'date-fns';

const DISPLAY_POINTS = 300;

function timeFormatter(t) {
  if (!t) return '';
  try { return format(t, 'HH:mm:ss'); } catch { return ''; }
}

function CustomTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="chart-tooltip">
      <div className="chart-tooltip__time">
        {label ? format(label, 'HH:mm:ss') : ''}
      </div>
      {payload.map(p => p.value != null && (
        <div key={p.dataKey} className="chart-tooltip__row" style={{ color: p.color }}>
          {p.name}: <strong>
            {typeof p.value === 'number'
              ? p.dataKey === 'hi' ? Math.round(p.value * 100) + '%' : p.value.toFixed(1)
              : p.value}
          </strong>
        </div>
      ))}
    </div>
  );
}

export default function ResourceChart({ stale = false }) {
  const thermalHistory = useLocoStore(s => s.activeSourceId && s.sources[s.activeSourceId] ? s.sources[s.activeSourceId].thermalHistory : []);
  const hiHistory      = useLocoStore(s => s.activeSourceId && s.sources[s.activeSourceId] ? s.sources[s.activeSourceId].hiHistory : []);

  const thermalData = useMemo(() => {
    const src = thermalHistory.slice(-DISPLAY_POINTS);
    const step = Math.max(1, Math.floor(src.length / 200));
    return src.filter((_, i) => i % step === 0);
  }, [thermalHistory]);

  const hiData = useMemo(() => {
    const src = hiHistory.slice(-DISPLAY_POINTS);
    const step = Math.max(1, Math.floor(src.length / 200));
    return src.filter((_, i) => i % step === 0);
  }, [hiHistory]);

  // Detect which params exist
  const hasStator  = thermalData.some(d => d.stator  != null);
  const hasCoolant = thermalData.some(d => d.coolant != null);

  return (
    <div className={`chart-card card ${stale ? 'stale' : ''}`}>
      <div className="card__title">ТЕПЛОВОЙ ПРОФИЛЬ + ИНДЕКС ЗДОРОВЬЯ</div>

      <div className="chart-row">
        {/* Thermal chart */}
        <div className="chart-half">
          <div className="chart-half__label">
            {hasStator ? 'T° статора ТЭД (°C)' : 'T° охлаждения (°C)'}
          </div>
          <ResponsiveContainer width="100%" height={140}>
            <ComposedChart data={thermalData} margin={{ top: 4, right: 8, left: -20, bottom: 0 }}>
              <CartesianGrid stroke="rgba(255,255,255,0.04)" strokeDasharray="3 3" />
              <XAxis
                dataKey="t"
                tickFormatter={timeFormatter}
                tick={{ fill: '#8B97B0', fontSize: 10 }}
                axisLine={false} tickLine={false} minTickGap={40}
              />
              <YAxis
                domain={[60, 160]}
                tick={{ fill: '#8B97B0', fontSize: 10 }}
                axisLine={false} tickLine={false}
              />
              <Tooltip content={<CustomTooltip />} />
              {/* Warning threshold line */}
              <ReferenceLine y={121} stroke="#EF9F27" strokeDasharray="4 4" strokeWidth={1} />
              <ReferenceLine y={155} stroke="#E24B4A" strokeDasharray="4 4" strokeWidth={1} />
              {hasStator && (
                <Line type="monotone" dataKey="stator" stroke="#FAC775"
                  strokeWidth={1.5} dot={false} isAnimationActive={false}
                  name="T° статора" />
              )}
              {hasCoolant && (
                <Line type="monotone" dataKey="coolant" stroke="#5DCAA5"
                  strokeWidth={1.5} dot={false} isAnimationActive={false}
                  name="T° охлаждения" />
              )}
            </ComposedChart>
          </ResponsiveContainer>
        </div>

        {/* HI history chart */}
        <div className="chart-half">
          <div className="chart-half__label">Индекс здоровья (15 мин)</div>
          <ResponsiveContainer width="100%" height={140}>
            <ComposedChart data={hiData} margin={{ top: 4, right: 8, left: -20, bottom: 0 }}>
              <CartesianGrid stroke="rgba(255,255,255,0.04)" strokeDasharray="3 3" />
              <XAxis
                dataKey="t"
                tickFormatter={timeFormatter}
                tick={{ fill: '#8B97B0', fontSize: 10 }}
                axisLine={false} tickLine={false} minTickGap={40}
              />
              <YAxis
                domain={[0, 1]}
                tickFormatter={v => Math.round(v * 100) + '%'}
                tick={{ fill: '#8B97B0', fontSize: 10 }}
                axisLine={false} tickLine={false}
              />
              <Tooltip content={<CustomTooltip />} />
              {/* Grade thresholds */}
              <ReferenceLine y={0.90} stroke="#5DCAA5" strokeDasharray="3 3" strokeOpacity={0.5} />
              <ReferenceLine y={0.55} stroke="#EF9F27" strokeDasharray="3 3" strokeOpacity={0.5} />
              <ReferenceLine y={0.30} stroke="#E24B4A" strokeDasharray="3 3" strokeOpacity={0.5} />
              <Area
                type="monotone"
                dataKey="hi"
                stroke="#97C459"
                fill="rgba(151,196,89,0.1)"
                strokeWidth={1.5}
                dot={false}
                isAnimationActive={false}
                name="ИЗ"
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
}
