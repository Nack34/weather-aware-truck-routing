# Loom walkthrough script (≈ 8 minutes)

Tip: record with the live app. If the free APIs are slow or rate-limited, run the backend with `DEMO_MODE=1`, which makes the storm scenario reproducible.

## 1. The problem and the result (0:00 – 1:00)
- "A driver enters origin, destination, departure and load. The app compares three routes on weather risk and time, and recommends one."
- Plan **Dallas → Denver, 40,000 lb, departing now**. Point out how fast it is: routes and the recommendation appear first, then the heatmap loads.

## 2. Recommendation and route cards (1:00 – 2:30)
- Read the recommendation banner and its reasons: each line names the criterion that decided against that route.
- Route cards: distance, total time including HOS stops, arrival, average risk, the stacked bar of miles per level, and the hazard stretches with when the truck reaches them.
- Explain the ordering: No Travel → Severe → High miles → average risk → time, with small tolerances so rounding can't decide.

## 3. Checkpoints and ETAs (2:30 – 4:00)
- Switch **10 / 25 / 50 mi**. It's instant because all three are computed in one request.
- Hover a checkpoint on the map: ETA, wind (with gust), rain, snow, level, and the load rule if one fired.
- Click table rows to focus them on the map. Show the HOS break/rest badges on the route, and that ETAs after a 10 h rest jump accordingly, so the forecast hour used is realistic.

## 4. Load rules (4:00 – 5:00)
- Re-plan with **20k vs 45k lb**. In demo mode, Route A's Severe miles become No Travel because the wind there is 45–54 mph and the load is over 30,000 lb.

## 5. Heatmap (5:00 – 6:30)
- Play the 0–48 h slider, then switch Risk / Wind / Rain / Snow. Colours use the risk thresholds as stops.
- The truck marker follows the selected route with the same HOS schedule. Show the storm crossing the corridor exactly when Route A would be there.
- Performance: one canvas pixel per grid cell on a Mercator-regular grid, GPU-smoothed, a few hundred pixel writes per frame, so it holds 60 fps.

## 6. Code tour (6:30 – 8:00)
- `risk.py`: thresholds, boundary interpretation, load rules (show the parametrised tests).
- `routing.py`: OSRM/ORS, truck speed cap, via-point alternatives and overlap de-duplication.
- `analysis.py`: checkpoint weights, summaries, recommendation. `weather.py`: batched Open-Meteo calls and caching.
- `heatOverlay.ts`: the canvas ImageOverlay.
- Close with the trade-offs: free-API limits, OSRM vs the HGV profile, simplified HOS.
