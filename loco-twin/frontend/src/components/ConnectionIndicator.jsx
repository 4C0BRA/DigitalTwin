/**
 * Connection Indicator + Stale Overlay — Supplement A §6.2–6.3
 *
 * updateUI(state) states: CONNECTED | CONNECTING | BACKING_OFF | ERROR | FAILED
 * Stale overlay: shown when state !== CONNECTED
 * - All numbers tinted grey + [УСТАРЕЛО] badge
 * - HI widget: amber flashing border (handled in HIWidget.css)
 * - "Reconnect" button — triggers ws.reconnect()
 */

import React from 'react';
import { useLocoStore } from '../store/useLocoStore';
import { CONNECTION_CONFIG } from '../lib/hiColors';

// The WS instance is passed via ref from App.jsx
export function ConnectionIndicator({ wsRef }) {
  const connectionState = useLocoStore(s => s.connectionState);
  const retryDelayMs    = useLocoStore(s => s.retryDelayMs);
  const lastFrameAt     = useLocoStore(s => s.lastFrameAt);

  const cfg = CONNECTION_CONFIG[connectionState] || CONNECTION_CONFIG.DISCONNECTED;
  const isConnected = connectionState === 'CONNECTED';

  const staleSecs = lastFrameAt
    ? Math.round((Date.now() - lastFrameAt) / 1000)
    : null;

  const retrySeconds = retryDelayMs ? Math.ceil(retryDelayMs / 1000) : null;

  return (
    <div className="connection-indicator" role="status" aria-live="polite">
      <span
        className={`connection-indicator__dot ${isConnected ? 'connection-indicator__dot--live' : ''}`}
        style={{ color: cfg.color }}
        aria-hidden="true"
      >
        {cfg.icon}
      </span>
      <span className="connection-indicator__text" style={{ color: cfg.color }}>
        {connectionState === 'BACKING_OFF' && retrySeconds
          ? `Перепод. через ${retrySeconds}с`
          : cfg.text}
      </span>

      {!isConnected && (
        <button
          className="connection-indicator__reconnect-btn"
          onClick={() => wsRef?.current?.reconnect()}
          aria-label="Переподключиться"
        >
          ⟳ Переподключить
        </button>
      )}

      {staleSecs !== null && staleSecs > 2 && (
        <span className="connection-indicator__staleness">
          Обновлено {staleSecs}с назад
        </span>
      )}
    </div>
  );
}

/**
 * §6.3 — "No Connection" number overlay.
 * Renders when connectionState !== CONNECTED.
 * Grays out numbers with [УСТАРЕЛО] suffix inside .main-content.
 */
export function StaleDataOverlay({ wsRef }) {
  const connectionState = useLocoStore(s => s.connectionState);
  const retryDelayMs    = useLocoStore(s => s.retryDelayMs);
  const lastFrameAt     = useLocoStore(s => s.lastFrameAt);

  if (connectionState === 'CONNECTED') return null;

  const staleSecs = lastFrameAt
    ? Math.round((Date.now() - lastFrameAt) / 1000)
    : null;

  return (
    <div className="stale-overlay" role="alertdialog" aria-live="assertive">
      <div className="stale-overlay__box">
        <div className="stale-overlay__icon">⟳</div>
        <div className="stale-overlay__title">Нет соединения с сервером</div>
        {staleSecs !== null && (
          <div className="stale-overlay__detail">
            Последнее обновление: {staleSecs} сек назад
          </div>
        )}
        <div className="stale-overlay__detail">Данные могут быть устаревшими</div>
        {retryDelayMs && (
          <div className="stale-overlay__detail stale-overlay__detail--timer">
            Переподключение через {Math.ceil(retryDelayMs / 1000)}с...
          </div>
        )}
        <button
          className="stale-overlay__reconnect-btn"
          onClick={() => wsRef?.current?.reconnect()}
        >
          ⟳ Переподключить
        </button>
      </div>
    </div>
  );
}
