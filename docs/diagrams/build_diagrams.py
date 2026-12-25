"""Draws the SeaLaneLog diagrams as SVG (light and dark) and PNG, with hand-set layouts.

Run from the repository root:

    python3 docs/diagrams/build_diagrams.py

It needs Pillow (to measure text) and google-chrome (to make the PNGs; skipped when missing).
The schema of the tables below is typed in here on purpose: only the key columns are shown, so
update it together with backend/app/db/migrations.sql and backend/app/db/gold.py.
"""

import shutil
import subprocess
import tempfile
from html import escape
from pathlib import Path

from PIL import ImageFont

OUT = Path(__file__).parent
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FAMILY = "'Noto Sans', 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "'Noto Sans Mono', 'DejaVu Sans Mono', Menlo, Consolas, monospace"

# Leosforge "Cut" palette (docs/brand/BRAND.md): the kit's neutrals and the SeaLaneLog blue. Header fills
# carry white text at 4.5:1 or more; every kind of table or box is also named in the legend.
THEMES = {
    "light": {
        "bg": "#ffffff", "ink": "#16171a", "muted": "#55575d", "line": "#8c8c89",
        "card": "#ffffff", "card_line": "#e1e0db", "row_alt": "#f6f5f2",
        "fact": "#2c60c8", "dim": "#1d4691", "src": "#55575d", "ops": "#7a5d00",
        "bronze": "#a0602a", "silver": "#6b6c70", "gold": "#8a6d00", "pk": "#8a6d00",
        "accent": "#2c60c8", "warn": "#c4520a", "ok": "#15803d", "badge": "#ecebe6",
        "e_vessel": "#2c60c8", "e_port": "#c4520a", "e_source": "#7c3aed", "e_other": "#66676a",
    },
    "dark": {
        "bg": "#111214", "ink": "#ecebe7", "muted": "#a6a7ab", "line": "#8a8a8d",
        "card": "#18191c", "card_line": "#2b2c30", "row_alt": "#202125",
        "fact": "#2c60c8", "dim": "#1d4691", "src": "#55575d", "ops": "#7a5d00",
        "bronze": "#a2612b", "silver": "#707175", "gold": "#8b6d00", "pk": "#e0b84a",
        "accent": "#4f8ef3", "warn": "#f08a3e", "ok": "#4ade80", "badge": "#202125",
        "e_vessel": "#4f8ef3", "e_port": "#f08a3e", "e_source": "#c4b5fd", "e_other": "#8a8a8d",
    },
}

_fonts: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def text_width(text: str, size: int, bold: bool = False) -> float:
    key = (BOLD_PATH if bold else FONT_PATH, size)
    if key not in _fonts:
        _fonts[key] = ImageFont.truetype(key[0], size)
    return _fonts[key].getlength(text)


class Canvas:
    def __init__(self, width: int, height: int, theme: str):
        self.w, self.h, self.t = width, height, THEMES[theme]
        self.parts: list[str] = []

    def add(self, markup: str) -> None:
        self.parts.append(markup)

    def rect(self, x, y, w, h, fill, stroke="none", r=10, sw=1.5, opacity=1.0, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" '
            f'stroke="{stroke}" stroke-width="{sw}" opacity="{opacity}"{d}/>'
        )

    def text(self, x, y, s, size=14, fill=None, bold=False, anchor="start", mono=False, italic=False):
        fill = fill or self.t["ink"]
        weight = "700" if bold else "400"
        family = MONO if mono else FAMILY
        style = ' font-style="italic"' if italic else ""
        self.add(
            f'<text x="{x}" y="{y}" font-family="{family}" font-size="{size}" '
            f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"{style}>{escape(s)}</text>'
        )

    def path(self, points, color, sw=2.2, dash=None, arrow=False):
        d = "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in points)
        extra = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(
            f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}" '
            f'stroke-linejoin="round" stroke-linecap="round"{extra}/>'
        )
        if arrow:
            self.arrow_head(points[-2], points[-1], color)

    def arrow_head(self, a, b, color, size=9):
        (x1, y1), (x2, y2) = a, b
        dx, dy = x2 - x1, y2 - y1
        n = (dx * dx + dy * dy) ** 0.5 or 1
        ux, uy = dx / n, dy / n
        px, py = -uy, ux
        p1 = (x2 - ux * size + px * size * 0.55, y2 - uy * size + py * size * 0.55)
        p2 = (x2 - ux * size - px * size * 0.55, y2 - uy * size - py * size * 0.55)
        self.add(f'<path d="M {x2:.1f} {y2:.1f} L {p1[0]:.1f} {p1[1]:.1f} L {p2[0]:.1f} {p2[1]:.1f} Z" fill="{color}"/>')

    def crow(self, at, toward, color, many: bool, optional: bool = False):
        """Relationship end drawn at `at`, the line leaves toward `toward` (the other table)."""
        (x, y), (tx, ty) = at, toward
        dx, dy = tx - x, ty - y
        n = (dx * dx + dy * dy) ** 0.5 or 1
        ux, uy = dx / n, dy / n
        px, py = -uy, ux
        s = 2.2
        if many:
            bx, by = x + ux * 13, y + uy * 13
            for k in (-1, 0, 1):
                self.add(
                    f'<line x1="{bx:.1f}" y1="{by:.1f}" x2="{x + px * 7 * k:.1f}" y2="{y + py * 7 * k:.1f}" '
                    f'stroke="{color}" stroke-width="{s}" stroke-linecap="round"/>'
                )
            ox, oy = x + ux * 21, y + uy * 21
        else:
            for off in (7, 12):
                cx, cy = x + ux * off, y + uy * off
                self.add(
                    f'<line x1="{cx + px * 6:.1f}" y1="{cy + py * 6:.1f}" x2="{cx - px * 6:.1f}" '
                    f'y2="{cy - py * 6:.1f}" stroke="{color}" stroke-width="{s}" stroke-linecap="round"/>'
                )
            ox, oy = x + ux * 20, y + uy * 20
        if optional:
            self.add(f'<circle cx="{ox:.1f}" cy="{oy:.1f}" r="4.2" fill="{self.t["bg"]}" stroke="{color}" stroke-width="2"/>')

    def svg(self) -> str:
        t = self.t
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" '
            f'width="{self.w}" height="{self.h}" role="img">'
            f'<rect width="{self.w}" height="{self.h}" fill="{t["bg"]}"/>' + "".join(self.parts) + "</svg>"
        )


