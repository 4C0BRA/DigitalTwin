/**
 * Alert Panel — Supplement A §0.4
 *
 * Priority order (STRICT):
 *  1. brake_trip_event — always first, blood-red
 *  2. Critical fault   — red
 *  3. Trend alert      — amber pulse
 *  4. Warning          — dim amber, collapsible
 *  5. Info/DTC         — "Details" only
 *
 * Max 3 visible at a time. Rest behind "Показать ещё" button.
 */

import React, { useState } from 'react';
import { useLocoStore } from '../store/useLocoStore';

const SEVERITY_STYLES = {
  critical: {
    bg:     'rgba(90,0,0,0.35)',
    border: '#8A0000',
    dot:    '#E24B4A',
    label:  'Критично',
  },
  warning: {
    bg:     'rgba(61,46,0,0.4)',
    border: '#7A5E00',
    dot:    '#EF9F27',
    label:  'Предупреждение',
  },
  info: {
    bg:     'rgba(22,32,53,0.5)',
    border: '#2A3D5E',
    dot:    '#5B8EBF',
    label:   'Информация',
  },
};

function AlertItem({ fault, onDismiss }) {
  const isBrake = fault.code?.includes('0567') || fault.code?.includes('BS-BRAKE');
  const sev = SEVERITY_STYLES[fault.severity] || SEVERITY_STYLES.info;

  return (
    <div
      className={`alert-item ${isBrake ? 'alert-item--brake' : ''}`}
      style={{ background: sev.bg, borderColor: sev.border }}
      role="alert"
    >
      <span className="alert-item__dot" style={{ background: sev.dot }} />
      <div className="alert-item__content">
        <div className="alert-item__header">
          <span className="alert-item__code">{fault.code}</span>
          <span className="alert-item__severity" style={{ color: sev.dot }}>
            {sev.label}
          </span>
          <button 
             className="alert-item__dismiss" 
             onClick={() => onDismiss(fault.code)}
             title="Скрыть предупреждение"
             style={{ marginLeft: 'auto', background: 'none', border: 'none', color: '#8b9bb4', cursor: 'pointer', padding: '0 4px', fontSize: '14px', lineHeight: '1' }}
          >
            ✕
          </button>
        </div>
        <div className="alert-item__driver">{fault.message_driver}</div>
        {fault.recommended_action && (
          <div className="alert-item__action">
            → {fault.recommended_action}
          </div>
        )}
      </div>
    </div>
  );
}

export default function AlertPanel({ stale = false }) {
  const activeSourceId = useLocoStore(s => s.activeSourceId);
  const alerts = useLocoStore(s => s.activeSourceId && s.sources[s.activeSourceId] ? s.sources[s.activeSourceId].alerts : []);
  const dismissAlert = useLocoStore(s => s.dismissAlert);
  const [expanded, setExpanded] = useState(false);

  // §0.4: Max 3 visible at once
  const visible = expanded ? alerts : alerts.slice(0, 3);
  const hidden  = Math.max(0, alerts.length - 3);

  return (
    <div className={`alert-panel ${stale ? 'alert-panel--stale' : ''}`}>
      <div className="alert-panel__title">
        <span>Активные Алерты</span>
        {alerts.length > 0 && (
          <span className="alert-panel__count">{alerts.length}</span>
        )}
      </div>

      {alerts.length === 0 ? (
        <div className="alert-panel__empty">
          <span className="alert-panel__empty-icon">✓</span>
          <span>Нет активных алертов</span>
        </div>
      ) : (
        <>
          <div className="alert-panel__list">
            {visible.map((fault, i) => (
              <AlertItem key={`${fault.code}-${i}`} fault={fault} onDismiss={(code) => dismissAlert(activeSourceId, code)} />
            ))}
          </div>

          {/* Collapse/expand for alerts beyond top 3 — §0.4 */}
          {hidden > 0 && (
            <button
              className="alert-panel__expand-btn"
              onClick={() => setExpanded(e => !e)}
            >
              {expanded ? '▲ Свернуть' : `▼ Показать ещё ${hidden}`}
            </button>
          )}
        </>
      )}
    </div>
  );
}
