"""Shared helpers for the logo builder (build_sealanelog.py): palette, outlined text, SVG wrapper.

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


def svg(width, height, body, label):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
            f'role="img" aria-label="{label}">{body}</svg>\n')