ROW_H, HEAD_H, PAD = 25, 38, 14


class Table:
    """A card with a coloured header and one row per column: (name, type, badge)."""

    def __init__(self, name, rows, x, y, kind="src", note=None, min_width=0):
        self.name, self.rows, self.x, self.y, self.kind, self.note = name, rows, x, y, kind, note
        name_w = max(text_width(r[0], 13) for r in rows)
        type_w = max(text_width(r[1], 12) for r in rows)
        head_w = text_width(name, 15, True) + 2 * PAD + (text_width(note, 11) + 12 if note else 0)
        self.w = int(max(min_width, head_w, 26 + name_w + 28 + type_w + PAD * 2))
        self.h = HEAD_H + ROW_H * len(rows) + 8

    def anchor(self, side, row=None):
        if side == "left":
            return (self.x, self.y + (HEAD_H + ROW_H * row + ROW_H / 2 if row is not None else self.h / 2))
        if side == "right":
            return (self.x + self.w, self.y + (HEAD_H + ROW_H * row + ROW_H / 2 if row is not None else self.h / 2))
        if side == "top":
            return (self.x + (self.w / 2 if row is None else row), self.y)
        return (self.x + (self.w / 2 if row is None else row), self.y + self.h)

    def draw(self, c: Canvas):
        t = c.t
        c.rect(self.x + 2, self.y + 4, self.w, self.h, "#000000", r=11, opacity=0.06 if t["bg"] == "#ffffff" else 0.25)
        c.rect(self.x, self.y, self.w, self.h, t["card"], t["card_line"], r=11)
        c.add(
            f'<path d="M {self.x} {self.y + HEAD_H} V {self.y + 11} Q {self.x} {self.y} {self.x + 11} {self.y} '
            f'H {self.x + self.w - 11} Q {self.x + self.w} {self.y} {self.x + self.w} {self.y + 11} '
            f'V {self.y + HEAD_H} Z" fill="{t[self.kind]}"/>'
        )
        c.text(self.x + PAD, self.y + 25, self.name, 15, "#ffffff", True, mono=False)
        if self.note:
            c.text(self.x + self.w - PAD, self.y + 24, self.note, 11, "#ffffffcc", anchor="end", italic=True)
        for i, (name, kind, badge) in enumerate(self.rows):
            ry = self.y + HEAD_H + ROW_H * i
            if i % 2 == 1:
                c.add(f'<rect x="{self.x + 1}" y="{ry}" width="{self.w - 2}" height="{ROW_H}" fill="{t["row_alt"]}"/>')
            if badge:
                color = t["pk"] if badge == "PK" else t["accent"]
                c.add(
                    f'<rect x="{self.x + 8}" y="{ry + 5}" width="22" height="15" rx="4" fill="none" '
                    f'stroke="{color}" stroke-width="1.4"/>'
                )
                c.text(self.x + 19, ry + 16.5, badge, 9, color, True, anchor="middle")
            c.text(self.x + 38, ry + 17, name, 13, t["ink"], bold=bool(badge), mono=False)
            c.text(self.x + self.w - PAD, ry + 17, kind, 12, t["muted"], anchor="end")


