/**
 * Zustand Store — loco-twin dashboard state (multi-source)
 *
 * Phase 5 multi-loco refactor:
 *   - `sources`         — map of source_id → per-loco state (frame + histories)
 *   - `activeSourceId`  — which loco is currently displayed
 *   - `selectSource(id)` — switch the active loco
 *
 * When a new source_id appears it is auto-registered with empty state.
 * displayFrame always reflects the ACTIVE source.
 *
 * Replay, EMA, CircularBuffer, §2.2–2.3 are per-source.
 *
 * Single store (one WS connection) — broker sends frames from all simulators.
 */

import { create } from 'zustand';
import { emaSmooth } from '../lib/ema';
import { gradeFromHI } from '../lib/hiColors';
import { CircularBuffer } from '../lib/CircularBuffer';

const MAX_HISTORY = 900;   // 15 min × 60 s × 1 Hz

function pushCapped(arr, item) {
  const next = [...arr, item];
  return next.length > MAX_HISTORY ? next.slice(next.length - MAX_HISTORY) : next;
}

function buildHistoryFromBuffer(buf, fromIdx = 0, toIdx = undefined) {
  const end = toIdx !== undefined ? Math.min(toIdx + 1, buf.length) : buf.length;
  const hiH = [], speedH = [], powerH = [], thermalH = [];
  for (let i = fromIdx; i < end; i++) {
    const { t, data: frame } = buf.at(i) || {};
    if (!frame) continue;
    const hi      = frame.health_index?.hi_value ?? 0;
    const grade   = gradeFromHI(hi);
    const speed   = frame.locomotive?.position?.speed_kmh ?? 0;
    const power   = frame.traction?.electrical_drive_power_kw ?? 0;
    const model   = frame.locomotive?.model || 'KZ8A';
    const motors  = frame.traction?.motors || [];
    const stator  = model === 'KZ8A' && motors.length
      ? Math.max(...motors.map(m => m.stator_temp_c ?? 0))
      : null;
    const coolant = frame.diesel?.coolant_temp_c ?? null;
    hiH.push({ t, hi, grade });
    speedH.push({ t, speed });
    powerH.push({ t, power });
    thermalH.push({ t, stator, coolant });
  }
  return { hiH, speedH, powerH, thermalH };
}

function prioritySortAlerts(faults) {
  const ORDER = { critical: 0, warning: 1, info: 2 };
  return [...(faults || [])].sort((a, b) => {
    const aIsBrake = a.code?.includes('0567') || a.code?.includes('BS-BRAKE');
    const bIsBrake = b.code?.includes('0567') || b.code?.includes('BS-BRAKE');
    if (aIsBrake && !bIsBrake) return -1;
    if (!aIsBrake && bIsBrake) return  1;
    return (ORDER[a.severity] ?? 1) - (ORDER[b.severity] ?? 1);
  });
}

/** Create a fresh per-source state slot */
function emptySourceState() {
  return {
    latestFrame:    null,
    displayFrame:   null,
    alerts:         [],
    dismissedAlerts: new Set(),
    lastFrameAt:    null,
    hiHistory:      [],
    speedHistory:   [],
    powerHistory:   [],
    thermalHistory: [],
    replayBuffer:   new CircularBuffer(MAX_HISTORY),
    replayMode:     'live',
    replayCursorIdx: 0,
    replaySpeed:    1,
  };
}

