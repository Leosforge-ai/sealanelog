# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "scipy", "shapely>=2", "pyproj", "cartopy", "pyshp"]
# ///
"""Source coverage study, step 2: set the source's published coverage against ours.

Inputs: cells.json (sealanelog_source_tiles.py), analysis.pkl and coverage_stats.json of the first
study, the Natural Earth files, and a saved copy of the source's public /v1/stats.
Output: source_coverage_stats.json and source_layers.pkl (for the renderer).

    uv run sealanelog_source_analyze.py --cells <cells.json> --stats <ow_stats.json> \
        --analysis <dir of the first study> --assets <asset dir> --out <dir>
"""
from __future__ import annotations

import argparse
import json
import pickle
from pathlib import Path

import numpy as np
import pyproj
import shapely
import shapely.wkt
from scipy.spatial import cKDTree
from shapely import STRtree

import sealanelog_coverage_common as C

DARK_KM = 150.0  # beyond this distance from any coast no terrestrial receiver is expected to hear a ship
RECV_HEX_MIN = 100  # our positions inside a hexagon before we call it received by us
HEX_KM2 = 1770.0
PERSIST_DAYS = 4  # a hexagon counts as covered when heard on at least 4 of the 7 days


def to_unit(lat, lon):
    la, lo = np.radians(lat), np.radians(lon)
    return np.column_stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)])


def chord_km(c):
    return 2 * 6371.0088 * np.arcsin(np.clip(c / 2, 0, 1))


