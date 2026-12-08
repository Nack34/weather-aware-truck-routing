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

export function planTrip(body: PlanRequest, signal?: AbortSignal) {
  return request<PlanResponse>("plan", { method: "POST", body: JSON.stringify(body), signal });
}

export function fetchHeatmap(
  body: { corridor: [number, number][][]; departure: string; load_lb: number; hours?: number },
  signal?: AbortSignal,
) {
  return request<HeatmapResponse>("heatmap", { method: "POST", body: JSON.stringify(body), signal });
}
