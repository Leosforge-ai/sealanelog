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
from scipy import ndimage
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
DEBUG = False
DEBUG_QUIET = False
HEAD = "Host Grotesk"
# The brand text font Atkinson Hyperlegible Next only has a slashed zero (140, 2026 read like another
# character), so all map text is set in Host Grotesk, the brand display font, which has a plain zero.
BODY = "Host Grotesk"

# Labels: number, label offset (dlon, dlat) from the area's representative point, alignment
PINS = {  # label -> (lon, lat, side of text): spots in free space near areas that sit in crowded waters
    "East China Sea": (118, 60, 1), "North Atlantic": (-74, 57, -1),
}
CROP_PINS = {  # LinkedIn images: first free spot wins, then the free search
    "North Atlantic": [(-66, 54, -1, 1)],
    "Bay of Biscay": [(-17, 35.5, -1, 1)],
}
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



class Placer:
    """Puts labels into free space, judged on a raster of the axes: no hatching, marker, dense cell,
    frame line or earlier label underneath; each label gets a thin leader line to its shadow area."""

    def __init__(self, ax, proj, nx=420):
        ax.set_aspect("equal", adjustable="box")
        ax.apply_aspect()
        self.ax, self.proj = ax, proj
        self.x0, self.x1 = ax.get_xlim()
        self.y0, self.y1 = ax.get_ylim()
        self.nx = nx
        self.ny = int(round(nx * (self.y1 - self.y0) / (self.x1 - self.x0)))
        xs = np.linspace(self.x0, self.x1, nx)
        ys = np.linspace(self.y0, self.y1, self.ny)
        self.X, self.Y = np.meshgrid(xs, ys)
        self.dx = (self.x1 - self.x0) / (nx - 1)
        bb = ax.get_position()
        fw, fh = ax.figure.get_size_inches()
        self.upp = (self.x1 - self.x0) / (bb.width * fw * 72)  # data units per point
        self.mask = np.zeros((self.ny, nx), bool)
        try:
            from shapely import Polygon

            b = Polygon(np.asarray(proj.boundary.coords))
            self.mask |= ~shapely.contains_xy(shapely.buffer(b, -6 * self.upp), self.X, self.Y)
        except Exception:
            pass

    def forbid_geom(self, g, pad_pt=2.0):
        if g is None or g.is_empty:
            return
        self.mask |= shapely.contains_xy(g.buffer(pad_pt * self.upp), self.X, self.Y)

    def forbid_points(self, x, y, r):
        i = np.floor((np.asarray(x) - self.x0) / self.dx).astype(int)
        j = np.floor((np.asarray(y) - self.y0) / self.dx).astype(int)
        ok = (i >= 0) & (i < self.nx) & (j >= 0) & (j < self.ny)
        pts = np.zeros_like(self.mask)
        pts[j[ok], i[ok]] = True
        if pts.any():
            self.mask |= ndimage.distance_transform_edt(~pts) * self.dx < r

    def place(self, item, th):
        import matplotlib.patheffects as pe
        from shapely.ops import nearest_points

        fs = item["fs"]
        n, text = item.get("n"), item.get("text")
        d = fs * 1.8 * self.upp if n is not None else 0.0
        gap = fs * 0.35 * self.upp
        tw = (max(len(t_) for t_ in text.split("\n")) * 0.60 * fs * self.upp + gap) if text else 0.0
        nl = (text.count("\n") + 1) if text else 1
        hh = max(d, fs * 1.3 * nl * self.upp) / 2
        anchor = item["anchor"]
        own = shapely.contains_xy(anchor.buffer(1.5 * self.dx), self.X, self.Y)
        if not own.any():
            i0 = int(np.clip((anchor.centroid.x - self.x0) / self.dx, 0, self.nx - 1))
            j0 = int(np.clip((anchor.centroid.y - self.y0) / self.dx, 0, self.ny - 1))
            own[j0, i0] = True
        near = ndimage.distance_transform_edt(~own) * self.dx
        best = None
        pin = item.get("pin")
        I = np.pad(self.mask.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
        for side in ((pin[2],) if pin else (1, -1)):
            wl = int(np.ceil(((d / 2) if side > 0 else (d / 2 + tw)) / self.dx)) + 1
            wr = int(np.ceil(((d / 2 + tw) if side > 0 else (d / 2)) / self.dx)) + 1
            hb = ht = int(np.ceil(hh / self.dx)) + 1
            if wl + wr >= self.nx or hb + ht >= self.ny:
                continue
            ii = np.arange(wl, self.nx - wr)
            jj = np.arange(hb, self.ny - ht)
            J, Ii = np.meshgrid(jj, ii, indexing="ij")
            tot = (I[J + ht + 1, Ii + wr + 1] - I[J - hb, Ii + wr + 1]
                   - I[J + ht + 1, Ii - wl] + I[J - hb, Ii - wl])
            ok = tot == 0
            if pin:
                px, py = self.proj.transform_point(pin[0], pin[1], PC)
                pi_ = int(round((px - self.x0) / self.dx))
                pj_ = int(round((py - self.y0) / self.dx))
                ok = np.zeros_like(ok)
                if wl <= pi_ < self.nx - wr and hb <= pj_ < self.ny - ht:
                    ok[pj_ - hb, pi_ - wl] = True if len(pin) > 3 else tot[pj_ - hb, pi_ - wl] == 0
                elif DEBUG:
                    print('pin out of bounds', pi_, pj_, wl, wr, hb, ht, self.nx, self.ny)
                if DEBUG and ok.sum() == 0:
                    print('pin blocked', item.get('text'), tot[pj_ - hb, pi_ - wl] if wl <= pi_ < self.nx - wr and hb <= pj_ < self.ny - ht else None)
            if not ok.any():
                continue
            dist = near[J, Ii]
            dist = np.where(ok, dist, np.inf)
            k = np.unravel_index(np.argmin(dist), dist.shape)
            if best is None or dist[k] < best[0]:
                best = (dist[k], side, J[k], Ii[k], wl, wr, hb, ht)
        if best is None:
            if not DEBUG_QUIET:
                print("no free spot for", text or n)
            return False
        _, side, j, i, wl, wr, hb, ht = best
        cx, cy = self.X[j, i], self.Y[j, i]
        self.mask[max(j - hb - 2, 0):j + ht + 3, max(i - wl - 2, 0):i + wr + 3] = True
        ax = self.ax
        a_pt = nearest_points(anchor, shapely.Point(cx, cy))[0]
        if np.hypot(a_pt.x - cx, a_pt.y - cy) > d * 0.75:
            ax.plot([cx, a_pt.x], [cy, a_pt.y], color=th["ink"], lw=0.9, zorder=6.6, solid_capstyle="round")
            ax.plot([a_pt.x], [a_pt.y], marker="o", ms=3.2, color=th["ink"], mec=th["halo"], mew=0.6, zorder=6.7, ls="none")
        if n is not None:
            ax.text(cx, cy, f"{n}", ha="center", va="center", fontsize=fs, family=HEAD, weight="bold",
                    color=th["halo"], zorder=7,
                    bbox=dict(boxstyle="circle,pad=0.25", fc=th["ink"], ec=th["halo"], lw=1.0))
        if text:
            off = (d / 2 + gap) * side
            ax.text(cx + off, cy, text, ha="left" if side > 0 else "right", va="center", fontsize=fs * 0.95,
                    family=BODY, weight="bold" if n is not None else "normal", color=th["ink"], zorder=7,
                    linespacing=1.05, multialignment="left" if side > 0 else "right",
                    path_effects=[pe.withStroke(linewidth=2.6, foreground=th["halo"])])
        return True


def shadow_anchor(proj, d, box):
    """Projected, largest part of the shadow area inside the view (lon0, lon1, lat0, lat1)."""
    g = shapely.intersection(shapely.wkt.loads(d["wkt"]), shapely.box(*[box[0], box[2], box[1], box[3]]))
    if g.is_empty:
        return None
    pg = proj.project_geometry(g, PC)
    return pg if not pg.is_empty else None


def draw_labels(ax, th, proj, L, named, ids, fs, names, recs, dens, view_box, extra=(), forbid_geoms=(),
                forbid_rect=None, wrap=False, pins=False):
    """Place shadow labels (and plain text notes) in open space with leader lines."""
    pl = Placer(ax, proj)
    geoms = []
    for d in named:
        g = shapely.wkt.loads(d["wkt"])
        g = shapely.intersection(g, shapely.box(view_box[0], view_box[2], view_box[1], view_box[3]))
        if not g.is_empty:
            geoms.append(proj.project_geometry(g, PC))
    for g in geoms:
        pl.forbid_geom(g, 2.5)
    for g in forbid_geoms:
        pl.forbid_geom(g, 2.0)
    if recs:
        p = proj.transform_points(PC, np.array([r["lon"] for r in recs]), np.array([r["lat"] for r in recs]))
        pl.forbid_points(p[:, 0], p[:, 1], (3.4 if wrap else 6.5) * pl.upp)
    lo, la, bin_deg = dens
    p = proj.transform_points(PC, lo + bin_deg / 2, la + bin_deg / 2)
    pl.forbid_points(p[:, 0], p[:, 1], bin_deg * 111e3 * 0.75 + 3 * pl.upp)
    if forbid_rect is not None:
        pl.mask |= forbid_rect(pl.X, pl.Y)
    for d in named:
        if ids is not None and d["n"] not in ids:
            continue
        a = shadow_anchor(proj, d, view_box)
        if a is None:
            continue
        lab = d["label"]
        if wrap:  # the LinkedIn images use short two-line names
            lab = {"Bay of Biscay": "Biscay", "East China Sea": "China\nSea", "North Atlantic": "North Atlantic",
                   "North Pacific": "North\nPacific", "SW Indian Ocean": "Indian\nOcean",
                   "Malacca / SCS": "Malacca"}.get(lab, lab)
        cands = (pins.get(d["label"]) if isinstance(pins, dict) else PINS.get(d["label"]) if pins else None)
        cands = [None] if not cands else ([cands] if isinstance(cands[0], (int, float)) else list(cands))
        for pin in cands + ([None] if cands != [None] else []):
            if pl.place(dict(n=d["n"], text=lab if names else None, anchor=a, fs=fs, pin=pin), th):
                break
    for txt, lon, lat, efs in extra:
        pt = proj.transform_point(lon, lat, PC)
        pl.place(dict(n=None, text=txt, anchor=shapely.Point(pt), fs=efs), th)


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
               gap_alpha=0.30, gap_size=0.5, receiver_ms=4.4, offsets=None, salvador=True, frames=None, wrap=False, pins=True):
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
    extra = [("Salvador: box almost silent", -38.5, -12.97, badge_fs * 0.95)] if salvador else []
    frame_lines = [proj.project_geometry(shapely.LineString([(a_, c_), (b_, c_), (b_, d_), (a_, d_), (a_, c_)]), PC)
                   for a_, b_, c_, d_ in (frames or ())]
    draw_labels(ax, th, proj, L, named, only_labels, badge_fs, label_names, recs, (lon, lat, WORLD_BIN),
                (LON0 - 179.9, LON0 + 179.9, ext[0], ext[1]), extra=extra, forbid_geoms=frame_lines, wrap=wrap, pins=pins)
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
    extra = [("Norway:\nnational feed", 3.0, 62.0, fs * 0.95), ("Finland:\nnational feed", 26.0, 61.3, fs * 0.95)] if national else []
    x0_, x1_ = ax.get_xlim()
    y0_, y1_ = ax.get_ylim()
    ax.set_aspect("equal", adjustable="box")
    ax.apply_aspect()
    sb = lambda X, Y: ((X - ax.get_xlim()[0] < scale_km * 1000 * 1.35) & (Y - ax.get_ylim()[0] < (ax.get_ylim()[1] - ax.get_ylim()[0]) * 0.14))  # noqa: E731
    draw_labels(ax, th, proj, L, named, None, badge_fs, label_names, recs, (lo_, la_, cell), frame,
                extra=extra, forbid_rect=sb)
    scale_bar(ax, th, scale_km, fs)
    for sp in ax.spines.values():
        sp.set_edgecolor(th["ink3"])
        sp.set_linewidth(0.8)
    if title:
        ax.annotate(title, xy=(0, 1), xycoords="axes fraction", xytext=(0, 5), textcoords="offset points",
                    ha="left", va="bottom", fontsize=fs * 1.15, family=HEAD, weight="bold", color=th["ink"],
                    annotation_clip=False)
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
        x0 = 0.695 + i * 0.095
        fig.text(x0, 0.985, num, fontsize=30, family=HEAD, weight="bold", color=th["ink"], va="top")
        fig.text(x0, 0.985 - 0.042, cap, fontsize=9.2, family=BODY, color=th["ink2"], va="top", linespacing=1.3)
    # world map
    wproj = ccrs.EqualEarth(central_longitude=LON0)
    frames = {"A": (-11, 32, 35, 63), "B": (99, 147, -2, 42)}
    axw = geo_ax(fig, [0.03, 0.42, 0.94, 0.46], wproj)
    norm, vmax = world_view(axw, th, wproj, L, S, named, assets, 10, badge_fs=10.5,
                            frames=[(a, b, c_, d_) for (a, b, c_, d_) in frames.values()])
    for k, (a, b, c_, d_) in frames.items():
        axw.plot([a, b, b, a, a], [c_, c_, d_, d_, c_], transform=PC, color=th["ink"], lw=1.0, zorder=9)
        t = axw.text(a, d_ + 1.2, k, transform=PC, fontsize=11, family=HEAD, weight="bold", color=th["ink"], zorder=9)
        halo(t, th)
    # insets
    eproj = ccrs.LambertAzimuthalEqualArea(central_longitude=12, central_latitude=50)
    axe = geo_ax(fig, [0.03, 0.095, 0.37, 0.27], eproj, frames["A"])
    ne = inset_view(axe, th, L, named, assets, frames["A"], eproj, 10, 500,
                    title="A  Europe: North Sea, Baltic, Mediterranean", badge_fs=8, label_names=False, national=True)
    aproj = ccrs.LambertAzimuthalEqualArea(central_longitude=122, central_latitude=20)
    axa = geo_ax(fig, [0.425, 0.095, 0.30, 0.27], aproj, frames["B"])
    na = inset_view(axa, th, L, named, assets, frames["B"], aproj, 10, 500,
                    title="B  East Asia, incl. Hong Kong", badge_fs=8, label_names=False)
    for ax_ in (axe, axa):
        ax_.set_aspect("equal", adjustable="box")
    # legend and notes
    legend_panel(fig, th, (0.765, 0.095, 0.22, 0.27), S, 9.6, 3, vmax)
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


