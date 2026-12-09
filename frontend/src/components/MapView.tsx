import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { memo, useEffect, useMemo, useRef } from "react";
import { fmtDayTime, fmtDuration, fmtMiles, fmtNum } from "../lib/format";
import { cumulativeMiles, pointAt, sliceByMiles } from "../lib/geometry";
import { driveAtClock, positionAtDrive, type TruckState } from "../lib/hos";
import { levelColor, levelLabel } from "../lib/risk";
import { HeatLayer } from "../map/heatOverlay";
import type { Checkpoint, HeatField, HeatmapResponse, IntervalAnalysis, Place, PlanResponse } from "../types";

interface Props {
  plan: PlanResponse | null;
  analysis: IntervalAnalysis | null;
  selectedId: string | null;
  recommendedId: string | null;
  onSelectRoute: (id: string) => void;
  focusCheckpoint: { routeId: string; index: number } | null;
  onCheckpointClick: (routeId: string, index: number) => void;
  origin: Place | null;
  destination: Place | null;
  heatmap: HeatmapResponse | null;
  heatOn: boolean;
  heatField: HeatField;
  hour: number;
  onTruckState: (s: { state: TruckState; mile: number } | null) => void;
  onHover: (v: number | null) => void;
}

const US_CENTER: L.LatLngExpression = [38.5, -97];

function checkpointTooltip(routeId: string, cp: Checkpoint): string {
  const w = cp.weather;
  const r = cp.risk;
  const level = `<span class="tt-level" style="background:${levelColor(cp.level)}">${levelLabel(cp.level)}</span>`;
  if (!w || !r) return `<b>Route ${routeId} · mile ${Math.round(cp.mile)}</b><br/>ETA ${fmtDayTime(cp.eta)}<br/>${level} forecast unavailable`;
  const drivers = r.drivers.length ? ` <span class="tt-muted">(${r.drivers.join(", ")})</span>` : "";
  return `<div class="tt">
    <div class="tt-title">Route ${routeId} · mile ${Math.round(cp.mile)}</div>
    <div class="tt-muted">ETA ${fmtDayTime(cp.eta)}</div>
    <div class="tt-grid">
      <span>Wind</span><b>${fmtNum(w.wind_mph)} mph${w.gust_mph != null ? ` <span class="tt-muted">gust ${fmtNum(w.gust_mph)}</span>` : ""}</b>
      <span>Rain</span><b>${w.rain_in_hr.toFixed(2)} in/hr</b>
      <span>Snow</span><b>${w.snow_in_hr.toFixed(2)} in/hr</b>
    </div>
    <div>${level}${drivers}</div>
    ${r.load_rule ? `<div class="tt-note">${r.load_rule}</div>` : ""}
  </div>`;
}