def relation(c, a, b, color, one_end, many_end, via, a_opt=False, b_opt=False, dash=None):
    """Orthogonal link from point a to point b through `via` waypoints, with crow's feet."""
    pts = [a, *via, b]
    c.path(pts, color, dash=dash)
    c.crow(a, pts[1], color, many=(one_end == "many"), optional=a_opt)
    c.crow(b, pts[-2], color, many=(many_end == "many"), optional=b_opt)


def title(c, heading, sub=None, x=40, y=52):
    c.text(x, y, heading, 26, c.t["ink"], True)
    if sub:
        c.text(x, y + 26, sub, 14.5, c.t["muted"])


def legend(c, x, y, items):
    for label, color, shape in items:
        if shape == "rect":
            c.rect(x, y - 11, 22, 14, color, r=4)
        else:
            c.path([(x, y - 4), (x + 22, y - 4)], color, sw=3)
        c.text(x + 30, y, label, 12.5, c.t["muted"])
        x += 30 + text_width(label, 12.5) + 26


# ---------------------------------------------------------------------------------------------
# 1. Source tables (migrations.sql)
# ---------------------------------------------------------------------------------------------


def ulink(c, src, sx, dst, dx, y_bus, color, dash=None, optional=False, via_x=None):
    """Parent bottom -> child top: down to a horizontal bus, along it, down into the child."""
    pts = [(sx, src.y + src.h), (sx, y_bus)]
    if via_x is not None:
        pts += [(via_x, y_bus), (via_x, dst.y)]
        dx = via_x
    else:
        pts += [(dx, y_bus), (dx, dst.y)]
    c.path(pts, color, dash=dash)
    c.crow(pts[0], pts[1], color, many=False)
    c.crow(pts[-1], pts[-2], color, many=True, optional=optional)