def crop_world(L, S, named, th_name, assets, w_in, h_in, spec):
    """LinkedIn image, layout shared with the AirLaneLog sister image: logo, two-line title, world map,
    one row of three numbers, one legend row, one credit line."""
    th = C.theme(th_name)
    matplotlib.rcParams["hatch.linewidth"] = 0.9
    fig = new_fig(w_in, h_in, th, 100)
    C.draw_lockup(fig.axes[0], th, 0.05, spec["logo_y"], spec["logo_h"])
    fig.text(0.05, spec["title_y"], "Where SeaLaneLog\ncannot hear ships", fontsize=spec["title_fs"], family=HEAD,
             weight="bold", color=th["ink"], va="top", linespacing=1.05)
    wproj = ccrs.EqualEarth(central_longitude=LON0)
    axw = geo_ax(fig, spec["map"], wproj)
    world_view(axw, th, wproj, L, S, named, assets, 16, badge_fs=spec["label_fs"], ext=(-58, 84), boxes_lw=1.0,
               receiver_ms=6.5, only_labels=(4, 10, 11, 1, 2, 3), rings=False, gap_alpha=0.12, salvador=False, wrap=True, pins=CROP_PINS)
    for i, (num, cap) in enumerate(spec["numbers"]):
        x0 = 0.05 + i * 0.315
        fig.text(x0, spec["num_y"], num, fontsize=spec["num_fs"], family=HEAD, weight="bold", color=th["ink"], va="top")
        fig.text(x0, spec["num_y"] - spec["num_gap"], cap, fontsize=spec["cap_fs"], family=HEAD, color=th["ink2"],
                 va="top", linespacing=1.25)
    ax = fig.add_axes([0.05, spec["legend_y"], 0.9, 0.06])
    ax.set_axis_off()
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.add_patch(Rectangle((0.0, 0.2), 0.06, 0.6, fc=th["ink"] + "12", ec=th["ink2"], hatch="///", lw=0))
    ax.add_patch(Rectangle((0.0, 0.2), 0.06, 0.6, fill=False, ec=th["hatch"], lw=1.2, linestyle=(0, (5, 2.2))))
    ax.text(0.08, 0.5, "shadow: traffic seen, nothing received", fontsize=17, family=BODY, color=th["ink"], va="center")
    ax.plot([0.70], [0.5], marker="^", ms=14, color=th["ink"], mec=th["halo"], mew=0.8, ls="none")
    ax.text(0.73, 0.5, "estimated receiver", fontsize=17, family=BODY, color=th["ink"], va="center")
    fig.text(0.05, spec["credit_y"], crop_caption_credit(), fontsize=spec["credit_fs"], family=BODY, color=th["ink2"], va="top")
    return fig


