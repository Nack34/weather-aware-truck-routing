import type { HeatmapResponse, Place, PlanRequest, PlanResponse } from "./types";

const BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, "") ?? "";

export class ApiError extends Error {}

async function request<T>(path: string, init: RequestInit & { signal?: AbortSignal } = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}/api/${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init.headers ?? {}) },
    });
  } catch (err) {
    if ((err as Error).name === "AbortError") throw err;
    throw new ApiError("Can't reach the server. Check your connection and try again.");
  }
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const details = body?.details ? flatten(body.details) : "";
    throw new ApiError([body?.error ?? `Request failed (${res.status})`, details].filter(Boolean).join(": "));
  }
  return body as T;
}

function flatten(details: unknown): string {
  if (typeof details === "string") return details;
  if (Array.isArray(details)) return details.map(flatten).join(" ");
  if (details && typeof details === "object") {
    return Object.entries(details)
      .map(([k, v]) => (k === "non_field_errors" ? flatten(v) : `${k}: ${flatten(v)}`))
      .join("; ");
  }
  return "";
}

export function geocode(q: string, signal?: AbortSignal) {
  return request<{ results: Place[] }>(`geocode?q=${encodeURIComponent(q)}`, { signal }).then((r) => r.results);
}

/** Weather request the server returns (HTTP 202) when Open-Meteo rate-limits it. */
interface WeatherRequest {
  url: string;
  points: [number, number][];
  hourly: string[];
  params: Record<string, string>;
  chunk: number;
}

const WEATHER_FIELDS = ["wind_speed_10m", "wind_gusts_10m", "rain", "showers", "snowfall", "weather_code"] as const;

/**
 * Fetch the forecast from the browser. Free weather APIs limit requests per IP,
 * and cloud hosts share theirs between many apps; the user's own IP has its own
 * quota. The backend still does all of the risk analysis on this data.
 */
type Progress = (message: string | null) => void;

const RETRY_DELAYS_S = [3, 6, 12, 20, 30]; // ~70 s in total: covers Open-Meteo's per-minute limit

function sleep(ms: number, signal?: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const t = setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => {
      clearTimeout(t);
      reject(new DOMException("Aborted", "AbortError"));
    });
  });
}

/** GET one Open-Meteo batch; on 429 (per-minute or concurrency limit) wait and retry. */
async function fetchMeteoChunk(url: string, signal: AbortSignal | undefined, onWait: (s: number) => void) {
  for (let attempt = 0; ; attempt++) {
    let res: Response;
    try {
      res = await fetch(url, { signal });
    } catch (err) {
      if ((err as Error).name === "AbortError") throw err;
      throw new ApiError("Couldn't reach the weather service (Open-Meteo). Check your connection and try again.");
    }
    if (res.ok) return res.json();
    if (res.status === 429) {
      // Open-Meteo says which limit was hit: per-minute / concurrency limits clear in
      // seconds (retry), hourly / daily ones don't (stop and say so).
      const reason = String((await res.json().catch(() => ({})))?.reason ?? "");
      if (/hourly|daily/i.test(reason)) {
        throw new ApiError(
          `The free weather service (Open-Meteo) limit for your network has been reached (${reason.replace(/\.\s*$/, "")}). Please try again later.`,
        );
      }
    }
    if (res.status === 429 && attempt < RETRY_DELAYS_S.length) {
      onWait(RETRY_DELAYS_S[attempt]);
      await sleep(RETRY_DELAYS_S[attempt] * 1000, signal);
      continue;
    }
    throw new ApiError(`The weather service (Open-Meteo) answered ${res.status}. Please try again in a minute.`);
  }
}

async function fetchClientWeather(req: WeatherRequest, signal?: AbortSignal, onProgress?: Progress) {
  const chunks: [number, number][][] = [];
  for (let i = 0; i < req.points.length; i += req.chunk) chunks.push(req.points.slice(i, i + req.chunk));
  const results: Record<string, unknown>[][] = new Array(chunks.length);
  let next = 0;
  let done = 0;
  const report = (extra = "") =>
    onProgress?.(`Fetching forecasts for ${req.points.length} points… ${done}/${chunks.length}${extra}`);
  report();
  const worker = async () => {
    while (next < chunks.length) {
      const idx = next++;
      const pts = chunks[idx];
      const qs = new URLSearchParams({
        ...req.params,
        latitude: pts.map((p) => p[0].toFixed(4)).join(","),
        longitude: pts.map((p) => p[1].toFixed(4)).join(","),
        hourly: req.hourly.join(","),
      });
      const data = await fetchMeteoChunk(`${req.url}?${qs}`, signal, (s) =>
        report(` — weather service busy, retrying in ${s}s`),
      );
      const entries = (Array.isArray(data) ? data : [data]) as { hourly: Record<string, unknown[]> }[];
      results[idx] = entries.map((e, k) => {
        const item: Record<string, unknown> = { lat: pts[k][0], lon: pts[k][1] };
        for (const f of WEATHER_FIELDS) item[f] = e.hourly[f];
        return item;
      });
      done++;
      report();
    }
  };
  // Three at a time: Open-Meteo also limits concurrent requests per IP.
  await Promise.all(Array.from({ length: Math.min(3, chunks.length) }, worker));
  onProgress?.("Analysing weather risk…");
  return { start: req.params.start_hour, series: results.flat() };
}

/** POST that transparently completes a 202 "weather required" round trip. */
async function postWithWeather<T>(path: string, body: object, signal?: AbortSignal, onProgress?: Progress): Promise<T> {
  const first = await request<T | { weather_request: WeatherRequest }>(path, {
    method: "POST",
    body: JSON.stringify(body),
    signal,
  });
  if (first && typeof first === "object" && "weather_request" in first) {
    const weather = await fetchClientWeather(first.weather_request, signal, onProgress);
    return request<T>(path, { method: "POST", body: JSON.stringify({ ...body, weather }), signal });
  }
  return first as T;
}

export function planTrip(body: PlanRequest, signal?: AbortSignal, onProgress?: Progress) {
  return postWithWeather<PlanResponse>("plan", body, signal, onProgress);
}

export function fetchHeatmap(
  body: { corridor: [number, number][][]; departure: string; load_lb: number; hours?: number; offset_hours?: number },
  signal?: AbortSignal,
  onProgress?: Progress,
) {
  return postWithWeather<HeatmapResponse>("heatmap", body, signal, onProgress);
}
