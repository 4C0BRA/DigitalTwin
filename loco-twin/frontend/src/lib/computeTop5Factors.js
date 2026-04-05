/**
 * computeTop5Factors — Supplement A §PARTIAL#2
 *
 * Computes per-parameter marginal contribution to HI degradation.
 * loss = weight * (1 - score)  → how many HI points this param "costs"
 */

const HI_WEIGHTS = { brake: 0.40, traction: 0.30, cooling: 0.18, electrical: 0.12 };

const SUBSYSTEM_LABELS = {
  brake:      'Тормозная система',
  traction:   'Тяга / ТЭД',
  cooling:    'Охлаждение',
  electrical: 'Электрика',
};

/**
 * @param {object} frame - Enriched broker frame (§5.2)
 * @returns {Array<{label,score,loss,weight,pct}>} sorted by loss desc, max 5
 */
export function computeTop5Factors(frame) {
  if (!frame?.health_index?.subsystem_scores) return [];

  const scores = frame.health_index.subsystem_scores;
  const factors = [];

  // Subsystem level — always present
  for (const [sys, score] of Object.entries(scores)) {
    const weight = HI_WEIGHTS[sys] || 0;
    const loss = weight * (1.0 - score);
    if (loss > 0.0001) {
      factors.push({
        label:  SUBSYSTEM_LABELS[sys] || sys,
        score,
        loss: parseFloat(loss.toFixed(3)),
        weight,
        pct: parseFloat((loss * 100).toFixed(1)),
      });
    }
  }

  // Motor-level detail (KZ8A only — Supplement §PARTIAL#2 example)
  if (frame.locomotive?.model === 'KZ8A') {
    const motors = frame.traction?.motors || [];
    const hasMotorDrag = motors.some(m => m.score < 0.95);
    if (hasMotorDrag) {
      // Replace traction entry with per-motor breakdown
      const tractIdx = factors.findIndex(f => f.label === SUBSYSTEM_LABELS.traction);
      if (tractIdx !== -1) factors.splice(tractIdx, 1);

      motors.forEach(m => {
        const mScore = m.score ?? 1.0;
        const mLoss = (HI_WEIGHTS.traction / 8) * (1.0 - mScore);
        if (mLoss > 0.001) {
          factors.push({
            label:  `ТЭД-${m.axle_id} (ст. ${m.stator_temp_c ?? '?'}°C)`,
            score:  mScore,
            loss:   parseFloat(mLoss.toFixed(3)),
            weight: HI_WEIGHTS.traction / 8,
            pct:    parseFloat((mLoss * 100).toFixed(1)),
          });
        }
      });
    }
  }

  // Sort by loss descending, take top 5
  return factors.sort((a, b) => b.loss - a.loss).slice(0, 5);
}