function MapViewImpl(props: Props) {
  const {
    plan, analysis, selectedId, recommendedId, onSelectRoute, focusCheckpoint, onCheckpointClick,
    origin, destination, heatmap, heatOn, heatField, hour, onTruckState, onHover,
  } = props;
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layers = useRef<{
    routes: L.LayerGroup;
    checkpoints: L.LayerGroup;
    stops: L.LayerGroup;
    endpoints: L.LayerGroup;
    truck: L.Marker | null;
    heat: HeatLayer | null;
    cpMarkers: Map<string, L.CircleMarker>;
    renderer: L.Canvas;
  } | null>(null);
  const callbacks = useRef({ onSelectRoute, onCheckpointClick, onHover });
  callbacks.current = { onSelectRoute, onCheckpointClick, onHover };
  const heatState = useRef({ heatField, hour, on: heatOn });
  heatState.current = { heatField, hour, on: heatOn };

  // --- one-time map setup
  useEffect(() => {
    if (!el.current || map.current) return;
    const m = L.map(el.current, { zoomControl: false, preferCanvas: true, worldCopyJump: true }).setView(US_CENTER, 5);
    L.control.zoom({ position: "bottomright" }).addTo(m);
    L.control.scale({ position: "bottomleft", imperial: true, metric: false }).addTo(m);
    // Esri light-gray canvas (no API key; OSM's and CARTO's free tiles refuse hosted apps).
    // A neutral base keeps the risk colours readable; labels come from a separate layer.
    const esri = "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas";
    const attribution =
      'Tiles &copy; <a href="https://www.esri.com/">Esri</a> — Esri, HERE, Garmin, &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors · Weather <a href="https://open-meteo.com/">Open-Meteo</a>';
    L.tileLayer(`${esri}/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}`, { attribution, maxZoom: 16 }).addTo(m);
    L.tileLayer(`${esri}/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}`, { maxZoom: 16 }).addTo(m);
    m.createPane("heat").style.zIndex = "350";
    m.getPane("heat")!.style.pointerEvents = "none";
    const renderer = L.canvas({ padding: 0.3, tolerance: 4 });
    layers.current = {
      routes: L.layerGroup().addTo(m),
      checkpoints: L.layerGroup().addTo(m),
      stops: L.layerGroup().addTo(m),
      endpoints: L.layerGroup().addTo(m),
      truck: null,
      heat: null,
      cpMarkers: new Map(),
      renderer,
    };
    m.on("mousemove", (e: L.LeafletMouseEvent) => {
      const s = heatState.current;
      const heat = layers.current?.heat;
      callbacks.current.onHover(heat && s.on ? heat.valueAt(s.heatField, s.hour, e.latlng.lat, e.latlng.lng) : null);
    });
    m.on("mouseout", () => callbacks.current.onHover(null));
    map.current = m;
    return () => {
      m.remove();
      map.current = null;
      layers.current = null;
    };
  }, []);

  const cumByRoute = useMemo(() => {
    const out: Record<string, number[]> = {};
    plan?.routes.forEach((r) => (out[r.id] = cumulativeMiles(r.geometry, r.distance_mi)));
    return out;
  }, [plan]);

  // --- fit to a new plan
  useEffect(() => {
    if (!map.current || !plan) return;
    const b = L.latLngBounds(plan.routes.flatMap((r) => r.geometry));
    map.current.fitBounds(b, { paddingTopLeft: [40, 40], paddingBottomRight: [40, 120], maxZoom: 11 });
  }, [plan]);

  // --- origin/destination pins (visible before planning too)
  useEffect(() => {
    const ly = layers.current;
    if (!ly) return;
    ly.endpoints.clearLayers();
    const pin = (p: Place, cls: string, letter: string) =>
      L.marker([p.lat, p.lon], {
        icon: L.divIcon({ className: "", html: `<div class="pin ${cls}">${letter}</div>`, iconSize: [26, 26], iconAnchor: [13, 13] }),
        keyboard: false,
        zIndexOffset: 1000,
      }).bindTooltip(p.label, { direction: "top", offset: [0, -12] });
    if (origin) ly.endpoints.addLayer(pin(origin, "pin-origin", "O"));
    if (destination) ly.endpoints.addLayer(pin(destination, "pin-dest", "D"));
    if (!plan && map.current) {
      if (origin && destination) map.current.fitBounds(L.latLngBounds([[origin.lat, origin.lon], [destination.lat, destination.lon]]), { padding: [80, 80] });
      else if (origin || destination) {
        const p = (origin ?? destination)!;
        map.current.setView([p.lat, p.lon], 8);
      }
    }
  }, [origin, destination, plan]);

  // --- routes, risk-coloured selected route, checkpoints, stops
  useEffect(() => {
    const ly = layers.current;
    if (!ly) return;
    ly.routes.clearLayers();
    ly.checkpoints.clearLayers();
    ly.stops.clearLayers();
    ly.cpMarkers.clear();
    if (!plan || !analysis) return;

    // Unselected routes first (underneath), selected last.
    const ordered = [...plan.routes].sort((a, b) => (a.id === selectedId ? 1 : 0) - (b.id === selectedId ? 1 : 0));
    for (const r of ordered) {
      const selected = r.id === selectedId;
      const ra = analysis.routes[r.id];
      const summary = ra.summary;
      const cum = cumByRoute[r.id];
      if (!selected) {
        const line = L.polyline(r.geometry, { color: "#5b6576", weight: 5, opacity: 0.55, renderer: ly.renderer });
        line.on("click", () => callbacks.current.onSelectRoute(r.id));
        line.bindTooltip(`Route ${r.id} — click to inspect`, { sticky: true });
        ly.routes.addLayer(line);
      } else {
        ly.routes.addLayer(L.polyline(r.geometry, { color: "#1b2333", weight: 10, opacity: 0.9, renderer: ly.renderer, interactive: false }));
        // Each checkpoint colours the stretch of road it represents.
        for (const cp of ra.checkpoints) {
          const from = Math.max(0, cp.mile - cp.weight_mi / 2);
          const to = Math.min(r.distance_mi, cp.mile + cp.weight_mi / 2);
          if (to - from < 0.05) continue;
          ly.routes.addLayer(
            L.polyline(sliceByMiles(r.geometry, cum, from, to), {
              color: levelColor(cp.level), weight: 6, opacity: 1, renderer: ly.renderer, interactive: false, lineCap: "butt",
            }),
          );
        }
      }
      // Route summary label at the middle of the route.
      const mid = pointAt(r.geometry, cum, r.distance_mi * (0.42 + 0.08 * "ABC".indexOf(r.id)));
      const star = r.id === recommendedId ? '<span class="lbl-star">★</span>' : "";
      const label = L.marker(mid, {
        icon: L.divIcon({
          className: "",
          html: `<div class="route-label ${selected ? "is-selected" : ""}">
              <b>${star}${r.id}</b><span>${fmtMiles(r.distance_mi)} · ${fmtDuration(r.duration_s)}</span>
              <i style="background:${levelColor(summary.max_level)}" title="Worst risk"></i></div>`,
          iconSize: null as unknown as L.PointExpression, // size from CSS
          iconAnchor: [0, 0],
        }),
        zIndexOffset: selected ? 900 : 800,
      });
      label.on("click", () => callbacks.current.onSelectRoute(r.id));
      ly.routes.addLayer(label);

      ra.checkpoints.forEach((cp, i) => {
        const m = L.circleMarker([cp.lat, cp.lon], {
          renderer: ly.renderer,
          radius: selected ? 5.5 : 3.5,
          color: selected ? "#fff" : levelColor(cp.level),
          weight: selected ? 2 : 1,
          fillColor: levelColor(cp.level),
          fillOpacity: selected ? 1 : 0.7,
          opacity: selected ? 1 : 0.7,
        });
        m.bindTooltip(checkpointTooltip(r.id, cp), { direction: "top", offset: [0, -6], className: "cp-tooltip" });
        m.on("click", () => {
          if (!selected) callbacks.current.onSelectRoute(r.id);
          callbacks.current.onCheckpointClick(r.id, i);
        });
        ly.checkpoints.addLayer(m);
        ly.cpMarkers.set(`${r.id}:${i}`, m);
      });

      if (selected) {
        for (const s of r.stops) {
          const text = s.kind === "rest" ? "10h rest" : "30m break";
          ly.stops.addLayer(
            L.marker([s.lat, s.lon], {
              icon: L.divIcon({ className: "", html: `<div class="stop-badge stop-${s.kind}">${s.kind === "rest" ? "🛏" : "☕"}</div>`, iconSize: [22, 22], iconAnchor: [11, 11] }),
              zIndexOffset: 950,
            }).bindTooltip(`<b>HOS ${text}</b><br/>Mile ${Math.round(s.mile)} · starts ${fmtDayTime(s.eta)}`, { direction: "top", offset: [0, -10] }),
          );
        }
      }
    }
  }, [plan, analysis, selectedId, recommendedId, cumByRoute]);

  // --- focus a checkpoint (from the table)
  useEffect(() => {
    const ly = layers.current;
    if (!ly || !focusCheckpoint || !map.current) return;
    const m = ly.cpMarkers.get(`${focusCheckpoint.routeId}:${focusCheckpoint.index}`);
    if (!m) return;
    const ll = m.getLatLng();
    if (!map.current.getBounds().pad(-0.15).contains(ll)) map.current.panTo(ll, { animate: true });
    m.openTooltip();
  }, [focusCheckpoint, analysis]);

  // --- heatmap layer lifecycle
  useEffect(() => {
    const ly = layers.current;
    const m = map.current;
    if (!ly || !m) return;
    if (ly.heat) {
      m.removeLayer(ly.heat.overlay);
      ly.heat = null;
    }
    if (!heatmap) return;
    const heat = new HeatLayer(heatmap);
    heat.overlay.options.pane = "heat";
    ly.heat = heat;
    heat.paint(heatState.current.heatField, heatState.current.hour);
    if (heatState.current.on) heat.overlay.addTo(m);
  }, [heatmap]);

  useEffect(() => {
    const ly = layers.current;
    const m = map.current;
    if (!ly?.heat || !m) return;
    if (heatOn && !m.hasLayer(ly.heat.overlay)) ly.heat.overlay.addTo(m);
    if (!heatOn && m.hasLayer(ly.heat.overlay)) m.removeLayer(ly.heat.overlay);
  }, [heatOn, heatmap]);

  useEffect(() => {
    // Repaint is a few hundred pixel writes; schedule on the next frame so slider
    // drags never block input handling.
    const id = requestAnimationFrame(() => layers.current?.heat?.paint(heatField, hour));
    return () => cancelAnimationFrame(id);
  }, [heatField, hour, heatmap]);

  // --- truck position at slider time on the selected route
  useEffect(() => {
    const ly = layers.current;
    const m = map.current;
    if (!ly || !m) return;
    const route = plan?.routes.find((r) => r.id === selectedId);
    if (!plan || !route || !heatmap) {
      if (ly.truck) {
        m.removeLayer(ly.truck);
        ly.truck = null;
      }
      onTruckState(null);
      return;
    }
    const clock = hour * 3600 + (new Date(heatmap.start).getTime() - new Date(plan.departure).getTime()) / 1000;
    const { drive, state } = driveAtClock(clock, route.drive_s, plan.hos);
    const pos = positionAtDrive(route.geometry, route.drive_at_vertex, drive);
    const cum = cumByRoute[route.id];
    // mile at this position (vertex-level precision is enough for the readout)
    let idx = route.drive_at_vertex.findIndex((d) => d >= drive);
    if (idx < 0) idx = cum.length - 1;
    const icon = () =>
      L.divIcon({ className: "", html: `<div class="truck truck-${state}">🚚</div>`, iconSize: [30, 30], iconAnchor: [15, 15] });
    if (!ly.truck) {
      ly.truck = L.marker(pos, { icon: icon(), zIndexOffset: 2000, interactive: false }).addTo(m);
    } else {
      ly.truck.setLatLng(pos);
      // Only rebuild the icon DOM when the state changes (not on every frame).
      if ((ly.truck as L.Marker & { _state?: string })._state !== state) ly.truck.setIcon(icon());
    }
    (ly.truck as L.Marker & { _state?: string })._state = state;
    onTruckState({ state, mile: cum[idx] ?? 0 });
  }, [hour, selectedId, plan, heatmap, cumByRoute, onTruckState]);

  return <div ref={el} className="map" role="region" aria-label="Route map" />;
}

export const MapView = memo(MapViewImpl);