def source_erd(theme):
    c = Canvas(1900, 1090, theme)
    title(c, "SeaLaneLog source tables", "Hot buffer in DuckDB, twelve tables. Links are logical: the DDL declares no foreign keys.")
    v = Table("vessels", [
        ("mmsi", "BIGINT", "PK"), ("imo", "BIGINT", ""), ("name / callsign", "VARCHAR", ""), ("flag_iso2", "VARCHAR", ""),
        ("vessel_category", "VARCHAR", ""), ("glec_vessel_class", "VARCHAR", ""), ("length_m / beam_m", "DOUBLE", ""),
        ("sanctioned", "BOOLEAN", ""),
    ], 40, 140, "dim", note="registry")
    mrv = Table("vessel_emissions_mrv", [
        ("imo", "BIGINT", "PK"), ("reporting_year", "INTEGER", "PK"), ("total_co2_tonnes", "DOUBLE", ""),
        ("ttw_kg_co2_per_nm", "DOUBLE", ""),
    ], 560, 140, "src", note="EMSA THETIS-MRV")
    block = Table("mmsi_blocklist", [
        ("mmsi", "BIGINT", "PK"), ("reason", "VARCHAR", ""), ("requested_at", "TIMESTAMP", ""), ("source", "VARCHAR", ""),
    ], 1060, 140, "ops", note="removal requests")
    ports = Table("ports", [
        ("port_id", "VARCHAR", "PK"), ("unlocode", "VARCHAR", ""), ("name", "VARCHAR", ""), ("country_code", "VARCHAR(2)", ""),
        ("latitude / longitude", "DOUBLE", ""), ("geofence_radius_m", "DOUBLE", ""),
    ], 1470, 140, "dim", note="registry")
    ais = Table("ais_positions", [
        ("mmsi", "BIGINT", "FK"), ("ts", "TIMESTAMP", ""), ("latitude / longitude", "DOUBLE", ""),
        ("sog_knots / cog_deg", "DOUBLE", ""), ("source", "VARCHAR", ""),
    ], 40, 520, "bronze", note="Bronze, 30 days")
    latest = Table("vessel_latest_state", [
        ("mmsi", "BIGINT", "PK"), ("ts", "TIMESTAMP", ""), ("current_port_id", "VARCHAR", "FK"),
        ("port_state", "VARCHAR", ""), ("live_ttw_kg_co2_hr", "DOUBLE", ""), ("emissions_basis", "VARCHAR", ""),
    ], 490, 520, "src")
    calls = Table("port_calls", [
        ("call_id", "VARCHAR", "PK"), ("mmsi", "BIGINT", "FK"), ("port_id", "VARCHAR", "FK"),
        ("arrival_ts", "TIMESTAMP", ""), ("departure_ts", "TIMESTAMP", ""), ("detection_source", "VARCHAR", ""),
    ], 920, 520, "fact", note="derived")
    voy = Table("voyages", [
        ("voyage_id", "VARCHAR", "PK"), ("mmsi", "BIGINT", "FK"), ("origin_port_id", "VARCHAR", "FK"),
        ("dest_port_id", "VARCHAR", "FK"), ("departure_ts / arrival_ts", "TIMESTAMP", ""),
        ("actual_sailed_nm", "DOUBLE", ""), ("estimated_voyage_ttw_t_co2", "DOUBLE", ""),
    ], 1340, 520, "fact", note="derived")
    lake = Table("lake_watermarks", [
        ("dataset", "VARCHAR", "PK"), ("last_flushed_ts", "TIMESTAMP", ""), ("last_flush_uri", "VARCHAR", ""), ("row_count", "BIGINT", ""),
    ], 40, 830, "ops")
    days = Table("port_call_backfill_days", [
        ("source", "VARCHAR", "PK"), ("day", "DATE", "PK"), ("backfill_run_id", "VARCHAR", ""), ("calls_added", "BIGINT", ""),
    ], 440, 830, "ops")
    prov = Table("port_call_provenance", [
        ("call_id", "VARCHAR", "PK"), ("source", "VARCHAR", ""), ("source_licence", "VARCHAR", ""), ("backfill_run_id", "VARCHAR", ""),
    ], 860, 830, "src")
    anom = Table("vessel_anomalies", [
        ("event_id", "VARCHAR", "PK"), ("mmsi", "BIGINT", "FK"), ("event_type", "VARCHAR", ""), ("severity", "VARCHAR", ""),
        ("detected_ts", "TIMESTAMP", ""),
    ], 1150, 830, "fact", note="derived")
    for table in (v, mrv, block, ports, ais, latest, calls, voy, lake, days, prov, anom):
        table.draw(c)
    ev, ep, es = c.t["e_vessel"], c.t["e_port"], c.t["e_source"]
    base = 520
    # vessel (MMSI) links: parent bottom, five buses, one per child
    ulink(c, v, v.x + 60, ais, ais.x + 60, base - 100, ev)
    ulink(c, v, v.x + 120, latest, latest.x + 60, base - 90, ev, optional=True)
    ulink(c, v, v.x + 180, calls, calls.x + 60, base - 80, ev)
    ulink(c, v, v.x + 240, voy, voy.x + 60, base - 70, ev)
    ulink(c, v, v.x + 300, anom, anom.x + 60, base - 60, ev, via_x=calls.x + calls.w + 22)
    # port links
    ulink(c, ports, ports.x + 60, latest, latest.x + 260, base - 40, ep, optional=True)
    ulink(c, ports, ports.x + 120, calls, calls.x + 240, base - 30, ep)
    ulink(c, ports, ports.x + 180, voy, voy.x + 200, base - 20, ep)
    ulink(c, ports, ports.x + 240, voy, voy.x + 330, base - 10, ep, dash="7 5")
    # imo link vessels -> emissions, and provenance under port_calls
    a, b = v.anchor("right", 1), mrv.anchor("left", 0)
    c.path([a, (a[0] + 25, a[1]), (a[0] + 25, b[1]), b], es, dash="7 5")
    c.crow(a, (a[0] + 25, a[1]), es, many=False)
    c.crow(b, (b[0] - 25, b[1]), es, many=True)
    c.text((a[0] + b[0]) / 2 + 30, b[1] - 10, "IMO", 12, c.t["muted"], anchor="middle", italic=True)
    p1 = (calls.x + 110, calls.y + calls.h)
    p2 = (prov.x + 110, prov.y)
    c.path([p1, (p1[0], p1[1] + 35), (p2[0], p1[1] + 35), p2], c.t["e_other"])
    c.crow(p1, (p1[0], p1[1] + 35), c.t["e_other"], many=False)
    c.crow(p2, (p2[0], p1[1] + 35), c.t["e_other"], many=False, optional=True)
    c.text(1090, 112, "enforces removal requests at ingestion", 12, c.t["muted"], italic=True)
    legend(c, 40, 1062, [("vessel link (MMSI)", ev, "line"), ("port link", ep, "line"), ("IMO link", es, "line"),
                         ("registry", c.t["dim"], "rect"), ("derived", c.t["fact"], "rect"), ("bronze", c.t["bronze"], "rect"),
                         ("operations", c.t["ops"], "rect")])
    return c


# ---------------------------------------------------------------------------------------------
# 2. Gold star (gold.py)
# ---------------------------------------------------------------------------------------------


