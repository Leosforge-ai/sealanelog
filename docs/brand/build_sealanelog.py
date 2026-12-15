"""Generates the Sealanelog logo files (direction C, port gate) as SVG.

Run:  uv run --with fonttools python docs/brand/build_sealanelog.py
Wordmarks are converted to outlines (Noto Sans Bold, SIL OFL) so the SVGs render the same everywhere.
"""
from pathlib import Path

from build_brand import NAVY, THEMES, outline, svg

HERE = Path(__file__).parent / "sealanelog"
NAME = "Sealanelog"


def mark(t):
    """Port gate: a hexagonal port area with a vessel marker leaving it."""
    return (
        f'<path d="M44.9 15.4 52.8 20V44L32 56 11.2 44V20L32 8l5.2 3" fill="none" stroke="{t["fg"]}" stroke-width="6" stroke-linejoin="round" stroke-linecap="round"/>'
        f'<path d="M42 10 42.6 43.2 31.8 35.4 21.5 40.5Z" fill="{t["accent"]}" stroke="{t["accent"]}" stroke-width="2.5" stroke-linejoin="round" transform="rotate(-8 32 28)"/>'
    )


def mark_small(t):
    """Simplified for 16 to 48 px: heavier hexagon stroke, one bold vessel head, wider gap."""
    return (
        f'<path d="M47 16 53.5 20V44L32 56.5 10.5 44V20L32 7.5l3.5 2" fill="none" stroke="{t["fg"]}" stroke-width="9" stroke-linejoin="round" stroke-linecap="round"/>'
        f'<path d="M45 6 44 46 30 36 17 43Z" fill="{t["accent"]}" stroke="{t["accent"]}" stroke-width="3" stroke-linejoin="round" transform="rotate(-8 32 28)"/>'
    )


def lockup(theme):
    t = THEMES[theme]
    x, parts = 80, []
    for text, colour in (("SEA", "text"), ("LANE", "fg"), ("LOG", "text")):
        d, width = outline("NotoSans-Bold.ttf", text, 31, x, 42, 3.2)
        parts.append(f'<path d="{d}" fill="{t[colour]}"/>')
        x += width + 3.2
    return svg(round(x) + 8, 64, f'<g>{mark(t)}</g>{"".join(parts)}', NAME)


def icon(small, rounded=True, scale=0.82):
    t = THEMES["dark"]
    off = 32 * (1 - scale)
    inner = f'<g transform="translate({off:.1f} {off:.1f}) scale({scale})">{(mark_small if small else mark)(t)}</g>'
    rx = ' rx="14"' if rounded else ""
    return svg(64, 64, f'<rect width="64" height="64"{rx} fill="{NAVY}"/>{inner}', f"{NAME} app icon")


def main():
    HERE.mkdir(exist_ok=True)
    for theme in THEMES:
        (HERE / f"mark-on-{theme}.svg").write_text(svg(64, 64, mark(THEMES[theme]), f"{NAME} mark"))
        (HERE / f"mark-small-on-{theme}.svg").write_text(svg(64, 64, mark_small(THEMES[theme]), f"{NAME} mark"))
        (HERE / f"lockup-on-{theme}.svg").write_text(lockup(theme))
    (HERE / "app-icon.svg").write_text(icon(False))
    (HERE / "app-icon-small.svg").write_text(icon(True, scale=0.9))
    (HERE / "app-icon-square.svg").write_text(icon(False, rounded=False, scale=0.72))  # apple-touch / maskable
    print("wrote", HERE)


if __name__ == "__main__":
    main()
