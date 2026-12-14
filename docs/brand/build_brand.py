"""Generates the three OpenSeaWatch logo directions as SVG, plus the comparison page source.

Run:  uv run --with fonttools python docs/brand/build_brand.py
Wordmarks are converted to outlines (Noto Sans, SIL OFL) so the SVGs render the same everywhere.
"""
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

HERE = Path(__file__).parent
FONTS = Path("/usr/share/fonts/truetype/noto")
NAVY = "#071526"
THEMES = {
    "dark": {"fg": "#67e8f9", "accent": "#fbbf24", "text": "#f1f5f9", "dim": "#94a3b8", "page": NAVY},
    "light": {"fg": "#0b4a6f", "accent": "#b45309", "text": "#0b1f33", "dim": "#4b5d73", "page": "#f8fafc"},
}


def outline(font_file: str, text: str, size: float, x: float, y: float, tracking: float = 0.0):
    """Returns (path data, advance width) for text set on a baseline at (x, y)."""
    font = TTFont(FONTS / font_file)
    glyphs, cmap, scale = font.getGlyphSet(), font.getBestCmap(), size / font["head"].unitsPerEm
    pen = SVGPathPen(glyphs)
    cursor = x
    for char in text:
        name = cmap[ord(char)]
        glyphs[name].draw(TransformPen(pen, (scale, 0, 0, -scale, cursor, y)))
        cursor += glyphs[name].width * scale + tracking
    return pen.getCommands(), cursor - x - tracking


# --- marks on a 64 x 64 grid -------------------------------------------------------------------

def mark_track(t):
    """A. Track: a sailed route that ends in the vessel's heading."""
    return (
        f'<path d="M11 51C11 38 24 42 29 33S38 21 46 18" fill="none" stroke="{t["fg"]}" stroke-width="6" stroke-linecap="round"/>'
        f'<circle cx="11" cy="51" r="5" fill="{t["fg"]}"/>'
        f'<path d="M58 14.5 44.2 25.8 43.6 10.2Z" fill="{t["accent"]}" stroke="{t["accent"]}" stroke-width="3" stroke-linejoin="round"/>'
    )


def mark_porthole(t):
    """B. Porthole: watching the sea; a vessel marker above the horizon wave."""
    return (
        f'<circle cx="32" cy="32" r="25" fill="none" stroke="{t["fg"]}" stroke-width="6"/>'
        f'<path d="M12 43c6.5-6.5 13-6.5 20 0s13 6.5 20 0" fill="none" stroke="{t["fg"]}" stroke-width="6" stroke-linecap="round"/>'
        f'<path d="M40.5 15.5 46.5 31.5 37 29 33.5 31.5Z" fill="{t["accent"]}" stroke="{t["accent"]}" stroke-width="2" stroke-linejoin="round" transform="rotate(-12 40 24)"/>'
    )


def mark_portgate(t):
    """C. Port gate: a port geofence with a vessel marker crossing out of it."""
    return (
        f'<path d="M44.9 15.4 52.8 20V44L32 56 11.2 44V20L32 8l5.2 3" fill="none" stroke="{t["fg"]}" stroke-width="6" stroke-linejoin="round" stroke-linecap="round"/>'
        f'<path d="M42 10 42.6 43.2 31.8 35.4 21.5 40.5Z" fill="{t["accent"]}" stroke="{t["accent"]}" stroke-width="2.5" stroke-linejoin="round" transform="rotate(-8 32 28)"/>'
    )


OPTIONS = {
    "a-track": {
        "title": "A · Track", "mark": mark_track,
        "concept": "A sailed route ending in a heading arrow: what the map actually shows, a vessel and where it has been.",
        "words": [("NotoSans-Regular.ttf", "Open", "dim"), ("NotoSans-Bold.ttf", "SeaWatch", "text")], "tracking": -0.4, "size": 40,
    },
    "b-porthole": {
        "title": "B · Porthole", "mark": mark_porthole,
        "concept": "A porthole onto the sea with a vessel above the horizon: the 'watch' in OpenSeaWatch, calm and approachable.",
        "words": [("NotoSans-Bold.ttf", "Open", "text"), ("NotoSans-Bold.ttf", "Sea", "fg"), ("NotoSans-Bold.ttf", "Watch", "text")], "tracking": -0.4, "size": 40,
    },
    "c-portgate": {
        "title": "C · Port gate", "mark": mark_portgate,
        "concept": "A hexagonal port geofence with a vessel leaving it: port calls and arrivals, the data this project adds to AIS.",
        "words": [("NotoSans-Bold.ttf", "OPEN", "dim"), ("NotoSans-Bold.ttf", "SEA", "fg"), ("NotoSans-Bold.ttf", "WATCH", "text")], "tracking": 3.2, "size": 31,
    },
}


def svg(width, height, body, label):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
            f'role="img" aria-label="{label}">{body}</svg>\n')


def lockup(option, theme):
    t = THEMES[theme]
    x, baseline = 80, 44 if option["size"] > 35 else 42
    parts, spacing = [], 0
    for font_file, text, colour in option["words"]:
        d, width = outline(font_file, text, option["size"], x, baseline, option["tracking"])
        parts.append(f'<path d="{d}" fill="{t[colour]}"/>')
        x += width + option["tracking"]
    return svg(round(x) + 8, 64, f'<g>{option["mark"](t)}</g>{"".join(parts)}', "OpenSeaWatch")


def app_icon(option):
    t = THEMES["dark"]
    inner = f'<g transform="translate(5.8 5.8) scale(0.82)">{option["mark"](t)}</g>'
    return svg(64, 64, f'<rect width="64" height="64" rx="14" fill="{NAVY}"/>{inner}', "OpenSeaWatch app icon")


def main():
    for key, option in OPTIONS.items():
        folder = HERE / f"option-{key}"
        folder.mkdir(exist_ok=True)
        for theme in THEMES:
            body = option["mark"](THEMES[theme])
            (folder / f"mark-on-{theme}.svg").write_text(svg(64, 64, body, "OpenSeaWatch mark"))
            (folder / f"lockup-on-{theme}.svg").write_text(lockup(option, theme))
        (folder / "app-icon.svg").write_text(app_icon(option))
    print("wrote", ", ".join(f"option-{key}" for key in OPTIONS))


if __name__ == "__main__":
    main()