def gold_star(theme, brief=False):
    full = not brief
    c = Canvas(1700, 1240, theme) if full else Canvas(1500, 800, theme)
    title(c, "SeaLaneLog Gold: a star of events", "Hash keys everywhere. Facts keep the vessel version that was valid at the event.")
    t = c.t

    def cols(rows, keep):
        return rows if full else [r for r in rows if r[0] in keep]

    dv = [("vessel_key", "hash", "PK"), ("imo / mmsi", "BIGINT", ""), ("name / callsign", "VARCHAR", ""),
          ("flag_iso2", "VARCHAR", ""), ("vessel_category", "VARCHAR", ""), ("glec_vessel_class", "VARCHAR", ""),
          ("length_m / beam_m / gross_tonnage", "DOUBLE", ""), ("valid_from / valid_to", "TIMESTAMP", ""),
          ("is_current / is_stub", "BOOLEAN", "")]
    dp = [("port_key", "hash", "PK"), ("port_id", "VARCHAR", ""), ("unlocode", "VARCHAR", ""), ("name", "VARCHAR", ""),
          ("country_code", "VARCHAR(2)", ""), ("latitude / longitude", "DOUBLE", "")]
    ds = [("source_key", "hash", "PK"), ("source", "VARCHAR", ""), ("commercial_safe", "BOOLEAN", "")]
    fpc = [("port_call_key", "hash", "PK"), ("vessel_key", "hash", "FK"), ("vessel_match", "VARCHAR", ""),
           ("port_key", "hash", "FK"), ("source_key", "hash", "FK"), ("arrival_ts", "TIMESTAMP", ""),
           ("departure_ts", "TIMESTAMP", ""), ("dwell_hours", "DOUBLE", ""), ("detection_source", "VARCHAR", "")]
    fst = [("stay_key", "hash", "PK"), ("vessel_key", "hash", "FK"), ("vessel_match", "VARCHAR", ""),
           ("port_key", "hash", "FK"), ("entered_at", "TIMESTAMP", ""), ("departed_at", "TIMESTAMP", ""),
           ("duration_s", "DOUBLE", ""), ("stay_type", "VARCHAR", "")]
    fvo = [("voyage_key", "hash", "PK"), ("vessel_key", "hash", "FK"), ("vessel_match", "VARCHAR", ""),
           ("origin_port_key", "hash", "FK"), ("dest_port_key", "hash", "FK"), ("departure_ts", "TIMESTAMP", ""),
           ("arrival_ts", "TIMESTAMP", ""), ("actual_sailed_nm", "DOUBLE", ""), ("estimated_voyage_ttw_t_co2", "DOUBLE", ""),
           ("intensity_source", "VARCHAR", ""), ("commercial_safe", "BOOLEAN", "")]
    keepv = {"vessel_key", "imo / mmsi", "name / callsign", "vessel_category", "valid_from / valid_to"}
    keepp = {"port_key", "port_id", "name"}
    keepf = {"port_call_key", "stay_key", "voyage_key", "vessel_key", "port_key", "origin_port_key", "dest_port_key",
             "source_key", "arrival_ts", "departure_ts", "entered_at", "departed_at", "actual_sailed_nm",
             "estimated_voyage_ttw_t_co2"}
    vh_rows = [("vessel_key", "hash", "PK"), ("identity_key", "VARCHAR", ""), ("imo / mmsi", "BIGINT", ""),
               ("name / callsign", "VARCHAR", ""), ("observed_at", "TIMESTAMP", "")]
    if full:
        Vh = Table("vessel_history", vh_rows, 40, 150, "ops", note="append only")
        Dv = Table("dim_vessel", cols(dv, keepv), 420, 150, "dim", note="one row per version")
        Dp = Table("dim_port", dp, 930, 150, "dim")
        Ds = Table("dim_source", ds, 1290, 150, "dim")
        Fc = Table("fact_port_call", fpc, 60, 600, "fact", note="closed events")
        Fs = Table("fact_stay", fst, 520, 640, "fact", note="closed events")
        Fv = Table("fact_voyage", fvo, 920, 600, "fact", note="closed events")
        Gs = Table("gold_snapshot", [("snapshot_date", "DATE", "PK"), ("built_at", "TIMESTAMP", ""),
                   ("data_through", "TIMESTAMP", ""), ("row_counts", "VARCHAR", "")], 60, 960, "ops", note="weekly manifest")
        Rr = Table("removal_requests", [("request_id", "VARCHAR", "PK"), ("mmsi / imo", "BIGINT", ""),
                   ("period_start / end", "TIMESTAMP", ""), ("decision", "VARCHAR", ""),
                   ("justification_category", "VARCHAR", ""), ("redaction_run", "VARCHAR", "")], 520, 960, "ops", note="register")
        Ea = Table("agg_port_activity", [("week_start", "DATE", "PK"), ("port_key", "hash", "PK"),
                   ("vessel_category", "VARCHAR", "PK"), ("length_band", "VARCHAR", "PK"), ("vessels", "INTEGER", ""),
                   ("port_calls", "INTEGER", ""), ("dwell_hours", "DOUBLE", "")], 920, 960, "fact",
                   note="anonymous, at least 5 vessels")
        bus = 100
    else:
        Vh = Table("vessel_history", [("vessel_key", "hash", "PK"), ("observed_at", "TIMESTAMP", "")], 40, 140, "ops", note="append only")
        Dv = Table("dim_vessel", cols(dv, keepv), 390, 140, "dim", note="one row per version")
        Dp = Table("dim_port", cols(dp, keepp), 830, 140, "dim")
        Ds = Table("dim_source", ds, 1130, 140, "dim")
        Fc = Table("fact_port_call", cols(fpc, keepf), 60, 470, "fact")
        Fs = Table("fact_stay", cols(fst, keepf), 480, 500, "fact")
        Fv = Table("fact_voyage", cols(fvo, keepf), 880, 470, "fact")
        Gs = Rr = Ea = None
        bus = 95
    for tb in [Vh, Dv, Dp, Ds, Fc, Fs, Fv] + [x for x in (Gs, Rr, Ea) if x]:
        tb.draw(c)
    ev, ep, es = t["e_vessel"], t["e_port"], t["e_source"]

    def link(src, sx, dst, frac, level, color, dash=None, optional=False):
        """Dimension bottom -> fact top through a horizontal bus at `level` pixels above the fact row."""
        top = min(Fc.y, Fv.y)
        y_bus = top - level
        dx = dst.x + dst.w * frac
        pts = [(sx, src.y + src.h), (sx, y_bus), (dx, y_bus), (dx, dst.y)]
        c.path(pts, color, dash=dash)
        c.crow(pts[0], pts[1], color, many=False)
        c.crow(pts[-1], pts[-2], color, many=True, optional=optional)

    v0 = Dv.x + Dv.w
    link(Dv, Dv.x + Dv.w * 0.30, Fc, 0.25, bus, ev)
    link(Dv, Dv.x + Dv.w * 0.50, Fs, 0.30, bus - 10, ev)
    link(Dv, Dv.x + Dv.w * 0.70, Fv, 0.20, bus - 20, ev)
    link(Dp, Dp.x + Dp.w * 0.20, Fc, 0.60, bus - 40, ep)
    link(Dp, Dp.x + Dp.w * 0.40, Fs, 0.65, bus - 50, ep)
    link(Dp, Dp.x + Dp.w * 0.60, Fv, 0.45, bus - 60, ep)
    link(Dp, Dp.x + Dp.w * 0.80, Fv, 0.75, bus - 70, ep, dash="7 5")
    link(Ds, Ds.x + Ds.w * 0.5, Fc, 0.90, bus - 90, es, optional=True)
    # vessel_history builds the dim_vessel versions
    a, b = Vh.anchor("right", 0), Dv.anchor("left", 0)
    c.path([a, b], t["e_other"], dash="7 5")
    c.crow(a, b, t["e_other"], many=True)
    c.crow(b, a, t["e_other"], many=False)
    c.text((a[0] + b[0]) / 2, a[1] - 10, "builds versions", 12, t["muted"], anchor="middle", italic=True)
    if full:
        legend(c, 60, 1212, [("vessel link", ev, "line"), ("port link", ep, "line"), ("source link", es, "line"),
                             ("dimension", t["dim"], "rect"), ("fact", t["fact"], "rect"), ("support", t["ops"], "rect")])
        c.text(1300, 1212, "Gold is saved in weekly dated snapshots.", 12.5, t["muted"])
    else:
        legend(c, 50, 770, [("vessel link", ev, "line"), ("port link", ep, "line"), ("source link", es, "line"),
                            ("dimension", t["dim"], "rect"), ("fact", t["fact"], "rect")])
    return c