export const useLocoStore = create((set, get) => ({
  // ── Multi-source registry ──────────────────────────────────────────────────
  sources:        {},          // { [source_id]: SourceState }
  sourceOrder:    [],          // ordered list of source_ids (insertion order)
  activeSourceId: null,        // currently displayed loco

  // ── Single WS connection state (shared) ───────────────────────────────────
  connectionState: 'DISCONNECTED',
  retryDelayMs:    null,

  // ── Actions ──────────────────────────────────────────────────────────────

  /**
   * Switch the active (displayed) locomotive.
   */
  selectSource(sourceId) {
    const { sources } = get();
    if (!sources[sourceId]) return;
    set({ activeSourceId: sourceId });
  },

  /**
   * Dismiss an alert so it no longer shows up
   */
  dismissAlert(sourceId, code) {
    set(state => {
      const src = state.sources[sourceId];
      if (!src) return state;

      const newDismissed = new Set(src.dismissedAlerts || []);
      newDismissed.add(code);

      const newAlerts = src.alerts.filter(a => a.code !== code);

      return {
        sources: {
          ...state.sources,
          [sourceId]: {
            ...src,
            dismissedAlerts: newDismissed,
            alerts: newAlerts,
          }
        }
      };
    });
  },

  /**
   * Main ingestion — called by ResilientWebSocket.onMessage.
   * Routes frame to its source_id slot; auto-registers new sources.
   * Only the ACTIVE source updates displayFrame.
   */
  ingestFrame(frame) {
    const now  = Date.now();
    const t    = frame.header?.event_time_ms || now;
    const sid  = frame.header?.source_id     || 'unknown';
    const model = frame.locomotive?.model    || 'KZ8A';

    set(state => {
      // ── Register new source ──────────────────────────────────────────────
      let sources    = state.sources;
      let sourceOrder = state.sourceOrder;
      let activeSourceId = state.activeSourceId;

      if (!sources[sid]) {
        sources = { ...sources, [sid]: emptySourceState() };
        sourceOrder = [...sourceOrder, sid];
        // Auto-select first source seen
        if (!activeSourceId) activeSourceId = sid;
      }

      const src = sources[sid];

      // ── Push to replay buffer (§2.2) — always ──────────────────────────
      src.replayBuffer.push({ t, data: frame });

      // ── Skip display update if this source is in replay mode ────────────
      if (src.replayMode !== 'live') {
        sources = {
          ...sources,
          [sid]: { ...src, latestFrame: frame, lastFrameAt: now },
        };
        return { sources, sourceOrder, activeSourceId };
      }

      // ── EMA smoothing ───────────────────────────────────────────────────
      const hiRaw      = frame.health_index?.hi_value ?? 0;
      const killSwitch = frame.health_index?.kill_switch_active ?? false;
      const grade      = gradeFromHI(hiRaw);
      // §2.3: Kill switch bypasses EMA — HI must drop to 0 instantly, not over 6s
      const hiEma    = killSwitch ? hiRaw : emaSmooth(sid, 'hi_value', 0, hiRaw);
      const speedRaw = frame.locomotive?.position?.speed_kmh ?? 0;
      const speedEma = emaSmooth(sid, 'speed_kmh', 0, speedRaw);
      const powerRaw = frame.traction?.electrical_drive_power_kw ?? 0;
      const powerEma = emaSmooth(sid, 'elec_drive_power', 0, powerRaw);


      let statorEma = null, coolantEma = null;
      if (model === 'KZ8A') {
        const motors = frame.traction?.motors || [];
        const maxSt = motors.length > 0 ? Math.max(...motors.map(m => m.stator_temp_c ?? 0)) : 0;
        statorEma = emaSmooth(sid, 'stator_temp_c', 'max', maxSt);
      } else {
        const coolant = frame.diesel?.coolant_temp_c ?? 0;
        coolantEma = emaSmooth(sid, 'coolant_temp_c', 0, coolant);
      }

      // ── Alerts (DTC faults) ──
      const incomingFaults = frame.active_faults || [];
      const newAlerts = [...(src.alerts || [])];
      let alertsChanged = false;

      for (const fault of incomingFaults) {
        if (src.dismissedAlerts?.has(fault.code)) continue;
        const exists = newAlerts.some(a => a.code === fault.code);
        if (!exists) {
          newAlerts.push(fault);
          alertsChanged = true;
        }
      }
      
      const alerts = alertsChanged ? prioritySortAlerts(newAlerts) : src.alerts;

      const updatedSrc = {
        ...src,
        latestFrame:    frame,
        displayFrame:   frame,
        alerts,
        lastFrameAt:    now,
        hiHistory:      pushCapped(src.hiHistory,      { t, hi: hiEma, grade }),
        speedHistory:   pushCapped(src.speedHistory,   { t, speed: speedEma }),
        powerHistory:   pushCapped(src.powerHistory,   { t, power: powerEma }),
        thermalHistory: pushCapped(src.thermalHistory, { t, stator: statorEma, coolant: coolantEma }),
      };

      return {
        sources: { ...sources, [sid]: updatedSrc },
        sourceOrder,
        activeSourceId,
      };
    });
  },

  // ── Replay actions (operate on the ACTIVE source) ─────────────────────────

  renderReplayFrame(idx) {
    const { activeSourceId, sources } = get();
    if (!activeSourceId || !sources[activeSourceId]) return;
    const src = sources[activeSourceId];
    const item = src.replayBuffer.at(idx);
    if (!item) return;
    const { t, data: frame } = item;
    const { hiH, speedH, powerH, thermalH } = buildHistoryFromBuffer(src.replayBuffer, 0, idx);
    const alerts = prioritySortAlerts(frame.active_faults);
    set(state => ({
      sources: {
        ...state.sources,
        [activeSourceId]: {
          ...state.sources[activeSourceId],
          displayFrame:    frame,
          replayCursorIdx: idx,
          alerts,
          hiHistory:      hiH.length ? hiH : src.hiHistory,
          speedHistory:   speedH.length ? speedH : src.speedHistory,
          powerHistory:   powerH.length ? powerH : src.powerHistory,
          thermalHistory: thermalH.length ? thermalH : src.thermalHistory,
        },
      },
    }));
  },

  enterReplay(cursorMs) {
    const { activeSourceId, sources } = get();
    if (!activeSourceId || !sources[activeSourceId]) return;
    const src = sources[activeSourceId];
    const idx = src.replayBuffer.indexAt(cursorMs);
    set(state => ({
      sources: {
        ...state.sources,
        [activeSourceId]: { ...state.sources[activeSourceId], replayMode: 'paused', replayCursorIdx: idx },
      },
    }));
    get().renderReplayFrame(idx);
  },

  scrubReplay(idx) {
    const { activeSourceId, sources } = get();
    if (!activeSourceId || !sources[activeSourceId]) return;
    const src = sources[activeSourceId];
    const clamped = Math.max(0, Math.min(idx, src.replayBuffer.length - 1));
    set(state => ({
      sources: {
        ...state.sources,
        [activeSourceId]: { ...state.sources[activeSourceId], replayMode: 'paused', replayCursorIdx: clamped },
      },
    }));
    get().renderReplayFrame(clamped);
  },

  setReplaySpeed(speed) {
    const { activeSourceId } = get();
    if (!activeSourceId) return;
    set(state => ({
      sources: { ...state.sources, [activeSourceId]: { ...state.sources[activeSourceId], replaySpeed: speed } },
    }));
  },

  setReplayMode(mode) {
    const { activeSourceId } = get();
    if (!activeSourceId) return;
    set(state => ({
      sources: { ...state.sources, [activeSourceId]: { ...state.sources[activeSourceId], replayMode: mode } },
    }));
  },

  endReplay() {
    const { activeSourceId, sources } = get();
    if (!activeSourceId || !sources[activeSourceId]) return;
    const src = sources[activeSourceId];
    const lf  = src.latestFrame;
    if (lf) {
      const { hiH, speedH, powerH, thermalH } = buildHistoryFromBuffer(src.replayBuffer);
      set(state => ({
        sources: {
          ...state.sources,
          [activeSourceId]: {
            ...state.sources[activeSourceId],
            replayMode:      'live',
            replayCursorIdx: src.replayBuffer.length - 1,
            displayFrame:    lf,
            alerts:          prioritySortAlerts(lf.active_faults),
            hiHistory:       hiH,
            speedHistory:    speedH,
            powerHistory:    powerH,
            thermalHistory:  thermalH,
          },
        },
      }));
    } else {
      set(state => ({
        sources: { ...state.sources, [activeSourceId]: { ...state.sources[activeSourceId], replayMode: 'live' } },
      }));
    }
  },

  setConnectionState(state, retryDelayMs = null) {
    set({ connectionState: state, retryDelayMs });
  },
}));

// ── Convenience selector helpers (use these in components) ──────────────────
export const selectActive = key => state => {
  const sid = state.activeSourceId;
  return sid ? (state.sources[sid]?.[key] ?? null) : null;
};

// Export the active source's replayBuffer for ReplayControls
export function getActiveReplayBuffer() {
  const { activeSourceId, sources } = useLocoStore.getState();
  return activeSourceId ? sources[activeSourceId]?.replayBuffer ?? null : null;
}
