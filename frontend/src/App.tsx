import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, fetchHeatmap, planTrip } from "./api";
import { HeatControls } from "./components/HeatControls";
import { MapView } from "./components/MapView";
import { PlanForm, type FormState } from "./components/PlanForm";
import { CheckpointTable, IntervalPicker, Recommendation, RouteCards } from "./components/Results";
import { fmtLb, nextHalfHour, shortLabel, toLocalInput } from "./lib/format";
import type { TruckState } from "./lib/hos";
import { LEVELS } from "./lib/risk";
import type { HeatField, HeatmapResponse, PlanResponse } from "./types";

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
  const [planLoading, setPlanLoading] = useState(false);
  const [planError, setPlanError] = useState<string | null>(null);
  const [interval, setIntervalMi] = useState(25);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [focus, setFocus] = useState<{ routeId: string; index: number } | null>(null);

  // One 48 h heatmap window per offset (0, 48, 96 … h after departure), cached once loaded.
  const [heatWindows, setHeatWindows] = useState<Record<number, HeatmapResponse>>({});
  const [windowOffset, setWindowOffset] = useState(0);
  const [heatLoading, setHeatLoading] = useState(false);
  const [planProgress, setPlanProgress] = useState<string | null>(null);
  const [heatProgress, setHeatProgress] = useState<string | null>(null);
  const [heatError, setHeatError] = useState<string | null>(null);
  const [heatOn, setHeatOn] = useState(true);
  const [heatField, setHeatField] = useState<HeatField>("risk");
  const [hour, setHour] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [truck, setTruck] = useState<{ state: TruckState; mile: number } | null>(null);
  const [hover, setHover] = useState<number | null>(null);

  const ctrl = useRef<AbortController | null>(null);

  const analysis = plan ? plan.analyses[String(interval)] : null;
  const heatmap = heatWindows[windowOffset] ?? null;
  // The slider spans 48 h (as the brief asks); longer trips get one window per 48 h.
  const windowOffsets = useMemo(() => {
    if (!plan) return [0];
    const tripH = Math.max(...plan.routes.map((r) => r.duration_s)) / 3600;
    return Array.from({ length: Math.max(1, Math.ceil(tripH / 48)) }, (_, i) => i * 48);
  }, [plan]);

  const loadWindow = useCallback(async (p: PlanResponse, offset: number, signal: AbortSignal) => {
    setHeatLoading(true);
    setHeatError(null);
    setHeatProgress(null);
    try {
      const hm = await fetchHeatmap(
        { corridor: p.corridor, departure: p.departure, load_lb: p.load_lb, offset_hours: offset },
        signal,
        setHeatProgress,
      );
      setHeatWindows((w) => ({ ...w, [offset]: hm }));
    } catch (e) {
      if ((e as Error).name !== "AbortError") setHeatError((e as Error).message);
    } finally {
      if (!signal.aborted) {
        setHeatLoading(false);
        setHeatProgress(null);
      }
    }
  }, []);

  const selectWindow = useCallback(
    (offset: number) => {
      setPlaying(false);
      setHour(0);
      setWindowOffset(offset);
      if (plan && !heatWindows[offset] && ctrl.current) void loadWindow(plan, offset, ctrl.current.signal);
    },
    [plan, heatWindows, loadWindow],
  );
  const recommendedId = analysis?.recommendation.route_id ?? null;

  const submit = useCallback(async () => {
    if (!form.origin || !form.destination) return;
    ctrl.current?.abort();
    const c = new AbortController();
    ctrl.current = c;
    setPlanLoading(true);
    setPlanError(null);
    setPlaying(false);
    setHeatWindows({});
    setWindowOffset(0);
    setHeatError(null);
    setPlanProgress(null);
    try {
      const p = await planTrip(
        {
          origin: form.origin,
          destination: form.destination,
          departure: new Date(form.departure).toISOString(),
          load_lb: Number(form.loadLb),
          hos: form.hos,
        },
        c.signal,
        setPlanProgress,
      );
      setPlan(p);
      setSelectedId(p.analyses[String(interval)].recommendation.route_id);
      setFocus(null);
      setHour(0);
      setPlanLoading(false);
      // The heatmap is fetched second so routes and the recommendation show immediately.
      await loadWindow(p, 0, c.signal);
    } catch (e) {
      if ((e as Error).name === "AbortError") return;
      setPlanError(e instanceof ApiError ? e.message : "Something went wrong while planning the trip.");
    } finally {
      if (!c.signal.aborted) {
        setPlanLoading(false);
        setPlanProgress(null);
      }
    }
  }, [form, interval, loadWindow]);

  // Keep the selection valid if the recommendation changes with the interval.
  useEffect(() => {
    if (plan && selectedId && !plan.routes.some((r) => r.id === selectedId)) setSelectedId(recommendedId);
  }, [plan, selectedId, recommendedId]);

  const selectRoute = useCallback((id: string) => {
    setSelectedId(id);
    setFocus(null);
  }, []);
  const onCheckpointClick = useCallback((routeId: string, index: number) => setFocus({ routeId, index }), []);
  const onTruckState = useCallback((s: { state: TruckState; mile: number } | null) => setTruck(s), []);

  const tripTitle = useMemo(
    () => (plan && form.origin && form.destination ? `${shortLabel(form.origin.label)} → ${shortLabel(form.destination.label)}` : null),
    [plan, form.origin, form.destination],
  );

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

        <PlanForm form={form} setForm={setForm} onSubmit={submit} loading={planLoading} />

        {planError && (
          <div className="alert" role="alert">
            {planError}
          </div>
        )}

        {plan && analysis && (
          <div className="results">
            <div className="results-head">
              <h2>{tripTitle}</h2>
              <span className="muted">
                {fmtLb(plan.load_lb)} · {plan.routes.length} routes · {plan.provider === "osrm" ? "OSRM + truck speed cap" : "ORS truck profile"}
              </span>
            </div>
            <IntervalPicker value={interval} options={plan.intervals} onChange={setIntervalMi} />
            <Recommendation analysis={analysis} plan={plan} />
            <RouteCards plan={plan} analysis={analysis} selectedId={selectedId} onSelect={selectRoute} />
            {selectedId && (
              <>
                <h3 className="section-title">
                  Route {selectedId} checkpoints <span className="muted">every {interval} mi · ETA-matched forecast</span>
                </h3>
                <CheckpointTable
                  analysis={analysis}
                  routeId={selectedId}
                  focusIndex={focus?.routeId === selectedId ? focus.index : null}
                  onFocus={(index) => setFocus({ routeId: selectedId, index })}
                />
              </>
            )}
          </div>
        )}

        {!plan && !planLoading && (
          <section className="intro">
            <h2>How it works</h2>
            <ol>
              <li>Three route options are generated for the trip.</li>
              <li>Weather is sampled every 10, 25 or 50 miles at the truck's <em>estimated arrival time</em> at each point.</li>
              <li>Each checkpoint is rated with the wind / rain / snow thresholds and load rules.</li>
              <li>The recommendation minimises Severe miles, then High miles, then average risk, then travel time.</li>
            </ol>
            <div className="intro-legend">
              {LEVELS.slice(0, 5).map((l) => (
                <span key={l.key}>
                  <i style={{ background: l.color }} />
                  {l.label}
                </span>
              ))}
            </div>
          </section>
        )}
        <footer className="foot muted">
          Routing © OpenStreetMap contributors via OSRM/ORS · Weather: Open-Meteo · Geocoding: Photon
        </footer>
      </aside>

      <main className="map-area">
        <MapView
          plan={plan}
          analysis={analysis}
          selectedId={selectedId}
          recommendedId={recommendedId}
          onSelectRoute={selectRoute}
          focusCheckpoint={focus}
          onCheckpointClick={onCheckpointClick}
          origin={form.origin}
          destination={form.destination}
          heatmap={heatmap}
          heatOn={heatOn}
          heatField={heatField}
          hour={hour}
          onTruckState={onTruckState}
          onHover={setHover}
        />
        {plan && (
          <HeatControls
            heatmap={heatmap}
            loading={heatLoading}
            progress={heatProgress}
            windows={windowOffsets}
            windowOffset={windowOffset}
            onWindow={selectWindow}
            error={heatError}
            on={heatOn}
            setOn={setHeatOn}
            field={heatField}
            setField={setHeatField}
            hour={hour}
            setHour={setHour}
            playing={playing}
            setPlaying={setPlaying}
            truck={truck}
            routeId={selectedId}
            hover={hover}
          />
        )}
        {planLoading && (
          <div className="map-loading">
            <span className="spinner" /> {planProgress ?? "Fetching routes and checkpoint forecasts…"}
          </div>
        )}
      </main>
    </div>
  );
}
