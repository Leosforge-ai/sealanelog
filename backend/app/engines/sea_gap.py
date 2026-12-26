"""Estimate missing sections of finished legs only. Coordinates here are GeoJSON."""

from datetime import UTC
from functools import cache
from itertools import pairwise
from math import ceil, isfinite

import searoute
from networkx import NetworkXException
from roaring_landmask import LandmaskProvider, RoaringLandmask

from app.db.connection import read_rows
from app.engines.port_calls import PortIndex
from app.geo import Point
from app.schemas import Port

SNAP_MAX_KM = 30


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
        km = distance(p[1], p[0], q[1], q[0]) * 1.852
        return abs(p[0] - q[0]) <= 180 and not crosses(p, q, km)

    # searoute joins each fix to its nearest graph node, which can lie behind the ship. Skip
    # such nodes while the straight join to the next one stays over water. A snapped port
    # endpoint lies on the coarse shoreline and cannot be tested, so it keeps its node.
    if "start" not in snaps:
        while len(nodes) > 1 and clear(a, nodes[1]):
            nodes.pop(0)
    if "end" not in snaps:
        while len(nodes) > 1 and clear(nodes[-2], b):
            nodes.pop()
    path = [a, *nodes, b]
    length = 0
    for i, (p, q) in enumerate(pairwise(path)):
        if abs(p[0] - q[0]) > 180 or abs(q[0]) > 180 or abs(q[1]) > 90:
            return rejected("unsafe_path")
        span = distance(p[1], p[0], q[1], q[0]) * 1.852
        # The coarse coast mask misses channels. Trust network edges and known port
        # approaches, but check every other connection from an AIS fix to the graph.
        side = "start" if i == 0 else "end" if i == len(nodes) else None
        if not isfinite(span) or (side and side not in snaps and crosses(p, q, span)):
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
