"""Estimate missing sections of finished legs only. Coordinates here are GeoJSON."""

import ctypes
import gc
import logging
import time
from datetime import UTC
from functools import lru_cache, wraps
from itertools import pairwise
from math import ceil, copysign, cos, hypot, isfinite, radians
from threading import RLock

import networkx
import numpy as np
import searoute
from networkx import NetworkXException
from roaring_landmask import LandmaskProvider, RoaringLandmask

from app.db.connection import read_rows
from app.engines import passages
from app.engines.once import once
from app.engines.port_calls import PortIndex
from app.geo import Point
from app.schemas import Port

SNAP_MAX_KM = 30
# How far along the graph path a fix may join it directly (km).
PULL_KM = 300
# Around a fix snapped to a port, land within this distance is the port itself (km).
PORT_KM = 5
# Sea margin kept by a join from a fix to the graph (km).
MARGIN_KM = 0.5
# An estimate keeps at least this far from the real track next to it (km).
OVERLAP_KM = 0.3
# Shortest-path runs per gap, each without the graph edges the runs before found over land.
MAX_ROUTES = 60
# searoute's default: the Northwest Passage stays closed.
CLOSED = frozenset({"northwest"})
# Offsets tried, nearest first, for a waypoint beside a graph edge over land (km).
DETOUR_KM = (1, 2, 3, 5, 8, 12, 20, 30)
_graph_lock = RLock()
# The land checks of graph edges and detours are pure, so a bounded cache changes speed only.
# A repair run on the 28 December copy kept under 3,000 of each (measurements in the pull request).
EDGE_CACHE = 20_000
DETOUR_CACHE = 5_000
logger = logging.getLogger(__name__)
# Held by a repair while it runs: memory is never released under it.
_busy = RLock()
_last_use = [time.monotonic()]
_raster_use = [time.monotonic()]


def preload() -> None:
    """Load the land mask, the coastline, the passage areas and the sea-lane graph now (about
    1.5 GB, ten seconds), so that no repair inside the writer pays for the first load."""
    from app.engines import coastline

    land()
    coastline.load()
    passages.areas()
    graph()
    _last_use[0] = time.monotonic()
    trim()  # the coastline build peaks 0.35 GB above what it keeps


def trim() -> None:
    """Hand freed heap pages back to the system (glibc; elsewhere nothing happens)."""
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass


def release_idle(minutes: float) -> list[str]:
    """Free what route repair holds when no repair has run for ``minutes``: the land mask, the
    coastline, the passage areas and the sea-lane graph (about 1.5 GB), and apart from them the
    raster copy of the mask (0.3 GB) which only the rare scan beside an allowed passage area
    needs. They load again on the next repair. A repair under way blocks it. Returns what went."""
    if minutes <= 0 or not _busy.acquire(blocking=False):
        return []
    try:
        from app.engines import coastline

        now, idle, freed = time.monotonic(), minutes * 60, []
        if _RASTER[0] is not None and now - _raster_use[0] >= idle:
            _RASTER[:] = [None, None, None]
            freed.append("raster")
        if now - _last_use[0] >= idle:
            for name, part in (("land", land.release), ("coastline", coastline.release),
                               ("passages", passages.areas.release), ("graph", graph.release)):
                if part():
                    freed.append(name)
        if freed:
            trim()
            logger.info("Route repair idle for %s min: released %s", minutes, ", ".join(freed))
        return freed
    finally:
        _busy.release()


@once
def land():
    return RoaringLandmask.new_with_provider(LandmaskProvider.Gshhg)


def utc(moment):
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone(UTC).isoformat()


def crosses(a, b, km):
    steps = ceil(km)
    return any(
        land().contains(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps)
        for i in range(1, steps)
    )


def port_index(db):
    # Local import avoids the port corrections module's dependency on the writer.
    from app.ingestion.port_corrections import active_ports, terminal_zones

    ports = [Port.model_validate(row) for row in read_rows(db, "SELECT * FROM ports")]
    return PortIndex(active_ports(ports), terminal_zones())


# Spacing of the fine scan of land near a join (km); land closer than the margin plus half its
# diagonal counts, so no GSHHG feature wider than this is missed within the margin.
FINE_KM = 0.01