# ---------------------------------------------------------------------------------------------
# 3. Flows
# ---------------------------------------------------------------------------------------------


def box(c, x, y, w, h, heading, lines, kind, sub=None):
    t = c.t
    c.rect(x + 2, y + 4, w, h, "#000000", r=14, opacity=0.06 if t["bg"] == "#ffffff" else 0.25)
    c.rect(x, y, w, h, t["card"], t["card_line"], r=14)
    c.add(
        f'<path d="M {x} {y + 36} V {y + 14} Q {x} {y} {x + 14} {y} H {x + w - 14} Q {x + w} {y} {x + w} {y + 14} V {y + 36} Z" fill="{t[kind]}"/>'
    )
    c.text(x + 16, y + 25, heading, 15, "#ffffff", True)
    for i, line in enumerate(lines):
        c.text(x + 16, y + 60 + i * 21, line, 13.5, t["ink"])
    if sub:
        c.text(x + 16, y + h - 14, sub, 12, t["muted"], italic=True)


def architecture(theme):
    c = Canvas(1500, 720, theme)
    t = c.t
    title(c, "How SeaLaneLog moves data", "From open AIS feeds to the map. One writer, one database file, one lake.")
    c.rect(300, 120, 640, 560, t["row_alt"], t["card_line"], r=20, sw=1.4)
    c.text(322, 148, "Backend (FastAPI, self-hosted, behind a Cloudflare Tunnel)", 14, t["muted"], True)
    box(c, 40, 150, 220, 130, "Digitraffic", ["MQTT and REST", "Finland, Baltic"], "src")
    box(c, 40, 310, 220, 130, "BarentsWatch", ["WebSocket", "Norway, Svalbard"], "src")
    box(c, 40, 470, 220, 130, "Open Waters", ["WebSocket", "selected ports"], "src")
    box(c, 330, 190, 210, 110, "Privacy filter", ["no Class B, leisure,", "military, blocklist"], "ops")
    box(c, 330, 380, 210, 100, "Live store", ["in memory,", "WebSocket stream"], "dim")
    box(c, 330, 540, 210, 110, "Single writer", ["5 s micro-batches,", "the only DB writer"], "fact")
    box(c, 640, 380, 270, 130, "DuckDB hot buffer", ["Bronze: 48 hours", "ports, vessels, port calls,", "voyages, anomalies"], "fact")
    box(c, 640, 560, 270, 100, "Engines", ["port calls, voyages,", "emissions, anomalies"], "dim")
    box(c, 640, 190, 270, 110, "Reference data", ["NGA WPI, UN/LOCODE,", "EMSA THETIS-MRV, OpenSanctions"], "src")
    box(c, 1000, 380, 220, 130, "Cloudflare R2 lake", ["Parquet, ZSTD", "ais/ 30 days, events/,", "reference/, live/, gold/"], "bronze")
    box(c, 1260, 150, 200, 120, "Pages worker", ["proxies /api and /ws,", "adds the Access token"], "dim")
    box(c, 1260, 330, 200, 110, "React map", ["MapLibre, deck.gl,", "English and German"], "fact")
    line = c.t["line"]
    # feeds -> filter
    for y in (215, 375, 535):
        c.path([(260, y), (295, y), (295, 245), (330, 245)] if y != 215 else [(260, y), (295, y), (295, 245), (330, 245)], line, arrow=False)
    c.arrow_head((295, 245), (330, 245), line)
    c.path([(435, 300), (435, 380)], line, arrow=True)
    c.path([(435, 480), (435, 540)], line, arrow=True)
    c.path([(540, 595), (590, 595), (590, 445), (640, 445)], line, arrow=True)
    c.path([(775, 560), (775, 510)], line, arrow=True)
    c.path([(775, 300), (775, 380)], line, arrow=True)
    c.path([(910, 445), (1000, 445)], line, arrow=True)
    c.text(918, 432, "hourly", 12, t["muted"], italic=True)
    c.path([(540, 430), (600, 430), (600, 335), (1215, 335), (1215, 210), (1260, 210)], t["accent"], arrow=True)
    c.text(1080, 325, "live stream and read-only API", 12.5, t["accent"], anchor="middle", italic=True)
    c.path([(1360, 270), (1360, 330)], line, arrow=True)
    c.path([(1220, 480), (1240, 480), (1240, 400), (1260, 400)], line, arrow=True, dash="6 5")
    c.text(1232, 534, "snapshot mode", 12, t["muted"], anchor="middle", italic=True)
    return c


