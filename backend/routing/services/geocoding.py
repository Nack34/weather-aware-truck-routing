"""Place search for the origin/destination autocomplete (Photon, Nominatim fallback)."""

from __future__ import annotations

from django.core.cache import cache

from .http import ProviderError, cfg, get_json


def _photon_label(props: dict) -> str:
    name = props.get("name") or props.get("street") or ""
    parts = [name]
    for key in ("city", "county", "state", "country"):
        val = props.get(key)
        if val and val not in parts:
            parts.append(val)
    return ", ".join(p for p in parts if p)


def _photon(query: str, limit: int) -> list[dict]:
    data = get_json(
        "Photon",
        cfg("PHOTON_URL"),
        params={"q": query, "limit": limit, "lang": "en"},
    )
    results = []
    for feat in data.get("features", []):
        lon, lat = feat["geometry"]["coordinates"][:2]
        props = feat.get("properties", {})
        results.append(
            {
                "label": _photon_label(props),
                "lat": float(lat),
                "lon": float(lon),
                "kind": props.get("osm_value") or props.get("type"),
            }
        )
    return results


def _nominatim(query: str, limit: int) -> list[dict]:
    data = get_json(
        "Nominatim",
        cfg("NOMINATIM_URL"),
        params={"q": query, "format": "jsonv2", "limit": limit},
    )
    return [
        {"label": r.get("display_name", ""), "lat": float(r["lat"]), "lon": float(r["lon"]), "kind": r.get("type")}
        for r in data
    ]


def search_places(query: str, limit: int = 6) -> list[dict]:
    query = query.strip()
    key = f"geo:{query.lower()}:{limit}"
    hit = cache.get(key)
    if hit is not None:
        return hit
    try:
        results = _photon(query, limit)
    except ProviderError:
        results = _nominatim(query, limit)
    # De-duplicate identical labels (Photon often returns a city and its boundary).
    seen, unique = set(), []
    for r in results:
        if r["label"] and r["label"] not in seen:
            seen.add(r["label"])
            unique.append(r)
    cache.set(key, unique, 24 * 3600)
    return unique