_RASTER: list = [None, None, None]


def _raster(lm):
    """The mask of a landmask and its cell size; reading ``mask`` copies it, so it is kept."""
    _raster_use[0] = time.monotonic()
    if _RASTER[0] is not lm:
        _RASTER[:] = [lm, getattr(lm, "mask", None), getattr(lm, "dx", None) or 1 / 240]
    return _RASTER[1], _RASTER[2]


def _nearness(a, b, x, y, margin_km, taper):
    """Distance of points from a straight join and the margin there, at the local scale of each
    point (km): the whole margin, or narrowing to the distance from ``a`` (``"start"``) or from
    either end (``"both"``)."""
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    kx = 111.2 * np.cos(np.radians(y))
    ex, ey = (bx - ax) * kx, (by - ay) * 111.2
    px, py = (x - ax) * kx, (y - ay) * 111.2
    length2 = ex * ex + ey * ey
    raw = (px * ex + py * ey) / np.where(length2 > 0, length2, 1.0)
    t = np.clip(raw, 0.0, 1.0)
    span = np.sqrt(length2)
    along = t * span
    if taper == "none":
        margin = np.full_like(x, margin_km)
    elif taper == "start":
        margin = np.where(raw > 1, margin_km, np.minimum(margin_km, along))
    else:
        margin = np.minimum(margin_km, np.minimum(along, span - along))
    return np.hypot(px - t * ex, py - t * ey), margin


def _first_unexempt(xs, ys, exempt, through):
    """The first point not inside an allowed area (or None); areas of those before it added."""
    found = passages.areas_at(xs, ys) if exempt else [None] * len(xs)
    k = next((i for i, area in enumerate(found) if area is None), None)
    through.update(area.id for area in found[:k] if area is not None)
    return None if k is None else (float(xs[k]), float(ys[k]))


def _scan_coastline(a, b, km, margin_km, taper, exempt, centre_first=False):
    """``_scan`` against the exact GSHHG boundary (see ``coastline``): every boundary point within
    the margin lies within half the sample spacing of a sample tested out to the margin plus that
    half spacing. Land with no boundary that close covers the join, which its centre line finds
    (sampled every 100 m). ``centre_first`` tests the cheap centre line first (same answer,
    another first point), for callers that need only whether the join is blocked."""
    from app.engines import coastline

    slack = coastline.SAMPLE_KM / 2
    through: set = set()

    def boundary():
        xs, ys = coastline.samples(a, b, margin_km + slack)
        if len(xs):
            gap, margin = _nearness(a, b, xs, ys, margin_km, taper)
            hit = np.flatnonzero(gap <= margin + slack)
            if len(hit):
                hit = hit[np.argsort(gap[hit])]
                return _first_unexempt(xs[hit], ys[hit], exempt, through)
        return None

    def centre():
        steps = max(1, ceil(km / 0.1))
        f = np.arange(steps + 1) / steps
        cx, cy = a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
        inland = land().contains_many(np.ascontiguousarray(cx), np.ascontiguousarray(cy))
        return _first_unexempt(cx[inland], cy[inland], exempt, through) if inland.any() else None

    for check in (centre, boundary) if centre_first else (boundary, centre):
        if point := check():
            return point, frozenset(through)
    return None, frozenset(through)


def _scan(a, b, km, margin_km=MARGIN_KM, step_km=FINE_KM, taper="none", exempt=True,
          centre_first=False):
    """The first point of land within the margin of a straight join that no allowed area exempts
    (or None), and the ids of the areas whose land lies within it.

    ``taper`` says where the margin narrows to the distance from an end: ``"both"``, ``"start"``
    (only at ``a``, a ship's real position) or ``"none"``; elsewhere the whole margin holds along
    the join and round both ends. The GSHHG boundary is tested exactly (``_scan_coastline``).
    Where the join meets the land of an allowed area, the edge of the area's corridor may cut
    through land that has no coastline near the join; there the raster scan (``_scan_raster``)
    finds it as well."""
    lm = land()
    if not hasattr(lm, "shapes"):
        # A land mask without geometry (a test double).
        return _scan_raster(a, b, km, margin_km, step_km, taper, exempt)
    point, through = _scan_coastline(a, b, km, margin_km, taper, exempt, centre_first)
    if point is None and through:
        point, more = _scan_raster(a, b, km, margin_km, step_km, taper, exempt)
        through = through | more
    return point, through


