# /// script
# requires-python = ">=3.12"
# dependencies = ["mapbox-vector-tile", "numpy", "shapely>=2"]
# ///
"""Source coverage study, step 1: the source's own published coverage layer.

Open Waters publishes, with no token, a vector-tile layer of where its network heard vessels in the
last 7 complete days (H3 hexagons; days heard, vessels a day, number of stations, station ids).
https://ais.openwaters.io/v1/coverage/tiles.json  (documented at https://openwaters.io/api/ais/)

Input: a directory of tiles z/x/y saved as <x>_<y>.mvt (zoom 5). Fetch them one at a time,
identified by a User-Agent, far below the documented 600 requests a minute (see the notes).
Output: cells.json with one record per hexagon. Station ids are read to classify who heard the cell
(open government feed or volunteer) and are then dropped: no id or name is written.

    uv run sealanelog_source_tiles.py <tile dir> <out cells.json> [zoom]
"""
import glob
import json
import math
import re
import sys
from collections import defaultdict

import mapbox_vector_tile as mvt
import shapely
from shapely.geometry import shape
from shapely.ops import unary_union

OPEN_FEEDS = {"kystverket", "barentswatch", "digitraffic"}
GONE = {"aishub", "aisstream"}  # no longer supply Open Waters from 1 January 2027


def to_lonlat(z, x, y, px, py, ext):
    n = 2 ** z
    lon = (x + px / ext) / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + py / ext) / n))))
    return lon, lat


def main() -> None:
    tdir, out = sys.argv[1], sys.argv[2]
    z = int(sys.argv[3]) if len(sys.argv) > 3 else 5
    frag = defaultdict(list)
    props = {}
    for f in glob.glob(tdir + "/*.mvt"):
        x, y = map(int, re.match(r"(\d+)_(\d+)\.mvt", f.rsplit("/", 1)[-1]).groups())
        data = open(f, "rb").read()
        if not data:
            continue
        tile = mvt.decode(data, y_coord_down=True)
        for layer in tile.values():
            ext = layer.get("extent", 4096)
            for ft in layer["features"]:
                g = shape(ft["geometry"])
                g = shapely.transform(g, lambda c: [to_lonlat(z, x, y, px, py, ext) for px, py in c])
                frag[ft["id"]].append(g)
                props[ft["id"]] = ft["properties"]
    cells = []
    for cid, parts in frag.items():
        g = unary_union(parts)
        p = props[cid]
        ids = json.loads(p.get("station_ids") or "[]")
        feeds = sorted({i for i in ids if i in OPEN_FEEDS})
        gone = sorted({i for i in ids if i in GONE})
        other = [i for i in ids if i not in OPEN_FEEDS and i not in GONE]
        volunteers = len(other)  # any station:, udp:, mmsi:, peer: or other feed name; ids not kept
        c = g.centroid
        cells.append(dict(
            lon=round(c.x, 3), lat=round(c.y, 3), wkt=g.simplify(0.01).wkt,
            days=int(p.get("days", 0)), vessels=float(p.get("vessels", 0)),
            stations=int(p.get("stations", 0)), volunteers=volunteers, open_feeds=feeds,
            gone_feeds=gone, only_gone=bool(ids) and not feeds and not other))
    json.dump(cells, open(out, "w"))
    print(len(cells), "cells;", sum(c["only_gone"] for c in cells), "heard only by AISHub or aisstream.io")


if __name__ == "__main__":
    main()