def medallion(theme):
    c = Canvas(1170, 690, theme)
    t = c.t
    title(c, "Bronze, Silver, Gold", "What is kept, for how long, and what happens on a removal request.")
    layers = [
        (40, "Bronze", "bronze", "raw positions", ["ais_positions", "hot buffer 48 hours", "lake ais/ partitions"], "30 days"),
        (420, "Silver", "silver", "cleaned tracks", ["silver_ais_positions", "drift removed, berth jitter", "collapsed; pruned only once a", "weekly Gold snapshot covers it"], "90 days"),
        (800, "Gold", "gold", "events and dimensions", ["fact_port_call, fact_stay,", "fact_voyage, dim_vessel,", "dim_port, dim_source"], "no fixed end"),
    ]
    for x, name, kind, sub, lines, keep in layers:
        c.rect(x, 130, 330, 300, t["card"], t["card_line"], r=18)
        c.add(
            f'<path d="M {x} 190 V 148 Q {x} 130 {x + 18} 130 H {x + 312} Q {x + 330} 130 {x + 330} 148 V 190 Z" fill="{t[kind]}"/>'
        )
        c.text(x + 22, 168, name, 24, "#ffffff", True)
        c.text(x + 308, 168, sub, 13, "#ffffffdd", anchor="end", italic=True)
        for i, line in enumerate(lines):
            c.text(x + 22, 222 + i * 24, line, 15, t["ink"], mono=False)
        c.rect(x + 22, 330, 286, 70, t["row_alt"], t["card_line"], r=12)
        c.text(x + 40, 358, "kept", 12.5, t["muted"])
        c.text(x + 40, 387, keep, 22, t[kind], True)
    c.path([(370, 280), (420, 280)], t["line"], sw=3, arrow=True)
    c.text(395, 262, "clean", 12, t["muted"], anchor="middle", italic=True)
    c.path([(750, 280), (800, 280)], t["line"], sw=3, arrow=True)
    c.text(775, 262, "enrich", 12, t["muted"], anchor="middle", italic=True)
    c.rect(40, 510, 1090, 150, t["card"], t["card_line"], r=16)
    c.text(62, 545, "Removal request (when justified)", 17, t["ink"], True)
    c.text(62, 575, "MMSI or IMO, and since when or for which period.", 14, t["muted"])
    c.text(62, 602, "Bronze and Silver positions of the vessel are deleted. Derived records and Gold rows in the period are deleted, no tombstones.", 14, t["muted"])
    c.text(62, 629, "The register keeps the MMSI or IMO, dates, decision and reason indefinitely; the requester's contact data for 3 years.", 14, t["muted"])
    c.path([(205, 510), (205, 445)], t["warn"], arrow=True, dash="6 5")
    c.path([(585, 510), (585, 445)], t["warn"], arrow=True, dash="6 5")
    c.path([(965, 510), (965, 445)], t["warn"], arrow=True, dash="6 5")
    return c


