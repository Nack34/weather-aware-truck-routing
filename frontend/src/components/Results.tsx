import { useEffect, useRef } from "react";
import { fmtDayTime, fmtDuration, fmtMiles, fmtNum } from "../lib/format";
import { LEVELS, levelColor, levelLabel } from "../lib/risk";
import type { IntervalAnalysis, PlanResponse, RouteSummary } from "../types";

export function Recommendation({ analysis, plan }: { analysis: IntervalAnalysis; plan: PlanResponse }) {
  const rec = analysis.recommendation;
  const route = plan.routes.find((r) => r.id === rec.route_id)!;
  return (
    <section className={`rec rec-${rec.status}`} aria-live="polite">
      <div className="rec-head">
        <span className="rec-badge">★ {rec.route_id}</span>
        <div>
          <div className="rec-title">{rec.headline}</div>
          <div className="rec-sub">
            {fmtMiles(route.distance_mi)} · {fmtDuration(route.duration_s)} · arrives {fmtDayTime(route.arrival)}
          </div>
        </div>
      </div>
      <ul className="rec-reasons">
        {rec.reasons.map((r) => (
          <li key={r.vs}>{r.text}</li>
        ))}
      </ul>
      {plan.suggestion && rec.status !== "ok" && (
        <div className="rec-suggestion">
          ⏱ {plan.suggestion.text}
          {plan.suggestion.departure && <> Depart {fmtDayTime(plan.suggestion.departure)}.</>}
        </div>
      )}
    </section>
  );
}

export function IntervalPicker({ value, options, onChange }: { value: number; options: number[]; onChange: (v: number) => void }) {
  return (
    <div className="segmented" role="radiogroup" aria-label="Weather sampling interval">
      <span className="seg-label">Sample weather every</span>
      {options.map((o) => (
        <button key={o} role="radio" aria-checked={o === value} className={o === value ? "on" : ""} onClick={() => onChange(o)}>
          {o} mi
        </button>
      ))}
    </div>
  );
}

function RiskBar({ summary, total }: { summary: RouteSummary; total: number }) {
  return (
    <div className="riskbar" aria-label="Miles by risk level">
      {LEVELS.map((l) => {
        const mi = summary.miles_by_level[l.key] ?? 0;
        if (mi <= 0) return null;
        return <span key={l.key} style={{ width: `${(mi / total) * 100}%`, background: l.color }} title={`${l.label}: ${Math.round(mi)} mi`} />;
      })}
    </div>
  );
}

export function RouteCards({
  plan,
  analysis,
  selectedId,
  onSelect,
}: {
  plan: PlanResponse;
  analysis: IntervalAnalysis;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const rec = analysis.recommendation;
  const fastest = Math.min(...plan.routes.map((r) => r.duration_s));
  return (
    <div className="cards" role="listbox" aria-label="Route options">
      {rec.ranking.map((id, rank) => {
        const r = plan.routes.find((x) => x.id === id)!;
        const s = analysis.routes[id].summary;
        const m = s.miles_by_level;
        const selected = id === selectedId;
        const extra = r.duration_s - fastest;
        return (
          <button
            key={id}
            role="option"
            aria-selected={selected}
            className={`card ${selected ? "selected" : ""} ${id === rec.route_id ? "recommended" : ""}`}
            onClick={() => onSelect(id)}
          >
            <div className="card-top">
              <span className="card-id">{id}</span>
              <span className="card-rank">#{rank + 1}{id === rec.route_id && " · Recommended"}</span>
              <span className="card-max" style={{ background: levelColor(s.max_level) }}>
                {levelLabel(s.max_level)}
              </span>
            </div>
            <div className="card-stats">
              <div><b>{fmtMiles(r.distance_mi)}</b><small>distance</small></div>
              <div><b>{fmtDuration(r.duration_s)}</b><small>{extra > 60 ? `+${fmtDuration(extra)}` : "fastest"}</small></div>
              <div><b>{fmtDayTime(r.arrival)}</b><small>arrival</small></div>
              <div><b>{fmtNum(s.avg_risk, 2)}</b><small>avg risk /4</small></div>
            </div>
            <RiskBar summary={s} total={r.distance_mi} />
            <div className="card-miles">
              <span>No Travel <b>{Math.round(m.no_travel)}</b></span>
              <span>Severe <b>{Math.round(m.severe)}</b></span>
              <span>High <b>{Math.round(m.high)}</b></span>
              <span>Moderate <b>{Math.round(m.moderate)}</b></span>
              <span className="muted">mi</span>
            </div>
            {s.hazards.length > 0 && (
              <ul className="card-hazards">
                {s.hazards.slice(0, 3).map((h, i) => (
                  <li key={i}>
                    <i style={{ background: levelColor(h.level) }} />
                    Mi {Math.round(h.from_mile)}–{Math.round(h.to_mile)}: {levelLabel(h.level)} ({h.drivers.join(", ")}) · {fmtDayTime(h.first_eta)}
                  </li>
                ))}
                {s.hazards.length > 3 && <li className="muted">+{s.hazards.length - 3} more stretches</li>}
              </ul>
            )}
            {r.stops.length > 0 && (
              <div className="card-stops muted">
                Driving {fmtDuration(r.drive_s)} + {r.stops.filter((x) => x.kind === "rest").length} rest / {r.stops.filter((x) => x.kind === "break").length} break (HOS)
              </div>
            )}
          </button>
        );
      })}
    </div>
  );
}

export function CheckpointTable({
  analysis,
  routeId,
  focusIndex,
  onFocus,
}: {
  analysis: IntervalAnalysis;
  routeId: string;
  focusIndex: number | null;
  onFocus: (i: number) => void;
}) {
  const cps = analysis.routes[routeId].checkpoints;
  const body = useRef<HTMLTableSectionElement>(null);
  useEffect(() => {
    if (focusIndex == null) return;
    body.current?.children[focusIndex]?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [focusIndex]);
  return (
    <div className="table-wrap">
      <table className="cp-table">
        <thead>
          <tr>
            <th>Mile</th>
            <th>ETA</th>
            <th title="Sustained wind, mph">Wind</th>
            <th title="Rain, in/hr">Rain</th>
            <th title="Snow, in/hr">Snow</th>
            <th>Risk</th>
          </tr>
        </thead>
        <tbody ref={body}>
          {cps.map((cp, i) => (
            <tr key={i} className={i === focusIndex ? "focus" : ""} onClick={() => onFocus(i)} onMouseEnter={() => onFocus(i)}>
              <td>{Math.round(cp.mile)}</td>
              <td>{fmtDayTime(cp.eta)}</td>
              <td className={cp.risk?.factors.wind !== "low" ? `f-${cp.risk?.factors.wind}` : ""}>{fmtNum(cp.weather?.wind_mph)}</td>
              <td className={cp.risk?.factors.rain !== "low" ? `f-${cp.risk?.factors.rain}` : ""}>{fmtNum(cp.weather?.rain_in_hr, 2)}</td>
              <td className={cp.risk?.factors.snow !== "low" ? `f-${cp.risk?.factors.snow}` : ""}>{fmtNum(cp.weather?.snow_in_hr, 2)}</td>
              <td>
                <span className="lvl" style={{ background: levelColor(cp.level) }} title={cp.risk?.load_rule ?? undefined}>
                  {levelLabel(cp.level)}
                  {cp.risk?.load_rule ? " ⚖" : ""}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
