"""Shared helpers of the SeaLaneLog coverage study: regions, fonts, Natural Earth, brand, geometry.

Analysis-only code. Nothing here is imported by the product (backend/ or frontend/).
"""
from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
BRAND = Path("/home/leo/lharaujo/leosforge-brand/kit")

CELL = 20  # grid cells per degree of the extract (0.05 degree)

# --------------------------------------------------------------------------- regions
REGIONS = [
    "North Sea and Baltic", "Mediterranean", "North Atlantic", "South Atlantic (Brazil)",
    "Salvador", "Indian Ocean", "East Asia (incl. Hong Kong)", "Pacific and Oceania",
    "Americas coasts",
]
SALVADOR = (-13.75, -39.45, -12.05, -37.8)  # the presets box: south, west, north, east


def region_of(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    """Region index (into REGIONS) of points. Ordered rules, first match wins."""
    lat = np.asarray(lat, float)
    lon = np.asarray(lon, float)
    r = np.full(lat.shape, -1, int)

    def put(idx: int, mask: np.ndarray) -> None:
        r[(r < 0) & mask] = idx

    s, w, n, e = SALVADOR
    put(4, (lat >= s) & (lat <= n) & (lon >= w) & (lon <= e))
    put(1, (lat >= 30.5) & (lat <= 47.5) & (lon >= -5.7) & (lon <= 42))  # Mediterranean, Black Sea
    put(0, (lat >= 47.5) & (lon >= -13) & (lon <= 35))  # Channel, North Sea, Baltic, Norway
    put(0, (lat >= 36) & (lat < 47.5) & (lon >= -13) & (lon < -5.7))  # Biscay, Iberia Atlantic side
    put(6, (lon >= 99) & (lon < 146) & (lat > -11) & (lat <= 55))  # East and Southeast Asia
    put(7, (lon >= 99) & (lat <= -11))  # Western and southern Australia
    put(7, (lon >= 146) | (lon <= -130))  # Pacific and Oceania: east of 146 E, or mid-Pacific
    put(5, (lon >= 20) & (lon < 99) & (lat >= -50) & (lat <= 32))  # Indian Ocean, Red Sea, Gulf
    put(3, (lat < 7) & (lon >= -70) & (lon < 20) & (lat > -60))
    put(8, (lon < -45) & (lat > -60))  # Americas coasts incl. Caribbean, Gulf of Mexico
    put(2, (lat >= 5) & (lon >= -45) & (lon < 20))  # North Atlantic proper, Canaries, West Africa
    put(7, r < 0)
    return r


# --------------------------------------------------------------------------- presets (boxes)
def load_boxes() -> list[tuple[float, float, float, float]]:
    """The 140 Open Waters boxes (south, west, north, east) from the product's own preset file."""
    p = REPO / "backend" / "app" / "ingestion" / "presets.py"
    spec = importlib.util.spec_from_file_location("presets", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return [tuple(b) for b in m.GLOBAL_PORTS_WIDE]


# --------------------------------------------------------------------------- Natural Earth
def ne_path(name: str, asset_dir: Path) -> str:
    return str(asset_dir / "ne" / name / f"{name}.shp")


def ne_geoms(name: str, asset_dir: Path):
    import cartopy.io.shapereader as shp

    return list(shp.Reader(ne_path(name, asset_dir)).geometries())


# --------------------------------------------------------------------------- brand
LIGHT = dict(
    bg="#f6f5f2", ocean="#fbfbf9", land="#e4e3de", coast="#8c8c89", border="#c5c4bf",
    ink="#16171a", ink2="#55575d", ink3="#66676a", line="#e1e0db", accent="#2c60c8",
    frame="#16171a", ramp=("#e3ebfa", "#a9c0ee", "#6d92dc", "#2c60c8", "#183a85", "#0a1d4d"),
    halo="#fbfbf9", box="#66676a", hatch="#16171a", lockup="light",
)
DARK = dict(
    bg="#111214", ocean="#0a0b0c", land="#1c1d21", coast="#656567", border="#34353a",
    ink="#ecebe7", ink2="#a6a7ab", ink3="#8a8a8d", line="#2b2c30", accent="#4f8ef3",
    frame="#0a0b0c", ramp=("#14264d", "#1f3f85", "#2f63c9", "#4f8ef3", "#9cc1ff", "#eaf2ff"),
    halo="#0a0b0c", box="#8a8a8d", hatch="#ecebe7", lockup="dark",
)


def theme(name: str) -> dict:
    return LIGHT if name == "light" else DARK


def build_fonts(asset_dir: Path) -> dict[str, Path]:
    """Static TTF instances of the brand's variable WOFF2 fonts (matplotlib cannot read WOFF2)."""
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer

    out = asset_dir / "fonts"
    out.mkdir(parents=True, exist_ok=True)
    spec = {
        "HostGrotesk-Regular": ("host-grotesk/host-grotesk-latin.woff2", 500),
        "HostGrotesk-Bold": ("host-grotesk/host-grotesk-latin.woff2", 700),
        "Atkinson-Regular": ("atkinson-hyperlegible-next/atkinson-hyperlegible-next-latin.woff2", 400),
        "Atkinson-Bold": ("atkinson-hyperlegible-next/atkinson-hyperlegible-next-latin.woff2", 700),
    }
    res = {}
    for name, (src, wght) in spec.items():
        dst = out / f"{name}.ttf"
        if not dst.exists():
            f = TTFont(BRAND / "fonts" / src)
            f.flavor = None
            inst = instancer.instantiateVariableFont(f, {"wght": wght})
            inst.save(dst)
        res[name] = dst
    return res


def register_fonts(asset_dir: Path) -> None:
    from matplotlib import font_manager as fm

    for p in build_fonts(asset_dir).values():
        fm.fontManager.addfont(str(p))


def draw_lockup(ax, th: dict, x: float, y: float, height: float, *, coords="fig") -> float:
    """Draw the SeaLaneLog lockup (brand SVG paths) with its left-top at (x, y) figure fraction.

    Returns the drawn width in figure-fraction units. Uses the brand's own path data unchanged.
    """
    from matplotlib.patches import PathPatch
    from matplotlib.transforms import Affine2D
    from svgpath2mpl import parse_path

    svg = (BRAND / "sealanelog" / "svg" / f"sealanelog-lockup-{th['lockup']}.svg").read_text()
    vb = [float(v) for v in re.search(r'viewBox="([^"]+)"', svg).group(1).split()]
    fig = ax.figure
    fw, fh = fig.get_size_inches()
    scale = height * fh / vb[3]  # inches per svg unit
    patches = []
    for m in re.finditer(r"<path([^>]*)/>", svg):
        attrs = m.group(1)
        d = re.search(r'\bd="([^"]+)"', attrs).group(1)
        fill = re.search(r'fill="([^"]+)"', attrs).group(1)
        tr = re.search(r'scale\(([\d.]+)\)', attrs)
        tl = re.search(r'translate\(([-\d.]+)[ ,]+([-\d.]+)\)', attrs)
        path = parse_path(d)
        t = Affine2D()
        if tr:
            k = float(tr.group(1))
            t.scale(k, k)
        if tl:
            t.translate(float(tl.group(1)), float(tl.group(2)))
        t.scale(1, -1).translate(0, vb[3])  # svg y down to y up
        t.scale(scale / fw, scale / fh).translate(x, y - height)
        patches.append(PathPatch(path, fc=fill, ec="none", lw=0, transform=t + fig.transFigure))
    for p in patches:
        fig.add_artist(p)
    return vb[2] * scale / fw


# --------------------------------------------------------------------------- geometry
def equal_earth_xy(lat, lon, lon0=0.0):
    import pyproj

    tr = pyproj.Transformer.from_crs("EPSG:4326", f"+proj=eqearth +lon_0={lon0} +R=6371008.8", always_xy=True)
    return tr.transform(np.asarray(lon), np.asarray(lat))


def haversine_km(lat0, lon0, lat1, lon1):
    p0, p1 = np.radians(lat0), np.radians(lat1)
    dl = np.radians(lon1) - np.radians(lon0)
    a = np.sin((p1 - p0) / 2) ** 2 + np.cos(p0) * np.cos(p1) * np.sin(dl / 2) ** 2
    return 2 * 6371.0088 * np.arcsin(np.sqrt(a))


def geodesic_circle(lat, lon, radius_km, n=181):
    import pyproj

    g = pyproj.Geod(ellps="sphere")
    az = np.linspace(0, 360, n)
    lo, la, _ = g.fwd(np.full(n, lon), np.full(n, lat), az, np.full(n, radius_km * 1000.0))
    return np.asarray(lo), np.asarray(la)


# Reference lanes (well-known deep-sea routes, waypoints lat, lon). These are reference lines
# drawn from public geography, not from our data; the study checks reception along them.
LANES = {
    "Suez to Malacca": [(31.3, 32.4), (27.5, 34.0), (20.0, 38.5), (13.0, 43.0), (12.5, 47.0),
                        (12.0, 55.0), (10.5, 65.0), (7.5, 77.0), (6.0, 80.5), (5.5, 88.0),
                        (5.8, 95.0), (4.0, 99.5), (1.3, 103.8)],
    "Cape route": [(48.5, -5.5), (43.5, -10.5), (36.5, -10.5), (28.0, -16.5), (15.0, -19.0),
                   (4.0, -12.0), (-10.0, 2.0), (-25.0, 10.0), (-34.5, 17.5), (-36.0, 22.0),
                   (-31.5, 31.5), (-20.0, 45.0), (-5.0, 60.0), (5.5, 77.0)],
    "Transatlantic": [(49.5, -5.0), (49.5, -15.0), (47.0, -30.0), (44.0, -45.0), (41.5, -60.0),
                      (40.3, -70.0), (40.4, -73.8)],
    "Transpacific": [(35.0, 140.0), (40.0, 160.0), (45.0, 180.0), (47.0, -160.0),
                     (44.0, -140.0), (38.0, -125.0), (33.7, -118.3)],
    "Europe to Brazil": [(38.5, -10.0), (28.0, -16.5), (15.0, -25.0), (0.0, -30.0),
                         (-8.0, -33.5), (-13.0, -37.5), (-23.9, -46.2)],
    "Panama to Asia": [(8.9, -79.5), (5.0, -90.0), (10.0, -110.0), (17.0, -135.0), (24.0, -160.0),
                       (30.0, 175.0), (32.0, 150.0), (34.5, 140.0)],
}
