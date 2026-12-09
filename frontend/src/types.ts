export type LevelKey = "low" | "moderate" | "high" | "severe" | "no_travel";
export type LevelOrUnknown = LevelKey | "unknown";

export interface Place {
  label: string;
  lat: number;
  lon: number;
  kind?: string | null;
}

export interface Weather {
  wind_mph: number;
  gust_mph: number | null;
  rain_in_hr: number;
  snow_in_hr: number;
  weather_code: number | null;
}

export interface RiskInfo {
  level: LevelKey;
  level_label: string;
  score: number;
  factors: { wind: LevelKey; rain: LevelKey; snow: LevelKey };
  drivers: ("wind" | "rain" | "snow")[];
  load_rule: string | null;
}

export interface Checkpoint {
  mile: number;
  lat: number;
  lon: number;
  eta: string;
  elapsed_s: number;
  weight_mi: number;
  weather: Weather | null;
  risk: RiskInfo | null;
  level: LevelOrUnknown;
  score: number | null;
}

export interface Hazard {
  from_mile: number;
  to_mile: number;
  level: LevelKey;
  drivers: string[];
  first_eta: string;
}

export interface RouteSummary {
  miles_by_level: Record<LevelOrUnknown, number>;
  avg_risk: number | null;
  max_level: LevelOrUnknown;
  hazards: Hazard[];
}

export interface Stop {
  kind: "break" | "rest";
  lat: number;
  lon: number;
  mile: number;
  elapsed_s: number;
  duration_s: number;
  eta: string;
}

export interface RouteInfo {
  id: string;
  source: string;
  distance_mi: number;
  drive_s: number;
  duration_s: number;
  arrival: string;
  geometry: [number, number][];
  drive_at_vertex: number[];
  stops: Stop[];
}

export interface Reason {
  vs: string;
  criterion: string | null;
  text: string;
}

export interface Recommendation {
  route_id: string;
  ranking: string[];
  status: "ok" | "caution" | "no_travel";
  headline: string;
  reasons: Reason[];
}

export interface IntervalAnalysis {
  routes: Record<string, { checkpoints: Checkpoint[]; summary: RouteSummary }>;
  recommendation: Recommendation;
}

export interface Suggestion {
  delay_h: number | null;
  departure?: string;
  route_id?: string;
  text: string;
}

export interface PlanResponse {
  departure: string;
  load_lb: number;
  hos: boolean;
  provider: string;
  intervals: number[];
  routes: RouteInfo[];
  analyses: Record<string, IntervalAnalysis>;
  suggestion: Suggestion | null;
  corridor: [number, number][][];
  timings_ms: Record<string, number>;
}

export type HeatField = "risk" | "wind" | "rain" | "snow";

export interface HeatmapResponse {
  nx: number;
  ny: number;
  bounds: [[number, number], [number, number]];
  cells: number[];
  hours: number;
  offset_hours: number;
  start: string;
  corridor_width_mi: number;
  fields: Record<HeatField, (number | null)[]>;
}

export interface PlanRequest {
  origin: Place;
  destination: Place;
  departure: string;
  load_lb: number;
  hos: boolean;
}
