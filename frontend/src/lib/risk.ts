import type { HeatField, LevelOrUnknown } from "../types";

export const LEVELS: { key: LevelOrUnknown; label: string; color: string }[] = [
  { key: "low", label: "Low", color: "#2f9e62" },
  { key: "moderate", label: "Moderate", color: "#e6b400" },
  { key: "high", label: "High", color: "#f0780f" },
  { key: "severe", label: "Severe", color: "#dc3545" },
  { key: "no_travel", label: "No Travel", color: "#6f2dbd" },
  { key: "unknown", label: "No data", color: "#9aa5b5" },
];

const BY_KEY = Object.fromEntries(LEVELS.map((l) => [l.key, l]));

export const levelColor = (k: LevelOrUnknown) => BY_KEY[k]?.color ?? "#9aa5b5";
export const levelLabel = (k: LevelOrUnknown) => BY_KEY[k]?.label ?? k;

/** RGBA stops used by every heatmap field: green → yellow → orange → red → purple. */
const RAMP: [number, number, number, number][] = [
  [47, 158, 98, 0.16],
  [230, 180, 0, 0.5],
  [240, 120, 15, 0.6],
  [220, 53, 69, 0.68],
  [111, 45, 189, 0.75],
];

/**
 * Break-points that map a field's value onto the ramp. They are the risk-rule
 * thresholds, so a colour means the same thing on every layer (e.g. orange on the
 * wind layer = the wind alone is in the High band).
 */
export const FIELD_STOPS: Record<HeatField, number[]> = {
  risk: [0, 1, 2, 3, 4],
  wind: [0, 25, 35, 45, 55],
  rain: [0, 0.1, 0.25, 0.5, 1.0],
  snow: [0, 0.5, 1, 2, 3],
};

export const FIELD_META: Record<HeatField, { label: string; unit: string; ticks: string[] }> = {
  risk: { label: "Risk", unit: "", ticks: ["Low", "Mod", "High", "Severe", "No travel"] },
  wind: { label: "Wind", unit: "mph", ticks: ["0", "25", "35", "45", "55+"] },
  rain: { label: "Rain", unit: "in/hr", ticks: ["0", ".10", ".25", ".50", "1.0+"] },
  snow: { label: "Snow", unit: "in/hr", ticks: ["0", ".5", "1", "2", "3+"] },
};

export function rampColor(field: HeatField, value: number): [number, number, number, number] {
  const stops = FIELD_STOPS[field];
  if (value <= stops[0]) {
    // Fade in from transparent so calm areas don't paint the whole corridor.
    return [RAMP[0][0], RAMP[0][1], RAMP[0][2], field === "risk" ? RAMP[0][3] : 0.04];
  }
  for (let i = 1; i < stops.length; i++) {
    if (value <= stops[i]) {
      const t = (value - stops[i - 1]) / (stops[i] - stops[i - 1]);
      const a = RAMP[i - 1];
      const b = RAMP[i];
      const startAlpha = i === 1 && field !== "risk" ? 0.04 : a[3];
      return [
        a[0] + (b[0] - a[0]) * t,
        a[1] + (b[1] - a[1]) * t,
        a[2] + (b[2] - a[2]) * t,
        startAlpha + (b[3] - startAlpha) * t,
      ];
    }
  }
  return RAMP[RAMP.length - 1];
}

export function rampCss(): string {
  return `linear-gradient(90deg, ${RAMP.map(([r, g, b], i) => `rgb(${r},${g},${b}) ${(i / (RAMP.length - 1)) * 100}%`).join(", ")})`;
}
