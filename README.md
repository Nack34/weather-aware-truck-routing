# Weather-Aware Truck Routing

A React + Django web app that helps a truck driver pick the **safest route** between two places, given a departure time and a load weight. It generates three route options, forecasts the weather at the moment the truck will actually reach each checkpoint, rates every checkpoint with the assessment's risk and load rules, and recommends the best route.

**Live app:** https://weather-aware-truck-routing-bn6y.onrender.com (free tier: the first visit after ~15 min idle takes ~50 s to wake up) · **Walkthrough:** _add your Loom link here_

---

## Features

| Requirement | How it's met |
| --- | --- |
| Origin, destination, departure, load | Autocomplete place search (Photon/OSM), local date-time picker, load in lb with presets |
| 3 route options from a routing API | OSRM (default) or OpenRouteService truck profile; missing alternatives are filled with "via" detours so there are always three distinct options when the road network allows |
| Weather every 10 / 25 / 50 miles at the truck's ETA | Checkpoints at mile 0, N, 2N, …, destination. ETA = departure + driving time to that mile (+ Hours-of-Service stops). Forecast for that exact hour from Open-Meteo |
| Risk rules + load rules | `backend/routing/services/risk.py`, covered by boundary tests |
| Recommendation | Fewest No-Travel → Severe → High miles, then lowest average risk, then shortest travel time, with a plain-English reason for each comparison |
| Map: routes, checkpoints, risk levels, ETAs, summaries | Selected route is coloured by risk segment-by-segment; every checkpoint has a tooltip (ETA, wind/gust, rain, snow, level, triggered load rule); route labels show distance/time/worst risk |
| Heatmap with 0–48 h slider | Corridor grid of forecasts for every hour after departure; Risk / Wind / Rain / Snow layers; scrubbing and playback run at 60 fps; a truck marker shows where the selected route's truck is at that hour |

Extras that improve correctness rather than add scope: HOS-aware ETAs (toggleable), a "leave N hours later" suggestion when every route hits Severe/No-Travel weather, and an offline demo mode.

## Architecture

```
frontend/ (Vite + React + TypeScript + Leaflet)
   │  POST /api/plan      → routes, checkpoints for 10/25/50 mi, summaries, recommendation
   │  POST /api/heatmap   → corridor grid × 49 hourly frames (fetched after the plan, so results show first)
   │  GET  /api/geocode   → place autocomplete
backend/ (Django + DRF, stateless, in-memory cache)
   routing/services/
     routing.py    OSRM / ORS adapters, truck speed cap, via-point alternatives, de-duplication
     timeline.py   driving time → wall-clock time with HOS breaks
     weather.py    Open-Meteo batch fetch (many points per request), caching, ETA sampling
     risk.py       threshold + load rules
     analysis.py   checkpoint sampling, per-route summaries, recommendation
     heatmap.py    Mercator-regular corridor grid
     planner.py    orchestration
```

In production Django also serves the built React app (WhiteNoise), so the whole product is **one container / one web service**.

## Logic in detail

### Routes
* **Provider.** Without configuration the public OSRM server is used. OSRM is a car router, so every segment's speed is capped at `TRUCK_SPEED_CAP_MPH` (65 mph) to approximate truck travel times. With `ORS_API_KEY` set, OpenRouteService's `driving-hgv` profile is used instead, with the gross weight (load + 15 t tractor-trailer) as a restriction.
* **Always three options.** Routers often return fewer than three alternatives (OSRM typically gives one or two on long trips). The fastest route is then pushed sideways through waypoints offset perpendicular to the trip (15–30 % of the trip length, both sides, at 35/50/65 % of the way). A candidate is kept only if ≤ 75 % of it overlaps an existing option (sampled every 1 km, 350 m tolerance) and it's at most 60 % slower than the fastest.

