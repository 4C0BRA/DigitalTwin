/**
 * Top-5 HI Factors — Supplement A §PARTIAL#2
 *
 * Bar chart showing the parameters most responsible for HI degradation.
 * Each bar: loss = weight * (1 - score) → how many HI points this param "costs"
 * Sorted descending by loss.
 */

import React, { useMemo } from 'react';
import { useLocoStore } from '../store/useLocoStore';
import { computeTop5Factors } from '../lib/computeTop5Factors';

function FactorBar({ factor, maxLoss, rank, onSelect }) {
  const widthPct = maxLoss > 0 ? (factor.loss / maxLoss) * 100 : 0;
  const scoreColor = factor.score < 0.5 ? '#E24B4A'
                   : factor.score < 0.75 ? '#EF9F27'
                   : '#FAC775';

  return (
    <div
      className="factor-bar"
      role="listitem button"
      tabIndex={0}
      style={{ cursor: 'pointer' }}
      onClick={() => onSelect?.(factor.key)}
      onKeyDown={e => e.key === 'Enter' && onSelect?.(factor.key)}
      title={`Открыть тренд: ${factor.label}`}
    >
      <div className="factor-bar__header">
        <span className="factor-bar__rank">#{rank}</span>
        <span className="factor-bar__label">{factor.label}</span>
        <span className="factor-bar__loss" style={{ color: scoreColor }}>
          −{factor.pct}
        </span>
      </div>
      <div className="factor-bar__track">
        <div
          className="factor-bar__fill"
          style={{
            width: `${widthPct}%`,
            background: scoreColor,
            boxShadow: `0 0 8px ${scoreColor}50`,
          }}
          role="progressbar"
          aria-valuenow={widthPct}
          aria-valuemin={0}
          aria-valuemax={100}
        />
      </div>
    </div>
  );
}

export default function Top5Factors({ stale = false, onSelectParam }) {
  const latestFrame = useLocoStore(s => s.activeSourceId && s.sources[s.activeSourceId] ? s.sources[s.activeSourceId].displayFrame : null);

  const factors = useMemo(() => {
    if (!latestFrame) return [];
    return computeTop5Factors(latestFrame);
  }, [latestFrame]);

  const maxLoss = factors[0]?.loss ?? 1;

  return (
    <div className={`top5-panel card ${stale ? 'stale' : ''}`} role="list">
      <div className="card__title">ТОП-5 ФАКТОРОВ СНИЖЕНИЯ ИЗ</div>

      {factors.length === 0 ? (
        <div className="top5-panel__empty">
          <span>✓ Все параметры в норме</span>
        </div>
      ) : (
        <div className="top5-panel__list">
          {factors.map((f, i) => (
            <FactorBar
              key={f.label}
              factor={f}
              maxLoss={maxLoss}
              rank={i + 1}
              onSelect={onSelectParam}
            />
          ))}
        </div>
      )}


      {/* Current subsystem scores summary */}
      {latestFrame?.health_index?.subsystem_scores && (
        <div className="top5-panel__scores">
          {Object.entries(latestFrame.health_index.subsystem_scores).map(([k, v]) => {
            const labels = { brake:'Торм', traction:'Тяга', cooling:'Охл', electrical:'Эл.' };
            const color = v < 0.5 ? '#E24B4A' : v < 0.75 ? '#EF9F27' : '#5DCAA5';
            return (
              <div key={k} className="top5-panel__score-chip" style={{ borderColor: color }}>
                <span style={{ color: '#8B97B0', fontSize: '0.65rem' }}>{labels[k] || k}</span>
                <span style={{ color, fontWeight: 600 }}>{Math.round(v * 100)}%</span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