def eq_area_km2(geoms):
    tr = pyproj.Transformer.from_crs("EPSG:4326", "+proj=eqearth +R=6371008.8", always_xy=True)
    return np.array([shapely.area(shapely.transform(g, lambda c: np.column_stack(tr.transform(c[:, 0], c[:, 1])))) / 1e6
                     for g in geoms])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cells", required=True)
    ap.add_argument("--stats", required=True)
    ap.add_argument("--analysis", required=True)
    ap.add_argument("--assets", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    out = Path(a.out)
    L = pickle.load(open(Path(a.analysis) / "analysis.pkl", "rb"))
    S1 = json.loads((Path(a.analysis) / "coverage_stats.json").read_text())
    src_stats = json.loads(Path(a.stats).read_text())
    cells = json.load(open(a.cells))
    assets = Path(a.assets)

    # ---------------------------------------------------------------- coast distance and land
    coast = []
    for g in C.ne_geoms("ne_10m_coastline", assets):
        for part in getattr(g, "geoms", [g]):
            coast.append(np.asarray(part.coords)[:, :2])
    coast = np.vstack(coast)
    tree = cKDTree(to_unit(coast[:, 1], coast[:, 0]))

    def coast_km(lat, lon):
        d, _ = tree.query(to_unit(np.asarray(lat), np.asarray(lon)))
        return chord_km(d)

    land = shapely.union_all(C.ne_geoms("ne_50m_land", assets))
    shapely.prepare(land)

    # ---------------------------------------------------------------- hexagons
    polys = [shapely.wkt.loads(c["wkt"]) for c in cells]
    lat = np.array([c["lat"] for c in cells])
    lon = np.array([c["lon"] for c in cells])
    days = np.array([c["days"] for c in cells])
    vessels = np.array([c["vessels"] for c in cells])
    stations = np.array([c["stations"] for c in cells])
    vol = np.array([c["volunteers"] for c in cells])
    open_feed = np.array([bool(c["open_feeds"]) for c in cells])
    only_gone = np.array([c["only_gone"] for c in cells])
    area = eq_area_km2(polys)
    reg = C.region_of(lat, lon)
    ckm = coast_km(lat, lon)

    # our reception inside each hexagon (0.05 degree cells, all sources)
    pts = shapely.points(L["glon"], L["glat"])
    pt_tree = STRtree(pts)
    ours = np.zeros(len(polys))
    idx_h, idx_p = pt_tree.query(polys, predicate="contains")
    np.add.at(ours, idx_h, L["gpos"][idx_p])
    received = ours >= RECV_HEX_MIN

    box_union = shapely.wkt.loads(L["box_union_wkt"])
    shapely.prepare(box_union)
    in_box = np.array([box_union.intersection(p).area > 0.5 * p.area for p in polys])

    # classes: 0 published, current, received by us; 1 published, current, not used by us;
    # 2 heard only by feeds that ended on 1 January 2027
    # 4 heard on fewer than PERSIST_DAYS of the 7 days: passing traffic or a receiver on a moving boat,
    # not a fixed network footprint
    persistent = days >= PERSIST_DAYS
    cls = np.where(~persistent, 4, np.where(only_gone, 2, np.where(received, 0, 1)))

    # ---------------------------------------------------------------- terrestrial-dark sea
    res = 0.5
    gl = np.arange(-180 + res / 2, 180, res)
    ga = np.arange(-60 + res / 2, 84, res)
    LO, LA = np.meshgrid(gl, ga)
    lo_f, la_f = LO.ravel(), LA.ravel()
    sea = ~shapely.contains_xy(land, lo_f, la_f)
    dk = coast_km(la_f, lo_f)
    dark = sea & (dk > DARK_KM)
    dark_sq = [shapely.box(x - res / 2, y - res / 2, x + res / 2, y + res / 2) for x, y in zip(lo_f[dark], la_f[dark], strict=True)]
    dark_geom = shapely.union_all(dark_sq).simplify(0.05)

    # ---------------------------------------------------------------- evidence cells (first study)
    ev = L["evidence"]
    ev_sq = [shapely.box(x - .25, y - .25, x + .25, y + .25) for x, y in zip(ev["clon"], ev["clat"], strict=True)]
    hex_tree = STRtree(polys)
    ih, ie = hex_tree.query(ev_sq, predicate="intersects")  # (evidence idx, hex idx)
    best = np.full(len(ev_sq), 3)  # 3 = no persistent published cell
    for e_i, h_i in zip(ih, ie, strict=True):
        if cls[h_i] < 3:
            best[e_i] = min(best[e_i], cls[h_i])
    e_dark = np.array([shapely.contains_xy(dark_geom, x, y) for x, y in zip(ev["clon"], ev["clat"], strict=True)])
    e_reg = ev["reg"]
    ours_recv = ev["recv"]

    # ---------------------------------------------------------------- shadows against the source
    shadows = []
    cur_union = shapely.union_all([p for p, c in zip(polys, cls, strict=True) if c < 2])
    gone_union = shapely.union_all([p for p, c in zip(polys, cls, strict=True) if c == 2])
    for s in L["shadows"]:
        g = shapely.wkt.loads(s["wkt"])
        ga_ = eq_area_km2([g])[0]
        cur = eq_area_km2([shapely.intersection(g, cur_union)])[0]
        gone = eq_area_km2([shapely.intersection(g, gone_union)])[0]
        dk_a = eq_area_km2([shapely.intersection(g, dark_geom)])[0]
        shadows.append(dict(name=s["name"], label=s["label"], km2=ga_, published_now_share=cur / ga_,
                            only_ended_feeds_share=gone / ga_, beyond_terrestrial_share=dk_a / ga_,
                            gold_filled_km=s["gold_filled_km"], gold_filled=s["gold_filled"],
                            share_of_filled_km=s["share_of_filled_km"],
                            addressable_filled_km=s["gold_filled_km"] * cur / ga_))

    # ---------------------------------------------------------------- per region
    table = []
    for i, nm in enumerate(C.REGIONS):
        m = reg == i
        me = e_reg == i
        n_ev = int(me.sum())
        row = dict(
            region=nm, hexagons=int(m.sum()), published_km2=float(area[m & (cls < 2)].sum()), transient_km2=float(area[m & (cls == 4)].sum()),
            received_by_us_km2=float(area[m & (cls == 0)].sum()),
            published_not_used_km2=float(area[m & (cls == 1)].sum()),
            only_ended_feeds_km2=float(area[m & (cls == 2)].sum()),
            evidence_cells=n_ev,
            ev_received_by_us=float(ours_recv[me].mean()) if n_ev else None,
            ev_published_now=float((best[me] < 2).mean()) if n_ev else None,
            ev_only_ended_feeds=float((best[me] == 2).mean()) if n_ev else None,
            ev_no_published_cell=float((best[me] == 3).mean()) if n_ev else None,
            ev_beyond_terrestrial=float(e_dark[me].mean()) if n_ev else None,
            ev_no_cell_and_near_coast=float(((best[me] == 3) & ~e_dark[me]).mean()) if n_ev else None,
            volunteer_only_hexagons=int((m & (vol > 0) & ~open_feed & (cls < 2)).sum()),
            open_feed_hexagons=int((m & open_feed).sum()),
        )
        table.append(row)

    # ---------------------------------------------------------------- satellite / offshore check
    far = (ckm > DARK_KM) & (cls < 2)
    far_any = (ckm > DARK_KM) & (cls != 4)
    offshore = dict(
        hexagons_over_150km_from_coast=int(far_any.sum()),
        of_which_current=int(far.sum()),
        share_of_hexagons=float(far_any.mean()),
        transient_hexagons_over_150km=int(((ckm > DARK_KM) & (cls == 4)).sum()),
        transient_hexagons_total=int((cls == 4).sum()),
        by_feed={"open_government_feed": int((far_any & open_feed).sum()),
                 "volunteer_only": int((far_any & ~open_feed & (vol > 0)).sum()),
                 "only_ended_feeds": int((far_any & only_gone).sum())},
    )
    stats = dict(
        source="Open Waters AIS (aiscast), network coverage layer /v1/coverage/tiles.json",
        window=dict(first="2026-12-25", last="2026-12-31", days=7),
        hexagons=dict(total=len(cells), h3_resolution=4, mean_km2=float(area.mean()),
                      published_km2_total=float(area.sum()), persistent_km2=float(area[cls != 4].sum()),
                      current_km2=float(area[cls < 2].sum()),
                      received_by_us_km2=float(area[cls == 0].sum()),
                      published_not_used_km2=float(area[cls == 1].sum()),
                      only_ended_feeds_km2=float(area[cls == 2].sum()),
                      counts={"received_by_us": int((cls == 0).sum()), "published_not_used": int((cls == 1).sum()),
                              "only_ended_feeds": int((cls == 2).sum()), "transient": int((cls == 4).sum())},
                      transient_km2=float(area[cls == 4].sum()), persist_days=PERSIST_DAYS),
        in_our_boxes=dict(hexagons=int(in_box.sum()), share_received_by_us=float(received[in_box].mean())),
        offshore=offshore,
        terrestrial_dark=dict(km_threshold=DARK_KM, sea_km2=float(eq_area_km2([dark_geom])[0])),
        network=dict(
            volunteer_stations_active=src_stats["stations"]["volunteer_active"],
            volunteer_stations_seen_30d=src_stats["stations"]["volunteer_total"],
            vessels_last_24h=src_stats["vessels"]["last_24h"], vessels_last_7d=src_stats["vessels"]["last_7d"],
            events_last_7d=src_stats["events"]["last_7d"],
            events_by_source_7d={k: v["events"]["last_7d"] for k, v in src_stats["sources"].items()},
            stats_time=src_stats["time"]),
        regions=table, shadows=shadows,
        evidence=dict(cells=len(ev_sq), received_by_us=float(ours_recv.mean()),
                      published_now=float((best < 2).mean()), only_ended_feeds=float((best == 2).mean()),
                      no_published_cell=float((best == 3).mean()),
                      beyond_terrestrial=float(e_dark.mean())),
    )
    (out / "source_coverage_stats.json").write_text(json.dumps(stats, indent=1, default=float))
    lay = dict(cells=[dict(wkt=c["wkt"], cls=int(k), days=int(d), vessels=float(v), stations=int(s),
                           volunteer=int(vv), open_feed=bool(o), lat=c["lat"], lon=c["lon"], in_box=bool(b), ckm=float(ck))
                      for c, k, d, v, s, vv, o, b, ck in zip(cells, cls, days, vessels, stations, vol, open_feed, in_box, ckm, strict=True)],
               dark_wkt=dark_geom.wkt, shadows=shadows)
    pickle.dump(lay, open(out / "source_layers.pkl", "wb"))
    print(json.dumps(stats["hexagons"], indent=1)); print(json.dumps(stats["evidence"], indent=1))
    print(json.dumps(offshore)); print(stats["in_our_boxes"])


if __name__ == "__main__":
    main()
