const R_MI = 3958.7613;

export function haversineMi(a: [number, number], b: [number, number]): number {
  const toRad = Math.PI / 180;
  const dLat = (b[0] - a[0]) * toRad;
  const dLon = (b[1] - a[1]) * toRad;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a[0] * toRad) * Math.cos(b[0] * toRad) * Math.sin(dLon / 2) ** 2;
  return 2 * R_MI * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** Cumulative miles per vertex, rescaled so the last value equals `totalMi`. */
export function cumulativeMiles(geometry: [number, number][], totalMi: number): number[] {
  const cum = [0];
  for (let i = 1; i < geometry.length; i++) cum.push(cum[i - 1] + haversineMi(geometry[i - 1], geometry[i]));
  const k = cum[cum.length - 1] > 0 ? totalMi / cum[cum.length - 1] : 1;
  return cum.map((v) => v * k);
}

function pointAt(geometry: [number, number][], cum: number[], mi: number): [number, number] {
  if (mi <= 0) return geometry[0];
  const last = cum.length - 1;
  if (mi >= cum[last]) return geometry[last];
  let lo = 0;
  let hi = last;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (cum[mid] <= mi) lo = mid;
    else hi = mid;
  }
  const t = (mi - cum[lo]) / (cum[hi] - cum[lo] || 1);
  return [geometry[lo][0] + (geometry[hi][0] - geometry[lo][0]) * t, geometry[lo][1] + (geometry[hi][1] - geometry[lo][1]) * t];
}

/** Sub-polyline between two mileposts. */
export function sliceByMiles(geometry: [number, number][], cum: number[], from: number, to: number): [number, number][] {
  const out: [number, number][] = [pointAt(geometry, cum, from)];
  for (let i = 0; i < cum.length; i++) if (cum[i] > from && cum[i] < to) out.push(geometry[i]);
  out.push(pointAt(geometry, cum, to));
  return out;
}

export { pointAt };