def _scan_raster(a, b, km, margin_km, step_km, taper, exempt):
    """Land within the margin found on a grid. Land is GSHHG as roaring-landmask answers it, which
    is never land outside the cells of its raster mask (15 arc seconds). Every mask cell that comes
    within the margin is found (a grid finer than the cells over the margin widened by a cell
    diagonal) and the land cells among them are scanned on a ``step_km`` grid; land counts out to
    the margin plus half the grid diagonal, so a feature wider than the grid cannot be missed.
    ``km`` is kept for the callers; distances are measured on the local scale of each point."""
    lm = land()
    mask, cell = _raster(lm)
    slack = step_km * 0.7072
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    reach = margin_km + slack

    def nearness(x, y):
        # Distance from the join and the margin there, at the local scale of each point (km).
        kx = 111.2 * np.cos(np.radians(y))
        ex, ey = (bx - ax) * kx, (by - ay) * 111.2
        px, py = (x - ax) * kx, (y - ay) * 111.2
        length2 = ex * ex + ey * ey
        raw = (px * ex + py * ey) / np.where(length2 > 0, length2, 1.0)
        t = np.clip(raw, 0.0, 1.0)
        span = np.sqrt(length2)
        along = t * span
        if taper == "none":
            margin = np.full_like(x, margin_km)
        elif taper == "start":
            margin = np.where(raw > 1, margin_km, np.minimum(margin_km, along))
        else:
            margin = np.minimum(margin_km, np.minimum(along, span - along))
        return np.hypot(px - t * ex, py - t * ey), margin

    # The mask cells within reach: a grid finer than the smallest cell over the band widened by
    # a cell diagonal finds each of them.
    top = min(85.0, max(abs(ay), abs(by)) + reach / 111.2 + cell)
    side = cell * 111.2 * cos(radians(top))
    diagonal = hypot(cell * 111.2, cell * 111.2)
    h = max(0.005, side / 1.5)
    wide = reach + diagonal
    if (ax, ay) == (bx, by):
        bx += 1e-9  # a point: the disc round it
    length = _km((ax, ay), (bx, by))
    # Points along the straight lon/lat line (before and beyond its ends too) and across it,
    # at the local scale of each.
    f = (-wide + np.arange(ceil((length + 2 * wide) / h) + 1) * h) / length
    x0, y0 = ax + (bx - ax) * f, ay + (by - ay) * f
    kx = 111.2 * np.maximum(np.cos(np.radians(y0)), 1e-9)
    tx, ty = (bx - ax) * kx, (by - ay) * 111.2
    norm = np.hypot(tx, ty)
    nx, ny = -ty / norm, tx / norm
    across = -wide + np.arange(ceil(2 * wide / h) + 1) * h
    xs = (x0[:, None] + across[None, :] * (nx / kx)[:, None]).ravel()
    ys = (y0[:, None] + across[None, :] * (ny / 111.2)[:, None]).ravel()
    rows = 1 << 20
    keys = np.unique(np.round((xs + 180) / cell).astype(np.int64) * rows
                     + np.round((ys + 90) / cell).astype(np.int64))  # fmt: skip
    cx = (keys // rows).astype(float) * cell - 180
    cy = (keys % rows).astype(float) * cell - 90
    if mask is not None:
        # No land in a cell the mask leaves out.
        land_cells = mask.contains_many(np.ascontiguousarray(cx), np.ascontiguousarray(cy))
        cx, cy = cx[land_cells], cy[land_cells]
    gap, _ = nearness(cx, cy)
    close = gap - diagonal / 2 <= reach
    order = np.argsort(gap[close])
    through = set()
    half = cell / 2
    many = getattr(lm, "contains_many", None)
    # Nearest cells first: land close to the join is found soonest.
    for cx0, cy0 in zip(cx[close][order], cy[close][order], strict=True):
        if exempt and passages.covers(cx0 - half, cy0 - half, cx0 + half, cy0 + half):
            continue  # all land in this cell lies inside an allowed corridor
        lat_step = step_km / 111.2
        lon_step = step_km / (111.2 * (cos(radians(cy0)) or 1e-9))
        ys = cy0 - half + np.arange(ceil(cell / lat_step) + 1) * lat_step
        xs = cx0 - half + np.arange(ceil(cell / lon_step) + 1) * lon_step
        gx, gy = np.meshgrid(xs, ys)
        gx, gy = gx.ravel(), gy.ravel()
        gap, margin = nearness(gx, gy)
        near = gap <= margin + slack
        if not near.any():
            continue
        gx, gy = gx[near], gy[near]
        if many is not None:
            on_land = many(np.ascontiguousarray(gx), np.ascontiguousarray(gy))
        else:
            on_land = np.array([lm.contains(x, y) for x, y in zip(gx, gy, strict=True)])
        gx, gy = gx[on_land], gy[on_land]
        found = passages.areas_at(gx, gy) if exempt else [None] * len(gx)
        k = next((i for i, area in enumerate(found) if area is None), None)
        if k is not None:
            through.update(area.id for area in found[:k])
            return (float(gx[k]), float(gy[k])), frozenset(through)
        through.update({area.id for area in found})
    return None, frozenset(through)


def near_land(a, b, km, margin_km=MARGIN_KM, step_km=FINE_KM, taper="both"):
    """Whether a straight join passes over land or within ``margin_km`` of it (``_scan`` without
    the allowed areas). By default the margin narrows near either end to the distance from it, so
    a fix may lie close to the shore while the join beyond it still keeps clear."""
    return _scan(a, b, km, margin_km, step_km, taper, exempt=False)[0] is not None


def land_check(a, b, km, margin_km=MARGIN_KM, step_km=FINE_KM, taper="none"):
    """``near_land`` outside the allowed passage areas: whether land outside them blocks the
    join, and the ids of the areas whose land it crosses (where size limits apply). The whole
    margin applies along the join and round both ends unless ``taper`` says otherwise."""
    point, through = _scan(a, b, km, margin_km, step_km, taper, centre_first=True)
    return point is not None, through


@once
def graph():
    """searoute's graph with the lines of the passage areas that are routes (the Kiel Canal)."""
    marnet = searoute.setup_M("networkx")
    extended = networkx.Graph(marnet)
    for area in passages.areas():
        for line in area.route:
            for p, q in pairwise(line):
                km = _km(p, q)
                extended.add_edge(p, q, weight=round(km, 1), passage=area.id)
    return marnet.kdtree, extended


def _km(p, q):
    from app.engines.voyages import _haversine_nm

    return _haversine_nm(p[1], p[0], q[1], q[0]) * 1.852


@lru_cache(maxsize=EDGE_CACHE)
def edge_verdict(u, v):
    """``land_check`` of one graph edge, the latest ``EDGE_CACHE`` kept."""
    return land_check(list(u), list(v), _km(u, v))


def _edge(u, v):
    return (u, v) if u <= v else (v, u)


@lru_cache(maxsize=DETOUR_CACHE)
def detour(u, v, depth=2):
    """Waypoints beside a graph edge over land that take it clear of land, or None.

    Tried at the place the edge first meets land, on the side away from it first, at 1 to 30 km
    off the edge, nearest first; a leg that still meets land may be bent once more."""
    point, _ = _scan(list(u), list(v), _km(u, v))
    if point is None:
        return ()
    scale = cos(radians((u[1] + v[1]) / 2)) or 1e-9
    dx, dy = (v[0] - u[0]) * scale, v[1] - u[1]
    norm = hypot(dx, dy) or 1.0
    t = max(0.0, min(1.0, ((point[0] - u[0]) * scale * dx + (point[1] - u[1]) * dy) / norm**2))
    base = (u[0] + (v[0] - u[0]) * t, u[1] + (v[1] - u[1]) * t)
    nx, ny = -dy / norm / 111.2 / scale, dx / norm / 111.2
    land_side = (point[0] - base[0]) * nx * scale**2 + (point[1] - base[1]) * ny
    away = -copysign(1.0, land_side) if land_side else 1.0
    for km in DETOUR_KM:
        for side in (away, -away):
            w = (round(base[0] + side * km * nx, 6), round(base[1] + side * km * ny, 6))
            first, second = edge_verdict(*_edge(u, w))[0], edge_verdict(*_edge(w, v))[0]
            if not first and not second:
                return (w,)
            if depth > 1 and first != second:
                rest = detour(*((u, w) if first else (w, v)), depth=depth - 1)
                if rest is not None:
                    return (*rest, w) if first else (w, *rest)
    return None


def add_detour(u, v):
    """Add the detour of a graph edge over land, if one clears, to the graph. Its legs carry the
    edge they replace and may be used only by a search that has closed that edge, so a repair
    never depends on the gaps repaired before it in the same process."""
    waypoints = detour(u, v)
    if waypoints:
        with _graph_lock:
            _, extended = graph()
            line = [u, *waypoints, v]
            for p, q in pairwise(line):
                if not extended.has_edge(p, q):
                    extended.add_edge(p, q, weight=round(_km(p, q), 1), detour_of=(u, v))


def shortest(a, b, closed=frozenset()):
    """Shortest graph path between the nodes nearest to two fixes, without ``closed`` edges;
    the detour of an edge counts only while that edge is closed."""
    tree, extended = graph()
    source, target = tree.query(a), tree.query(b)

    def weight(u, v, data):
        parent = data.get("detour_of")
        if data.get("passage") in CLOSED or _edge(u, v) in closed or (
                parent is not None and parent not in closed):  # fmt: skip
            return None
        return data["weight"]

    with _graph_lock:
        return networkx.bidirectional_dijkstra(extended, source, target, weight)


def overlaps(path, track, distance, within_km=OVERLAP_KM, skip_km=2.0, step_km=0.5):
    """Whether an estimate runs over the real track next to it.

    ``track`` holds polylines of real positions before and after the gap. Points of the
    estimate further than ``skip_km`` from both ends may not come within ``within_km`` of them."""
    segments = [(p, q) for line in track for p, q in pairwise(line)]
    if not segments or len(path) < 2:
        return False
    lat0 = path[0][1]
    kx, ky = 111.2 * cos(radians(lat0)), 111.2

    def xy(p):
        return p[0] * kx, p[1] * ky

    def runs_back(fix, towards, earlier):
        # A real position of the ship lying ahead on the join from its fix, more than
        # ``within_km`` along it and within ``within_km`` of it: the join runs back over the
        # ship's own track (an earlier fix 6 % along the first join, minutes before the gap).
        (x0, y0), (x1, y1) = xy(fix), xy(towards)
        dx, dy = x1 - x0, y1 - y0
        length = hypot(dx, dy)
        if not length:
            return False
        for point in earlier:
            x, y = xy(point)
            along = ((x - x0) * dx + (y - y0) * dy) / length
            side = abs((x - x0) * dy - (y - y0) * dx) / length
            if within_km < along <= length and side < within_km:
                return True
        return False

    before, after = (track[0], track[1]) if len(track) == 2 else ([], [])
    if runs_back(path[0], path[1], before[:-1]) or runs_back(path[-1], path[-2], after[1:]):
        return True

    def gap(point, p, q):
        (x, y), (x1, y1), (x2, y2) = xy(point), xy(p), xy(q)
        dx, dy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy or 1.0)))
        return hypot(x - x1 - t * dx, y - y1 - t * dy)

    total = sum(distance(p[1], p[0], q[1], q[0]) * 1.852 for p, q in pairwise(path))
    walked = 0.0
    for p, q in pairwise(path):
        span = distance(p[1], p[0], q[1], q[0]) * 1.852
        steps = max(1, ceil(span / step_km))
        for k in range(steps + 1):
            along = walked + span * k / steps
            if along < skip_km or total - along < skip_km:
                continue
            point = (p[0] + (q[0] - p[0]) * k / steps, p[1] + (q[1] - p[1]) * k / steps)
            if any(gap(point, u, v) < within_km for u, v in segments):
                return True
        walked += span
    return False


