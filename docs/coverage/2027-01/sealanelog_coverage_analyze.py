# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "scipy", "shapely>=2", "pyproj", "cartopy", "duckdb>=1.4", "pyshp"]
# ///
"""SeaLaneLog coverage study, step 2: estimate receiver areas, find shadow areas, write numbers.

Input: the CSV tables of sealanelog_coverage_extract.py (no MMSI, no vessel data).
Output: coverage_stats.json and a pickle with the layers the renderer draws.

    uv run sealanelog_coverage_analyze.py --cache <extract dir> --assets <asset dir> --out <dir>
"""
from __future__ import annotations

import argparse
import json
import pickle
from pathlib import Path

import duckdb
import numpy as np
import pyproj
import shapely
import shapely.ops
from scipy import ndimage
from scipy.spatial import cKDTree

import sealanelog_coverage_common as C

RECV_MIN = 20  # positions in a 0.5 degree cell for "we receive here"
GAP_EVID_MIN = 3  # distinct gaps crossing a 0.5 degree cell before it counts as traffic evidence
SAMPLE_KM = 25.0
SNAP_KM = 55.0  # receiver markers are snapped to a grid of this size (never finer than ~50 km)
CELLS = C.CELL
SRC_OW = "openwaters_personal"
PEAK_SEP_KM = 70.0  # two estimated receiver areas are at least this far apart
PEAK_MIN_POS = 3000  # positions within 20 km of a peak before it counts as a receiver area
CORRIDOR_DEG = 0.9  # shadow corridor half-width, about 100 km
ASSIGN_KM = 150.0  # a cell is explained by the nearest peak within this distance

# (name, short map label, lon0, lon1, lat0, lat1); first matching frame wins, so order matters
SECTORS = [
    ("Gulf of Guinea and Angola coast", "Gulf of Guinea", -12, 15, -30, 6),
    ("South Atlantic, Brazil to Africa", "South Atlantic", -46, -12, -36, 6),
    ("Canaries to Cape Verde and West Africa", "West Africa", -28, -8, 6, 31),
    ("Central North Atlantic crossing", "North Atlantic", -62, -12, 37, 60),
    ("Western approaches and Bay of Biscay", "Bay of Biscay", -14, -1, 43, 51),
    ("Norwegian Sea and Barents approaches", "Norwegian Sea", -12, 36, 62, 78),
    ("Eastern Mediterranean and Levant", "East Med", 20, 37, 29, 38),
    ("Central Mediterranean and Ionian Sea", "Central Med", 8, 20, 30, 41),
    ("Western Mediterranean and Alboran Sea", "West Med", -6, 8, 34, 44),
    ("Black Sea", "Black Sea", 27, 42, 41, 47),
    ("Cape of Good Hope and Agulhas", "Cape route", 15, 42, -42, -25),
    ("Southwest Indian Ocean", "SW Indian Ocean", 42, 95, -42, -5),
    ("Red Sea and Gulf of Aden", "Red Sea / Aden", 32, 52, 11, 30),
    ("Arabian Sea and Gulf of Oman", "Arabian Sea", 52, 78, 5, 27),
    ("Bay of Bengal and Andaman Sea", "Bay of Bengal", 78, 99, 2, 23),
    ("Malacca Strait to South China Sea", "Malacca / SCS", 99, 119, -8, 23),
    ("East China Sea, Korea and Japan", "East China Sea", 119, 146, 20, 46),
    ("Caribbean Sea", "Caribbean", -90, -60, 8, 24),
    ("Gulf of Mexico", "Gulf of Mexico", -98, -80, 18, 31),
    ("US East Coast offshore and Newfoundland", "US East Coast", -82, -52, 24, 48),
    ("US and Canada West Coast offshore", "US West Coast", -135, -115, 30, 52),
    ("Pacific coast of South America", "Pacific S America", -90, -70, -45, 6),
    ("North Pacific crossing", "North Pacific", 147, -135, 28, 58),
    ("Tasman Sea, Coral Sea and Australia", "Tasman / Coral Sea", 110, 180, -48, -9),
]


def eq_area(geom) -> float:
    """Area in km2 of a lon/lat geometry (Equal Earth is equal-area), centred on the geometry."""
    lon0 = float(geom.centroid.x)
    tr = pyproj.Transformer.from_crs("EPSG:4326", f"+proj=eqearth +lon_0={lon0} +R=6371008.8", always_xy=True)
    return shapely.area(shapely.transform(geom, lambda c: np.column_stack(tr.transform(c[:, 0], c[:, 1])))) / 1e6


