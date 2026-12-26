"""Estimate missing sections of finished legs only. Coordinates here are GeoJSON."""

from datetime import UTC
from functools import cache
from itertools import pairwise
from math import ceil, cos, hypot, isfinite, radians

import searoute
from networkx import NetworkXException
from roaring_landmask import LandmaskProvider, RoaringLandmask

from app.db.connection import read_rows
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


def near_land(a, b, km, margin_km=MARGIN_KM, step_km=0.25):
    """Whether a straight join passes over land or within ``margin_km`` of it.

    Sampled every ``step_km``, on the line and on both sides at the margin. Within 1 km of either
    end only the line itself is tested: a fix may lie close to the shore."""
    steps = max(1, ceil(km / step_km))
    scale = cos(radians((a[1] + b[1]) / 2))
    dx, dy = (b[0] - a[0]) * scale, b[1] - a[1]
    norm = hypot(dx, dy) or 1.0
    # Unit normal in degrees of latitude, then converted back to longitude.
    ox, oy = -dy / norm * margin_km / 111.2, dx / norm * margin_km / 111.2
    ox = ox / scale if scale else 0.0
    for i in range(1, steps):
        x, y = a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps
        if land().contains(x, y):
            return True
        from_end = min(i, steps - i) * km / steps
        if from_end > 1 and (land().contains(x + ox, y + oy) or land().contains(x - ox, y - oy)):
            return True
    return False


def pull(fix, line, clear, distance, reach_km=PULL_KM, step_km=2):
    """``line`` from the point furthest along it, within ``reach_km``, that ``fix`` sees.

    The point may lie part way along an edge; the nodes before it are dropped."""
    candidates, walked = [line], 0.0
    for i, (p, q) in enumerate(pairwise(line)):
        span = distance(p[1], p[0], q[1], q[0]) * 1.852
        steps = max(1, ceil(span / step_km))
        for k in range(1, steps):
            t = k / steps
            candidates.append([[p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t], *line[i + 1:]])
        candidates.append(line[i + 1:])
        walked += span
        if walked >= reach_km:
            break
    for rest in reversed(candidates):
        if clear(fix, rest[0]):
            return rest
    return line


def repair(start, end, a, b, km, distance, max_kn=60, ports=None):
    """Return a detour, an explicit rejection or None for an unchanged clear passage."""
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
        if land().contains(*point):
            match = ports().nearest(Point(latitude=point[1], longitude=point[0])) if ports else None
            if not match:
                return rejected("endpoint_on_land")
            snaps[side] = match[0].port_id
    try:
        # searoute resolves each fix to its nearest graph node before pathfinding.
        # The GeoJSON wrapper substitutes rounded fixes for a zero-length graph path.
        weight, nodes = searoute.setup_M("networkx").shortest_path(a, b)
    except (ValueError, NetworkXException):
        return rejected("no_path")
    if not nodes or len(nodes) < 2 or not isfinite(weight) or weight <= 0:
        return rejected("no_path")
    nodes = list(nodes)

    def clear(p, q):
        # Joins from a fix to the graph keep a sea margin: they must not clip a cape or islet.
        km = distance(p[1], p[0], q[1], q[0]) * 1.852
        return abs(p[0] - q[0]) <= 180 and not near_land(p, q, km)

    def clear_from_port(p, q):
        # A snapped fix lies on the coarse shoreline of its port: land counts only beyond it.
        km = distance(p[1], p[0], q[1], q[0]) * 1.852
        if km <= PORT_KM:
            return True
        t = PORT_KM / km
        return clear([p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t], q)

    # searoute joins each fix to its nearest graph node, which can lie behind the ship, so the
    # route ran back to it first, over water the ship had already sailed with real positions.
    # Join each fix instead to the point furthest along the graph path that it sees over
    # water, also part way along an edge, so an estimate never runs back over the real track.
    nodes = pull(a, nodes, clear_from_port if "start" in snaps else clear, distance)
    # The end may also join the start's own connection, when the path has passed it by.
    back = pull(b, [*nodes[::-1], a], clear_from_port if "end" in snaps else clear, distance)
    nodes = back[::-1][1:] or nodes
    path = [a, *nodes, b]
    length = 0
    for i, (p, q) in enumerate(pairwise(path)):
        if abs(p[0] - q[0]) > 180 or abs(q[0]) > 180 or abs(q[1]) > 90:
            return rejected("unsafe_path")
        span = distance(p[1], p[0], q[1], q[0]) * 1.852
        # The coarse coast mask misses channels. Trust network edges and known port
        # approaches, but check every other connection from an AIS fix to the graph.
        side = "start" if i == 0 else "end" if i == len(nodes) else None
        if not isfinite(span) or (side and side not in snaps and not clear(p, q)):
            return rejected("unsafe_path")
        # An untested port approach longer than this means the graph does not reach the port;
        # the straight line would cut across land (Barranquilla to Santa Marta, Rouen to Dieppe).
        if side in snaps and span > SNAP_MAX_KM:
            return rejected("unsafe_path")
        length += span
    if length > limit:
        return rejected("speed")
    if length > km * 5 or length <= km + 0.001:
        return rejected("invalid_detour")
    return dict(**gap, path=path, method="sea_route_shortest", filled_km=length, snaps=snaps)
