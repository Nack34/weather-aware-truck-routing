import type { FormEvent } from "react";
import type { Place } from "../types";
import { PlaceInput } from "./PlaceInput";

export interface FormState {
  origin: Place | null;
  destination: Place | null;
  departure: string; // datetime-local value
  loadLb: string;
  hos: boolean;
}

interface Props {
  form: FormState;
  setForm: (f: (prev: FormState) => FormState) => void;
  onSubmit: () => void;
  loading: boolean;
}

const LOAD_PRESETS = [15_000, 30_000, 40_000, 45_000];

export function PlanForm({ form, setForm, onSubmit, loading }: Props) {
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onSubmit();
  };
  const load = Number(form.loadLb);
  const ready = form.origin && form.destination && form.departure && form.loadLb !== "" && load >= 0;

  return (
    <form className="plan-form" onSubmit={submit}>
      <PlaceInput
        label="Origin"
        marker="O"
        value={form.origin}
        placeholder="City or address"
        onChange={(origin) => setForm((f) => ({ ...f, origin }))}
      />
      <button
        type="button"
        className="swap"
        title="Swap origin and destination"
        aria-label="Swap origin and destination"
        onClick={() => setForm((f) => ({ ...f, origin: f.destination, destination: f.origin }))}
      >
        ⇅
      </button>
      <PlaceInput
        label="Destination"
        marker="D"
        value={form.destination}
        placeholder="City or address"
        onChange={(destination) => setForm((f) => ({ ...f, destination }))}
      />
      <div className="row">
        <div className="field">
          <label htmlFor="departure">Departure</label>
          <input
            id="departure"
            type="datetime-local"
            value={form.departure}
            onChange={(e) => setForm((f) => ({ ...f, departure: e.target.value }))}
            required
          />
        </div>
        <div className="field">
          <label htmlFor="load">Load weight (lb)</label>
          <input
            id="load"
            type="number"
            inputMode="numeric"
            min={0}
            max={120000}
            step={500}
            value={form.loadLb}
            onChange={(e) => setForm((f) => ({ ...f, loadLb: e.target.value }))}
            required
          />
        </div>
      </div>
      <div className="presets" role="group" aria-label="Load presets">
        {LOAD_PRESETS.map((p) => (
          <button
            type="button"
            key={p}
            className={load === p ? "chip on" : "chip"}
            onClick={() => setForm((f) => ({ ...f, loadLb: String(p) }))}
          >
            {p / 1000}k
          </button>
        ))}
        <span className="preset-hint" title="Load rules: wind 35–44 mph with >40,000 lb → Severe; 45–54 mph with >30,000 lb → No Travel">
          {load > 40_000 ? "Heavy: wind ≥35 mph → Severe" : load > 30_000 ? "Wind ≥45 mph → No Travel" : "Standard wind thresholds"}
        </span>
      </div>
      <label className="toggle">
        <input type="checkbox" checked={form.hos} onChange={(e) => setForm((f) => ({ ...f, hos: e.target.checked }))} />
        <span>Include Hours-of-Service breaks in ETAs</span>
      </label>
      <button className="primary" type="submit" disabled={!ready || loading}>
        {loading ? (
          <>
            <span className="spinner" aria-hidden /> Planning…
          </>
        ) : (
          "Find safest route"
        )}
      </button>
    </form>
  );
}