def wrap_lon(geom):
    """Fold a geometry that runs past +-180 back into [-180, 180]."""
    from shapely import affinity

    parts = [shapely.intersection(geom, shapely.box(-180, -90, 180, 90))]
    east = shapely.intersection(geom, shapely.box(180, -90, 540, 90))
    west = shapely.intersection(geom, shapely.box(-540, -90, -180, 90))
    if not east.is_empty:
        parts.append(affinity.translate(east, xoff=-360))
    if not west.is_empty:
        parts.append(affinity.translate(west, xoff=360))
    return shapely.union_all(parts)


def box_names() -> list[str]:
    import re

    src = (C.REPO / "backend/app/ingestion/presets.py").read_text()
    body = src[src.index("GLOBAL_PORTS_WIDE = ("):src.index("GLOBAL_PORTS_WIDE_WEIGHTS")]
    return [m.group(1).strip() for m in re.finditer(r"^\s*\([^)]*\),\s*#\s*(.+)$", body, re.M)]


def cell_half(lat, lon):
    return np.floor(np.asarray(lat) * 2).astype(int), np.floor(np.asarray(lon) * 2).astype(int)


def to_unit(lat, lon):
    la, lo = np.radians(lat), np.radians(lon)
    return np.column_stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)])


def chord_to_km(c):
    return 2 * 6371.0088 * np.arcsin(np.clip(c / 2, 0, 1))


def weighted_quantiles(x, w, qs):
    o = np.argsort(x)
    x, w = x[o], w[o]
    cw = np.cumsum(w) / w.sum()
    return [float(x[min(np.searchsorted(cw, q), len(x) - 1)]) for q in qs]


