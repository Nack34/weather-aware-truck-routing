/**
 * Mirrors backend/routing/services/timeline.py so the truck marker on the map
 * follows exactly the same schedule as the checkpoint ETAs.
 */
const H = 3600;
const DRIVE_LIMIT = 11 * H;
const BREAK_AFTER = 8 * H;
const BREAK = 0.5 * H;
const REST = 10 * H;

export type TruckState = "not_departed" | "driving" | "break" | "rest" | "arrived";

/** Driving seconds completed `clockS` seconds after departure. */
export function driveAtClock(clockS: number, totalDriveS: number, hos: boolean): { drive: number; state: TruckState } {
  if (clockS < 0) return { drive: 0, state: "not_departed" };
  if (!hos) {
    return clockS >= totalDriveS ? { drive: totalDriveS, state: "arrived" } : { drive: clockS, state: "driving" };
  }
  const cycle = DRIVE_LIMIT + BREAK + REST;
  const k = Math.floor(clockS / cycle);
  const t = clockS - k * cycle;
  const base = k * DRIVE_LIMIT;
  let drive: number;
  let state: TruckState;
  if (t < BREAK_AFTER) [drive, state] = [base + t, "driving"];
  else if (t < BREAK_AFTER + BREAK) [drive, state] = [base + BREAK_AFTER, "break"];
  else if (t < DRIVE_LIMIT + BREAK) [drive, state] = [base + t - BREAK, "driving"];
  else [drive, state] = [base + DRIVE_LIMIT, "rest"];
  if (drive >= totalDriveS) return { drive: totalDriveS, state: "arrived" };
  return { drive, state };
}

/** Position along a polyline given cumulative driving seconds per vertex. */
export function positionAtDrive(
  geometry: [number, number][],
  driveAtVertex: number[],
  drive: number,
): [number, number] {
  const n = driveAtVertex.length;
  if (drive <= driveAtVertex[0]) return geometry[0];
  if (drive >= driveAtVertex[n - 1]) return geometry[n - 1];
  let lo = 0;
  let hi = n - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (driveAtVertex[mid] <= drive) lo = mid;
    else hi = mid;
  }
  const span = driveAtVertex[hi] - driveAtVertex[lo];
  const t = span > 0 ? (drive - driveAtVertex[lo]) / span : 0;
  const [a, b] = [geometry[lo], geometry[hi]];
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
}
