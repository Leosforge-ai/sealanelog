# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "scipy", "shapely>=2", "pyproj", "cartopy", "matplotlib>=3.9", "pyshp",
#                 "fonttools", "brotli", "svgpath2mpl", "pillow", "duckdb>=1.4"]
# ///
"""SeaLaneLog coverage study, step 3: draw the maps (light and dark, master and LinkedIn crops).

    uv run sealanelog_coverage_render.py --analysis <dir with analysis.pkl> --assets <asset dir> \
        --out <image dir>
"""
from __future__ import annotations

import argparse
import json
import pickle
from pathlib import Path

import cartopy.crs as ccrs
import matplotlib
import numpy as np
import shapely
import shapely.wkt
from matplotlib import pyplot as plt
from matplotlib.collections import PolyCollection
from matplotlib.colors import LinearSegmentedColormap, LogNorm
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from PIL import Image

import sealanelog_coverage_common as C

matplotlib.use("Agg")
matplotlib.rcParams["hatch.linewidth"] = 0.45
PC = ccrs.PlateCarree()
LON0 = 10.0  # world view centre
WORLD_BIN = 1.0  # degrees: world view bins; the insets use 0.1
HEAD = "Host Grotesk"
BODY = "Atkinson Hyperlegible Next"

# Labels: number, label offset (dlon, dlat) from the area's representative point, alignment
OFFSETS = {  # label -> (dlon, dlat, side of the text: 1 right, -1 left)
    "North Pacific": (8, 7, 1), "North Atlantic": (-16, 5, 1), "Bay of Biscay": (-1, -3, -1),
    "East China Sea": (0, 2, -1), "Caribbean": (-2, 0, 1), "US East Coast": (0, 0, -1),
    "Malacca / SCS": (0, 0, 1), "Tasman / Coral Sea": (0, 0, 1),
}


def load(a):
    L = pickle.load(open(Path(a.analysis) / "analysis.pkl", "rb"))
    S = json.loads((Path(a.analysis) / "coverage_stats.json").read_text())
    return L, S


def pick_named(shadows):
    """The 12 named shadow areas: the largest by size, the three costliest to the product kept in."""
    by_size = sorted(shadows, key=lambda d: -d["km2"])
    costly = sorted(shadows, key=lambda d: -d["gold_filled_km"])[:3]
    named = by_size[:10]
    for c in costly:
        if c not in named:
            named.append(c)
    while len(named) > 12:
        drop = min((d for d in named if d not in costly), key=lambda d: d["km2"])
        named.remove(drop)
    named.sort(key=lambda d: -d["km2"])
    for i, d in enumerate(named, 1):
        d["n"] = i
    return named


