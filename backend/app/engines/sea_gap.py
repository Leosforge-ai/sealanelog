"""Estimate missing sections of finished legs only. Coordinates here are GeoJSON."""

from datetime import UTC
from functools import cache
from itertools import pairwise
from math import ceil, copysign, cos, hypot, isfinite, pi, radians, sin
from threading import RLock

import networkx
import searoute
from networkx import NetworkXException
from roaring_landmask import LandmaskProvider, RoaringLandmask

from app.db.connection import read_rows
from app.engines import passages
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
MAX_ROUTES = 30
# searoute's default: the Northwest Passage stays closed.
CLOSED = frozenset({"northwest"})
# Offsets tried, nearest first, for a waypoint beside a graph edge over land (km).
DETOUR_KM = (1, 2, 3, 5, 8, 12, 20, 30)
# Graph edges found over land in this process; each is replaced by its detour, if one clears.
OVER_LAND: set = set()
_graph_lock = RLock()


@cache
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


def _samples(a, b, km, margin_km, step_km, taper="both"):
    """Points of a straight join, centre line first, then the margin on both sides.

    ``taper`` says where the margin narrows to the distance from an end: ``"both"``, ``"start"``
    (only at ``a``, a ship's real position) or ``"none"``. An end without narrowing gets the
    whole margin round it, a disc of samples, so a vertex keeps it in every direction."""
    steps = max(1, ceil(km / step_km))
    scale = cos(radians((a[1] + b[1]) / 2)) or 1e-9
    dx, dy = (b[0] - a[0]) * scale, b[1] - a[1]
    norm = hypot(dx, dy) or 1.0
    # Unit normal, as degrees of longitude and latitude per km.
    nx, ny = -dy / norm / 111.2 / scale, dx / norm / 111.2
    centre = [(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps)
              for i in range(1, steps)]  # fmt: skip
    yield from centre
    lanes = max(1, ceil(margin_km / step_km))
    for i, (x, y) in enumerate(centre, start=1):
        near = {"both": min(i, steps - i), "start": i, "none": steps}[taper]
        margin = min(margin_km, near * km / steps)
        for k in range(1, lanes + 1):
            offset = margin * k / lanes
            yield x + nx * offset, y + ny * offset
            yield x - nx * offset, y - ny * offset
    ends = {"both": (), "start": (b,), "none": (a, b)}[taper]
    for x, y in ends:
        yield x, y
        for k in range(1, lanes + 1):
            radius = margin_km * k / lanes
            turns = max(8, ceil(2 * pi * radius / step_km))
            for j in range(turns):
                angle = 2 * pi * j / turns
                yield (x + radius * cos(angle) / 111.2 / scale,
                       y + radius * sin(angle) / 111.2)  # fmt: skip


def near_land(a, b, km, margin_km=MARGIN_KM, step_km=0.1, taper="both"):
    """Whether a straight join passes over land or within ``margin_km`` of it.

    Sampled on a grid ``step_km`` (100 m) apart along the line and across it out to the margin
    on both sides, so an islet 100 m across is found anywhere within the margin. The centre
    line is tested first, over its whole length. Near either end the margin narrows to the
    distance from that end, so a fix may lie close to the shore while the join beyond it still
    keeps clear."""
    return any(land().contains(x, y) for x, y in _samples(a, b, km, margin_km, step_km, taper))


def _scan(a, b, km, margin_km=MARGIN_KM, step_km=0.1, taper="none"):
    """The first sample of a join on land outside the allowed areas (or None), and the ids of
    the areas whose land it crosses before it."""
    through = set()
    for x, y in _samples(a, b, km, margin_km, step_km, taper):
        if land().contains(x, y):
            area = passages.area_at(x, y)
            if area is None:
                return (x, y), frozenset(through)
            through.add(area.id)
    return None, frozenset(through)


def land_check(a, b, km, margin_km=MARGIN_KM, step_km=0.1, taper="none"):
    """``near_land`` outside the allowed passage areas: whether land outside them blocks the
    join, and the ids of the areas whose land it crosses (where size limits apply). The whole
    margin applies along the join and round both ends unless ``taper`` says otherwise."""
    point, through = _scan(a, b, km, margin_km, step_km, taper)
    return point is not None, through


@cache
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


@cache
def edge_verdict(u, v):
    """``land_check`` of one graph edge, kept for the life of the process."""
    return land_check(list(u), list(v), _km(u, v))


def _edge(u, v):
    return (u, v) if u <= v else (v, u)


@cache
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


def close_over_land(u, v):
    """Hide a graph edge over land for good and add its detour, if one clears, to the graph."""
    with _graph_lock:
        if (u, v) in OVER_LAND:
            return
        OVER_LAND.add((u, v))
        waypoints = detour(u, v)
        if waypoints:
            _, extended = graph()
            line = [u, *waypoints, v]
            for p, q in pairwise(line):
                extended.add_edge(p, q, weight=round(_km(p, q), 1), detour=True)


def shortest(a, b, closed=frozenset(), over_land=True):
    """Shortest graph path between the nodes nearest to two fixes, without ``closed`` edges
    and (``over_land``) the edges found over land."""
    tree, extended = graph()
    source, target = tree.query(a), tree.query(b)
    hidden = OVER_LAND if over_land else ()

    def weight(u, v, data):
        key = _edge(u, v)
        if data.get("passage") in CLOSED or key in closed or key in hidden:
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
            # Without the edges over land (also those found on earlier gaps) no path is left.
            return rejected(_reason(why) if why or _connected(a, b) else "no_path")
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
                    if reason == "route_crosses_land" and edge_verdict(*key)[0]:
                        # Over land for every ship: replaced by a detour beside it, if one clears.
                        close_over_land(*key)
                    else:
                        failed.add(key)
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


def _connected(a, b):
    try:
        shortest(a, b, over_land=False)
    except (ValueError, NetworkXException):
        return False
    return True


def _reason(why):
    # A passage area too small for the ship comes first: without it a route existed.
    return "ship_too_large_for_passage" if "ship_too_large_for_passage" in why else (
        "route_crosses_land")
