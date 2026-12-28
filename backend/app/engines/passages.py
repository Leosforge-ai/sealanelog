"""Allowed passage areas: canals, rivers, port channels and narrow straits where an estimated
route may cross the coarse GSHHG shoreline. Coordinates here are GeoJSON ``[lon, lat]``.

The list lives in ``passages.json`` (versioned, each area with its reason, evidence and source).
An area is a box and a corridor: the land test ignores a point only inside the box and within
``width_km`` of one of the area's lines, so only the part of an edge inside the box is exempt.
The lines are the sea-lane graph edges passing through the box (``"graph": true``), never a link
across the antimeridian, and the area's own ``lines``; ``"route": true`` adds those lines to the
graph as navigable edges (the graph lacks the Kiel Canal). Size ``limits`` close an area to
ships known to be longer, wider or deeper than it allows; an unknown dimension does not close it.

Audit of stored routes on a copy: ``uv run python -m app.engines.passages --database copy.duckdb``.
"""

import argparse
import json
from dataclasses import dataclass
from math import ceil, cos, hypot, radians
from pathlib import Path

from app.engines.once import once

FILE = Path(__file__).with_name("passages.json")
KM_PER_DEG = 111.2
DIMENSIONS = (("length_m", "length_m"), ("beam_m", "beam_m"), ("draught_m", "draught_m"))


@dataclass(frozen=True)
class Area:
    id: str
    name: str
    box: tuple[float, float, float, float]  # lon_min, lat_min, lon_max, lat_max
    width_km: float
    segments: tuple[tuple[tuple[float, float], tuple[float, float]], ...]
    route: tuple[tuple[tuple[float, float], ...], ...]
    limits: dict

    def contains(self, lon: float, lat: float) -> bool:
        x0, y0, x1, y1 = self.box
        if not (x0 <= lon <= x1 and y0 <= lat <= y1):
            return False
        kx = KM_PER_DEG * cos(radians(lat))
        for (ax, ay), (bx, by) in self.segments:
            dx, dy = (bx - ax) * kx, (by - ay) * KM_PER_DEG
            px, py = (lon - ax) * kx, (lat - ay) * KM_PER_DEG
            t = max(0.0, min(1.0, (px * dx + py * dy) / (dx * dx + dy * dy or 1.0)))
            if hypot(px - t * dx, py - t * dy) <= self.width_km:
                return True
        return False

    def contains_many(self, lon, lat):
        """``contains`` for numpy arrays of points."""
        import numpy as np

        x0, y0, x1, y1 = self.box
        found = np.zeros(len(lon), bool)
        if not len(lon) or lon.max() < x0 or lon.min() > x1 or lat.max() < y0 or lat.min() > y1:
            return found
        inside = (lon >= x0) & (lon <= x1) & (lat >= y0) & (lat <= y1)
        if not inside.any() or not self.segments:
            return found
        x, y = lon[inside], lat[inside]
        ax, ay, bx, by = _segment_arrays(self)
        # Only segments whose box, widened by the width, meets the points' box.
        pad_y = self.width_km / KM_PER_DEG
        pad_x = pad_y / max(0.01, np.cos(np.radians(max(abs(y.min()), abs(y.max())))))
        near = ((np.minimum(ax, bx) - pad_x <= x.max()) & (np.maximum(ax, bx) + pad_x >= x.min())
                & (np.minimum(ay, by) - pad_y <= y.max()) & (np.maximum(ay, by) + pad_y >= y.min()))
        if not near.any():
            return found
        ax, ay, bx, by = ax[near], ay[near], bx[near], by[near]
        kx = (KM_PER_DEG * np.cos(np.radians(y)))[:, None]
        dx, dy = (bx - ax)[None, :] * kx, ((by - ay) * KM_PER_DEG)[None, :]
        px, py = (x[:, None] - ax[None, :]) * kx, (y[:, None] - ay[None, :]) * KM_PER_DEG
        length2 = dx * dx + dy * dy
        t = np.clip((px * dx + py * dy) / np.where(length2 > 0, length2, 1.0), 0.0, 1.0)
        found[inside] = (np.hypot(px - t * dx, py - t * dy) <= self.width_km).any(axis=1)
        return found

    def too_small_for(self, ship) -> str | None:
        """The first limit a ship of known size exceeds, as ``length_m>235``, or None."""
        for key, field in DIMENSIONS:
            limit, value = self.limits.get(key), getattr(ship, field, None) if ship else None
            if limit and value and value > limit:
                return f"{key}>{limit:g}"
        return None


_SEGMENTS: dict = {}


def _segment_arrays(area: "Area"):
    """An area's corridor segments as numpy columns, kept per area (areas live for the process)."""
    import numpy as np

    key = area.id
    if key not in _SEGMENTS or _SEGMENTS[key][0] is not area:
        points = np.array(area.segments, dtype=float).reshape(-1, 4)
        _SEGMENTS[key] = (area, (points[:, 0], points[:, 1], points[:, 2], points[:, 3]))
    return _SEGMENTS[key][1]


def _through(edge, box, step_km=1.0):
    """Whether a straight graph edge passes through a box (sampled about every kilometre)."""
    (ax, ay), (bx, by) = edge
    x0, y0, x1, y1 = box
    if abs(ax - bx) > 180:
        # A link across the antimeridian is no straight line through the box.
        return False
    if max(ax, bx) < x0 or min(ax, bx) > x1 or max(ay, by) < y0 or min(ay, by) > y1:
        return False
    steps = max(1, ceil(hypot((bx - ax) * KM_PER_DEG, (by - ay) * KM_PER_DEG) / step_km))
    return any(x0 <= ax + (bx - ax) * i / steps <= x1 and y0 <= ay + (by - ay) * i / steps <= y1
               for i in range(steps + 1))  # fmt: skip


