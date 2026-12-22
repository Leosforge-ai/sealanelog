"""A vessel's track over a chosen window of up to 30 days.

The live store keeps only 24 h of track in memory (``TRACK_WINDOW``). Longer windows are read
from the hot buffer and the lake, thinned to the live store's 30 s interval, cleaned exactly like
the live track (jumps dropped, every stay at its centre) and measured there; only then is the
drawn path simplified, so a month stays a small payload while the distance stays exact.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from heapq import heapify, heappop, heappush
from math import cos, radians, sqrt
from typing import NamedTuple

from app.engines.drift import DriftConfig, TrackRow, clean_track
from app.geo import EARTH_RADIUS_M, distance_m
from app.schemas import as_utc

MAX_WINDOW = timedelta(days=30)
# A preset sent as from/to was computed on the browser's clock a moment before it arrives.
CLOCK_SKEW = timedelta(minutes=5)
MIN_INTERVAL = timedelta(seconds=30)  # the live store's TRACK_MIN_INTERVAL_US
MAX_POINTS = 2000
TOLERANCE_M = 15.0

CleanPoint = tuple[datetime, float, float, float | None]  # ts, lat, lon, sog


class WindowError(ValueError):
    pass


def resolve_window(
    now: datetime,
    *,
    hours: float | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> tuple[datetime, datetime]:
    """The [start, end) window asked for, inside the last 30 days; WindowError if it is not.
    Without hours or from/to it is the last 24 h."""
    if hours is None and start is None and end is None:
        hours = 24
    if hours is not None:
        if start is not None or end is not None:
            raise WindowError("give hours or from/to, not both")
        if not 0 < hours <= MAX_WINDOW / timedelta(hours=1):
            raise WindowError("hours must be greater than 0 and at most 720")
        return now - timedelta(hours=hours), now
    if start is None:
        raise WindowError("from is required when hours is not given")
    oldest = now - MAX_WINDOW
    start, end = as_utc(start), as_utc(end) if end is not None else now
    if start < oldest - CLOCK_SKEW:
        raise WindowError("from must be within the last 30 days")
    if end > now + CLOCK_SKEW:
        raise WindowError("to must not be in the future")
    start, end = max(start, oldest), min(end, now)
    if end <= start:
        raise WindowError("to must be after from")
    return start, end


def thin(rows: Sequence[TrackRow], interval: timedelta = MIN_INTERVAL) -> list[TrackRow]:
    """Keep a fix only when it is at least ``interval`` after the last one kept (rows in time
    order), as the live store keeps its 24 h tracks."""
    kept: list[TrackRow] = []
    for row in rows:
        if not kept or row[0] - kept[-1][0] >= interval:
            kept.append(row)
    return kept


class _Fix(NamedTuple):
    latitude: float
    longitude: float


def distance_km(points: Sequence[CleanPoint]) -> float:
    fixes = [_Fix(lat, lon) for _, lat, lon, _ in points]
    return sum(distance_m(a, b) for a, b in zip(fixes, fixes[1:], strict=False)) / 1000


def simplify(
    points: Sequence[CleanPoint], max_points: int = MAX_POINTS, tolerance_m: float = TOLERANCE_M
) -> list[CleanPoint]:
    """The path without the points that bend it least (Visvalingam-Whyatt, measured as the
    offset from the line between their neighbours): points are dropped while one lies within
    ``tolerance_m`` of that line or more than ``max_points`` remain. The ends always stay.
    A heap keeps this O(n log n) whatever the shape, unlike Douglas-Peucker on zigzags."""
    count = len(points)
    if count < 3:
        return list(points)
    scale = cos(radians(sum(p[1] for p in points) / count)) * EARTH_RADIUS_M
    xs = [radians(p[2]) * scale for p in points]
    ys = [radians(p[1]) * EARTH_RADIUS_M for p in points]
    before, after = list(range(-1, count - 1)), list(range(1, count + 1))

    def offset(i: int) -> float:
        a, b = before[i], after[i]
        dx, dy = xs[b] - xs[a], ys[b] - ys[a]
        px, py = xs[i] - xs[a], ys[i] - ys[a]
        if length := dx * dx + dy * dy:
            t = min(1.0, max(0.0, (px * dx + py * dy) / length))
            px, py = px - t * dx, py - t * dy
        return sqrt(px * px + py * py)

    current = [0.0] + [offset(i) for i in range(1, count - 1)] + [0.0]
    heap = [(current[i], i) for i in range(1, count - 1)]
    heapify(heap)
    dropped = bytearray(count)
    remaining = count
    while heap:
        gap, i = heap[0]
        if dropped[i] or gap != current[i]:  # superseded by a later entry
            heappop(heap)
            continue
        if gap > tolerance_m and remaining <= max_points:
            break
        heappop(heap)
        dropped[i] = 1
        remaining -= 1
        a, b = before[i], after[i]
        after[a], before[b] = b, a
        for j in (a, b):
            if 0 < j < count - 1:
                current[j] = offset(j)
                heappush(heap, (current[j], j))
    return [point for point, gone in zip(points, dropped, strict=True) if not gone]


def windowed_track(
    rows: Sequence[TrackRow],
    config: DriftConfig,
    length_m: float | None,
    ship_type: int | None,
    max_points: int = MAX_POINTS,
) -> dict:
    """Summary and drawn path of one vessel's positions in a window (rows in time order)."""
    kept = thin(rows)
    cleaned = clean_track(kept, config, length_m, ship_type)
    path = simplify(cleaned, max_points)
    return {
        "positions": len(kept),
        "first_ts": kept[0][0] if kept else None,
        "last_ts": kept[-1][0] if kept else None,
        "distance_km": round(distance_km(cleaned), 3),
        "cleaned_track": path,
    }
