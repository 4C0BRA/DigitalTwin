/**
 * ReplayControls.jsx — Supplement A §2.3
 * =========================================
 * Timeline scrubber + playback controls:
 *   ◄◄  ◄  ‖  ►  ► ►   + 1× / 2× speed
 *   [-15 мин ─────────────── СЕЙЧАС]
 *   Cursor: HH:MM:SS
 *
 * State machine: LIVE → PAUSED → PLAYING → LIVE (at live edge)
 */

import React, { useEffect, useRef, useCallback } from 'react';
import { useLocoStore, getActiveReplayBuffer } from '../store/useLocoStore';
import './ReplayControls.css';

function fmtRelative(spanMs) {
  const m = Math.round(spanMs / 60000);
  if (m <= 0) return 'сейчас';
  return `-${m} мин`;
}

export default function ReplayControls() {
  const activeSourceId  = useLocoStore(s => s.activeSourceId);
  const sources         = useLocoStore(s => s.sources);
  const activeSrc       = activeSourceId ? sources[activeSourceId] : null;
  const replayMode      = activeSrc?.replayMode      ?? 'live';
  const replayCursorIdx = activeSrc?.replayCursorIdx ?? 0;
  const replaySpeed     = activeSrc?.replaySpeed     ?? 1;

  const enterReplay     = useLocoStore(s => s.enterReplay);
  const scrubReplay     = useLocoStore(s => s.scrubReplay);
  const setReplayMode   = useLocoStore(s => s.setReplayMode);
  const setReplaySpeed  = useLocoStore(s => s.setReplaySpeed);
  const endReplay       = useLocoStore(s => s.endReplay);
  const renderReplayFrame = useLocoStore(s => s.renderReplayFrame);

  const timerRef = useRef(null);

  // ── Playback loop §2.3 tick() ─────────────────────────────────────────────
  const tick = useCallback(() => {
    const buf = getActiveReplayBuffer();
    if (!buf) return;
    const nextIdx = useLocoStore.getState().sources[
      useLocoStore.getState().activeSourceId
    ]?.replayCursorIdx + 1;
    if (nextIdx >= buf.length) {
      useLocoStore.getState().endReplay();
      return;
    }
    useLocoStore.getState().renderReplayFrame(nextIdx);
    const src = useLocoStore.getState().sources[useLocoStore.getState().activeSourceId];
    if (src?.replayMode === 'playing') {
      const speed = src.replaySpeed;
      timerRef.current = setTimeout(tick, 1000 / speed);
    }
  }, []);

  // Start/stop playback
  useEffect(() => {
    if (replayMode === 'playing') {
      timerRef.current = setTimeout(tick, 1000 / replaySpeed);
    } else {
      if (timerRef.current) clearTimeout(timerRef.current);
    }
    return () => { if (timerRef.current) clearTimeout(timerRef.current); };
  }, [replayMode, replaySpeed]);

  // ── Derived display values ────────────────────────────────────────────────
  const replayBuffer = getActiveReplayBuffer();
  const bufLen    = replayBuffer?.length ?? 0;
  const startMs   = replayBuffer?.startMs ?? 0;
  const endMs     = replayBuffer?.endMs   ?? 0;
  const cursorMs  = replayBuffer?.at(replayCursorIdx)?.t ?? 0;
  const spanMs    = cursorMs - endMs;
  const pct       = bufLen > 1 ? (replayCursorIdx / (bufLen - 1)) * 100 : 100;
  const isLive    = replayMode === 'live';
  const isPlaying = replayMode === 'playing';
  const isPaused  = replayMode === 'paused';


  // ── Handler: scrubber moved ───────────────────────────────────────────────
  function handleScrub(e) {
    const val = Number(e.target.value);
    if (isLive) {
      // First interaction enters replay mode
      scrubReplay(val);
    } else {
      scrubReplay(val);
    }
  }

  // ── Handler: go-back-15min ────────────────────────────────────────────────
  function handleGoBack() {
    enterReplay(startMs);
  }

  // ── Handler: step back ────────────────────────────────────────────────────
  function handleStepBack() {
    const newIdx = Math.max(0, replayCursorIdx - 1);
    scrubReplay(newIdx);
  }

  // ── Handler: play / pause ─────────────────────────────────────────────────
  function handlePlayPause() {
    if (isLive) {
      const thirtyAgoMs = endMs - 30000;
      enterReplay(thirtyAgoMs);
      setReplayMode('playing');
    } else if (isPlaying) {
      setReplayMode('paused');
    } else {
      setReplayMode('playing');
    }
  }

  // ── Handler: go to live ───────────────────────────────────────────────────
  function handleGoLive() {
    endReplay();
  }

  // ── Handler: toggle mode ──────────────────────────────────────────────────
  function handleToggleMode() {
    if (isLive) {
      // Switch to replay at the end of the buffer
      enterReplay(endMs - 1000);
    } else {
      handleGoLive();
    }
  }

  if (bufLen < 2) return null;   // Not enough data yet

  return (
    <div className={`replay-controls ${!isLive ? 'replay-controls--active' : ''}`}>
      {/* Mode toggle button explicitly added per user request */}
      <div className="replay-controls__mode-toggle">
        <button 
          className={`mode-btn ${isLive ? 'mode-btn--active' : ''}`}
          onClick={handleGoLive}
        >
          Прямой эфир
        </button>
        <button 
          className={`mode-btn ${!isLive ? 'mode-btn--active' : ''}`}
          onClick={handleToggleMode}
        >
          Воспроизведение
        </button>
      </div>

      {/* Controls row */}
      <div className="replay-controls__row">
        {/* ◄◄ Go to start */}
        <button
          className="replay-btn"
          title="Перемотать к началу (-15 мин)"
          onClick={handleGoBack}
          disabled={isLive}
        >◄◄</button>

        {/* ‖ Play/Pause */}
        <button
          className={`replay-btn replay-btn--play ${isPlaying ? 'replay-btn--playing' : ''}`}
          title={isPlaying ? 'Пауза' : 'Воспроизведение'}
          onClick={handlePlayPause}
          disabled={isLive}
        >
          {isPlaying ? '‖' : '►'}
        </button>
      </div>

      {/* Timeline scrubber */}
      <div className="replay-controls__timeline">
        <span className="replay-controls__time-label">
          {fmtRelative(startMs - endMs)}
        </span>

        <div className="replay-controls__slider-wrap">
          <input
            type="range"
            className="replay-slider"
            min={0}
            max={Math.max(1, bufLen - 1)}
            value={replayCursorIdx}
            onChange={handleScrub}
            onMouseDown={() => {
              // Entering replay on scrubber click
              if (isLive && bufLen > 1) {
                setReplayMode('paused');
              }
            }}
          />
          {/* Cursor time display */}
          <div
            className="replay-controls__cursor-time"
            style={{ left: `${pct}%` }}
          >
            {new Date(cursorMs).toLocaleTimeString('ru-RU', { hour12: false }) }
          </div>
        </div>

        <span className="replay-controls__time-label">СЕЙЧАС</span>
      </div>

      {/* Status line */}
      <div className="replay-controls__status">
        {!isLive && (
          <span>
            Кадр {replayCursorIdx + 1} / {bufLen} ·{' '}
            {new Date(cursorMs).toLocaleTimeString('ru-RU', { hour12: false })} ·{' '}
            {fmtRelative(cursorMs - endMs)} от прямого эфира
          </span>
        )}
        {isLive && (
          <span>Перетащите ползунок для перемотки истории</span>
        )}
      </div>
    </div>
  );
}
