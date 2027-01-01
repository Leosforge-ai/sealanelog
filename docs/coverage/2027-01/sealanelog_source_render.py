# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy", "scipy", "shapely>=2", "pyproj", "cartopy", "matplotlib>=3.9", "pyshp",
#                 "fonttools", "brotli", "svgpath2mpl", "pillow", "duckdb>=1.4"]
# ///
"""Source coverage study, step 3: the source-coverage map (light and dark, master and 1200 crop).

    uv run sealanelog_source_render.py --analysis <first study dir> --source <dir of source_layers.pkl> \
        --assets <asset dir> --out <image dir>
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
from matplotlib.patches import Rectangle

import sealanelog_coverage_common as C
import sealanelog_coverage_render as R

matplotlib.use("Agg")
PC = R.PC
HEAD, BODY = R.HEAD, R.BODY
matplotlib.rcParams["hatch.linewidth"] = 0.5


def unions(SL):
    by = {0: [], 1: [], 2: []}
    for c in SL["cells"]:
        if c["cls"] in by:
            by[c["cls"]].append(shapely.wkt.loads(c["wkt"]))
    return {k: shapely.union_all(v) for k, v in by.items()}, shapely.wkt.loads(SL["dark_wkt"])


def draw_source(ax, th, U, dark, lw=0.4, ms_hatch=True):
    """Draw the four source classes, each with its own fill, pattern and outline."""
    ax.add_geometries([dark], PC, facecolor="none", edgecolor=th["ink3"], hatch="\\\\\\\\", linewidth=0, zorder=2.5)
    g2, g1, g0 = U[2], U[1], U[0]
    ax.add_geometries([g2], PC, facecolor="none", edgecolor=th["ink2"], hatch="xxx", linewidth=0, zorder=3)
    ax.add_geometries([g2], PC, facecolor="none", edgecolor=th["ink2"], linewidth=lw, linestyle=(0, (3, 2)), zorder=3.05)
    ax.add_geometries([g1], PC, facecolor=th["ramp"][1], edgecolor=th["ink2"], hatch="....", linewidth=0, zorder=3.1)
    ax.add_geometries([g1], PC, facecolor="none", edgecolor=th["ink3"], linewidth=lw, zorder=3.15)
    ax.add_geometries([g0], PC, facecolor=th["ramp"][4], edgecolor=th["halo"], linewidth=lw * 0.6, zorder=3.2)


def legend_source(fig, th, rect, fs, counts):
    x, y, w, h = rect
    ax = fig.add_axes([x, y, w, h])
    ax.set_axis_off()
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    rows = [
        ("heard by the source, received by us", f"{counts[0]}", "PUBLISHED + MEASURED"),
        ("heard by the source, outside our boxes", f"{counts[1]}", "PUBLISHED"),
        ("heard only by AISHub or aisstream.io", f"{counts[2]}", "PUBLISHED, ended 1 Jan 2027"),
        ("sea over 150 km from any coast: satellite only", "", "ESTIMATED"),
        ("blank, near a coast: not heard, unknown", "", "UNKNOWN"),
        ("subscribed Open Waters box (140)", "", "MEASURED"),
    ]
    ys = np.linspace(0.94, 0.07, len(rows))
    for (txt, _n, tag), yy in zip(rows, ys, strict=True):
        ax.text(0.14, yy + 0.028, txt, fontsize=fs, family=BODY, color=th["ink"], va="center")
        ax.text(0.14, yy - 0.032, tag, fontsize=fs * 0.78, family=HEAD, weight="bold", color=th["ink3"], va="center")
    # swatches
    sw = dict(x=0.0, w=0.1, h=0.075)
    yy = ys[0]
    ax.add_patch(Rectangle((0, yy - 0.0), sw["w"], sw["h"], fc=th["ramp"][4], ec=th["halo"], lw=0.6))
    yy = ys[1]
    ax.add_patch(Rectangle((0, yy), sw["w"], sw["h"], fc=th["ramp"][1], ec=th["ink2"], hatch="....", lw=0))
    ax.add_patch(Rectangle((0, yy), sw["w"], sw["h"], fill=False, ec=th["ink3"], lw=0.7))
    yy = ys[2]
    ax.add_patch(Rectangle((0, yy), sw["w"], sw["h"], fill=False, ec=th["ink2"], hatch="xxx", lw=0))
    ax.add_patch(Rectangle((0, yy), sw["w"], sw["h"], fill=False, ec=th["ink2"], lw=0.7, linestyle=(0, (3, 2))))
    yy = ys[3]
    ax.add_patch(Rectangle((0, yy), sw["w"], sw["h"], fill=False, ec=th["ink3"], hatch="\\\\\\\\", lw=0))
    yy = ys[4]
    ax.add_patch(Rectangle((0, yy), sw["w"], sw["h"], fc=th["ocean"], ec=th["line"], lw=0.7))
    yy = ys[5]
    ax.add_patch(Rectangle((0, yy), sw["w"], sw["h"], fill=False, ec=th["box"], lw=0.9))
    return ax


def region_labels(SL, S2):
    """Direct labels: the region, what the source hears of its traffic evidence and what we receive."""
    rows = {r["region"]: r for r in S2["regions"]}
    return rows


def labels_world(ax, th, proj, SL, S2, fs, names=None, notes=None, frames=()):
    """Region labels off the hexagons and off the hatching; notes may sit on the hatching."""
    pl = R.Placer(ax, proj)
    gu = shapely.union_all([shapely.wkt.loads(c["wkt"]) for c in SL["cells"] if c["cls"] < 3])
    pl.forbid_geom(proj.project_geometry(gu, PC), 2.0)
    for a_, b_, c_, d_ in frames:
        pl.forbid_geom(proj.project_geometry(shapely.LineString([(a_, c_), (b_, c_), (b_, d_), (a_, d_), (a_, c_)]), PC), 3.0)
    base = pl.mask.copy()
    dark = shapely.wkt.loads(SL["dark_wkt"])
    pl.forbid_geom(proj.project_geometry(dark, PC), 0.0)
    with_dark = pl.mask.copy()
    for text, lon, lat in names or []:
        pt = proj.transform_point(lon, lat, PC)
        pl.place(dict(n=None, text=text, anchor=shapely.Point(pt), fs=fs), th)
    placed = pl.mask & ~with_dark
    pl.mask = base | placed
    for text, lon, lat in notes or []:
        pt = proj.transform_point(lon, lat, PC)
        pl.place(dict(n=None, text=text, anchor=shapely.Point(pt), fs=fs), th)


def key_numbers2(S2, named_names, S1):
    ev = S2["evidence"]
    sh = [s for s in S2["shadows"] if s["name"] in named_names]
    w = np.array([s["km2"] for s in sh])
    pub = float(np.average([s["published_now_share"] for s in sh], weights=w))
    pers = S2["hexagons"]["counts"]
    share_ended = pers["only_ended_feeds"] / (pers["received_by_us"] + pers["published_not_used"] + pers["only_ended_feeds"])
    return [
        (f"{ev['published_now'] * 100:.0f}%", f"of traffic-evidence cells are\nheard by the source's fixed\nnetwork (we receive {ev['received_by_us'] * 100:.0f}%)"),
        ("<5%" if pub < 0.05 else f"{pub * 100:.0f}%", "of our named shadow areas\nis heard by the source"),
        (f"{share_ended * 100:.0f}%", "of its covered hexagons were\nheard only by feeds that\nended on 1 Jan 2027"),
    ]


FOOT = [
    "Published by the source: the coverage layer of Open Waters AIS (7 days to 31 Dec 2026, H3 hexagons of about 1 900 km2, read 1 Jan 2027). A hexagon counts as covered when it was heard on at least 4 of the 7 days.",
    "Measured by us: our 140 boxes and the positions we received in them (14 to 29 Dec 2026). Estimated: sea over 150 km from any coast (Natural Earth), where no shore receiver is expected to hear a ship. Unknown: the layer shows where vessels",
    "were heard, so an empty hexagon near a coast can mean no receiver or no traffic. Hexagons heard on fewer than 4 days (ships carrying a receiver, passing traffic) are not drawn. The layer still includes AISHub and aisstream.io, which ended on 1 Jan 2027.",
]
CREDIT2 = ("Data: Open Waters AIS, coverage layer and volunteer aggregate (ODbL 1.0; receptions CC0); Kystverket / BarentsWatch (NLOD 2.0); "
           "Fintraffic Digitraffic (CC BY 4.0); AISHub contributors. Basemap: Natural Earth (public domain).")


def master(th_name, L, S1, SL, S2, assets):
    th = C.theme(th_name)
    named = R.pick_named(L["shadows"])
    names = {d["name"] for d in named}
    W, H = 16.0, 13.6
    fig = R.new_fig(W, H, th, 300)
    C.draw_lockup(fig.axes[0], th, 0.03, 0.985, 0.025)
    fig.text(0.03, 0.985 - 0.027 - 0.012, "What the source itself covers", fontsize=29, family=HEAD, weight="bold",
             color=th["ink"], va="top")
    fig.text(0.03, 0.985 - 0.027 - 0.012 - 0.04,
             "Open Waters AIS network coverage, 25 to 31 December 2026, set against our 140 boxes", fontsize=14,
             family=BODY, color=th["ink2"], va="top")
    for i, (num, cap) in enumerate(key_numbers2(S2, names, S1)):
        x0 = 0.575 + i * 0.14
        fig.text(x0, 0.985, num, fontsize=30, family=HEAD, weight="bold", color=th["ink"], va="top")
        fig.text(x0, 0.985 - 0.042, cap, fontsize=8.8, family=BODY, color=th["ink2"], va="top", linespacing=1.3)
    U, dark = unions(SL)
    wproj = ccrs.EqualEarth(central_longitude=R.LON0)
    frames = {"A": (-11, 32, 35, 63), "B": (99, 147, -2, 42)}
    axw = R.geo_ax(fig, [0.03, 0.42, 0.94, 0.46], wproj)
    R.proj_extent(axw, wproj, R.LON0 - 179.9, R.LON0 + 179.9, -58, 82)
    axw.set_facecolor(th["ocean"])
    R.draw_base(axw, th, wproj, assets, "50m", lw=0.3)
    draw_source(axw, th, U, dark, lw=0.35)
    R.draw_boxes(axw, th, L["boxes"], lw=0.7)
    for k, (a, b, c_, d_) in frames.items():
        axw.plot([a, b, b, a, a], [c_, c_, d_, d_, c_], transform=PC, color=th["ink"], lw=1.0, zorder=9)
        t = axw.text(a, d_ + 1.2, k, transform=PC, fontsize=11, family=HEAD, weight="bold", color=th["ink"], zorder=9)
        R.halo(t, th)
    rg = {r["region"]: r for r in S2["regions"]}

    def lab(name, short):
        r = rg[name]
        return f"{short}\nsource {r['ev_published_now'] * 100:.0f}%, we {r['ev_received_by_us'] * 100:.0f}%"

    labels_world(axw, th, wproj, SL, S2, 10, names=[
        (lab("North Sea and Baltic", "North Sea, Baltic"), 20, 56),
        (lab("Mediterranean", "Mediterranean"), 14, 38),
        (lab("Americas coasts", "Americas coasts"), -80, 30),
        (lab("East Asia (incl. Hong Kong)", "East Asia"), 116, 24),
        (lab("South Atlantic (Brazil)", "Brazil, S. Atlantic"), -40, -20),
    ], notes=[
        ("Sea over 150 km from any coast:\nsatellite AIS only", -135, 5),
        ("Unknown: no published cell\nnear a busy coast", 122, 30),
    ], frames=list(frames.values()))
    # insets
    eproj = ccrs.LambertAzimuthalEqualArea(central_longitude=12, central_latitude=50)
    axe = R.geo_ax(fig, [0.03, 0.095, 0.37, 0.27], eproj, frames["A"])
    inset(axe, th, L, U, dark, frames["A"], eproj, assets, "A  Europe: North Sea, Baltic, Mediterranean")
    aproj = ccrs.LambertAzimuthalEqualArea(central_longitude=122, central_latitude=20)
    axa = R.geo_ax(fig, [0.425, 0.095, 0.30, 0.27], aproj, frames["B"])
    inset(axa, th, L, U, dark, frames["B"], aproj, assets, "B  East Asia, incl. Hong Kong")
    hc = S2["hexagons"]["counts"]
    legend_source(fig, th, (0.755, 0.095, 0.23, 0.27), 9.4, (hc["received_by_us"], hc["published_not_used"], hc["only_ended_feeds"]))
    for i, line in enumerate(FOOT):
        fig.text(0.03, 0.078 - i * 0.0135, line, fontsize=8.4, family=BODY, color=th["ink2"], va="top")
    fig.text(0.03, 0.078 - 3 * 0.0135 - 0.004, CREDIT2, fontsize=8.4, family=BODY, color=th["ink"], va="top")
    return fig


def inset(ax, th, L, U, dark, frame, proj, assets, title):
    R.proj_extent(ax, proj, *frame)
    ax.set_facecolor(th["ocean"])
    R.draw_base(ax, th, proj, assets, "10m", lw=0.4)
    draw_source(ax, th, U, dark, lw=0.5)
    R.draw_boxes(ax, th, L["boxes"], lw=0.7)
    R.scale_bar(ax, th, 500, 10)
    for sp in ax.spines.values():
        sp.set_edgecolor(th["ink3"])
        sp.set_linewidth(0.8)
    ax.annotate(title, xy=(0, 1), xycoords="axes fraction", xytext=(0, 5), textcoords="offset points", ha="left",
                va="bottom", fontsize=11.5, family=HEAD, weight="bold", color=th["ink"], annotation_clip=False)
    ax.set_aspect("equal", adjustable="box")


def square(th_name, L, S1, SL, S2, assets):
    th = C.theme(th_name)
    named = R.pick_named(L["shadows"])
    names = {d["name"] for d in named}
    fig = R.new_fig(12, 12, th, 100)
    C.draw_lockup(fig.axes[0], th, 0.05, 0.965, 0.04)
    fig.text(0.05, 0.895, "What Open Waters\ncan hear", fontsize=40, family=HEAD, weight="bold", color=th["ink"], va="top",
             linespacing=1.05)
    U, dark = unions(SL)
    wproj = ccrs.EqualEarth(central_longitude=R.LON0)
    axw = R.geo_ax(fig, [0.02, 0.37, 0.96, 0.40], wproj)
    R.proj_extent(axw, wproj, R.LON0 - 179.9, R.LON0 + 179.9, -58, 84)
    axw.set_facecolor(th["ocean"])
    R.draw_base(axw, th, wproj, assets, "50m", lw=0.3)
    draw_source(axw, th, U, dark, lw=0.5)
    R.draw_boxes(axw, th, L["boxes"], lw=1.0)
    labels_world(axw, th, wproj, SL, S2, 15, names=[
        ("Europe:\nmost heard", 22, 58), ("Brazil, Asia:\nmostly ended feeds", -42, -22),
    ], notes=[("Open ocean:\nsatellite only", -140, 8), ("Unknown", 124, 27)])
    for i, (num, cap) in enumerate(key_numbers2(S2, names, S1)):
        x0 = 0.05 + i * 0.315
        fig.text(x0, 0.325, num, fontsize=54, family=HEAD, weight="bold", color=th["ink"], va="top")
        cap2 = {0: "of evidenced cells heard\nby the source (we: 11%)", 1: "of our named shadows\nis heard by the source",
                2: "of its hexagons: ended\nfeeds only (1 Jan)"}[i]
        fig.text(x0, 0.325 - 0.075, cap2, fontsize=19, family=HEAD, color=th["ink2"], va="top", linespacing=1.25)
    ax = fig.add_axes([0.05, 0.10, 0.9, 0.06])
    ax.set_axis_off()
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    items = [(0.0, th["ramp"][4], None, "heard, used"), (0.25, th["ramp"][1], "....", "heard, not used"),
             (0.55, "none", "xxx", "ended 1 Jan"), (0.78, "none", "\\\\\\\\", "satellite only")]
    for x0, fc, h, t in items:
        ax.add_patch(Rectangle((x0, 0.2), 0.04, 0.6, fc=fc, ec=th["ink2"], hatch=h, lw=0.8))
        ax.text(x0 + 0.05, 0.5, t, fontsize=15, family=BODY, color=th["ink"], va="center")
    fig.text(0.05, 0.062, "Data: Open Waters AIS (ODbL, CC0), Kystverket, Fintraffic. Map: Natural Earth. Layer 25 to 31 Dec 2026.",
             fontsize=13.5, family=BODY, color=th["ink2"], va="top")
    return fig


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--analysis", required=True)
    ap.add_argument("--source", required=True)
    ap.add_argument("--assets", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--themes", default="light,dark")
    ap.add_argument("--only", default="master,crop")
    a = ap.parse_args()
    assets, out = Path(a.assets), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    C.register_fonts(assets)
    L = pickle.load(open(Path(a.analysis) / "analysis.pkl", "rb"))
    S1 = json.loads((Path(a.analysis) / "coverage_stats.json").read_text())
    SL = pickle.load(open(Path(a.source) / "source_layers.pkl", "rb"))
    S2 = json.loads((Path(a.source) / "source_coverage_stats.json").read_text())
    for th in a.themes.split(","):
        if "master" in a.only:
            fig = master(th, L, S1, SL, S2, assets)
            fig.savefig(out / f"sealanelog-source-coverage-master-{th}.png", dpi=300, facecolor=fig.get_facecolor())
            if th == "light":
                fig.savefig(out / "sealanelog-source-coverage-master-light.pdf", dpi=300, facecolor=fig.get_facecolor())
            plt.close(fig)
            R.grey(out, f"sealanelog-source-coverage-master-{th}")
        if "crop" in a.only:
            fig = square(th, L, S1, SL, S2, assets)
            fig.savefig(out / f"sealanelog-source-coverage-1200x1200-{th}.png", dpi=100, facecolor=fig.get_facecolor())
            plt.close(fig)
            R.grey(out, f"sealanelog-source-coverage-1200x1200-{th}")


if __name__ == "__main__":
    main()