### Checkpoints and ETAs
* Checkpoints sit at mile 0, N, 2N, … plus the destination, for N = 10, 25 and 50. All three are computed in one request, so switching the interval in the UI is instant.
* Each checkpoint **represents the road halfway to its neighbours**, so "miles at a risk level" always adds up to the route length.
* ETA = departure + driving time to that mile (interpolated from the router's per-segment durations) + **Hours-of-Service** stops: a 30-min break after 8 h of driving and a 10-h rest after 11 h. On a 14-hour trip that's 10.5 hours, which changes which forecast hour applies to the second half of the trip. HOS can be switched off.
* Weather at the ETA: wind is linearly interpolated between hourly values; rain (`rain + showers`) and snowfall are hourly totals, i.e. in/hr rates, and the hour containing the ETA is used.

### Risk rules
| Condition | Low | Moderate | High | Severe | No Travel |
| --- | --- | --- | --- | --- | --- |
| Wind (mph) | < 25 | 25–34 | 35–44 | 45–54 | ≥ 55 |
| Rain (in/hr) | < 0.10 | 0.10–0.25 | 0.25–0.50 | 0.50–1.00 | > 1.00 |
| Snow (in/hr) | < 0.5 | 0.5–1.0 | 1.0–2.0 | 2.0–3.0 | > 3.0 |

Load rules: ≥ 55 mph → No Travel for any load · 45–54 mph and > 30,000 lb → No Travel · 35–44 mph and > 40,000 lb → Severe.

The table's ranges share endpoints, so one interpretation is fixed and tested: a shared endpoint belongs to the **higher** band (0.25 in/hr rain is High, 35 mph is High), except the No Travel column for rain/snow, which the table writes as a strict "> 1.00" / "> 3.0". So exactly 1.00 in/hr rain is still Severe. Wind uses sustained 10 m wind speed; gusts are shown for context. A checkpoint's level is the worst of its three factors.

### Recommendation
Routes are ranked lexicographically, as the brief specifies:

1. fewest **No Travel** miles (treated as the worst kind of severe exposure),
2. fewest **Severe** miles,
3. fewest **High** miles,
4. lowest **average risk** (mileage-weighted, Low = 0 … No Travel = 4),
5. shortest **travel time** (including HOS stops).

Small tolerances (1 mile; 0.05 average risk; 1 minute) stop checkpoint-weighting noise from deciding the outcome. The UI states the deciding criterion against every other route (e.g. *"vs Route A: fewer No Travel miles (0 mi vs 75 mi)"*). If even the best route has Severe/No-Travel miles, the app tests departures 1–24 h later and suggests the earliest one that clears them.

### Heatmap
* The grid is regular in **longitude × Web-Mercator y**, covering a corridor around all routes (6 % of the route length, 25–60 mi). The cell size is chosen so the corridor holds about 220 forecast points.
* The browser paints it on a canvas with **one pixel per cell**, stretched over the map bounds. Because the grid is Mercator-regular this is geometrically exact, and the GPU's bilinear scaling smooths it. Each slider frame blends the two nearest hours and rewrites a few hundred pixels, so scrubbing and playback stay at 60 fps; pan and zoom use Leaflet's own transforms.
* Every layer uses the same colour ramp with the **risk thresholds as colour stops**, so orange on the wind layer means "the wind alone is High".
* **Trips longer than 48 h.** The slider always spans 48 hours, as the brief asks. When a trip lasts longer (for example New York → Los Angeles, about 3–4 days with Hours-of-Service stops), the panel adds window buttons (0–48 h, 48–96 h, …). Each window is loaded on demand (`offset_hours` on `/api/heatmap`) and cached, and the truck marker keeps following the same schedule. Checkpoint risk and the recommendation always cover the whole trip.

## Running locally

Requirements: Python 3.11+, Node 20+.

```bash
# API (http://127.0.0.1:8000)
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python manage.py runserver

# Web app (http://localhost:5173, proxies /api to :8000)
cd frontend
npm install
npm run dev
```

**Offline demo:** start the API with `DEMO_MODE=1` (PowerShell: `$env:DEMO_MODE=1`). It uses recorded Dallas→Denver OSRM routes and a synthetic storm that crosses the fastest route near Amarillo. That shows every risk level, the load rules (try 20k vs 45k lb) and the recommendation flipping, without any network access.

**Single-container production build:**
```bash
docker build -t truck-routing .
docker run -p 8000:8000 truck-routing      # → http://localhost:8000
```

## Tests

```bash
cd backend && pytest -q        # 81 tests: risk boundaries, load rules, HOS, sampling, recommendation, API end-to-end
cd frontend && npm test        # client HOS/position logic (mirrors the backend)
```
The API tests run the whole pipeline on the recorded real routes with the synthetic storm. CI runs both suites on every push (`.github/workflows/ci.yml`).

## Deployment

The repo includes a `render.yaml` blueprint: on [Render](https://render.com) choose **New → Blueprint** and select the repo. It builds the `Dockerfile` and checks `/api/health`. Any Docker host (Fly.io, Railway, Cloud Run…) works the same way; the container listens on `$PORT`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | dev key | set in production |
| `DJANGO_DEBUG` | `1` (`0` in Docker) | |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,0.0.0.0,.onrender.com` | add your domain |
| `ORS_API_KEY` | — | truck (HGV) routing with weight restrictions |
| `OPEN_METEO_API_KEY` | — | commercial Open-Meteo (no rate limits) |
| `TRUCK_SPEED_CAP_MPH` | `65` | cap on OSRM segment speeds |
| `DEMO_MODE` | `0` | offline demo providers |

## Assumptions and limitations

* **Free APIs.** The public OSRM server and Open-Meteo's free tier are rate-limited (Open-Meteo counts each location: about 600 per minute, 10,000 per day). A long trip uses roughly 250–500 points (10-mile checkpoints for three routes plus the heatmap). Responses are cached for 30 minutes per snapped location (0.05°), so repeat plans are cheap. For production use, set `OPEN_METEO_API_KEY`, and `ORS_API_KEY` or a self-hosted OSRM (`OSRM_URLS`, tried in order; defaults to the public OSRM demo server with `routing.openstreetmap.de` as fallback). Provider calls use short timeouts (5 s connect, 15 s read) and never wait on `Retry-After`, so a rate-limited provider produces a clear error instead of a hung request.
* **Browser weather fallback.** Cloud hosts share outbound IPs between many apps, so Open-Meteo's free per-IP quota is often already used up on the server (Render returns `429` from the first request). When that happens the API answers `202` with the exact forecast request it needs; the browser fetches it from Open-Meteo with its own quota and re-sends the plan with the data, and the backend runs the same risk analysis on it (`test_client_weather.py` checks the results are identical).
* **No route.** When the router finds no road connection (e.g. Dallas → Honolulu), the API answers `422` with a plain message instead of an error dump, and doesn't ask the fallback server.
* **Long trips and the free weather quota.** A coast-to-coast trip with 10-mile sampling on three routes needs about 800 forecast points. If Open-Meteo answers `429` (per-minute or concurrency limit), the browser waits and retries automatically (up to about 70 s) and shows its progress. With `OPEN_METEO_API_KEY` set, all of this runs server-side without limits.
* OSRM is a car router. The speed cap approximates truck ETAs but doesn't model truck restrictions (bridge heights, hazmat). The ORS HGV profile does.
* HOS is simplified: the driver starts with fresh hours, and there's no 70-hour/8-day cycle.
* Forecasts reach about 15 days ahead, so departures beyond that are rejected with a clear message.
* Times are shown in the browser's time zone.
* Basemap: Esri's light-gray canvas tiles (no key). OpenStreetMap's and CARTO's free tile servers refuse hosted apps without a key.
