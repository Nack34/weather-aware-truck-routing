import { useEffect, useRef } from "react";
import { fmtFull } from "../lib/format";
import type { TruckState } from "../lib/hos";
import { FIELD_META, LEVELS, rampCss } from "../lib/risk";
import type { HeatField, HeatmapResponse } from "../types";

interface Props {
  heatmap: HeatmapResponse | null;
  loading: boolean;
  progress: string | null;
  error: string | null;
  windows: number[]; // window start offsets in hours after departure
  windowOffset: number;
  onWindow: (offset: number) => void;
  on: boolean;
  setOn: (v: boolean) => void;
  field: HeatField;
  setField: (f: HeatField) => void;
  hour: number;
  setHour: (h: number | ((h: number) => number)) => void;
  playing: boolean;
  setPlaying: (p: boolean) => void;
  truck: { state: TruckState; mile: number } | null;
  routeId: string | null;
  hover: number | null;
}

const STATE_TEXT: Record<TruckState, string> = {
  not_departed: "not departed",
  driving: "driving",
  break: "on 30-min break",
  rest: "on 10-h rest",
  arrived: "arrived",
};

const PLAY_HOURS_PER_SEC = 3;

export function HeatControls(p: Props) {
  const { heatmap, hour, setHour, playing, setPlaying } = p;
  const last = useRef<number | null>(null);

  // Smooth playback: advance by wall-clock time each animation frame.
  useEffect(() => {
    if (!playing || !heatmap) return;
    let raf = 0;
    const tick = (ts: number) => {
      const dt = last.current == null ? 0 : (ts - last.current) / 1000;
      last.current = ts;
      setHour((h) => {
        const next = h + dt * PLAY_HOURS_PER_SEC;
        return next >= heatmap.hours ? 0 : next;
      });
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      last.current = null;
    };
  }, [playing, heatmap, setHour]);

  const meta = FIELD_META[p.field];
  const time = heatmap ? new Date(new Date(heatmap.start).getTime() + hour * 3600_000) : null;
  const hoverText =
    p.hover == null
      ? null
      : p.field === "risk"
        ? LEVELS[Math.round(p.hover)]?.label
        : `${p.hover.toFixed(p.field === "wind" ? 0 : 2)} ${meta.unit}`;

  return (
    <div className="heat-panel" aria-label="Weather heatmap controls">
      <div className="heat-row">
        <label className="toggle compact">
          <input type="checkbox" checked={p.on} onChange={(e) => p.setOn(e.target.checked)} />
          <span>Weather heatmap</span>
        </label>
        <div className="segmented small" role="radiogroup" aria-label="Heatmap layer">
          {(Object.keys(FIELD_META) as HeatField[]).map((f) => (
            <button key={f} role="radio" aria-checked={f === p.field} className={f === p.field ? "on" : ""} onClick={() => p.setField(f)}>
              {FIELD_META[f].label}
            </button>
          ))}
        </div>
      </div>
      {p.windows.length > 1 && (
        <div className="heat-row">
          <span className="heat-note">Trip is longer than 48 h — forecast window:</span>
          <div className="segmented small" role="radiogroup" aria-label="48-hour forecast window">
            {p.windows.map((o) => (
              <button key={o} role="radio" aria-checked={o === p.windowOffset} className={o === p.windowOffset ? "on" : ""} onClick={() => p.onWindow(o)}>
                {o}–{o + 48} h
              </button>
            ))}
          </div>
        </div>
      )}
      {p.loading && (
        <div className="heat-status">
          <span className="spinner small" /> {p.progress ?? `Loading forecast for hours ${p.windowOffset}–${p.windowOffset + 48}…`}
        </div>
      )}
      {p.error && <div className="heat-status error">{p.error}</div>}
      {heatmap && (
        <>
          <div className="heat-row slider-row">
            <button className="play" onClick={() => setPlaying(!playing)} aria-label={playing ? "Pause" : "Play forecast"}>
              {playing ? "❚❚" : "▶"}
            </button>
            <input
              type="range"
              min={0}
              max={heatmap.hours}
              step={0.25}
              value={hour}
              aria-label="Forecast hour within the 48-hour window"
              onChange={(e) => {
                setPlaying(false);
                setHour(Number(e.target.value));
              }}
            />
            <span className="hour-tag">+{p.windowOffset + Math.floor(hour)}h</span>
          </div>
          <div className="heat-time">
            <b>{time && fmtFull(time)}</b>
            {p.truck && p.routeId && (
              <span>
                🚚 Route {p.routeId}: {STATE_TEXT[p.truck.state]}
                {p.truck.state !== "not_departed" && ` · mile ${Math.round(p.truck.mile)}`}
              </span>
            )}
          </div>
          <div className="legend">
            <div className="legend-bar" style={{ background: rampCss() }} />
            <div className="legend-ticks">
              {meta.ticks.map((t) => (
                <span key={t}>{t}</span>
              ))}
            </div>
            <div className="legend-foot">
              {meta.label}
              {meta.unit && ` (${meta.unit})`} · {heatmap.corridor_width_mi} mi corridor
              {hoverText && <b className="hover-val"> · cursor: {hoverText}</b>}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
