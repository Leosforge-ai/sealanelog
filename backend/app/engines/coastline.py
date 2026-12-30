"""The GSHHG coastline as segments, for an exact margin test. Coordinates are ``[lon, lat]``.

roaring-landmask answers land from GSHHG polygons (its ``Shapes``, the same polygons as WKB).
Land within a distance of a straight join either has a polygon boundary within that distance or
covers the whole join; so the boundary, sampled every ``SAMPLE_KM`` and tested out to the
distance plus half that spacing, finds every point of land that close, also a cape tip thinner
than any raster.

Kept for the life of the process: one array of the 9.6 million vertices (float64, 154 MB) and the
first vertex of each segment, grouped by tile (int32, 37 MB). Loaded once, under a lock, so
concurrent first uses share one load (``load`` is called at startup, before the writer runs).
"""

import struct
from math import ceil, floor
from threading import Lock

import numpy as np

# Tile size of the index (degrees). A segment is filed under every tile it passes through.
TILE_DEG = 0.25
# Spacing of the boundary samples (km); a boundary point lies within half of it of a sample.
SAMPLE_KM = 0.005
_KEY = 100_000

_lock = Lock()
_loaded = None


def _key(tx, ty):
    return tx * _KEY + ty


def _build():
    from roaring_landmask import LandmaskProvider, Shapes

    wkb = Shapes.wkb(LandmaskProvider.Gshhg)
    # One pass for the rings' offsets and sizes, then one copy of all vertices.
    rings = []
    offset = 5
    (polygons,) = struct.unpack_from("<I", wkb, offset)
    offset += 4
    for _ in range(polygons):
        offset += 5
        (count,) = struct.unpack_from("<I", wkb, offset)
        offset += 4
        for _ in range(count):
            (n,) = struct.unpack_from("<I", wkb, offset)
            rings.append((offset + 4, n))
            offset += 4 + 16 * n
    total = sum(n for _, n in rings)
    points = np.empty((total, 2))
    first = np.empty(total, bool)  # whether a vertex starts a segment (not a ring's last)
    at = 0
    for start, n in rings:
        points[at:at + n] = np.frombuffer(wkb, "<f8", n * 2, start).reshape(n, 2)
        first[at:at + n - 1] = True
        first[at + n - 1] = False
        at += n
    del wkb, rings
    x, y = np.ascontiguousarray(points[:, 0]), np.ascontiguousarray(points[:, 1])
    del points
    candidates = np.flatnonzero(first).astype(np.int32)
    del first
    # File each segment under its tile; a segment longer than half a tile also under every tile
    # its line passes through (sampled at half a tile), which the few long straight runs need.
    # In chunks, to keep the intermediate arrays small.
    key_parts, segment_parts, extra_keys, extra_segments = [], [], [], []
    for begin in range(0, len(candidates), 1 << 20):
        starts = candidates[begin:begin + (1 << 20)]
        sx, sy, ex, ey = x[starts], y[starts], x[starts + 1], y[starts + 1]
        keep = np.abs(ex - sx) <= 180  # links across the antimeridian are no coastline
        starts, sx, sy, ex, ey = starts[keep], sx[keep], sy[keep], ex[keep], ey[keep]
        span = np.maximum(np.abs(ex - sx), np.abs(ey - sy))
        short = span <= TILE_DEG / 2
        key_parts.append(_key(np.floor((sx + ex)[short] / 2 / TILE_DEG).astype(np.int64),
                              np.floor((sy + ey)[short] / 2 / TILE_DEG).astype(np.int64)))
        segment_parts.append(starts[short])
        for i in np.flatnonzero(~short):
            steps = int(ceil(span[i] / (TILE_DEG / 2)))
            f = np.arange(steps + 1) / steps
            tiles = set(zip(
                np.floor((sx[i] + (ex[i] - sx[i]) * f) / TILE_DEG).astype(int).tolist(),
                np.floor((sy[i] + (ey[i] - sy[i]) * f) / TILE_DEG).astype(int).tolist(),
                strict=True))  # fmt: skip
            for tx, ty in tiles:
                extra_keys.append(_key(tx, ty))
                extra_segments.append(starts[i])
    del candidates
    keys = np.concatenate([*key_parts, np.array(extra_keys, np.int64)])
    segments = np.concatenate([*segment_parts, np.array(extra_segments, np.int32)])
    del key_parts, segment_parts
    order = np.argsort(keys, kind="stable")
    keys, segments = keys[order], segments[order]
    del order
    tiles, begins = np.unique(keys, return_index=True)
    ends = np.append(begins[1:], len(keys))
    del keys
    index = {int(k): (int(b), int(e)) for k, b, e in zip(tiles, begins, ends, strict=True)}
    return x, y, segments, index


def load():
    """The coastline, loaded on first use; concurrent first uses wait for one load."""
    global _loaded
    if _loaded is None:
        with _lock:
            if _loaded is None:
                _loaded = _build()
    return _loaded


def release() -> bool:
    """Drop the coastline (about 0.3 GB); the next use loads it again."""
    global _loaded
    with _lock:
        had = _loaded is not None
        _loaded = None
        return had


def near(a, b):
    """First vertices of the coastline segments filed in the tiles along the join ``a``-``b`` and
    their neighbours (a tile is far wider than the margin)."""
    x, y, segments, index = load()
    length = max(abs(b[0] - a[0]), abs(b[1] - a[1]))
    steps = max(1, ceil(length / (TILE_DEG / 2)))
    keys = set()
    for i in range(steps + 1):
        px, py = a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps
        tx, ty = floor(px / TILE_DEG), floor(py / TILE_DEG)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                keys.add(_key(tx + dx, ty + dy))
    found = [index[k] for k in keys if k in index]
    if not found:
        return np.empty(0, np.int32)
    return np.unique(np.concatenate([segments[b:e] for b, e in found]))


def samples(a, b, reach_km):
    """Points of the coastline near a join, at most ``SAMPLE_KM`` apart along each segment."""
    x, y, _, _ = load()
    s = near(a, b)
    if not len(s):
        return np.empty(0), np.empty(0)
    x1, y1, x2, y2 = x[s], y[s], x[s + 1], y[s + 1]
    pad_y = reach_km / 111.2
    lat = min(89.0, max(abs(a[1]), abs(b[1])) + pad_y)
    pad_x = reach_km / (111.2 * max(0.01, np.cos(np.radians(lat))))
    keep = ((np.minimum(x1, x2) <= max(a[0], b[0]) + pad_x)
            & (np.maximum(x1, x2) >= min(a[0], b[0]) - pad_x)
            & (np.minimum(y1, y2) <= max(a[1], b[1]) + pad_y)
            & (np.maximum(y1, y2) >= min(a[1], b[1]) - pad_y))  # fmt: skip
    x1, y1, x2, y2 = x1[keep], y1[keep], x2[keep], y2[keep]
    if not len(x1):
        return x1, y1
    km = np.hypot((x2 - x1) * 111.2 * np.cos(np.radians(y1)), (y2 - y1) * 111.2)
    n = np.maximum(1, np.ceil(km / SAMPLE_KM)).astype(np.int64)
    which = np.repeat(np.arange(len(x1)), n + 1)
    start = np.repeat(np.cumsum(n + 1) - (n + 1), n + 1)
    f = (np.arange(len(which)) - start) / n[which]
    return x1[which] + (x2[which] - x1[which]) * f, y1[which] + (y2[which] - y1[which]) * f