def build_stats(layers, table, shadows, receivers, networks, box_rows, silent_boxes, silent_ports,
                ports_rec, far_regions, ow_total, ow_outside, box_area, n_boxes, meta, e_recv,
                e_kind_gap, e_kind_lane, e_kind_port, seg, filled, tot_filled_km, legs, inwin):
    lane_pts = layers["lane_pts"]
    recv_tab = {}
    hl, ho = None, None
    lanes = {}
    gl, gp = layers["glat"], layers["gpos"]
    half = {}
    for la, lo, p in zip(gl, layers["glon"], gp, strict=True):
        k = (int(np.floor(la * 2)) + 400) * 1000 + int(np.floor(lo * 2)) + 400
        half[k] = half.get(k, 0.0) + p
    for name, (la, lo) in lane_pts.items():
        k = (np.floor(la * 2).astype(int) + 400) * 1000 + np.floor(lo * 2).astype(int) + 400
        got = np.array([half.get(int(v), 0.0) >= RECV_MIN for v in k])
        lanes[name] = dict(sample_points=int(len(la)), share_received=float(got.mean()),
                           length_km_sampled=float(len(la) * SAMPLE_KM))
    win = inwin
    gf = legs["gap_fill"][win]
    has_gap = legs["has_gap"][win]
    ev = layers["evidence"]
    top_cost = sorted(shadows, key=lambda d: -d["gold_filled_km"])[:3]
    for d in shadows:
        d["top3_by_product_cost"] = d in top_cost
    return dict(
        product="SeaLaneLog",
        period=dict(
            positions_from=meta["silver_from"], positions_to=meta["silver_to"], days=16,
            legs_window=layers["legs_window"],
            note="Silver positions 2026-12-14 to 2026-12-29 (the whole Silver history, it starts 2026-12-14; "
                 "backup taken 2026-12-29 22:35 UTC, API stopped, so no load on the live service). "
                 "Gold legs 2026-12-01 to 2026-12-29; leg statistics use legs departing 2026-12-15 to 2026-12-28."),
        positions_used=int(meta["silver_rows"]), ships=int(meta["silver_ships"]),
        sources=meta["sources"], grid=dict(extract_cell_deg=0.05, evidence_cell_deg=0.5,
                                           display_cell_deg=0.25,
                                           receiver_snap_km=SNAP_KM),
        thresholds=dict(track_gap_h=GAP_MIN_H if False else 3.0, track_gap_min_km=15.0,
                        track_gap_min_implied_kn=3.0, reception_min_positions_per_cell=RECV_MIN,
                        gap_evidence_min_crossings=GAP_EVID_MIN, sample_km=SAMPLE_KM,
                        peak_separation_km=PEAK_SEP_KM, peak_min_positions_20km=PEAK_MIN_POS),
        receiver_field="None: the feeds carry no receiver or station field, and our schema stores none.",
        subscription=dict(open_waters_boxes=n_boxes, box_area_sq_deg=box_area, limit_sq_deg=400,
                          open_waters_positions=int(ow_total),
                          open_waters_positions_outside_boxes=int(ow_outside),
                          share_inside_boxes=float(1 - ow_outside / ow_total),
                          silent_boxes=silent_boxes,
                          national_feeds="Digitraffic (Fintraffic, Finland/Baltic) and BarentsWatch (Norway) "
                                         "are whole-area national feeds, not boxes."),
        networks=networks, far_offshore_positions_over_200km_from_coast=far_regions,
        receivers=dict(
            count=len(receivers),
            by_region={nm: sum(1 for r in receivers if r["region"] == i) for i, nm in enumerate(C.REGIONS)},
            p50_km_median=float(np.median([r["p50_km"] for r in receivers])),
            p95_km_median=float(np.median([r["p95_km"] for r in receivers])),
            p95_km_p90=float(np.quantile([r["p95_km"] for r in receivers], 0.9)),
            edge_limited=int(sum(r["edge_limited"] for r in receivers)),
            list=[dict(lat=round(r["lat"], 1), lon=round(r["lon"], 1), region=C.REGIONS[r["region"]],
                       positions=r["positions"], p50_km=round(r["p50_km"], 1), p95_km=round(r["p95_km"], 1),
                       p99_km=round(r["p99_km"], 1), edge_limited=r["edge_limited"])
                  for r in sorted(receivers, key=lambda r: -r["positions"])]),
        evidence=dict(
            cells=int(len(e_recv)), cells_with_reception=int(e_recv.sum()),
            share_with_reception=float(e_recv.mean()),
            gap_cells=int(e_kind_gap.sum()), share_gap_cells_with_reception=float(e_recv[e_kind_gap].mean()),
            lane_cells=int(e_kind_lane.sum()), share_lane_cells_with_reception=float(e_recv[e_kind_lane].mean()),
            port_cells=int(e_kind_port.sum()), share_port_cells_with_reception=float(e_recv[e_kind_port].mean())),
        lanes=lanes,
        regions=table,
        legs=dict(window_legs=int(win.sum()), with_gap=int(has_gap.sum()),
                  share_with_gap=float(has_gap.mean()),
                  gap_filled=int(((gf != "none") & (gf != "not_repaired")).sum()),
                  share_gap_filled=float(((gf != "none") & (gf != "not_repaired")).mean()),
                  gap_unrepaired=int((gf == "not_repaired").sum()),
                  mean_ais_coverage_pct=float(legs["ais_coverage_pct"][win].mean()),
                  gold_segments_filled=int(filled.sum()), gold_segments_unrepaired=int((~filled).sum()),
                  gold_filled_km_total=tot_filled_km),
        shadows=[{k: v for k, v in d.items() if k != "wkt"} for d in shadows],
        ports=dict(large_medium=len(ports_rec),
                   without_positions_within_25km=len(silent_ports),
                   large_without_positions=[p for p in silent_ports if p["size"] == "L"][:30],
                   medium_without_positions_count=sum(1 for p in silent_ports if p["size"] == "M")),
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", required=True)
    ap.add_argument("--assets", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    cache, assets, out = Path(a.cache), Path(a.assets), Path(a.out)
    meta = json.loads((cache / "meta.json").read_text())
    con = duckdb.connect()
    rd = lambda n: con.execute(f"select * from read_csv('{cache / n}')").fetchnumpy()  # noqa: E731

    # ----------------------------------------------------------------- grid, land, coast distance
    g = rd("grid.csv")
    glat = (g["lat_i"] + 0.5) / CELLS
    glon = (g["lon_i"] + 0.5) / CELLS
    gpos = g["positions"].astype(float)
    gsrc = g["source"]
    print("grid cells", len(glat))

    land = shapely.union_all(C.ne_geoms("ne_10m_land", assets))
    shapely.prepare(land)
    coast_pts = []
    for geom in C.ne_geoms("ne_10m_coastline", assets):
        for part in getattr(geom, "geoms", [geom]):
            xy = np.asarray(part.coords)
            coast_pts.append(xy[:, :2])
    coast_pts = np.vstack(coast_pts)
    tree = cKDTree(to_unit(coast_pts[:, 1], coast_pts[:, 0]))
    d, _ = tree.query(to_unit(glat, glon))
    gcoast = chord_to_km(d)
    gland = shapely.contains_xy(land, glon, glat)
    greg = C.region_of(glat, glon)

    # ----------------------------------------------------------------- 0.5 degree reception
    hl, ho = cell_half(glat, glon)
    key = (hl + 400) * 1000 + (ho + 400)
    uk, inv = np.unique(key, return_inverse=True)
    recv_pos = np.bincount(inv, weights=gpos)
    recv_ships = np.zeros(len(uk))
    np.maximum.at(recv_ships, inv, g["ships"])
    recv = dict(zip(uk.tolist(), recv_pos.tolist(), strict=True))

    def received(lat, lon):
        hla, hlo = cell_half(lat, lon)
        k = (hla + 400) * 1000 + (hlo + 400)
        return np.array([recv.get(int(v), 0.0) for v in k])

    # ----------------------------------------------------------------- gap evidence
    gaps = rd("gaps.csv")
    seg = rd("gold_segments.csv")
    geod = pyproj.Geod(ellps="sphere")

    def sample(lat0, lon0, lat1, lon1):
        pts_lat, pts_lon, gid = [], [], []
        km = C.haversine_km(lat0, lon0, lat1, lon1)
        for i in range(len(km)):
            n = max(1, int((km[i] - 30) / SAMPLE_KM))
            if km[i] < 60:
                n = 1
            pts = geod.npts(lon0[i], lat0[i], lon1[i], lat1[i], n + 2)[1:-1] if n > 1 else \
                geod.npts(lon0[i], lat0[i], lon1[i], lat1[i], 3)[1:2]
            for lo, la in pts:
                pts_lat.append(la)
                pts_lon.append(lo)
                gid.append(i)
        return np.array(pts_lat), np.array(pts_lon), np.array(gid)

    s_la, s_lo, s_id = sample(gaps["lat0"], gaps["lon0"], gaps["lat1"], gaps["lon1"])
    on_land = shapely.contains_xy(land, s_lo, s_la)
    print("gap sample points", len(s_la), "on land", int(on_land.sum()))

    # Gold segments with no matching silver gap (shorter gaps) are extra evidence
    def kf(t, la, lo):
        return [(str(x)[:19], round(float(y), 4), round(float(z), 4)) for x, y, z in zip(t, la, lo, strict=True)]

    have = set(kf(gaps["t0"], gaps["lat0"], gaps["lon0"]))
    extra = np.array([k not in have for k in kf(seg["t0"], seg["lat0"], seg["lon0"])])
    print("gold segments", len(extra), "not in silver gaps", int(extra.sum()))
    e_la, e_lo, e_id = sample(seg["lat0"][extra], seg["lon0"][extra], seg["lat1"][extra], seg["lon1"][extra])
    e_land = shapely.contains_xy(land, e_lo, e_la) if len(e_la) else np.zeros(0, bool)

    # cell x gap crossings (distinct gap per cell)
    def crossings(la, lo, gid, land_mask):
        m = ~land_mask
        hla, hlo = cell_half(la[m], lo[m])
        k = (hla + 400) * 1000 + (hlo + 400)
        pairs = np.unique(np.column_stack([k, gid[m]]), axis=0)
        cnt = {}
        for kk in pairs[:, 0]:
            cnt[int(kk)] = cnt.get(int(kk), 0) + 1
        return cnt

    cross = crossings(s_la, s_lo, s_id, on_land)
    for k, v in crossings(e_la, e_lo, e_id + 10**6, e_land).items():
        cross[k] = cross.get(k, 0) + v

    # reference lanes
    lane_cells: dict[str, list[int]] = {}
    lane_pts = {}
    for name, wp in C.LANES.items():
        la_all, lo_all = [], []
        for (la0, lo0), (la1, lo1) in zip(wp[:-1], wp[1:], strict=True):
            km = C.haversine_km(la0, lo0, la1, lo1)
            n = max(2, int(km / SAMPLE_KM))
            pts = np.array(geod.npts(lo0, la0, lo1, la1, n))
            la_all.extend(pts[:, 1])
            lo_all.extend(pts[:, 0])
        la_all, lo_all = np.array(la_all), np.array(lo_all)
        m = ~shapely.contains_xy(land, lo_all, la_all)
        la_all, lo_all = la_all[m], lo_all[m]
        lane_pts[name] = (la_all, lo_all)
    # ----------------------------------------------------------------- ports L/M
    ports = rd("ports_lm.csv")

    # ----------------------------------------------------------------- evidence cells
    ev_cells: dict[int, set] = {}
    for k, v in cross.items():
        if v >= GAP_EVID_MIN:
            ev_cells.setdefault(k, set()).add("gap")
    for name, (la, lo) in lane_pts.items():
        hla, hlo = cell_half(la, lo)
        for v in np.unique((hla + 400) * 1000 + (hlo + 400)):
            ev_cells.setdefault(int(v), set()).add("lane")
    hla, hlo = cell_half(ports["latitude"], ports["longitude"])
    for v in np.unique((hla + 400) * 1000 + (hlo + 400)):
        ev_cells.setdefault(int(v), set()).add("port")

    ek = np.array(sorted(ev_cells))
    e_hla, e_hlo = ek // 1000 - 400, ek % 1000 - 400
    e_clat, e_clon = (e_hla + 0.5) / 2, (e_hlo + 0.5) / 2
    e_pos = np.array([recv.get(int(k), 0.0) for k in ek])
    e_recv = e_pos >= RECV_MIN
    e_reg = C.region_of(e_clat, e_clon)
    e_gapn = np.array([cross.get(int(k), 0) for k in ek])
    e_types = [ev_cells[int(k)] for k in ek]
    e_kind_gap = np.array(["gap" in t for t in e_types])
    e_kind_lane = np.array(["lane" in t for t in e_types])
    e_kind_port = np.array(["port" in t for t in e_types])
    cell_km2 = (55.6 * 55.6 * np.cos(np.radians(e_clat)))

    # ----------------------------------------------------------------- subscribed boxes
    boxes = C.load_boxes()
    box_area = sum((n - s) * (e - w) for s, w, n, e in boxes)
    ow = gsrc == SRC_OW
    box_rows = []
    in_any = np.zeros(len(glat), bool)
    for bi, (s, w, n, e) in enumerate(boxes):
        m = ow & (glat >= s) & (glat <= n) & (glon >= w) & (glon <= e)
        in_any |= m
        sea = m & ~gland
        ncell = int(round((n - s) * (e - w) * CELLS * CELLS))
        box_rows.append(dict(
            id=bi, south=s, west=w, north=n, east=e, positions=int(gpos[m].sum()),
            cells_with_reception=int(m.sum()), cells_total=ncell,
            region=int(C.region_of(np.array([(s + n) / 2]), np.array([(w + e) / 2]))[0]),
            sea_positions=int(gpos[sea].sum())))
    ow_total = gpos[ow].sum()
    ow_outside = gpos[ow & ~in_any].sum()

    # ----------------------------------------------------------------- receiver areas (Open Waters)
    # Greedy density-peak picking. Every Open Waters cell is explained by its nearest peak; a peak
    # is a site whose 20 km neighbourhood holds enough positions on enough days. Peaks are at least
    # PEAK_SEP_KM apart, so one area is not split into several markers.
    eq = pyproj.Transformer.from_crs("EPSG:4326", "+proj=eqearth +R=6371008.8", always_xy=True)
    oi = np.flatnonzero(ow)
    ou = to_unit(glat[oi], glon[oi])
    otree = cKDTree(ou)
    r20 = 2 * np.sin(20 / 6371.0088 / 2)
    sep = 2 * np.sin(PEAK_SEP_KM / 6371.0088 / 2)
    dens = np.array([gpos[oi][ix].sum() for ix in otree.query_ball_point(ou, r20)])
    alive = np.ones(len(oi), bool)
    peaks = []
    order = np.argsort(-dens)
    for j in order:
        if not alive[j] or dens[j] < PEAK_MIN_POS:
            continue
        peaks.append(j)
        for ix in otree.query_ball_point(ou[j], sep):
            alive[ix] = False
    print("peaks", len(peaks))
    pk = ou[peaks]
    dd, who = cKDTree(pk).query(ou)
    assign = np.where(chord_to_km(dd) <= ASSIGN_KM, who, -1)
    receivers = []
    for pi, j in enumerate(peaks):
        m = assign == pi
        if m.sum() < 8:
            continue
        ii = oi[m]
        # refine: density-weighted centroid of the assigned cells within 25 km of the peak
        near = C.haversine_km(glat[oi[j]], glon[oi[j]], glat[ii], glon[ii]) <= 25
        x, y = eq.transform(glon[ii][near], glat[ii][near])
        cx, cy = np.average(x, weights=gpos[ii][near]), np.average(y, weights=gpos[ii][near])
        tlon, tlat = eq.transform(cx, cy, direction="INVERSE")
        sx = np.round(cx / (SNAP_KM * 1000)) * SNAP_KM * 1000
        sy = np.round(cy / (SNAP_KM * 1000)) * SNAP_KM * 1000
        slon, slat = eq.transform(sx, sy, direction="INVERSE")
        dist = C.haversine_km(tlat, tlon, glat[ii], glon[ii])
        p50, p95, p99 = weighted_quantiles(dist, gpos[ii], [0.5, 0.95, 0.99])
        cd = gcoast[ii]
        tot = gpos[ii].sum()
        edge = np.zeros(len(ii), bool)
        for s_, w_, n_, e_ in boxes:
            la, lo = glat[ii], glon[ii]
            inb = (la >= s_) & (la <= n_) & (lo >= w_) & (lo <= e_)
            near_e = inb & ((la - s_ < 0.1) | (n_ - la < 0.1) | (lo - w_ < 0.1) | (e_ - lo < 0.1))
            edge |= near_e & ~gland[ii]
        edge_share = float(gpos[ii][edge].sum() / tot)
        receivers.append(dict(
            id=pi, lat=float(slat), lon=float(slon), positions=int(tot), cells=int(m.sum()),
            ships=int(g["ships"][ii].max()), days=int(g["n_days"][ii].max()),
            p50_km=p50, p95_km=p95, p99_km=p99,
            coast_p50_km=weighted_quantiles(cd, gpos[ii], [0.5])[0],
            coast_p95_km=weighted_quantiles(cd, gpos[ii], [0.95])[0],
            edge_limited=bool(edge_share >= 0.05), edge_share=edge_share,
            region=int(C.region_of(np.array([slat]), np.array([slon]))[0])))
    print("receiver areas", len(receivers))

    # national networks (not volunteer): reach measured from the coast
    networks = {}
    for src in ("digitraffic", "barentswatch", SRC_OW):
        m = (gsrc == src) & ~gland
        p = gpos[m]
        q = weighted_quantiles(gcoast[m], p, [0.5, 0.95, 0.99])
        networks[src] = dict(positions=int(gpos[gsrc == src].sum()), cells=int((gsrc == src).sum()),
                             coast_p50_km=q[0], coast_p95_km=q[1], coast_p99_km=q[2],
                             share_over_100km=float(p[gcoast[m] > 100].sum() / p.sum()),
                             share_over_200km=float(p[gcoast[m] > 200].sum() / p.sum()),
                             share_over_400km=float(p[gcoast[m] > 400].sum() / p.sum()))
    far = ow & ~gland & (gcoast > 200)
    far_regions = {C.REGIONS[i]: int(gpos[far & (greg == i)].sum()) for i in range(len(C.REGIONS))}
    far_inside = int(gpos[far & in_any].sum())

    # ----------------------------------------------------------------- shadow areas
    # Hand-drawn sector frames (lon0, lon1, lat0, lat1; lon0 > lon1 wraps the antimeridian) give the
    # areas their names. The shape inside a frame comes from evidence only: cells that track gaps or
    # reference lanes cross, and where we hold almost no positions. First frame that matches wins.
    shadow_cells = ~e_recv & (e_kind_gap | e_kind_lane)
    sec_idx = np.full(len(ek), -1)
    for si, (nm, _lbl, lo0, lo1, la0, la1) in enumerate(SECTORS):
        inlon = (e_clon >= lo0) & (e_clon <= lo1) if lo0 <= lo1 else (e_clon >= lo0) | (e_clon <= lo1)
        msk = (sec_idx < 0) & inlon & (e_clat >= la0) & (e_clat <= la1)
        sec_idx[msk] = si

    def sector_of(lat, lon):
        lat, lon = np.asarray(lat, float), np.asarray(lon, float)
        idx = np.full(lat.shape, -1)
        for si, (nm, _l, lo0, lo1, la0, la1) in enumerate(SECTORS):
            inlon = (lon >= lo0) & (lon <= lo1) if lo0 <= lo1 else (lon >= lo0) | (lon <= lo1)
            idx[(idx < 0) & inlon & (lat >= la0) & (lat <= la1)] = si
        return idx

    # midpoints of gaps and Gold gap segments
    def midpoints(la0, lo0, la1, lo1):
        out = np.array([geod.npts(lo0[i], la0[i], lo1[i], la1[i], 1)[0] for i in range(len(la0))])
        return out[:, 1], out[:, 0]

    gm_la, gm_lo = midpoints(gaps["lat0"], gaps["lon0"], gaps["lat1"], gaps["lon1"])
    sm_la, sm_lo = midpoints(seg["lat0"], seg["lon0"], seg["lat1"], seg["lon1"])
    g_sec, s_sec = sector_of(gm_la, gm_lo), sector_of(sm_la, sm_lo)
    g_reg, s_reg = C.region_of(gm_la, gm_lo), C.region_of(sm_la, sm_lo)
    filled = seg["method"] == "sea_route_shortest"
    tot_filled_km = float(seg["filled_km"][filled].sum())
    box_sets = [shapely.box(w, s_, e, n_) for s_, w, n_, e in boxes]
    box_union = shapely.union_all(box_sets)
    land50 = shapely.union_all(C.ne_geoms("ne_50m_land", assets))
    shapely.prepare(land50)
    recv_cells = [k for k, v in recv.items() if v >= RECV_MIN]
    recv_union = shapely.union_all([shapely.box(((k % 1000) - 400) / 2, ((k // 1000) - 400) / 2,
                                                ((k % 1000) - 400) / 2 + .5, ((k // 1000) - 400) / 2 + .5)
                                    for k in recv_cells])
    shadows = []
    for si, (nm, lbl, lo0, lo1, la0, la1) in enumerate(SECTORS):
        m = (sec_idx == si) & shadow_cells
        if m.sum() < 3:
            continue
        cells = [shapely.box(e_clon[i] - .25, e_clat[i] - .25, e_clon[i] + .25, e_clat[i] + .25)
                 for i in np.flatnonzero(m)]
        # corridor: everything within CORRIDOR_DEG of an unreceived evidence cell, minus land and
        # minus cells where we do receive; size is the area of this corridor
        geom = shapely.union_all(cells).buffer(CORRIDOR_DEG)
        geom = shapely.difference(geom, land50)
        geom = shapely.difference(geom, recv_union)
        geom = shapely.make_valid(geom).simplify(0.05)
        parts = [g_ for g_ in getattr(geom, "geoms", [geom]) if g_.geom_type == "Polygon" and eq_area(g_) > 5000]
        geom = shapely.MultiPolygon(parts) if parts else shapely.Polygon()
        if geom.is_empty:
            continue
        km2 = float(eq_area(geom))
        geom = wrap_lon(geom)
        gm = g_sec == si
        sm = s_sec == si
        inside_boxes = float(shapely.area(shapely.intersection(geom, box_union)) / max(geom.area, 1e-9))
        gl = [e for e, k in zip(e_gapn[m], np.flatnonzero(m), strict=True)]
        shadows.append(dict(
            sector=si, name=nm, label=lbl, km2=km2, cells=int(m.sum()), wkt=geom.wkt,
            evidence_gap_cells=int((m & e_kind_gap).sum()), evidence_lane_only_cells=int((m & ~e_kind_gap & e_kind_lane).sum()),
            centroid=[float(geom.representative_point().y), float(geom.representative_point().x)],
            region=int(C.region_of(np.array([geom.centroid.y]), np.array([geom.centroid.x]))[0]),
            gaps=int(gm.sum()), gap_median_h=float(np.median(gaps["dt_h"][gm])) if gm.any() else 0.0,
            gap_km=float(gaps["km"][gm].sum()),
            gold_segments=int(sm.sum()), gold_filled=int((sm & filled).sum()),
            gold_unrepaired=int((sm & ~filled).sum()),
            gold_filled_km=float(seg["filled_km"][sm & filled].sum()),
            share_of_filled_km=float(seg["filled_km"][sm & filled].sum() / tot_filled_km),
            share_in_subscribed_boxes=inside_boxes, max_gap_crossings=int(max(gl) if gl else 0),
            lanes=[n for n, (la, lo) in lane_pts.items()
                   if (sector_of(la, lo) == si).mean() > 0.1]))
    shadows.sort(key=lambda d: -d["km2"])

    # subscribed boxes with little or no reception, and large/medium ports without positions
    names = box_names()
    for r in box_rows:
        r["name"] = names[r["id"]]
    silent_boxes = [r for r in box_rows if r["positions"] < 1000]
    port_pos = []
    for lat, lon in zip(ports["latitude"], ports["longitude"], strict=True):
        port_pos.append(float(gpos[(np.abs(glat - lat) <= 0.25) & (np.abs(glon - lon) <= 0.25)].sum()))
    ports_rec = [dict(name=str(n), country=str(cc), size=str(sz), lat=float(la), lon=float(lo),
                      calls=int(c), positions_within_25km=p)
                 for n, cc, sz, la, lo, c, p in zip(
                     ports["name"], ports["country_code"], ports["harbor_size"], ports["latitude"],
                     ports["longitude"], ports["calls"], port_pos, strict=True)]
    in_box = np.array([bool(shapely.contains_xy(box_union, p["lon"], p["lat"])) for p in ports_rec])
    for p, ib in zip(ports_rec, in_box, strict=True):
        p["in_subscribed_box"] = bool(ib)
    silent_ports = [p for p in ports_rec if p["positions_within_25km"] < 50]

    # ----------------------------------------------------------------- legs by region
    legs = rd("legs.csv")
    dep = legs["departure_ts"].astype("datetime64[s]")
    inwin = (dep >= np.datetime64("2026-12-15T00:00:00")) & (dep < np.datetime64("2026-12-29T00:00:00"))
    lreg = C.region_of(legs["olat"], legs["olon"])

    # ----------------------------------------------------------------- per-region table
    seg_win = (np.array(seg["t0"], dtype="datetime64[s]") >= np.datetime64("2026-12-15T00:00:00"))
    table = []
    for i, nm in enumerate(C.REGIONS):
        me = e_reg == i
        mg = me & e_kind_gap
        ml = me & e_kind_lane
        rp = [r for r in receivers if r["region"] == i]
        w = np.array([r["positions"] for r in rp], float)
        mlg = inwin & (lreg == i)
        gpos_reg = float(gpos[greg == i].sum())
        row = dict(
            region=nm,
            evidence_cells=int(me.sum()), evidence_cells_received=int((me & e_recv).sum()),
            share_evidence_received=float((me & e_recv).sum() / me.sum()) if me.any() else None,
            gap_evidence_cells=int(mg.sum()),
            share_gap_evidence_received=float((mg & e_recv).sum() / mg.sum()) if mg.any() else None,
            lane_cells=int(ml.sum()),
            share_lane_received=float((ml & e_recv).sum() / ml.sum()) if ml.any() else None,
            positions=gpos_reg, cells_with_positions=int((greg == i).sum()),
            receiver_areas=len(rp),
            receiver_p50_km_median=float(np.median([r["p50_km"] for r in rp])) if rp else None,
            receiver_p95_km_median=float(np.median([r["p95_km"] for r in rp])) if rp else None,
            receiver_p50_km_weighted=weighted_quantiles(np.array([r["p50_km"] for r in rp]), w, [0.5])[0] if rp else None,
            receiver_p95_km_weighted=weighted_quantiles(np.array([r["p95_km"] for r in rp]), w, [0.5])[0] if rp else None,
            receiver_p95_km_max=float(max(r["p95_km"] for r in rp)) if rp else None,
            legs=int(mlg.sum()),
            legs_with_gap=int(legs["has_gap"][mlg].sum()),
            share_legs_with_gap=float(legs["has_gap"][mlg].mean()) if mlg.any() else None,
            legs_gap_filled=int((legs["gap_fill"][mlg] != "none").sum() - (legs["gap_fill"][mlg] == "not_repaired").sum()),
            share_legs_gap_filled=float(((legs["gap_fill"][mlg] != "none") & (legs["gap_fill"][mlg] != "not_repaired")).mean()) if mlg.any() else None,
            mean_ais_coverage_pct=float(legs["ais_coverage_pct"][mlg].mean()) if mlg.any() else None,
            gold_segments=int(((s_reg == i) & seg_win).sum()),
            gold_filled_km=float(seg["filled_km"][(s_reg == i) & seg_win & filled].sum()),
            track_gaps_3h=int((g_reg == i).sum()),
        )
        table.append(row)

    # ----------------------------------------------------------------- pickle
    layers = dict(
        meta=meta, glat=glat, glon=glon, gpos=gpos, gsrc=gsrc, gships=g["ships"], gdays=g["n_days"],
        gcoast=gcoast, gland=gland, greg=greg, boxes=boxes, box_rows=box_rows,
        receivers=receivers, networks=networks,
        gaps=dict(lat0=gaps["lat0"], lon0=gaps["lon0"], lat1=gaps["lat1"], lon1=gaps["lon1"],
                  km=gaps["km"], dt_h=gaps["dt_h"], method=gaps["gold_method"], reason=gaps["gold_reason"]),
        seg=dict(lat0=seg["lat0"], lon0=seg["lon0"], lat1=seg["lat1"], lon1=seg["lon1"],
                 method=seg["method"], reason=seg["reason"], direct_km=seg["direct_km"],
                 filled_km=seg["filled_km"], extra=extra),
        evidence=dict(clat=e_clat, clon=e_clon, pos=e_pos, recv=e_recv, reg=e_reg, gapn=e_gapn,
                      gap=e_kind_gap, lane=e_kind_lane, port=e_kind_port, km2=cell_km2),
        lane_pts=lane_pts, ports=ports,
        s_pts=dict(lat=s_la[~on_land], lon=s_lo[~on_land], gid=s_id[~on_land]),
        e_pts=dict(lat=e_la[~e_land], lon=e_lo[~e_land], gid=e_id[~e_land]),
        far=dict(regions=far_regions, inside=far_inside, total=int(gpos[far].sum())),
        ow=dict(total=int(ow_total), outside=int(ow_outside)),
        shadows=shadows, table=table, silent_boxes=silent_boxes, silent_ports=silent_ports,
        ports_rec=ports_rec, legs_window=["2026-12-15", "2026-12-29"],
        box_union_wkt=box_union.wkt,
    )
    with open(out / "analysis.pkl", "wb") as f:
        pickle.dump(layers, f)
    stats = build_stats(layers, table, shadows, receivers, networks, box_rows, silent_boxes,
                        silent_ports, ports_rec, far_regions, ow_total, ow_outside, box_area,
                        len(boxes), meta, e_recv, e_kind_gap, e_kind_lane, e_kind_port, seg, filled,
                        tot_filled_km, legs, inwin)
    (out / "coverage_stats.json").write_text(json.dumps(stats, indent=1, default=float))
    print("saved; evidence cells", len(ek), "received", int(e_recv.sum()))


if __name__ == "__main__":
    main()
