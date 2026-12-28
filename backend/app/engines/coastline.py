"""The GSHHG coastline as segments, for an exact margin test. Coordinates are ``[lon, lat]``.

roaring-landmask answers land from GSHHG polygons (its ``Shapes``, the same polygons as WKB).
Land within a distance of a straight join either has a polygon boundary within that distance or
covers the whole join; so the boundary, sampled every ``SAMPLE_KM`` and tested out to the
distance plus half that spacing, finds every point of land that close, also a cape tip thinner
than any raster. Kept for the life of the process (about 9.3 million segments, 0.4 GB).
"""

import struct
from functools import cache
from math import ceil, floor

import numpy as np

# Segment pieces are at most this long (degrees), and indexed on tiles of this size (degrees).
PIECE_DEG = 0.05
TILE_DEG = 0.25
# Spacing of the boundary samples (km); a boundary point lies within half of it of a sample.
SAMPLE_KM = 0.005


@cache
def segments():
    """Coastline segments sorted by tile: arrays x1, y1, x2, y2, and each tile's slice."""
    from roaring_landmask import LandmaskProvider, Shapes

    wkb = Shapes.wkb(LandmaskProvider.Gshhg)
    parts = []
    offset = 5
    (polygons,) = struct.unpack_from("<I", wkb, offset)
    offset += 4
    for _ in range(polygons):
        offset += 5
        (rings,) = struct.unpack_from("<I", wkb, offset)
        offset += 4
        for _ in range(rings):
            (n,) = struct.unpack_from("<I", wkb, offset)
            offset += 4
            ring = np.frombuffer(wkb, "<f8", n * 2, offset).reshape(n, 2)
            offset += 16 * n
            parts.append(np.hstack([ring[:-1], ring[1:]]))
    seg = np.concatenate(parts)
    seg = seg[np.abs(seg[:, 2] - seg[:, 0]) <= 180]
    # Split long segments (the polygons' straight runs) so that each fits a tile's neighbourhood.
    span = np.hypot(seg[:, 2] - seg[:, 0], seg[:, 3] - seg[:, 1])
    long = span > PIECE_DEG
    pieces = [seg[~long]]
    for x1, y1, x2, y2 in seg[long]:
        n = int(ceil(np.hypot(x2 - x1, y2 - y1) / PIECE_DEG))
        f = np.arange(n + 1) / n
        xs, ys = x1 + (x2 - x1) * f, y1 + (y2 - y1) * f
        pieces.append(np.stack([xs[:-1], ys[:-1], xs[1:], ys[1:]], axis=1))
    seg = np.concatenate(pieces)
    tx = np.floor((seg[:, 0] + seg[:, 2]) / 2 / TILE_DEG).astype(np.int64)
    ty = np.floor((seg[:, 1] + seg[:, 3]) / 2 / TILE_DEG).astype(np.int64)
    key = tx * 10_000 + ty
    order = np.argsort(key, kind="stable")
    seg, key = seg[order], key[order]
    tiles, starts = np.unique(key, return_index=True)
    ends = np.append(starts[1:], len(key))
    index = {int(k): (int(s), int(e)) for k, s, e in zip(tiles, starts, ends, strict=True)}
    return seg[:, 0].copy(), seg[:, 1].copy(), seg[:, 2].copy(), seg[:, 3].copy(), index


def near(a, b, reach_km):
    """Coastline segments that may come within ``reach_km`` of the straight join ``a``-``b``."""
    x1, y1, x2, y2, index = segments()
    # Tiles along the join, and their neighbours (a tile is far wider than the reach and holds
    # pieces whose midpoints lie in it, each at most half a piece from it).
    length = max(abs(b[0] - a[0]), abs(b[1] - a[1]))
    steps = max(1, ceil(length / (TILE_DEG / 2)))
    keys = set()
    for i in range(steps + 1):
        x, y = a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps
        cx, cy = floor(x / TILE_DEG), floor(y / TILE_DEG)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                keys.add((cx + dx) * 10_000 + cy + dy)
    found = [index[k] for k in keys if k in index]
    if not found:
        empty = np.empty(0)
        return empty, empty, empty, empty
    pick = np.concatenate([np.arange(s, e) for s, e in found])
    return x1[pick], y1[pick], x2[pick], y2[pick]


def samples(a, b, reach_km):
    """Points of the coastline near a join, at most ``SAMPLE_KM`` apart along each segment."""
    x1, y1, x2, y2 = near(a, b, reach_km)
    if not len(x1):
        return x1, y1
    pad_y = reach_km / 111.2 + PIECE_DEG
    lat = max(abs(a[1]), abs(b[1])) + pad_y
    pad_x = reach_km / (111.2 * max(0.01, np.cos(np.radians(min(89.0, lat))))) + PIECE_DEG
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