def workflow(theme):
    c = Canvas(1500, 570, theme)
    t = c.t
    title(c, "How it is built with AI agents", "Written rules first, tests and CI as the gate, the decisions stay with the maintainer.")
    steps = [
        (40, 140, "Spec", ["PROJECT_SPEC.md", "frozen contract"], "src"),
        (300, 140, "Rules", ["AGENTS.md", "stack, phases, secrets"], "ops"),
        (560, 140, "Phase N", ["one phase at a time,", "parallel worktrees"], "dim"),
        (820, 140, "Agents build", ["code and tests", "never real credentials"], "fact"),
        (1080, 140, "Verify", ["pytest, ruff, tsc,", "node tests"], "fact"),
        (1080, 400, "Pull request", ["branch, CI:", "tests and gitleaks"], "dim"),
        (820, 400, "Review", ["the maintainer decides:", "licence, privacy, scope"], "ops"),
        (560, 400, "Deploy", ["Cloudflare Pages", "and the tunnel"], "src"),
        (300, 400, "PROGRESS.md", ["files, outputs,", "known limits"], "src"),
    ]
    for x, y, head, lines, kind in steps:
        box(c, x, y, 220, 120, head, lines, kind)
    line = t["line"]
    for x in (260, 520, 780, 1040):
        c.path([(x, 200), (x + 40, 200)], line, sw=2.6, arrow=True)
    c.path([(1190, 260), (1190, 400)], line, sw=2.6, arrow=True)
    for x in (1080, 820, 560):
        c.path([(x, 460), (x - 40, 460)], line, sw=2.6, arrow=True)
    c.path([(1190, 140), (1190, 120), (930, 120), (930, 140)], t["warn"], sw=2, dash="6 5", arrow=True)
    c.text(1060, 108, "a check fails: back to the agents", 12.5, t["warn"], anchor="middle", italic=True)
    c.path([(300, 460), (280, 460), (280, 120), (670, 120), (670, 140)], t["accent"], sw=2, dash="6 5", arrow=True)
    c.text(475, 108, "the next phase starts only when every check passes", 12.5, t["accent"], anchor="middle", italic=True)
    return c


DIAGRAMS = {
    "architecture": lambda th: architecture(th),
    "medallion": lambda th: medallion(th),
    "ai-workflow": lambda th: workflow(th),
    "source-erd": lambda th: source_erd(th),
    "gold-star": lambda th: gold_star(th),
    "gold-star-brief": lambda th: gold_star(th, brief=True),
}


def png(svg_path: Path, width: int, height: int) -> None:
    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    if not chrome:
        print("no chrome: PNG skipped for", svg_path.name)
        return
    with tempfile.TemporaryDirectory() as tmp:
        html = Path(tmp) / "page.html"
        html.write_text(
            f'<!doctype html><body style="margin:0"><img src="{svg_path.resolve().as_uri()}" '
            f'width="{width}" height="{height}" style="display:block"></body>'
        )
        subprocess.run(
            [chrome, "--headless=new", "--no-sandbox", "--hide-scrollbars", "--force-device-scale-factor=2",
             f"--window-size={width},{height}", f"--screenshot={svg_path.with_suffix('.png')}", html.as_uri()],
            check=True, capture_output=True,
        )


def main() -> None:
    for name, make in DIAGRAMS.items():
        for theme in ("light", "dark"):
            canvas = make(theme)
            suffix = "" if theme == "light" else "-dark"
            path = OUT / f"{name}{suffix}.svg"
            path.write_text(canvas.svg())
            png(path, canvas.w, canvas.h)
            print("wrote", path.name)


if __name__ == "__main__":
    main()