def crop_square(L, S, named, th_name, assets):
    """1200 x 1200."""
    spec = dict(logo_y=0.965, logo_h=0.04, title_y=0.895, title_fs=40, map=[0.02, 0.37, 0.96, 0.40],
                label_fs=16, numbers=key_numbers(S, named, short=True), num_y=0.335, num_fs=54, num_gap=0.075,
                cap_fs=19, legend_y=0.105, credit_y=0.06, credit_fs=14.5)
    return crop_world(L, S, named, th_name, assets, 12, 12, spec)


def crop_portrait(L, S, named, th_name, assets):
    """1080 x 1350."""
    rec = S["receivers"]
    numbers = [
        (str(rec["count"]), "estimated receiver\nareas, none measured"),
        (f"{rec['p95_km_median']:.0f} km", "median p95 range of\nreceived positions"),
        (f"{S['evidence']['share_with_reception'] * 100:.0f}%", "of evidenced sea cells\nget any reception"),
    ]
    spec = dict(logo_y=0.968, logo_h=0.032, title_y=0.905, title_fs=38, map=[0.02, 0.44, 0.96, 0.36],
                label_fs=15, numbers=numbers, num_y=0.36, num_fs=52, num_gap=0.065, cap_fs=18,
                legend_y=0.155, credit_y=0.075, credit_fs=13)
    return crop_world(L, S, named, th_name, assets, 10.8, 13.5, spec)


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
