"""Optional live-traffic providers (off by default; no Google Maps).

Enable with environment variables:
    TRAFFIC_PROVIDER=tomtom   TOMTOM_API_KEY=...     (TomTom free tier)
    TRAFFIC_PROVIDER=here     HERE_API_KEY=...       (HERE free tier)

A provider returns a slowdown factor (free-flow speed / current speed) for a point on
a road. We sample a few points along the planned legs (not every road in the city:
free tiers have daily request limits), map each sample to the graph edges of that leg
segment, and feed the factors to the solver like any other road condition.
Check each provider's terms and limits before use.
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request


class TrafficProvider:
    name = "none"

    def slowdown(self, lat: float, lon: float) -> float | None:  # pragma: no cover - interface
        """free-flow speed / current speed at this point (1.0 = no traffic), or None."""
        return None


class TomTomProvider(TrafficProvider):
    name = "tomtom"
    URL = "https://api.tomtom.com/traffic/services/4/flowSegmentData/absolute/10/json"

    def __init__(self, key: str):
        self.key = key

    def slowdown(self, lat, lon):
        q = urllib.parse.urlencode({"point": f"{lat},{lon}", "unit": "KMPH", "key": self.key})
        with urllib.request.urlopen(f"{self.URL}?{q}", timeout=10) as r:
            d = json.loads(r.read())["flowSegmentData"]
        if d.get("roadClosure"):
            return 0.0
        cur, free = d.get("currentSpeed"), d.get("freeFlowSpeed")
        return (free / cur) if cur and free else None


class HereProvider(TrafficProvider):
    name = "here"
    URL = "https://data.traffic.hereapi.com/v7/flow"

    def __init__(self, key: str):
        self.key = key

    def slowdown(self, lat, lon):
        q = urllib.parse.urlencode({"in": f"circle:{lat},{lon};r=50", "locationReferencing": "none",
                                    "apiKey": self.key})
        with urllib.request.urlopen(f"{self.URL}?{q}", timeout=10) as r:
            res = json.loads(r.read()).get("results", [])
        if not res:
            return None
        flow = res[0]["currentFlow"]
        if flow.get("traversability") == "closed":
            return 0.0
        speed, free = flow.get("speed"), flow.get("freeFlow")
        return (free / speed) if speed and free else None


def get_provider() -> TrafficProvider | None:
    name = os.environ.get("TRAFFIC_PROVIDER", "").lower()
    if name == "tomtom" and os.environ.get("TOMTOM_API_KEY"):
        return TomTomProvider(os.environ["TOMTOM_API_KEY"])
    if name == "here" and os.environ.get("HERE_API_KEY"):
        return HereProvider(os.environ["HERE_API_KEY"])
    return None


_cache: dict[tuple, tuple[float, float]] = {}  # positions of the road's ends -> (factor, time)
TTL_S = 600
MAX_SAMPLES = int(os.environ.get("TRAFFIC_MAX_SAMPLES", "40"))


def traffic_factors(provider: TrafficProvider | None, legs_nodes: list[list[int]],
                    nodes: list[list[float]], every: int = 15) -> dict[tuple[int, int], float]:
    """Sample the provider every `every` graph nodes along each leg (capped at
    MAX_SAMPLES calls) and apply each answer to that stretch of road. Cached 10 min."""
    if provider is None:
        return {}
    out: dict[tuple[int, int], float] = {}
    calls = 0
    now = time.time()
    for path in legs_nodes:
        for start in range(0, max(1, len(path) - 1), every):
            chunk = list(zip(path[start:start + every + 1], path[start + 1:start + every + 1]))
            if not chunk:
                continue
            key = (*nodes[chunk[0][0]], *nodes[chunk[0][1]])
            if key in _cache and now - _cache[key][1] < TTL_S:
                f = _cache[key][0]
            else:
                if calls >= MAX_SAMPLES:
                    continue
                lat, lon = nodes[chunk[0][0]]
                try:
                    f = provider.slowdown(lat, lon)
                except Exception:  # noqa: BLE001 — traffic is best-effort
                    f = None
                calls += 1
                if f is None:
                    continue
                _cache[key] = (f, now)
            for e in chunk:
                out[e] = 0.0 if f == 0 else max(1.0, min(5.0, f))
    return out