def pull(fix, line, clear, distance, reach_km=PULL_KM, step_km=2):
    """``line`` from the point furthest along it, within ``reach_km``, that ``fix`` sees.

    The point may lie part way along an edge; the nodes before it are dropped. Points beyond
    ``reach_km`` along the line, also inside a long edge, are not considered."""
    candidates, walked = [line], 0.0
    for i, (p, q) in enumerate(pairwise(line)):
        span = distance(p[1], p[0], q[1], q[0]) * 1.852
        steps = max(1, ceil(span / step_km))
        for k in range(1, steps):
            if walked + span * k / steps > reach_km:
                break
            t = k / steps
            candidates.append([[p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t], *line[i + 1:]])
        if walked + span > reach_km:
            break
        candidates.append(line[i + 1:])
        walked += span
    for rest in reversed(candidates):
        if clear(fix, rest[0]):
            return rest
    return line


def _owner(segment, nodes):
    """The graph edge of ``nodes`` that a segment of the joined path lies on."""
    mid = ((segment[0][0] + segment[1][0]) / 2, (segment[0][1] + segment[1][1]) / 2)

    def off(edge):
        (x1, y1), (x2, y2) = edge
        dx, dy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, ((mid[0] - x1) * dx + (mid[1] - y1) * dy) / (dx * dx + dy * dy or 1)))
        return hypot(mid[0] - x1 - t * dx, mid[1] - y1 - t * dy)

    return min(pairwise(nodes), key=off)


