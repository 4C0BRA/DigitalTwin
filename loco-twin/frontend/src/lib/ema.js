/**
 * EMA Smoother — Supplement A §PARTIAL#1
 *
 * y_ema[t] = α · y_raw[t] + (1 − α) · y_ema[t-1]
 * α = 0.15  →  τ ≈ 6.2 seconds time constant
 *
 * IMPORTANT: Applied to graph display ONLY.
 * HI calculation always uses raw values (never masked by EMA lag).
 */

export const EMA_ALPHA = 0.15;

/**
 * Per-parameter EMA state, keyed by `${sourceId}:${paramName}:${axleId}`
 * Supplement §PARTIAL#1 implementation verbatim.
 */
const emaState = {};

/**
 * @param {string} sourceId  - e.g. "KZ8A-0047"
 * @param {string} paramName - e.g. "stator_temp_c"
 * @param {string|number} axleId - e.g. 1 or "coolant"
 * @param {number} rawValue
 * @param {number} alpha
 * @returns {number} EMA-smoothed value
 */
export function emaSmooth(sourceId, paramName, axleId, rawValue, alpha = EMA_ALPHA) {
  const key = `${sourceId}:${paramName}:${axleId}`;
  if (!(key in emaState)) {
    emaState[key] = rawValue;    // Initialize: first sample is unsmoothed
    return rawValue;
  }
  emaState[key] = alpha * rawValue + (1 - alpha) * emaState[key];
  return emaState[key];
}

export function resetEma(sourceId) {
  for (const key of Object.keys(emaState)) {
    if (key.startsWith(sourceId)) delete emaState[key];
  }
}
