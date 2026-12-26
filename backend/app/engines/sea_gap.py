"""Estimate missing sections of finished legs only. Coordinates here are GeoJSON."""

from datetime import UTC
from functools import cache
from itertools import pairwise
from math import ceil

import searoute
from networkx import NetworkXException
from roaring_landmask import LandmaskProvider, RoaringLandmask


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


def repair(start, end, a, b, km, distance, max_kn=60):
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
    if land().contains(*a) or land().contains(*b):
        return rejected("endpoint_on_land")
    try:
        path = searoute.searoute(a, b, append_orig_dest=True).geometry.coordinates
    except (ValueError, NetworkXException):
        return rejected("no_path")
    if len(path) < 2:
        return rejected("no_path")
    length = 0
    for p, q in pairwise(path):
        span = distance(p[1], p[0], q[1], q[0]) * 1.852
        if abs(p[0] - q[0]) > 180 or crosses(p, q, span):
            return rejected("unsafe_path")
        length += span
    if length > limit:
        return rejected("speed")
    if length > km * 5 or length <= km + 1e-6:
        return rejected("invalid_detour")
    return dict(**gap, path=path, method="sea_route_shortest", filled_km=length)
