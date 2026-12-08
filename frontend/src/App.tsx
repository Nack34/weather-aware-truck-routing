import { useCallback, useRef, useState } from "react";
import { ApiError, planTrip } from "./api";
import { PlanForm, type FormState } from "./components/PlanForm";
import { fmtDuration, fmtMiles, nextHalfHour, toLocalInput } from "./lib/format";
import type { PlanResponse } from "./types";

const DEFAULT_FORM: FormState = {
  origin: { label: "Dallas, Texas, United States", lat: 32.7767, lon: -96.797 },
  destination: { label: "Denver, Colorado, United States", lat: 39.7392, lon: -104.9903 },
  departure: toLocalInput(nextHalfHour()),
  loadLb: "40000",
  hos: true,
};

export default function App() {
  const [form, setForm] = useState<FormState>(DEFAULT_FORM);
  const [plan, setPlan] = useState<PlanResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ctrl = useRef<AbortController | null>(null);

  const submit = useCallback(async () => {
    if (!form.origin || !form.destination) return;
    ctrl.current?.abort();
    const c = new AbortController();
    ctrl.current = c;
    setLoading(true);
    setError(null);
    try {
      setPlan(
        await planTrip(
          {
            origin: form.origin,
            destination: form.destination,
            departure: new Date(form.departure).toISOString(),
            load_lb: Number(form.loadLb),
            hos: form.hos,
          },
          c.signal,
        ),
      );
    } catch (e) {
      if ((e as Error).name === "AbortError") return;
      setError(e instanceof ApiError ? e.message : "Something went wrong while planning the trip.");
    } finally {
      if (!c.signal.aborted) setLoading(false);
    }
  }, [form]);

  const rec = plan?.analyses["25"].recommendation;

  return (
    <div className="app">
      <aside className="sidebar">
        <header className="brand">
          <div className="logo" aria-hidden>
            🚚
          </div>
          <div>
            <h1>Weather-Aware Truck Routing</h1>
            <p>Safest route by weather, load and travel time</p>
          </div>
        </header>

        <PlanForm form={form} setForm={setForm} onSubmit={submit} loading={loading} />

        {error && (
          <div className="alert" role="alert">
            {error}
          </div>
        )}

        {plan && rec && (
          <div className="results">
            <p>{rec.headline}</p>
            <ul>
              {plan.routes.map((r) => (
                <li key={r.id}>
                  Route {r.id}: {fmtMiles(r.distance_mi)} · {fmtDuration(r.duration_s)}
                </li>
              ))}
            </ul>
          </div>
        )}
      </aside>
      <main className="map-area">
        <div className="map" />
      </main>
    </div>
  );
}
