/**
 * Grade Colors — Supplement A §0.2
 * Exact colors from the "Glance Test" widget specification.
 */

export const GRADE_CONFIG = {
  A: {
    bg:          '#1A3D2B',
    bgGlow:      '#1E4A32',
    text:        '#5DCAA5',
    border:      '#2D6E4E',
    label:       'Исправен',
    icon:        '✅',
    severity:    0,
  },
  B: {
    bg:          '#1A3020',
    bgGlow:      '#1E3A26',
    text:        '#97C459',
    border:      '#3A6632',
    label:       'Хорошее',
    icon:        '✅',
    severity:    1,
  },
  C: {
    bg:          '#3D2E00',
    bgGlow:      '#4A3800',
    text:        '#FAC775',
    border:      '#7A5E00',
    label:       'Удовлетворит.',
    icon:        '⚠',
    severity:    2,
  },
  D: {
    bg:          '#3D1000',
    bgGlow:      '#4A1400',
    text:        '#EF9F27',
    border:      '#8A3000',
    label:       'Плохое',
    icon:        '⚠',
    severity:    3,
  },
  E: {
    bg:          '#2D0000',
    bgGlow:      '#3D0000',
    text:        '#E24B4A',
    border:      '#7A0000',
    label:       'Критично',
    icon:        '🚨',
    severity:    4,
  },
};

export function getGradeConfig(grade) {
  return GRADE_CONFIG[grade] || GRADE_CONFIG['E'];
}

/** §3.8 — Grade from HI value */
export function gradeFromHI(hi) {
  if (hi >= 0.90) return 'A';
  if (hi >= 0.75) return 'B';
  if (hi >= 0.55) return 'C';
  if (hi >= 0.30) return 'D';
  return 'E';
}

/** Returns the text color hex for a grade — used by LocoSelector dot */
export function gradeColor(grade) {
  return (GRADE_CONFIG[grade] || GRADE_CONFIG['E']).text;
}


/** Connection state display config — §6.2 updateUI() messages */
export const CONNECTION_CONFIG = {
  CONNECTED:    { text: 'Онлайн',     color: '#5DCAA5', icon: '●' },
  CONNECTING:   { text: 'Подключение...', color: '#EF9F27', icon: '◌' },
  BACKING_OFF:  { text: 'Переподключение...', color: '#EF9F27', icon: '⟳' },
  ERROR:        { text: 'Ошибка канала', color: '#E24B4A', icon: '✕' },
  FAILED:       { text: 'НЕТ СВЯЗИ',  color: '#E24B4A', icon: '✕' },
  DISCONNECTED: { text: 'Отключено',  color: '#8B97B0', icon: '○' },
};