def cells_agg(L, deg, min_pos=3):
    """Received positions per `deg` cell, all sources, as (lon0, lat0, positions)."""
    k = int(round(1 / deg))
    li = np.floor(L["glat"] * k).astype(np.int64)
    lj = np.floor(L["glon"] * k).astype(np.int64)
    key = (li + 2000) * 100000 + (lj + 40000)
    uk, inv = np.unique(key, return_inverse=True)
    pos = np.bincount(inv, weights=L["gpos"])
    la = (uk // 100000 - 2000) / k
    lo = (uk % 100000 - 40000) / k
    m = pos >= min_pos
    return lo[m], la[m], pos[m]


def quad_polys(proj, lon, lat, deg):
    x = np.stack([lon, lon + deg, lon + deg, lon], 1)
    y = np.stack([lat, lat, lat + deg, lat + deg], 1)
    pts = proj.transform_points(PC, x.ravel(), y.ravel())
    return pts[:, :2].reshape(-1, 4, 2)


def cmap_for(th):
    return LinearSegmentedColormap.from_list("sll", list(th["ramp"]))


def draw_base(ax, th, proj, assets, res, lw=0.35, borders=True):
    land = C.ne_geoms(f"ne_{res}_land", assets)
    ax.add_geometries(land, PC, facecolor=th["land"], edgecolor=th["coast"], linewidth=lw, zorder=2)
    if borders:
        b = C.ne_geoms(f"ne_{res}_admin_0_boundary_lines_land", assets)
        ax.add_geometries(b, PC, facecolor="none", edgecolor=th["border"], linewidth=lw * 0.8,
                          zorder=2.1)


def draw_density(ax, th, proj, lon, lat, pos, deg, norm, zorder=3):
    polys = quad_polys(proj, lon, lat, deg)
    pc = PolyCollection(polys, array=pos, cmap=cmap_for(th), norm=norm, linewidths=0.15,
                        antialiaseds=False, rasterized=True, zorder=zorder)
    pc.set_edgecolor("face")
    ax.add_collection(pc)
    return pc


def draw_boxes(ax, th, boxes, lw=0.6, z=4):
    for s, w, n, e in boxes:
        ax.plot([w, e, e, w, w], [s, s, n, n, s], transform=PC, color=th["box"], lw=lw, zorder=z,
                solid_joinstyle="miter")


def draw_gaps(ax, th, L, size=0.5, alpha=0.30):
    p = L["s_pts"]
    ax.scatter(p["lon"], p["lat"], transform=PC, s=size, c=th["ink2"], marker=".", linewidths=0,
               alpha=alpha, rasterized=True, zorder=4.5)


def halo(t, th, w=2.4):
    import matplotlib.patheffects as pe

    t.set_path_effects([pe.withStroke(linewidth=w, foreground=th["halo"])])
    return t


def draw_shadows(ax, th, named, label=True, fs=9, badge=None, lw=0.8, off=None, only=None):
    for d in named:
        if only and d["n"] not in only:
            continue
        g = shapely.wkt.loads(d["wkt"])
        ax.add_geometries([g], PC, facecolor=th["ink"] + "12", edgecolor=th["ink2"], hatch="///",
                          linewidth=0, zorder=5)
        ax.add_geometries([g], PC, facecolor="none", edgecolor=th["hatch"], linewidth=lw,
                          linestyle=(0, (5, 2.2)), zorder=5.1)


def label_shadow(ax, th, d, fs, badge_r=None, name=True, offset=(0, 0), side=1):
    import matplotlib.patheffects as pe

    lat, lon = d["centroid"]
    dx, dy = offset
    tr = PC._as_mpl_transform(ax)
    ax.annotate(f"{d['n']}", xy=(lon + dx, lat + dy), xycoords=tr, ha="center", va="center", fontsize=fs,
                family=HEAD, weight="bold", color=th["halo"], zorder=7,
                bbox=dict(boxstyle="circle,pad=0.25", fc=th["ink"], ec=th["halo"], lw=1.0))
    if name:
        ax.annotate(d["label"], xy=(lon + dx, lat + dy), xycoords=tr, xytext=(side * fs * 1.25, 0),
                    textcoords="offset points", ha="left" if side > 0 else "right", va="center", fontsize=fs * 0.95, family=BODY,
                    weight="bold", color=th["ink"], zorder=7,
                    path_effects=[pe.withStroke(linewidth=2.6, foreground=th["halo"])])


def draw_receivers(ax, th, recs, rings="all", ms=3.2, p95_only=False, lw=0.7):
    for r in recs:
        if rings != "none":
            for km, style, w in (
                    (100.0, (0, (1.2, 2.4)), lw * 0.7),
                    (r["p95_km"], (0, (5, 1.6, 1, 1.6)), lw),
                    (r["p50_km"], "-", lw * 1.5)):
                if p95_only and km not in (r["p95_km"],):
                    continue
                lo, la = C.geodesic_circle(r["lat"], r["lon"], km)
                ax.plot(lo, la, transform=PC, color=th["ink"], lw=w, linestyle=style, zorder=6,
                        solid_capstyle="butt", alpha=0.9)
    lo = [r["lon"] for r in recs]
    la = [r["lat"] for r in recs]
    ax.scatter(lo, la, transform=PC, marker="^", s=ms ** 2, c=th["accent"] if False else th["ink"],
               edgecolors=th["halo"], linewidths=0.5, zorder=8)


def proj_extent(ax, proj, lon0, lon1, lat0, lat1):
    """Set a view by a lon/lat frame, sampling its border so the whole frame fits."""
    t = np.linspace(0, 1, 60)
    lon = np.r_[lon0 + (lon1 - lon0) * t, np.full(60, lon1), lon1 - (lon1 - lon0) * t, np.full(60, lon0)]
    lat = np.r_[np.full(60, lat0), lat0 + (lat1 - lat0) * t, np.full(60, lat1), lat1 - (lat1 - lat0) * t]
    p = proj.transform_points(PC, lon, lat)
    ax.set_xlim(p[:, 0].min(), p[:, 0].max())
    ax.set_ylim(p[:, 1].min(), p[:, 1].max())


def scale_bar(ax, th, km, fs, loc=(0.04, 0.05)):
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    x = x0 + (x1 - x0) * loc[0]
    y = y0 + (y1 - y0) * loc[1]
    ax.plot([x, x + km * 1000], [y, y], color=th["ink"], lw=2.2, solid_capstyle="butt", zorder=9)
    for xx in (x, x + km * 1000):
        ax.plot([xx, xx], [y - (y1 - y0) * 0.012, y + (y1 - y0) * 0.012], color=th["ink"], lw=1.2, zorder=9)
    t = ax.text(x + km * 500, y + (y1 - y0) * 0.02, f"{km:g} km", ha="center", va="bottom", fontsize=fs,
                family=BODY, color=th["ink"], zorder=9)
    halo(t, th)


# --------------------------------------------------------------------------- figure parts
def fmt_int(n):
    return f"{int(round(n)):,}".replace(",", " ")


def headline(S):
    ships = f"{S['ships']:,}".replace(",", " ")
    return f"{S['positions_used'] / 1e6:.1f} million AIS positions from {ships} ships, 14 to 29 December 2026 (16 days)"


CREDIT = ("Data: Digitraffic / Fintraffic (CC BY 4.0); Norwegian Coastal Administration via BarentsWatch "
          "(NLOD); Open Waters volunteer receivers (CC0 receptions).  Basemap: Natural Earth (public domain).")


def footer_text(S):
    return [
        "Measured: received positions, track gaps of 3 h or more (over 15 km, 3 kn or faster), Gold legs stamped gap-filled.  "
        "Estimated: receiver areas. The feeds carry no receiver field, so they come from where reception peaks;",
        f"markers sit on a {S['grid']['receiver_snap_km']:.0f} km grid, never at a station. Rings: p50 solid, p95 dash-dot (range of received positions "
        "from the estimate; a lower bound, limited by where ships are and by the subscription box edge);",
        "dotted ring = 100 km radio-horizon reference (theory, not measured). Shadow areas: gap tracks and reference lanes cross them, but we receive almost nothing; "
        "hatching = evidence, not empty sea.",
    ]


def ramp_strip(fig, th, x, y, w, h, vmin, vmax, fs):
    """Continuous density ramp with direct end labels."""
    ax = fig.add_axes([x, y, w, h])
    grad = np.linspace(0, 1, 256)[None, :]
    ax.imshow(grad, aspect="auto", cmap=cmap_for(th), extent=[0, 1, 0, 1])
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_color(th["ink3"])
        sp.set_linewidth(0.6)
    return ax


def legend_panel(fig, th, rect, S, fs, vmin, vmax, compact=False):
    """Small legend with real glyphs; rows are evenly spaced."""
    x, y, w, h = rect
    ax = fig.add_axes([x, y, w, h])
    ax.set_axis_off()
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    n = 9
    ys = np.linspace(0.95, 0.03, n)
    lab = dict(fontsize=fs, family=BODY, color=th["ink"], va="center")
    ax.text(0.0, ys[0], "RECEIVED POSITIONS PER BIN", fontsize=fs * 0.85, family=HEAD, weight="bold",
            color=th["ink2"], va="center")
    ax.imshow(np.linspace(0, 1, 256)[None, :], extent=[0.0, 0.34, ys[1] - 0.025, ys[1] + 0.025], aspect="auto",
              cmap=cmap_for(th), zorder=2)
    ax.text(0.0, ys[2] + 0.02, f"{vmin:g}", **{**lab, "fontsize": fs * 0.9, "va": "top"})
    big = vmax / 1e6 if vmax >= 1e6 else vmax / 1e3
    ax.text(0.34, ys[2] + 0.02, f"{big:.1f} {'M' if vmax >= 1e6 else 'k'}+", **{**lab, "fontsize": fs * 0.9, "va": "top", "ha": "right"})
    ax.text(0.40, ys[1], "log scale, " + ("darker" if th["lockup"] == "light" else "lighter") + " = more", **{**lab, "color": th["ink2"], "fontsize": fs * 0.9})
    r = ys[3]
    ax.add_patch(Rectangle((0.0, r - 0.028), 0.1, 0.056, fill=False, ec=th["box"], lw=0.8))
    ax.text(0.14, r, "subscribed Open Waters box (140)", **lab)
    r = ys[4]
    ax.plot([0.05], [r], marker="^", ms=fs * 0.9, color=th["ink"], mec=th["halo"], mew=0.5, ls="none")
    ax.text(0.14, r, "estimated receiver area", **lab)
    r = ys[5]
    ax.plot([0.0, 0.1], [r, r], color=th["ink"], lw=1.6)
    ax.text(0.14, r, "p50 range of received positions", **lab)
    r = ys[6]
    ax.plot([0.0, 0.1], [r, r], color=th["ink"], lw=1.1, linestyle=(0, (5, 1.6, 1, 1.6)))
    ax.text(0.14, r, "p95 range of received positions", **lab)
    r = ys[7]
    ax.plot([0.0, 0.1], [r, r], color=th["ink"], lw=0.8, linestyle=(0, (1.2, 2.4)))
    ax.text(0.14, r, "100 km radio horizon (theory only)", **lab)
    r = ys[8]
    ax.add_patch(Rectangle((0.0, r - 0.03), 0.1, 0.06, fc=th["ink"] + "12", ec=th["ink2"], hatch="///", lw=0))
    ax.add_patch(Rectangle((0.0, r - 0.03), 0.1, 0.06, fill=False, ec=th["hatch"], lw=0.9, linestyle=(0, (5, 2.2))))
    ax.text(0.14, r, "shadow: traffic evidenced, no reception", **lab)
    return ax


def header(fig, th, S, fw_in, title, sub, y_top=0.985, title_fs=30, sub_fs=14.5, lock_h=0.028, x=0.03):
    w = C.draw_lockup(fig.add_axes([0, 0, 1, 1], facecolor="none", zorder=0) if False else fig.axes[0], th, x, y_top, lock_h)
    fig.text(x, y_top - lock_h - 0.012, title, fontsize=title_fs, family=HEAD, weight="bold", color=th["ink"], va="top")
    return w


def world_view(ax, th, proj, L, S, named, assets, fs, lane_hint=False, boxes_lw=0.7,
               rings=True, label_names=True, badge_fs=9, ext=(-58, 82), only_labels=None,
               gap_alpha=0.30, gap_size=0.5, receiver_ms=4.4, offsets=None, salvador=True):
    proj_extent(ax, proj, LON0 - 179.9, LON0 + 179.9, *ext)
    ax.set_facecolor(th["ocean"])
    ax.spines["geo"].set_edgecolor(th["line"]) if "geo" in ax.spines else None
    draw_base(ax, th, proj, assets, "50m", lw=0.3)
    lon, lat, pos = cells_agg(L, WORLD_BIN)
    vmax = float(np.quantile(pos, 0.995))
    norm = LogNorm(vmin=3, vmax=vmax)
    draw_density(ax, th, proj, lon, lat, pos, WORLD_BIN, norm)
    draw_boxes(ax, th, L["boxes"], lw=boxes_lw)
    draw_gaps(ax, th, L, size=gap_size, alpha=gap_alpha)
    draw_shadows(ax, th, named)
    recs = [dict(lat=r["lat"], lon=r["lon"], p50_km=r["p50_km"], p95_km=r["p95_km"]) for r in L["receivers"]]
    draw_receivers(ax, th, recs, rings="p95" if rings else "none", ms=receiver_ms, p95_only=True, lw=0.6)
    sal = salvador and ax.annotate("Salvador: box almost silent", xy=(-38.5, -12.97), xycoords=PC._as_mpl_transform(ax),
                      xytext=(-33, -7), textcoords=PC._as_mpl_transform(ax), fontsize=badge_fs * 0.95, family=BODY,
                      color=th["ink"], ha="left", va="center", zorder=9,
                      arrowprops=dict(arrowstyle="-", color=th["ink"], lw=0.7, shrinkA=0, shrinkB=1),
                      path_effects=[__import__("matplotlib.patheffects").patheffects.withStroke(linewidth=2.6, foreground=th["halo"])])
    for d in named:
        if only_labels and d["n"] not in only_labels:
            continue
        dx, dy, side = (offsets or OFFSETS).get(d["label"], OFFSETS.get(d["label"], (0, 0, 1)))
        label_shadow(ax, th, d, badge_fs, name=label_names, offset=(dx, dy), side=side)
    return norm, vmax


def inset_view(ax, th, L, named, assets, frame, proj, fs, scale_km, cell=0.1, title=None, rings="all",
               ms=4.2, label_names=True, badge_fs=9, only_named=True, gap_alpha=0.28, receivers_in=None,
               national=False):
    lon0, lon1, lat0, lat1 = frame
    proj_extent(ax, proj, lon0, lon1, lat0, lat1)
    ax.set_facecolor(th["ocean"])
    draw_base(ax, th, proj, assets, "10m", lw=0.4)
    lo, la, ps = cells_agg(L, cell)
    m = (lo > lon0 - 1) & (lo < lon1 + 1) & (la > lat0 - 1) & (la < lat1 + 1)
    lo_, la_, ps_ = lo[m], la[m], ps[m]
    vmax = float(np.quantile(ps_, 0.995))
    draw_density(ax, th, proj, lo_, la_, ps_, cell, LogNorm(vmin=3, vmax=vmax))
    draw_boxes(ax, th, L["boxes"], lw=0.6)
    draw_gaps(ax, th, L, size=0.3, alpha=0.10)
    draw_shadows(ax, th, named, lw=0.9)
    recs = [dict(lat=r["lat"], lon=r["lon"], p50_km=r["p50_km"], p95_km=r["p95_km"]) for r in L["receivers"]
            if lon0 - 1 < r["lon"] < lon1 + 1 and lat0 - 1 < r["lat"] < lat1 + 1]
    draw_receivers(ax, th, recs, rings=rings, ms=ms, lw=0.9)
    for d in named:
        la_d, lo_d = d["centroid"]
        g = shapely.wkt.loads(d["wkt"])
        # put the label at the part of the area that lies inside the frame
        clip = shapely.intersection(g, shapely.box(lon0, lat0, lon1, lat1))
        if clip.is_empty or clip.area < 1.0:
            continue
        p = clip.representative_point()
        dd = dict(d)
        dd["centroid"] = [p.y, p.x]
        label_shadow(ax, th, dd, badge_fs, name=label_names)
    if national:
        for lo_, la_, txt in ((-5.5, 60.3, "Norway:\nnational feed"), (28.0, 57.9, "Finland:\nnational feed")):
            t = ax.text(lo_, la_, txt, transform=PC, fontsize=fs * 0.95, family=BODY, color=th["ink"], ha="center",
                        va="center", zorder=10, linespacing=1.1, clip_on=True)
            halo(t, th)
    scale_bar(ax, th, scale_km, fs)
    for sp in ax.spines.values():
        sp.set_edgecolor(th["ink3"])
        sp.set_linewidth(0.8)
    if title:
        t = ax.text(0.015, 0.985, title, transform=ax.transAxes, ha="left", va="top", fontsize=fs * 1.15,
                    family=HEAD, weight="bold", color=th["ink"], zorder=10)
        halo(t, th, 3.0)
    return len(recs)


def new_fig(w_in, h_in, th, dpi):
    fig = plt.figure(figsize=(w_in, h_in), dpi=dpi, facecolor=th["bg"])
    fig.add_axes([0, 0, 1, 1], facecolor="none").set_axis_off()  # axes[0]: canvas for brand paths
    return fig


def frame_aspect(proj, frame):
    lon0, lon1, lat0, lat1 = frame
    t = np.linspace(0, 1, 60)
    lon = np.r_[lon0 + (lon1 - lon0) * t, np.full(60, lon1), lon1 - (lon1 - lon0) * t, np.full(60, lon0)]
    lat = np.r_[np.full(60, lat0), lat0 + (lat1 - lat0) * t, np.full(60, lat1), lat1 - (lat1 - lat0) * t]
    p = proj.transform_points(PC, lon, lat)
    return (p[:, 0].max() - p[:, 0].min()) / (p[:, 1].max() - p[:, 1].min())


def geo_ax(fig, rect, proj, frame=None):
    """Axes inside rect (figure fractions); with a frame, shrink to its aspect, left/bottom aligned."""
    if frame is not None:
        fw, fh = fig.get_size_inches()
        x, y, w, h = rect
        r = frame_aspect(proj, frame)
        if (w * fw) / (h * fh) > r:
            w = h * fh * r / fw
        else:
            h = w * fw / r / fh
        rect = [x, y, w, h]
    ax = fig.add_axes(rect, projection=proj)
    ax.set_frame_on(True)
    return ax


# --------------------------------------------------------------------------- master
def key_numbers(S, named, short=False):
    ev = S["evidence"]
    inside = np.average([d["share_in_subscribed_boxes"] for d in named], weights=[d["km2"] for d in named])
    lg = S["legs"]
    if short:
        return [
            (f"{ev['share_with_reception'] * 100:.0f}%", "of evidenced sea\ncells get reception"),
            ("<1%" if inside < 0.01 else f"{inside * 100:.0f}%", "of the named shadows\nlie in our 140 boxes"),
            (f"{lg['share_with_gap'] * 100:.0f}%", f"of {fmt_int(lg['window_legs'])} legs\nhold a track gap"),
        ]
    return [
        (f"{ev['share_with_reception'] * 100:.0f}%", "of sea cells with\ntraffic evidence\nget any reception"),
        ("<1%" if inside < 0.01 else f"{inside * 100:.0f}%", "of the named shadows\nlies inside our 140\nsubscribed boxes"),
        (f"{lg['share_with_gap'] * 100:.0f}%", f"of {fmt_int(lg['window_legs'])} legs\nhold a track gap"),
    ]


def master(L, S, named, th_name, assets, out, dpi=300):
    th = C.theme(th_name)
    W, H = 16.0, 13.6
    fig = new_fig(W, H, th, dpi)
    lw = C.draw_lockup(fig.axes[0], th, 0.03, 0.985, 0.025)
    fig.text(0.03, 0.985 - 0.027 - 0.012, "Where SeaLaneLog hears ships, and where it does not", fontsize=29,
             family=HEAD, weight="bold", color=th["ink"], va="top")
    fig.text(0.03, 0.985 - 0.027 - 0.012 - 0.04, "Coverage and shadow areas, " + headline(S), fontsize=14,
             family=BODY, color=th["ink2"], va="top")
    kn = key_numbers(S, named)
    for i, (num, cap) in enumerate(kn):
        x0 = 0.735 + i * 0.09
        fig.text(x0, 0.985, num, fontsize=30, family=HEAD, weight="bold", color=th["ink"], va="top")
        fig.text(x0, 0.985 - 0.042, cap, fontsize=9.2, family=BODY, color=th["ink2"], va="top", linespacing=1.3)
    # world map
    wproj = ccrs.EqualEarth(central_longitude=LON0)
    axw = geo_ax(fig, [0.03, 0.40, 0.94, 0.495], wproj)
    norm, vmax = world_view(axw, th, wproj, L, S, named, assets, 10, badge_fs=10.5)
    axw.set_aspect("equal", adjustable="box")
    # inset frames on the world map
    frames = {"A": (-11, 32, 35, 63), "B": (99, 147, -2, 42)}
    for k, (a, b, c_, d_) in frames.items():
        axw.plot([a, b, b, a, a], [c_, c_, d_, d_, c_], transform=PC, color=th["ink"], lw=1.0, zorder=9)
        t = axw.text(a, d_ + 1.2, k, transform=PC, fontsize=11, family=HEAD, weight="bold", color=th["ink"], zorder=9)
        halo(t, th)
    # insets
    eproj = ccrs.LambertAzimuthalEqualArea(central_longitude=12, central_latitude=50)
    axe = geo_ax(fig, [0.03, 0.095, 0.37, 0.29], eproj, frames["A"])
    ne = inset_view(axe, th, L, named, assets, frames["A"], eproj, 10, 500,
                    title="A  Europe: North Sea, Baltic, Mediterranean", badge_fs=8, label_names=False, national=True)
    aproj = ccrs.LambertAzimuthalEqualArea(central_longitude=122, central_latitude=20)
    axa = geo_ax(fig, [0.425, 0.095, 0.30, 0.29], aproj, frames["B"])
    na = inset_view(axa, th, L, named, assets, frames["B"], aproj, 10, 500,
                    title="B  East Asia, incl. Hong Kong", badge_fs=8, label_names=False)
    for ax_ in (axe, axa):
        ax_.set_aspect("equal", adjustable="box")
    # legend and notes
    legend_panel(fig, th, (0.765, 0.095, 0.22, 0.29), S, 9.6, 3, vmax)
    # key numbers strip between map and insets is omitted; the list of named areas goes right of world map
    # footer
    y = 0.078
    for i, line in enumerate(footer_text(S)):
        fig.text(0.03, y - i * 0.0135, line, fontsize=8.6, family=BODY, color=th["ink2"], va="top")
    fig.text(0.03, 0.078 - 3 * 0.0135 - 0.004, CREDIT, fontsize=8.6, family=BODY, color=th["ink"], va="top")
    return fig


# --------------------------------------------------------------------------- LinkedIn crops
def crop_caption_credit():
    return "Data: Fintraffic, Kystverket via BarentsWatch, Open Waters (CC0). Map: Natural Earth. 14 to 29 Dec 2026."


def crop_square(L, S, named, th_name, assets):
    """1200 x 1200: one focus, the named shadows on the world map."""
    th = C.theme(th_name)
    matplotlib.rcParams["hatch.linewidth"] = 0.9
    fig = new_fig(12, 12, th, 100)
    C.draw_lockup(fig.axes[0], th, 0.05, 0.965, 0.04)
    fig.text(0.05, 0.965 - 0.04 - 0.02, "Where SeaLaneLog\ncannot hear ships", fontsize=40, family=HEAD, weight="bold",
             color=th["ink"], va="top", linespacing=1.05)
    wproj = ccrs.EqualEarth(central_longitude=LON0)
    axw = geo_ax(fig, [0.02, 0.345, 0.96, 0.46], wproj)
    keep = {d["label"] for d in named if d["n"] in (1, 2, 3, 4, 6)}
    world_view(axw, th, wproj, L, S, named, assets, 16, badge_fs=17, ext=(-48, 74), boxes_lw=1.0, receiver_ms=6.5,
               only_labels=[d["n"] for d in named if d["label"] in keep], rings=False, gap_alpha=0.12, salvador=False,
               offsets={"North Pacific": (-24, 7, 1), "North Atlantic": (-6, 0, -1), "Malacca / SCS": (2, -1, 1),
                        "SW Indian Ocean": (0, 0, 1), "South Atlantic": (0, 0, 1)})
    axw.set_aspect("equal", adjustable="box")
    kn = key_numbers(S, named, short=True)
    for i, (num, cap) in enumerate(kn):
        x0 = 0.05 + i * 0.315
        fig.text(x0, 0.325, num, fontsize=54, family=HEAD, weight="bold", color=th["ink"], va="top")
        fig.text(x0, 0.325 - 0.075, cap, fontsize=19, family=BODY, color=th["ink2"], va="top", linespacing=1.25)
    ax = fig.add_axes([0.05, 0.075, 0.9, 0.075])
    ax.set_axis_off()
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.add_patch(Rectangle((0.0, 0.2), 0.06, 0.6, fc=th["ink"] + "12", ec=th["ink2"], hatch="///", lw=0))
    ax.add_patch(Rectangle((0.0, 0.2), 0.06, 0.6, fill=False, ec=th["hatch"], lw=1.2, linestyle=(0, (5, 2.2))))
    ax.text(0.08, 0.5, "shadow: traffic seen, nothing received", fontsize=19, family=BODY, color=th["ink"], va="center")
    ax.plot([0.60], [0.5], marker="^", ms=15, color=th["ink"], mec=th["halo"], mew=0.8, ls="none")
    ax.text(0.63, 0.5, "estimated receiver", fontsize=19, family=BODY, color=th["ink"], va="center")
    fig.text(0.05, 0.05, crop_caption_credit(), fontsize=14.5, family=BODY, color=th["ink2"], va="top")
    return fig


def crop_portrait(L, S, named, th_name, assets):
    """1080 x 1350: one focus, where the antennas are (Europe), with labelled rings."""
    th = C.theme(th_name)
    matplotlib.rcParams["hatch.linewidth"] = 0.9
    fig = new_fig(10.8, 13.5, th, 100)
    C.draw_lockup(fig.axes[0], th, 0.055, 0.972, 0.032)
    fig.text(0.055, 0.972 - 0.032 - 0.014, "Where the antennas are: Europe", fontsize=35, family=HEAD, weight="bold",
             color=th["ink"], va="top", linespacing=1.05)
    frame = (-11, 31, 35.5, 62)
    eproj = ccrs.LambertAzimuthalEqualArea(central_longitude=11, central_latitude=49)
    axe = geo_ax(fig, [0.04, 0.325, 0.92, 0.54], eproj, frame)
    recs = [r for r in L["receivers"] if frame[0] - 1 < r["lon"] < frame[1] + 1 and frame[2] - 1 < r["lat"] < frame[3] + 1]
    # keep the crop readable: the rings of the larger receiver areas only
    inset_view(axe, th, L, named, assets, frame, eproj, 16, 500, cell=0.1, title=None, rings="none", ms=7.0,
               label_names=True, badge_fs=14, national=True)
    big = sorted(recs, key=lambda r: -r["positions"])[:14]
    draw_receivers(axe, th, [dict(lat=r["lat"], lon=r["lon"], p50_km=r["p50_km"], p95_km=r["p95_km"]) for r in big],
                   rings="all", ms=7.0, lw=1.6)
    # key: the median estimated receiver area, drawn at the map's own scale on empty land
    med = dict(p50=float(np.median([r["p50_km"] for r in L["receivers"]])),
               p95=float(np.median([r["p95_km"] for r in L["receivers"]])))
    klat, klon = 49.0, 25.5
    tr = PC._as_mpl_transform(axe)
    import matplotlib.patheffects as pe
    halo_fx = [pe.withStroke(linewidth=3.2, foreground=th["halo"])]
    for km, st, w_ in ((100.0, (0, (1.2, 2.4)), 1.3), (med["p95"], (0, (5, 1.6, 1, 1.6)), 1.8), (med["p50"], "-", 2.4)):
        lo, la = C.geodesic_circle(klat, klon, km)
        axe.plot(lo, la, transform=PC, color=th["ink"], lw=w_, linestyle=st, zorder=9)
    axe.scatter([klon], [klat], transform=PC, marker="^", s=70, c=th["ink"], edgecolors=th["halo"], zorder=10)
    for km, txt, ang, dx, dy in ((100.0, "100 km radio horizon\n(theory only)", 35, 62, 34),
                                 (med["p95"], f"p95 {med['p95']:.0f} km", 90, 62, 8),
                                 (med["p50"], f"p50 {med['p50']:.0f} km", 130, 62, -16)):
        lo, la = C.geodesic_circle(klat, klon, km)
        k = int(ang / 360 * (len(lo) - 1))
        axe.annotate(txt, xy=(lo[k], la[k]), xycoords=tr, xytext=(dx, dy), textcoords="offset points", fontsize=15,
                     family=BODY, weight="bold", color=th["ink"], ha="left", va="center", path_effects=halo_fx,
                     arrowprops=dict(arrowstyle="-", color=th["ink"], lw=1.0, shrinkA=0, shrinkB=0), zorder=11)
    axe.text(klon - 1.5, klat - 5.6, "median receiver area,\nat map scale", transform=PC, fontsize=14, family=BODY,
             color=th["ink2"], ha="center", va="top", zorder=11, path_effects=halo_fx)
    rows = S["regions"]
    nsb, medr = rows[0], rows[1]
    cols = [
        (str(len(recs)), "estimated receiver\nareas in this view"),
        (f"{nsb['share_evidence_received'] * 100:.0f}%", "North Sea and Baltic:\nevidenced cells received"),
        (f"{medr['share_evidence_received'] * 100:.0f}%", "Mediterranean:\nevidenced cells received"),
    ]
    for i, (num, cap) in enumerate(cols):
        x0 = 0.055 + i * 0.315
        fig.text(x0, 0.305, num, fontsize=52, family=HEAD, weight="bold", color=th["ink"], va="top")
        fig.text(x0, 0.305 - 0.06, cap, fontsize=17, family=BODY, color=th["ink2"], va="top", linespacing=1.25)
    fig.text(0.055, 0.155, "Markers are estimates on a 55 km grid, not stations.\nThe feeds carry no receiver field.", fontsize=17,
             family=BODY, color=th["ink"], va="top", linespacing=1.3)
    fig.text(0.055, 0.075, crop_caption_credit(), fontsize=12.5, family=BODY, color=th["ink2"], va="top")
    return fig


def save(fig, out, name, dpi, vector=False):
    fig.savefig(out / f"{name}.png", dpi=dpi, facecolor=fig.get_facecolor())
    if vector:
        fig.savefig(out / f"{name}.pdf", dpi=dpi, facecolor=fig.get_facecolor())
    plt.close(fig)


def grey(out, name):
    im = Image.open(out / f"{name}.png").convert("L")
    im.save(out / f"{name}-greyscale-check.png", optimize=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--analysis", required=True)
    ap.add_argument("--assets", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", default="master")
    ap.add_argument("--themes", default="light,dark")
    ap.add_argument("--dpi", type=int, default=300)
    a = ap.parse_args()
    assets, out = Path(a.assets), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    C.register_fonts(assets)
    L, S = load(a)
    named = pick_named(S_shadows(L))
    for th in a.themes.split(","):
        if "master" in a.only:
            fig = master(L, S, named, th, assets, out, a.dpi)
            save(fig, out, f"sealanelog-coverage-master-{th}", a.dpi, vector="pdf" in a.only)
            grey(out, f"sealanelog-coverage-master-{th}")
        if "crops" in a.only:
            fig = crop_square(L, S, named, th, assets)
            save(fig, out, f"sealanelog-coverage-linkedin-1200x1200-{th}", 100)
            fig = crop_portrait(L, S, named, th, assets)
            save(fig, out, f"sealanelog-coverage-linkedin-1080x1350-{th}", 100)
            grey(out, f"sealanelog-coverage-linkedin-1200x1200-{th}")
            grey(out, f"sealanelog-coverage-linkedin-1080x1350-{th}")


def S_shadows(L):
    return L["shadows"]


if __name__ == "__main__":
    main()
