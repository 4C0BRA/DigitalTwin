/**
 * routeData.js — Supplement A §3.1 route schema + §3.3 binding helpers
 * ======================================================================
 * Static route definition: Турксиб Алматы → Актобе (KZ-TKT-AKL-001)
 * Based on Supplement §3.1 data model and db/init.sql seed data.
 *
 * interpolateKmFromLatLon() — §3.3 verbatim
 */

/** Route definition — §3.1 */
export const ROUTE = {
  route_id:   'KZ-TKT-AKL-001',
  route_name: 'Турксиб: Алматы → Актобе',
  total_km:   2231,
  sections: [
    {
      section_id:     'S-001',
      name:           'Алматы – Шу',
      from_km:        0,
      to_km:          185,
      speed_limit_kmh: 120,
      track_class:    1,
      waypoints: [
        { km: 0,   lat: 43.2551, lon: 76.9126, name: 'Алматы-1' },
        { km: 92,  lat: 43.5924, lon: 74.2151, name: 'Отар' },
        { km: 185, lat: 43.6082, lon: 73.1441, name: 'Шу' },
      ],
    },
    {
      section_id:     'S-002',
      name:           'Шу – Жамбыл (ограничение 80)',
      from_km:        185,
      to_km:          246,
      speed_limit_kmh: 80,
      track_class:    2,
      waypoints: [
        { km: 185, lat: 43.6082, lon: 73.1441, name: 'Шу' },
        { km: 246, lat: 42.9029, lon: 71.4674, name: 'Жамбыл' },
      ],
      restriction: {
        type:   'SPEED_RESTRICTION',
        reason: 'Ремонт пути',
        active: true,
        color:  '#EF9F27',
      },
    },
    {
      section_id:     'S-003',
      name:           'Жамбыл – Шымкент',
      from_km:        246,
      to_km:          416,
      speed_limit_kmh: 110,
      track_class:    1,
      waypoints: [
        { km: 246, lat: 42.9029, lon: 71.4674, name: 'Жамбыл' },
        { km: 416, lat: 42.3417, lon: 69.5901, name: 'Шымкент' },
      ],
    },
  ],
};

/** Haversine distance between two lat/lon points (km) */
function haversine(lat1, lon1, lat2, lon2) {
  const R  = 6371;
  const dLat = ((lat2 - lat1) * Math.PI) / 180;
  const dLon = ((lon2 - lon1) * Math.PI) / 180;
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos((lat1 * Math.PI) / 180) *
    Math.cos((lat2 * Math.PI) / 180) *
    Math.sin(dLon / 2) ** 2;
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

/**
 * §3.3 interpolateKmFromLatLon — verbatim implementation
 *
 * Finds the km position along the route by projecting the given lat/lon
 * onto each waypoint segment using linear interpolation.
 *
 * @param {number} lat
 * @param {number} lon
 * @param {Array}  sections — ROUTE.sections
 * @returns {number} km along route (or 0 if no match)
 */
export function interpolateKmFromLatLon(lat, lon, sections = ROUTE.sections) {
  let bestKm   = 0;
  let bestDist = Infinity;

  for (const section of sections) {
    const wps = section.waypoints || [];
    for (let i = 0; i < wps.length - 1; i++) {
      const a = wps[i];
      const b = wps[i + 1];

      // Project point (lat, lon) onto segment A–B using linear interpolation
      const segLen = haversine(a.lat, a.lon, b.lat, b.lon);
      if (segLen < 0.001) continue;

      const tA = haversine(lat, lon, a.lat, a.lon);
      const tB = haversine(lat, lon, b.lat, b.lon);

      // Crude approximation: t is closeness to A along segment
      const t = Math.max(0, Math.min(1, (segLen ** 2 + tA ** 2 - tB ** 2) / (2 * segLen * segLen)));
      const projDist = Math.sqrt(Math.max(0, tA ** 2 - (t * segLen) ** 2));

      if (projDist < bestDist) {
        bestDist = projDist;
        bestKm   = a.km + t * (b.km - a.km);
      }
    }
  }
  return Math.round(bestKm * 10) / 10;
}

/**
 * Find the active speed restriction for a given km position.
 * §3.3 — activeRestriction check.
 */
export function getActiveRestriction(km, sections = ROUTE.sections) {
  return sections.find(
    s => km >= s.from_km && km <= s.to_km && s.restriction?.active
  ) || null;
}

/**
 * Find the next station ahead of the current km position.
 */
export function getNextStation(km, sections = ROUTE.sections) {
  for (const section of sections) {
    for (const wp of (section.waypoints || [])) {
      if (wp.km > km) return wp;
    }
  }
  return null;
}
