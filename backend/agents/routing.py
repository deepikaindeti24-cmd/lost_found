"""Route Optimization Agent: hazard-aware shortest safe path over the road network."""

from __future__ import annotations

import heapq
from dataclasses import dataclass
from sqlalchemy.orm import Session

from backend.models import RoadSegment, Zone


@dataclass
class RouteResult:
    reachable: bool
    nodes: list[str]
    coords: list[list[float]]
    distance_km: float
    eta_minutes: float
    avoided_hazards: list[str]
    reason: str = ""


def find_safe_route(
    db: Session,
    start_node: str,
    end_node: str,
    vehicle_speed_kmh: float = 45.0,
    rainfall_mm_hr: float = 20.0,
) -> RouteResult:
    """Compute optimal road path avoiding all flooded or blocked road segments."""
    segments = db.query(RoadSegment).all()
    zones = {z.node_id: z for z in db.query(Zone).all()}

    adjacency: dict[str, list[tuple[str, float, str]]] = {}
    avoided_hazards: list[str] = []

    for seg in segments:
        if seg.status in ("flooded", "blocked"):
            avoided_hazards.append(f"{seg.name} ({seg.id}: {seg.status})")
            continue
        adjacency.setdefault(seg.from_node, []).append((seg.to_node, seg.distance_km, seg.id))
        adjacency.setdefault(seg.to_node, []).append((seg.from_node, seg.distance_km, seg.id))

    if start_node == end_node:
        node = zones.get(start_node)
        coords = [[node.lat, node.lon]] if node else []
        return RouteResult(True, [start_node], coords, 0.0, 0.0, avoided_hazards, "Already at destination.")

    dist: dict[str, float] = {start_node: 0.0}
    prev: dict[str, str] = {}
    pq: list[tuple[float, str]] = [(0.0, start_node)]

    while pq:
        curr_d, u = heapq.heappop(pq)
        if u == end_node:
            break
        if curr_d > dist.get(u, float("inf")):
            continue
        for v, weight, _seg_id in adjacency.get(u, []):
            nd = curr_d + weight
            if nd < dist.get(v, float("inf")):
                dist[v] = nd
                prev[v] = u
                heapq.heappush(pq, (nd, v))

    if end_node not in dist:
        return RouteResult(
            reachable=False,
            nodes=[],
            coords=[],
            distance_km=0.0,
            eta_minutes=0.0,
            avoided_hazards=avoided_hazards,
            reason="All road corridors to destination are flooded or blocked. Air/boat lift escalation required.",
        )

    path: list[str] = []
    cur: str | None = end_node
    while cur is not None:
        path.append(cur)
        cur = prev.get(cur)
    path.reverse()

    coords = [[zones[n].lat, zones[n].lon] for n in path if n in zones]
    total_km = round(dist[end_node], 2)

    # Weather drag reduces effective speed up to 35% during extreme rain
    weather_factor = max(0.65, 1.0 - (rainfall_mm_hr / 220.0))
    effective_speed = max(18.0, vehicle_speed_kmh * weather_factor)
    eta_min = round((total_km / effective_speed) * 60.0 + 1.5, 1)

    return RouteResult(
        reachable=True,
        nodes=path,
        coords=coords,
        distance_km=total_km,
        eta_minutes=eta_min,
        avoided_hazards=avoided_hazards,
        reason=f"Safe path via {len(path) - 1} open road segments, avoiding {len(avoided_hazards)} hazardous corridors.",
    )