def _in_use(function):
    @wraps(function)
    def run(*args, **kwargs):
        with _busy:
            try:
                return function(*args, **kwargs)
            finally:
                _last_use[0] = time.monotonic()

    return run


@_in_use
def repair(start, end, a, b, km, distance, max_kn=60, ports=None, track=(), ship=None):
    """Return a detour, an explicit rejection or None for an unchanged clear passage.

    ``track`` holds the real positions before and after the gap (GeoJSON polylines): an
    estimate may fill only the stretch between them, never run over them. ``ship`` (length,
    beam and draught when known) closes passage areas too small for it."""
    hours = (end - start).total_seconds() / 3600
    if hours < 1 or km < 2:
        return None
    gap = dict(start=utc(start), end=utc(end), direct_km=km)

    def rejected(reason):
        return dict(**gap, method="not_repaired", reason=reason, filled_km=0.0)

    limit = hours * max_kn * 1.852
    if abs(a[0] - b[0]) > 180:
        return rejected("antimeridian")
    # Only a line over land needs a detour. A clear line is no gap to repair, also when an
    # endpoint lies in a port the coarse shoreline counts as land or the chord itself is too
    # fast (a position error): those keep their distance and get no stamp.
    if not crosses(a, b, km):
        return None
    if km > limit:
        return rejected("speed")
    snaps = {}
    for side, point in (("start", a), ("end", b)):
        # A fix inside an allowed passage area (a canal, a river) lies on water.
        if land().contains(*point) and not passages.area_at(*point):
            match = ports().nearest(Point(latitude=point[1], longitude=point[0])) if ports else None
            if not match:
                return rejected("endpoint_on_land")
            snaps[side] = match[0].port_id

    def passable(p, q, km, verdict=None, taper="none"):
        # Land outside the allowed areas blocks a join; so does an area too small for the ship.
        blocked, through = verdict or land_check(p, q, km, taper=taper)
        if blocked:
            return False, "route_crosses_land", through
        small = [area for area in passages.areas()
                 if area.id in through and area.too_small_for(ship)]  # fmt: skip
        return not small, "ship_too_large_for_passage", through

    def clear(p, q):
        # Joins from a fix ``p`` to the graph keep a sea margin: they must not clip a cape or
        # islet. Only towards the fix, a real position of the ship, the margin narrows to the
        # distance from it; at the graph end it is whole.
        km = distance(p[1], p[0], q[1], q[0]) * 1.852
        return abs(p[0] - q[0]) <= 180 and passable(p, q, km, taper="start")[0]

    def clear_from_port(p, q):
        # A snapped fix lies on the coarse shoreline of its port: land counts only beyond 5 km
        # from it, the margin narrowing towards that point as towards a fix.
        km = distance(p[1], p[0], q[1], q[0]) * 1.852
        if km <= PORT_KM:
            return True
        t = PORT_KM / km
        return clear([p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t], q)

    closed, why = set(), set()
    for _ in range(MAX_ROUTES):
        try:
            # searoute resolves each fix to its nearest graph node before pathfinding.
            weight, nodes = shortest(a, b, frozenset(closed))
        except (ValueError, NetworkXException):
            # Without the edges found over land (or closed to the ship) no path is left.
            return rejected(_reason(why) if why else "no_path")
        if not nodes or len(nodes) < 2 or not isfinite(weight) or weight <= 0:
            return rejected("no_path")
        graph_nodes = [list(node) for node in nodes]

        # searoute joins each fix to its nearest graph node, which can lie behind the ship, so
        # the route ran back to it first, over water the ship had already sailed with real
        # positions. Join each fix instead to the point furthest along the graph path that it
        # sees over water, also part way along an edge, so an estimate never runs back over the
        # real track.
        nodes = pull(a, graph_nodes, clear_from_port if "start" in snaps else clear, distance)
        # The end may also join the start's own connection, when the path has passed it by.
        back = pull(b, [*nodes[::-1], a], clear_from_port if "end" in snaps else clear,
                    distance)  # fmt: skip
        nodes = back[::-1][1:] or nodes
        path = [a, *nodes, b]
        length, failed, through, bad = 0, set(), set(), False
        for i, (p, q) in enumerate(pairwise(path)):
            if abs(p[0] - q[0]) > 180 or abs(q[0]) > 180 or abs(q[1]) > 90:
                return rejected("unsafe_path")
            span = distance(p[1], p[0], q[1], q[0]) * 1.852
            side = "start" if i == 0 else "end" if i == len(nodes) else None
            if not isfinite(span):
                return rejected("unsafe_path")
            if side and side not in snaps and not (clear(p, q) if side == "start" else clear(q, p)):
                return rejected("unsafe_path")
            # A port approach may cross the coarse shoreline only near the port itself, and
            # longer than this the graph does not reach the port (Barranquilla to Santa Marta).
            if side in snaps:
                fix, node = (p, q) if side == "start" else (q, p)
                if span > SNAP_MAX_KM or not clear_from_port(fix, node):
                    return rejected("unsafe_path")
            if not side:
                # Every edge of the route keeps clear of land outside the allowed areas. A
                # whole graph edge is checked once per process; part of one, where a fix joins.
                u, v = _owner((p, q), graph_nodes)
                whole = {tuple(p), tuple(q)} == {tuple(u), tuple(v)}
                verdict = edge_verdict(*_edge(tuple(u), tuple(v))) if whole else None
                ok, reason, crossed = passable(p, q, span, verdict)
                through |= crossed
                if not ok:
                    bad = True
                    key = _edge(tuple(u), tuple(v))
                    failed.add(key)
                    if reason == "route_crosses_land" and edge_verdict(*key)[0]:
                        # Over land for every ship: its detour beside it, if one clears, may
                        # replace it in this search.
                        add_detour(*key)
                    why.add(reason)
            length += span
        if not bad:
            break
        # Drop the edges over land (or closed to this ship) and look for the next shortest path.
        closed |= failed
    else:
        return rejected(_reason(why))
    # A route that had to leave out a canal too small for the ship and became too long or too
    # fast is disclosed as refused for the ship's size.
    small = "ship_too_large_for_passage" in why
    if length > limit:
        return rejected("ship_too_large_for_passage" if small else "speed")
    if length > km * 5:
        return rejected("ship_too_large_for_passage" if small else "invalid_detour")
    if length <= km + 0.001:
        return rejected("invalid_detour")
    if overlaps(path, track, distance):
        return rejected("overlaps_track")
    result = dict(**gap, path=path, method="sea_route_shortest", filled_km=length, snaps=snaps)
    if through:
        result["passages"] = sorted(through)
    return result


def _reason(why):
    # A passage area too small for the ship comes first: without it a route existed.
    return "ship_too_large_for_passage" if "ship_too_large_for_passage" in why else (
        "route_crosses_land")