def document() -> dict:
    return json.loads(FILE.read_text())


@once
def areas() -> tuple[Area, ...]:
    import searoute

    edges = [(tuple(u), tuple(v)) for u, v in searoute.setup_M("networkx").edges()]
    result = []
    for raw in document()["areas"]:
        box = tuple(raw["box"])
        lines = [tuple(tuple(p) for p in line) for line in raw.get("lines", [])]
        segments = [(p, q) for line in lines for p, q in zip(line, line[1:], strict=False)
                    if abs(p[0] - q[0]) <= 180]  # fmt: skip
        if raw.get("graph"):
            segments += [edge for edge in edges if _through(edge, box)]
        route = tuple(lines) if raw.get("route") else ()
        result.append(Area(raw["id"], raw["name"], box, raw["width_km"], tuple(segments), route,
                           raw.get("limits", {})))  # fmt: skip
    return tuple(result)


def area_at(lon: float, lat: float) -> Area | None:
    return next((area for area in areas() if area.contains(lon, lat)), None)


def covers(x0: float, y0: float, x1: float, y1: float) -> bool:
    """Whether one allowed area holds the whole rectangle: inside its box and with all four
    corners within its width of one of its segments (a segment's corridor is convex, so the
    rectangle lies inside it). Land there needs no closer look."""
    import numpy as np

    xs, ys = np.array([x0, x1, x0, x1]), np.array([y0, y0, y1, y1])
    for area in areas():
        bx0, by0, bx1, by1 = area.box
        if not (bx0 <= x0 and x1 <= bx1 and by0 <= y0 and y1 <= by1) or not area.segments:
            continue
        ax, ay, bx, by = _segment_arrays(area)
        kx = (KM_PER_DEG * np.cos(np.radians(ys)))[:, None]
        dx, dy = (bx - ax)[None, :] * kx, ((by - ay) * KM_PER_DEG)[None, :]
        px, py = (xs[:, None] - ax[None, :]) * kx, (ys[:, None] - ay[None, :]) * KM_PER_DEG
        length2 = dx * dx + dy * dy
        t = np.clip((px * dx + py * dy) / np.where(length2 > 0, length2, 1.0), 0.0, 1.0)
        inside = np.hypot(px - t * dx, py - t * dy) <= area.width_km * 0.999
        if inside.all(axis=0).any():
            return True
    return False


def areas_at(lon, lat) -> list[Area | None]:
    """``area_at`` for numpy arrays of points."""
    import numpy as np

    result: list[Area | None] = [None] * len(lon)
    left = np.ones(len(lon), bool)
    for area in areas():
        hit = area.contains_many(lon, lat) & left
        for i in np.flatnonzero(hit):
            result[i] = area
        left &= ~hit
    return result


def version() -> int:
    return document()["version"]


def audit(db, distance) -> dict:
    """Stored repaired routes with land, or within the 0.5 km margin, outside the allowed areas,
    checked as the repair checks them: the whole margin along every edge and round every vertex,
    narrowing only on a join from one of the ship's fixes (towards the fix) and, for a fix
    snapped to a port, beyond 5 km from it. Links across the antimeridian are counted apart."""
    from app.engines.sea_gap import PORT_KM, land_check

    rows = db.execute("""SELECT r.voyage_id, r.segments, e.method_version FROM voyage_repairs r
                         LEFT JOIN voyage_emissions e USING (voyage_id)
                         WHERE r.repaired""").fetchall()  # fmt: skip
    found, seam, used, by_version = [], [], {}, {}
    for key, segments, method in rows:
        for gap in json.loads(segments):
            if "path" not in gap:
                continue
            path, last = gap["path"], len(gap["path"]) - 2
            for i, (p, q) in enumerate(zip(path, path[1:], strict=False)):
                if abs(p[0] - q[0]) > 180:
                    seam.append({"voyage_id": key, "start": gap["start"], "edge": [p, q]})
                    break
                taper = "none"
                if i in (0, last):
                    # From the fix towards the graph; from 5 km out for a fix in a port.
                    taper = "start"
                    if i == last and i != 0:
                        p, q = q, p
                    km = distance(p[1], p[0], q[1], q[0]) * 1.852
                    if ("start" if i == 0 else "end") in gap.get("snaps", {}):
                        if km <= PORT_KM:
                            continue
                        t = PORT_KM / km
                        p = [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t]
                blocked, through = land_check(p, q, distance(p[1], p[0], q[1], q[0]) * 1.852,
                                              taper=taper)  # fmt: skip
                for area in through:
                    used.setdefault(area, set()).add((key, gap["start"]))
                if blocked:
                    found.append({"voyage_id": key, "start": gap["start"], "edge": [p, q],
                                  "method_version": method})  # fmt: skip
                    by_version[method] = by_version.get(method, 0) + 1
                    break
    return {"routes_with_land_outside_areas": len(found), "by_method_version": by_version,
            "routes_with_antimeridian_links": len(seam), "examples": found[:20],
            "routes_through_area": {k: len(v) for k, v in sorted(used.items())}}


def main() -> None:
    import duckdb

    from app.engines.voyages import _haversine_nm

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--database", type=Path, required=True, help="a copy, opened read-only")
    args = parser.parse_args()
    with duckdb.connect(str(args.database), read_only=True) as db:
        print(json.dumps(audit(db, _haversine_nm), indent=2))


if __name__ == "__main__":
    main()
