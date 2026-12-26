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


def repair(start, end, a, b, km, distance, history=None, max_kn=60):
    """``max_kn`` caps the implied speed along the estimate; a detour the ship could not have
    sailed in the time (a Kiel Canal transit drawn around Skagen) is rejected."""
    hours = (end - start).total_seconds() / 3600
    if hours <= 0 or km < 2 or abs(a[0] - b[0]) > 180:
        return None
    blocked = crosses(a, b, km)
    if not blocked and hours < 3 and km < 50:
        return None
    method = "sea_route_shortest"
    path = history(a, b, start) if history and km >= 50 else None
    if path and any(
        crosses(p, q, distance(p[1], p[0], q[1], q[0]) * 1.852) for p, q in pairwise(path)
    ):
        path = None
    if path:
        method = "sea_route_common"
    elif not blocked:
        path, method = [a, b], "direct"
    else:
        try:
            route = searoute.searoute(a, b, append_orig_dest=True)
        except (ValueError, NetworkXException):
            return None
        path = route.geometry.coordinates
    if len(path) < 2:
        return None
    length = 0
    for p, q in pairwise(path):
        span = distance(p[1], p[0], q[1], q[0]) * 1.852
        if abs(p[0] - q[0]) > 180 or crosses(p, q, span):
            return None
        length += span
    if length > hours * max_kn * 1.852 or length > km * 5:
        return None
    return dict(
        start=utc(start), end=utc(end), path=path, method=method, filled_km=length, direct_km=km
    )


def common_route(tracks, a, b, start, distance):
    """Vote by 0.25 degree midpoint cell among dense prior passages."""
    from collections import defaultdict

    votes = defaultdict(list)
    for fixes in tracks:
        if not fixes or utc(fixes[-1][0]) >= utc(start):
            continue

        def nearest(p):
            return min(
                range(len(fixes)), key=lambda i: distance(fixes[i][1], fixes[i][2], p[1], p[0])
            )

        i, j = nearest(a), nearest(b)
        if j <= i + 1:
            continue
        path = [a, *[[f[2], f[1]] for f in fixes[i : j + 1]], b]
        if any(distance(p[1], p[0], q[1], q[0]) > 3 for p, q in pairwise(path)):
            continue
        if any((y[0] - x[0]).total_seconds() > 1800 for x, y in pairwise(fixes[i : j + 1])):
            continue
        votes[tuple(round(c * 4) for c in path[len(path) // 2])].append(path)
    if votes:
        best = max(votes.values(), key=len)
        if len(best) >= 3 and len(best) * 2 > sum(map(len, votes.values())):
            return best[0]
