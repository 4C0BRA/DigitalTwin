/**
 * ExportPanel.jsx — Supplement A §4.1–4.3
 * ==========================================
 * Export UI: CSV + PDF download buttons.
 *
 * Trigger flow (§4.1):
 *   User clicks → selects window (5/15/60 min) → constructs URL →
 *   client calls GET /api/v2/telemetry/{source_id}/export?format=pdf&from_ms=...&to_ms=... →
 *   browser triggers file download
 *
 * JWT token: read from localStorage (set after auth/token call).
 * If no token: show quick-login form.
 */

import React, { useState } from 'react';
import { useLocoStore } from '../store/useLocoStore';
import './ExportPanel.css';

const API_BASE = import.meta.env.VITE_API_URL || 'http://localhost:8080/api/v2';
const WINDOWS  = [
  { label: '5 мин',  ms: 5  * 60 * 1000 },
  { label: '15 мин', ms: 15 * 60 * 1000 },
  { label: '60 мин', ms: 60 * 60 * 1000 },
];

function getStoredToken() {
  return localStorage.getItem('loco_jwt') || '';
}

function storeToken(t) {
  localStorage.setItem('loco_jwt', t);
}

export default function ExportPanel({ stale }) {
  const latestFrame  = useLocoStore(s => s.latestFrame);
  const [window_ms, setWindowMs]  = useState(15 * 60 * 1000);
  const [authOpen,  setAuthOpen]  = useState(false);
  const [username,  setUsername]  = useState('admin');
  const [password,  setPassword]  = useState('');
  const [authError, setAuthError] = useState('');
  const [authBusy,  setAuthBusy]  = useState(false);
  const [token,     setToken]     = useState(getStoredToken);
  const [status,    setStatus]    = useState('');   // feedback message

  const sourceId = latestFrame?.header?.source_id || 'KZ8A-0047-BOGIE-1';

  // ── Build download URL ───────────────────────────────────────────────────
  function buildUrl(format) {
    const toMs   = Date.now();
    const fromMs = toMs - window_ms;
    const params = new URLSearchParams({
      from_ms: fromMs,
      to_ms:   toMs,
      format,
    });
    return `${API_BASE}/telemetry/${encodeURIComponent(sourceId)}/export?${params}`;
  }

  // ── Trigger file download ────────────────────────────────────────────────
  async function handleExport(format) {
    const jwt = token || getStoredToken();
    if (!jwt) {
      setAuthOpen(true);
      return;
    }

    setStatus(`⏳ Формирование ${format.toUpperCase()}...`);
    try {
      const url = buildUrl(format);
      const res = await fetch(url, {
        headers: { Authorization: `Bearer ${jwt}` },
      });

      if (res.status === 401 || res.status === 403) {
        setAuthOpen(true);
        setStatus('');
        return;
      }

      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        const detail = body?.detail;
        if (res.status === 503) {
          // DB not available — fall back to CSV from buffer
          if (format === 'csv') {
            handleLocalCsvExport();
            return;
          }
          setStatus('⚠ БД недоступна. Запустите TimescaleDB для PDF.');
          return;
        }
        setStatus(`❌ Ошибка: ${detail || res.statusText}`);
        return;
      }

      // Trigger browser download
      const blob    = await res.blob();
      const dlUrl   = URL.createObjectURL(blob);
      const ext     = format === 'pdf' ? 'pdf' : 'csv';
      const filename = `loco_${sourceId}_${Date.now()}.${ext}`;

      const a = document.createElement('a');
      a.href     = dlUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(dlUrl);

      setStatus(`✅ ${format.toUpperCase()} загружен: ${filename}`);
    } catch (e) {
      if (format === 'csv') {
        handleLocalCsvExport();
      } else {
        setStatus('❌ Не удалось подключиться к API (:8080). PDF требует сервера.');
      }
    }
  }

  /**
   * Local CSV fallback — §4.3 format.
   * Generates CSV directly from the Zustand store hiHistory + displayFrame
   * when the API server is unreachable.
   */
  function handleLocalCsvExport() {
    const { hiHistory, speedHistory, powerHistory } = useLocoStore.getState();

    const rows = hiHistory.map((h, i) => {
      const sid   = sourceId;
      const spd   = speedHistory[i]?.speed?.toFixed(1) ?? '';
      const pwr   = powerHistory[i]?.power?.toFixed(1) ?? '';
      return [h.t, sid, spd, pwr, '', '', '', '', h.hi?.toFixed(4), h.grade, ''].join(',');
    });

    const header = 'timestamp_ms,source_id,speed_kmh,elec_drive_power_kw,coolant_temp_c,oil_pressure_bar,brake_pipe_kgf,stator_temp_c,hi_value,grade,active_faults';
    const csv = [header, ...rows].join('\n');

    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url  = URL.createObjectURL(blob);
    const a    = document.createElement('a');
    a.href     = url;
    a.download = `loco_${sourceId}_local_${Date.now()}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);

    setStatus('✅ CSV (локальный буфер) загружен');
  }

  // ── JWT login ────────────────────────────────────────────────────────────
  async function handleLogin(e) {
    e.preventDefault();
    setAuthBusy(true);
    setAuthError('');
    try {
      const res = await fetch(`${API_BASE}/auth/token`, {
        method:  'POST',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify({ username, password }),
      });
      if (!res.ok) throw new Error('Неверные учётные данные');
      const data = await res.json();
      const jwt  = data.access_token;
      setToken(jwt);
      storeToken(jwt);
      setAuthOpen(false);
      setStatus('✅ Авторизован. Повторите экспорт.');
    } catch (e) {
      setAuthError(e.message);
    } finally {
      setAuthBusy(false);
    }
  }

  return (
    <div className={`export-panel card ${stale ? 'stale' : ''}`}>
      <div className="card__title">
        <span>⬇ ЭКСПОРТ ОТЧЁТА</span>
        {token && (
          <span
            className="export-panel__token-badge"
            title="Авторизован. Нажмите для выхода."
            onClick={() => { setToken(''); localStorage.removeItem('loco_jwt'); }}
          >
            🔓 {token.slice(-8)}
          </span>
        )}
      </div>

      {/* Window selector */}
      <div className="export-panel__window-row">
        <span className="export-panel__label">Период:</span>
        {WINDOWS.map(w => (
          <button
            key={w.ms}
            className={`export-panel__window-btn ${window_ms === w.ms ? 'active' : ''}`}
            onClick={() => setWindowMs(w.ms)}
          >
            {w.label}
          </button>
        ))}
      </div>

      {/* Source info */}
      <div className="export-panel__source">
        Источник: <code>{sourceId}</code>
      </div>

      {/* Export buttons */}
      <div className="export-panel__buttons">
        <button
          className="export-btn export-btn--csv"
          onClick={() => handleExport('csv')}
          disabled={!latestFrame}
        >
          <span className="export-btn__icon">📊</span>
          <div className="export-btn__label">
            <span>Экспорт CSV</span>
            <span className="export-btn__sub">§4.3 — поля телеметрии</span>
          </div>
        </button>

        <button
          className="export-btn export-btn--pdf"
          onClick={() => handleExport('pdf')}
          disabled={!latestFrame}
        >
          <span className="export-btn__icon">📄</span>
          <div className="export-btn__label">
            <span>Экспорт PDF</span>
            <span className="export-btn__sub">§4.2 — отчёт A4</span>
          </div>
        </button>
      </div>

      {/* Status */}
      {status && (
        <div className={`export-panel__status ${status.startsWith('❌') ? 'error' : status.startsWith('⚠') ? 'warn' : 'ok'}`}>
          {status}
        </div>
      )}

      {/* Auth modal */}
      {authOpen && (
        <div className="export-panel__auth-overlay">
          <form className="export-panel__auth-form" onSubmit={handleLogin}>
            <div className="export-panel__auth-title">🔐 Авторизация API</div>
            <div className="export-panel__auth-hint">
              Для экспорта необходим JWT токен.<br />
              По умолчанию: admin / admin
            </div>
            <input
              type="text"
              placeholder="Имя пользователя"
              value={username}
              onChange={e => setUsername(e.target.value)}
              className="export-panel__input"
              autoFocus
            />
            <input
              type="password"
              placeholder="Пароль"
              value={password}
              onChange={e => setPassword(e.target.value)}
              className="export-panel__input"
            />
            {authError && <div className="export-panel__auth-error">{authError}</div>}
            <div className="export-panel__auth-actions">
              <button type="submit" className="export-btn export-btn--csv" disabled={authBusy}>
                {authBusy ? 'Вход...' : 'Войти'}
              </button>
              <button
                type="button"
                className="export-panel__cancel-btn"
                onClick={() => setAuthOpen(false)}
              >
                Отмена
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
