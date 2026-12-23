"""Port zones inferred from where ships berth.

UN/LOCODE and WPI give one point per port, often the town or the harbour master's office, with a
radius by harbour size. Many berths lie outside that circle, so the ships moored there never make
a port call. This module clusters the berth stays of the Gold layer (``gold_stationary_stays``,
every AIS source) that lie in no port's geofence, and gives each cluster to the nearest port:

- **reference**: the port's point and radius move to its main berth cluster, when almost no
  berth stays lie inside its current geofence;
- **terminal**: otherwise the cluster becomes an extra zone of the port's area, used by
  port-call detection (``PortCallDetector(zones=...)``) but not stored in the ports table.

Only stays that look like a ship alongside count as evidence: passenger, cargo and tanker ships
(AIS types 60-89; tugs, pilots, dredgers and other service craft berth anywhere), a Gold stay of
type ``berth`` (most pings reported moored, or no status and under 50 m of swing; most pings at
anchor make it an anchorage), at least an hour long and swinging at most 100 m. A cluster where
anchorage stays outnumber berth stays is an anchorage and is left out. A cluster needs a minimum
of stays and distinct ships, a port within ``attach_max_m``, and a zone that does not overlap
another port's geofence or zone (it shrinks to fit, or is dropped).

The result is written to ``app/ingestion/port_zones.json`` with each zone's evidence (stays,
ships, first and last day) and listed in ``docs/PORT_ZONES.md``; ``app.ingestion.port_corrections``
applies it. It is inferred, not registry data, and the API says so with the port.

Run on a read-only copy of the hot buffer:
``uv run python -m app.ingestion.port_berths --database copy.duckdb --write``
"""

import argparse
import json
import logging
from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, date, datetime
from math import atan2, cos, degrees, radians
from pathlib import Path
from statistics import median

import duckdb

from app.config import ROOT
from app.db.bulk import bulk_temp_table
from app.db.connection import read_rows
from app.engines.port_calls import PortIndex
from app.geo import Point, SphereGrid, distance_m
from app.ingestion.port_corrections import (
    CORRECTIONS,
    INFERRED_FILE,
    DuplicatePair,
    active_ports,
    apply_corrections,
    inferred_zones,
    merge_choices,
    merge_duplicates,
    pair_duplicates,
)
from app.schemas import Port

logger = logging.getLogger(__name__)
REPORT_FILE = ROOT / "docs/PORT_ZONES.md"
NO_FILE = Path("/nonexistent/port_zones.json")


@dataclass(frozen=True)
class BerthRules:
    # Evidence: a ship alongside, not at anchor and not a service craft.
    min_ship_type: int = 60
    max_ship_type: int = 89
    min_dwell_s: float = 3600
    max_swing_m: float = 100
    # Clustering: greedy discs of cluster_radius_m seeded at the densest seed_cell_m cells.
    seed_cell_m: float = 300
    cluster_radius_m: float = 1500
    min_seed: int = 3  # stays around a seed cell
    min_stays: int = 15
    min_ships: int = 8
    # Anchorage stays over this share of all stays in the zone make it an anchorage.
    max_anchorage_share: float = 0.5
    # Inland vessels are no evidence: no IMO number (they carry an ENI number) and either AIS
    # type 69, 79 or 89 or a barge's hull (beam up to inland_max_beam_m, length in bounds).
    inland_ship_types: tuple[int, ...] = (69, 79, 89)
    inland_max_beam_m: float = 11.6
    inland_min_length_m: float = 50
    inland_max_length_m: float = 140
    # Passage: at a lock or a waiting berth ships leave the way they were going; at a terminal
    # they turn back. A stay passes through when the bearing from the ship's last position
    # 1-10 km before it to the stay and from the stay to its first position 1-10 km after it
    # (Silver, within 3 h) differ by less than through_max_turn_deg. A cluster where at least
    # max_through_share of min_through_known such stays pass through is left out.
    through_max_turn_deg: float = 60
    max_through_share: float = 0.6
    min_through_known: int = 8
    # Zone radius: the 90th percentile of the stays' distances plus a margin, within bounds.
    zone_margin_m: float = 500
    zone_min_radius_m: float = 1000
    zone_max_radius_m: float = 3000
    # A zone shrunk to keep clear of other ports must keep this radius and half its stays.
    zone_floor_m: float = 500
    # The farthest a cluster's centre may lie from the point of the port it is given to: the
    # port's radius plus attach_beyond_m, and never more than attach_max_m.
    attach_beyond_m: float = 6_000
    attach_max_m: float = 15_000
    # Move the reference point when the main cluster holds this share of the port's clusters'
    # stays and the current geofence holds at most move_max_inside of the cluster's stays.
    move_min_share: float = 0.6
    move_max_inside: float = 0.1


@dataclass(frozen=True)
class Stay:
    latitude: float
    longitude: float
    mmsi: int
    entered_at: datetime
    departed_at: datetime
    through: bool | None = None  # passed through rather than turned back (see BerthRules)


@dataclass
class Cluster:
    latitude: float
    longitude: float
    radius_m: float
    stays: list[Stay] = field(repr=False)

    @property
    def ships(self) -> int:
        return len({stay.mmsi for stay in self.stays})


@dataclass
class Evidence:
    berths: list[Stay]  # the evidence stays
    anchorage_points: list[Point]  # every anchorage stay of the same ship types
    berth_points: list[Point]  # every berth stay of the same ship types


def load_evidence(db: duckdb.DuckDBPyConnection, rules: BerthRules,
                  since: datetime | None = None) -> Evidence:
    rows = read_rows(
        db,
        """SELECT s.mmsi, s.centroid_lat, s.centroid_lon, s.entered_at, s.departed_at,
                  s.duration_s, s.max_swing_m, s.stay_type, v.imo, v.ais_ship_type,
                  v.length_m, v.beam_m
           FROM gold_stationary_stays s JOIN vessels v USING (mmsi)
           WHERE v.ais_ship_type BETWEEN ? AND ? AND s.departed_at >= ?
             AND s.mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)
           ORDER BY s.mmsi, s.entered_at""",
        [rules.min_ship_type, rules.max_ship_type, since or datetime(1970, 1, 1)],
    )
    evidence = Evidence([], [], [])
    for row in rows:
        point = Point(row["centroid_lat"], row["centroid_lon"])
        if row["stay_type"] == "anchorage":
            evidence.anchorage_points.append(point)
            continue
        evidence.berth_points.append(point)
        if is_inland(row, rules):
            continue
        if row["duration_s"] >= rules.min_dwell_s and row["max_swing_m"] <= rules.max_swing_m:
            evidence.berths.append(Stay(*point, row["mmsi"], row["entered_at"], row["departed_at"]))
    through = passes_through(db, evidence.berths, rules)
    evidence.berths = [replace(stay, through=through.get((stay.mmsi, stay.entered_at)))
                       for stay in evidence.berths]
    return evidence


def _bearing(a: Point, b: Point) -> float:
    return degrees(atan2((b.longitude - a.longitude) * cos(radians(a.latitude)),
                         b.latitude - a.latitude))


def passes_through(db: duckdb.DuckDBPyConnection, stays: list[Stay],
                   rules: BerthRules) -> dict[tuple[int, datetime], bool]:
    """Whether each stay with Silver positions around it passes through (see BerthRules)."""
    tables = {row["table_name"] for row in read_rows(
        db, "SELECT table_name FROM duckdb_tables() WHERE schema_name = 'main'")}
    if not stays or "silver_ais_positions" not in tables:
        return {}
    bulk_temp_table(
        db, "berth_stay_keys",
        {"mmsi": "BIGINT", "entered_at": "TIMESTAMP", "departed_at": "TIMESTAMP",
         "lat": "DOUBLE", "lon": "DOUBLE"},
        [(s.mmsi, s.entered_at, s.departed_at, s.latitude, s.longitude) for s in stays],
    )
    meters = ("111195 * sqrt(pow(p.latitude - s.lat, 2)"
              " + pow((p.longitude - s.lon) * cos(radians(s.lat)), 2))")
    try:
        rows = db.execute(f"""
            WITH pre AS (
                SELECT s.mmsi, s.entered_at, arg_max(p.latitude, p.ts) AS lat,
                       arg_max(p.longitude, p.ts) AS lon
                FROM berth_stay_keys s JOIN silver_ais_positions p ON p.mmsi = s.mmsi
                 AND p.ts BETWEEN s.entered_at - INTERVAL 3 HOUR AND s.entered_at
                WHERE p.record_kind = 'underway' AND {meters} BETWEEN 1000 AND 10000
                GROUP BY ALL),
            post AS (
                SELECT s.mmsi, s.entered_at, arg_min(p.latitude, p.ts) AS lat,
                       arg_min(p.longitude, p.ts) AS lon
                FROM berth_stay_keys s JOIN silver_ais_positions p ON p.mmsi = s.mmsi
                 AND p.ts BETWEEN s.departed_at AND s.departed_at + INTERVAL 3 HOUR
                WHERE p.record_kind = 'underway' AND {meters} BETWEEN 1000 AND 10000
                GROUP BY ALL)
            SELECT s.mmsi, s.entered_at, s.lat, s.lon, pre.lat, pre.lon, post.lat, post.lon
            FROM berth_stay_keys s JOIN pre USING (mmsi, entered_at)
            JOIN post USING (mmsi, entered_at)""").fetchall()
    finally:
        db.execute("DROP TABLE berth_stay_keys")
    through = {}
    for mmsi, entered, lat, lon, pre_lat, pre_lon, post_lat, post_lon in rows:
        stay = Point(lat, lon)
        turn = _bearing(stay, Point(post_lat, post_lon)) - _bearing(Point(pre_lat, pre_lon), stay)
        through[(mmsi, entered)] = abs((turn + 180) % 360 - 180) < rules.through_max_turn_deg
    return through


def is_inland(vessel: dict, rules: BerthRules) -> bool:
    if vessel["imo"]:
        return False
    if vessel["ais_ship_type"] in rules.inland_ship_types:
        return True
    beam, length = vessel["beam_m"], vessel["length_m"]
    return bool(beam and length and beam <= rules.inland_max_beam_m
                and rules.inland_min_length_m <= length <= rules.inland_max_length_m)


def _median_point(stays: list[Stay]) -> Point:
    return Point(median(s.latitude for s in stays), median(s.longitude for s in stays))


def cluster_stays(stays: list[Stay], rules: BerthRules) -> list[Cluster]:
    """Greedy discs over the stays, densest first; each stay is in at most one cluster."""
    seeds: SphereGrid[int] = SphereGrid(rules.seed_cell_m)
    near: SphereGrid[int] = SphereGrid(rules.cluster_radius_m)
    cells: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    for i, stay in enumerate(stays):
        cells[seeds.cell(stay.latitude, stay.longitude)].append(i)
        near.add(stay.latitude, stay.longitude, i)
    density = {
        cell: sum(len(cells.get((cell[0] + dx, cell[1] + dy, cell[2] + dz), ()))
                  for dx, dy, dz in SphereGrid.NEIGHBORS)
        for cell in cells
    }
    taken = [False] * len(stays)
    clusters = []
    for cell in sorted(cells, key=lambda cell: (-density[cell], cell)):
        if density[cell] < rules.min_seed:
            break
        free = [stays[i] for i in cells[cell] if not taken[i]]
        if not free:
            continue
        center = _median_point(free)
        for _ in range(2):  # gather around the seed, then around the members' median
            members = [
                i for i in near.near(*center)
                if not taken[i] and distance_m(center, stays[i]) <= rules.cluster_radius_m
            ]
            if not members:
                break
            center = _median_point([stays[i] for i in members])
        chosen = [stays[i] for i in sorted(members)]
        if len(chosen) < rules.min_stays or len({s.mmsi for s in chosen}) < rules.min_ships:
            continue
        for i in members:
            taken[i] = True
        distances = sorted(distance_m(center, stay) for stay in chosen)
        p90 = distances[min(len(distances) - 1, int(0.9 * len(distances)))]
        radius = min(max(p90 + rules.zone_margin_m, rules.zone_min_radius_m),
                     rules.zone_max_radius_m)
        clusters.append(Cluster(center.latitude, center.longitude, radius, chosen))
    return clusters


def _count_within(grid: SphereGrid[Point], center: Point, radius_m: float) -> int:
    return sum(distance_m(center, point) <= radius_m for point in grid.near(*center))


def _points_grid(points: list[Point], cell_m: float) -> SphereGrid[Point]:
    grid: SphereGrid[Point] = SphereGrid(cell_m)
    for point in points:
        grid.add(*point, point)
    return grid


def _day(ts: datetime) -> str:
    return ts.date().isoformat()


def infer_zones(ports: list[Port], evidence: Evidence,
                rules: BerthRules = BerthRules()) -> tuple[list[dict], list[dict]]:
    """Zones to add and clusters rejected, from the base registry (no inferred changes)."""
    index = PortIndex(ports)
    by_id = index.by_id
    inside: dict[str, int] = defaultdict(int)
    uncovered = []
    for stay in evidence.berths:
        if (hit := index.nearest(stay)) is None:
            uncovered.append(stay)
        else:
            inside[hit[0].port_id] += 1
    clusters = cluster_stays(uncovered, rules)

    zone_cell = rules.zone_max_radius_m
    anchorages = _points_grid(evidence.anchorage_points, zone_cell)
    berths = _points_grid(evidence.berth_points, zone_cell)
    reach: SphereGrid[Port] = SphereGrid(rules.attach_max_m)
    for port in ports:
        reach.add(port.latitude, port.longitude, port)
    hand = {correction.port_id for correction in CORRECTIONS}

    rejected: list[dict] = []
    by_port: dict[str, list[Cluster]] = defaultdict(list)

    def reject(cluster: Cluster, reason: str, port_id: str | None = None) -> None:
        rejected.append({
            "latitude": round(cluster.latitude, 5), "longitude": round(cluster.longitude, 5),
            "radius_m": round(cluster.radius_m), "stays": len(cluster.stays),
            "ships": cluster.ships, "port_id": port_id, "reason": reason,
        })

    for cluster in clusters:
        center = Point(cluster.latitude, cluster.longitude)
        anchored = _count_within(anchorages, center, cluster.radius_m)
        moored = _count_within(berths, center, cluster.radius_m)
        if anchored > rules.max_anchorage_share * (anchored + moored):
            reject(cluster, f"anchorage: {anchored} anchorage and {moored} berth stays")
            continue
        known = [stay.through for stay in cluster.stays if stay.through is not None]
        if len(known) >= rules.min_through_known and (
                sum(known) >= rules.max_through_share * len(known)):
            reject(cluster, f"passage: {sum(known)} of {len(known)} ships passed through "
                            "(a lock or waiting berth)")
            continue
        nearest = min(((distance_m(center, port), port.port_id, port.geofence_radius_m)
                       for port in reach.near(*center)), default=None)
        if nearest is None or nearest[0] > min(rules.attach_max_m,
                                               nearest[2] + rules.attach_beyond_m):
            reject(cluster, "no port near enough", nearest and nearest[1])
            continue
        if nearest[1] in hand:
            reject(cluster, "nearest port is hand-corrected", nearest[1])
            continue
        by_port[nearest[1]].append(cluster)

    # Candidate zones, largest first, so the busiest terminals claim contested water first.
    candidates = []
    for port_id, owned in by_port.items():
        owned.sort(key=lambda c: (-len(c.stays), c.latitude, c.longitude))
        total = sum(len(c.stays) for c in owned)
        main = owned[0]
        move = (len(main.stays) >= rules.move_min_share * total
                and inside[port_id] <= rules.move_max_inside * len(main.stays))
        for rank, cluster in enumerate(owned):
            candidates.append((port_id, cluster, "reference" if move and rank == 0 else "terminal"))
    candidates.sort(key=lambda c: (-len(c[1].stays), c[0], c[1].latitude))

    occupied: SphereGrid[tuple[str, float, float, float]] = SphereGrid(
        rules.zone_max_radius_m + max((p.geofence_radius_m for p in ports), default=0))
    for port in ports:
        occupied.add(port.latitude, port.longitude,
                     (port.port_id, port.latitude, port.longitude, port.geofence_radius_m))
    accepted: list[tuple[str, Cluster, str, float]] = []
    for port_id, cluster, kind, in candidates:
        center = Point(cluster.latitude, cluster.longitude)
        radius, blocker = cluster.radius_m, None
        for other, lat, lon, other_radius in occupied.near(*center):
            room = distance_m(center, Point(lat, lon)) - other_radius
            if other != port_id and room < radius:
                radius, blocker = room, other
        kept = sum(distance_m(center, stay) <= radius for stay in cluster.stays)
        if radius < rules.zone_floor_m or kept < max(rules.min_stays, len(cluster.stays) / 2):
            reject(cluster, f"would overlap {blocker}", port_id)
            continue
        occupied.add(*center, (port_id, *center, radius))
        accepted.append((port_id, cluster, kind, radius))

    zones = []
    terminals: dict[str, int] = defaultdict(int)
    for port_id, cluster, kind, radius in sorted(
        accepted, key=lambda a: (a[0], a[2] != "reference", -len(a[1].stays), a[1].latitude)
    ):
        port = by_id[port_id]
        center = Point(cluster.latitude, cluster.longitude)
        if kind == "terminal":
            terminals[port_id] += 1
        zone = {
            "port_id": port_id,
            "name": port.name,
            "kind": kind,
            "zone": "reference" if kind == "reference" else f"T{terminals[port_id]}",
            "latitude": round(center.latitude, 5),
            "longitude": round(center.longitude, 5),
            "radius_m": float(round(radius)),
            "from": {"latitude": port.latitude, "longitude": port.longitude,
                     "radius_m": port.geofence_radius_m} if kind == "reference" else None,
            "distance_m": round(distance_m(port, center)),
            "evidence": {
                "stays": len(cluster.stays),
                "ships": cluster.ships,
                "stays_in_zone": sum(distance_m(center, s) <= radius for s in cluster.stays),
                "stays_in_old_geofence": inside[port_id],
                "first_day": _day(min(s.entered_at for s in cluster.stays)),
                "last_day": _day(max(s.departed_at for s in cluster.stays)),
            },
        }
        zones.append(zone)
    rejected.sort(key=lambda r: (-r["stays"], r["latitude"], r["longitude"]))
    return zones, rejected


def base_registry(ports: list[Port], previous: Path = INFERRED_FILE,
                  choices: dict | None = None) -> list[Port]:
    """The registry the inference starts from: duplicates merged (with ``choices``, else the
    previous file's) and hand corrections applied, with any reference point moved by a previous
    inference put back where it was."""
    undo = {
        zone["port_id"]: zone for zone in inferred_zones(previous) if zone["kind"] == "reference"
    }
    restored = []
    merged = merge_duplicates(ports, previous if choices is None else choices)
    for port in apply_corrections(merged, inferred=NO_FILE):
        zone = undo.get(port.port_id)
        if zone and abs(port.latitude - zone["latitude"]) < 1e-6 \
                and abs(port.longitude - zone["longitude"]) < 1e-6:
            port = port.model_copy(update={
                "latitude": zone["from"]["latitude"], "longitude": zone["from"]["longitude"],
                "geofence_radius_m": zone["from"]["radius_m"],
            })
        restored.append(port)
    return restored


def write_report(path: Path, result: dict) -> None:
    zones = result["zones"]
    moved = [z for z in zones if z["kind"] == "reference"]
    lines = [
        "# Port zones inferred from berth stays",
        "",
        "Generated by `app/ingestion/port_berths.py` (see the method in "
        "[DATA_SOURCES.md](DATA_SOURCES.md#port-zones-inferred-from-berth-stays)). These are "
        "inferred, not registry data. Stays are Gold berth stays of passenger, cargo and tanker "
        "ships; distances are from the registry point.",
        "",
        f"Gold stays from {result['window']['from']} to {result['window']['to']}: "
        f"{len(moved)} reference points moved, "
        f"{len(zones) - len(moved)} terminal zones added, "
        f"{len(result['rejected'])} clusters left out.",
        "",
        "| Port | Name | Zone | Point | Radius (m) | From | Distance (m) | Stays | Ships | Days |",
        "| --- | --- | --- | --- | ---: | --- | ---: | ---: | ---: | --- |",
    ]
    for z in zones:
        before = z["from"]
        origin = (f"{before['latitude']:.4f}, {before['longitude']:.4f} ({before['radius_m']:g} m)"
                  if before else "")
        e = z["evidence"]
        lines.append(
            f"| `{z['port_id']}` | {z['name']} | {z['zone']} | {z['latitude']:.4f}, "
            f"{z['longitude']:.4f} | {z['radius_m']:g} | {origin} | {z['distance_m']} | "
            f"{e['stays']} | {e['ships']} | {e['first_day']} to {e['last_day']} |"
        )
    lines += ["", "## Clusters left out", "",
              "| Point | Stays | Ships | Nearest port | Reason |",
              "| --- | ---: | ---: | --- | --- |"]
    for r in result["rejected"]:
        lines.append(f"| {r['latitude']:.4f}, {r['longitude']:.4f} | {r['stays']} "
                     f"| {r['ships']} | {r['port_id'] or ''} | {r['reason']} |")
    lines += ["", "## Duplicate rows merged", "",
              "WPI rows merged into the UN/LOCODE row of the same port by "
              "`port_corrections.pair_duplicates` that the seeder had not merged yet. The "
              "point kept is the one of the row with more port calls detected around it "
              "(the UN/LOCODE point on a tie), with the larger radius.", "",
              "| Kept | Name | Merged | Name | Distance (m) | Rule | Point kept | Calls UN/WPI |",
              "| --- | --- | --- | --- | ---: | --- | --- | ---: |"]
    for m in result["merges"]:
        e = m["evidence"]
        lines.append(f"| `{m['port_id']}` | {m['name']} | `{m['absorbs']}` | "
                     f"{m['absorbed_name']} | {m['distance_m']} | {m['rule']} | {m['point']} | "
                     f"{e['calls_unlocode']}/{e['calls_wpi']} |")
    path.write_text("\n".join(lines) + "\n")


def run(db: duckdb.DuckDBPyConnection, rules: BerthRules = BerthRules(),
        previous: Path = INFERRED_FILE, since: datetime | None = None) -> dict:
    registry = [Port.model_validate(r) for r in read_rows(db, "SELECT * FROM ports")]
    active = active_ports(registry)
    merges = pair_duplicates(
        [p for p in active if p.port_id.startswith("WPI:") and p.source == "WPI"],
        [p for p in active if p.port_id.startswith("UN:") and p.wpi_number is None],
    )
    choices = choose_merge_points(db, merges, previous)
    ports = base_registry(registry, previous, choices)
    evidence = load_evidence(db, rules, since)
    zones, rejected = infer_zones(ports, evidence, rules)
    first = min((s.entered_at for s in evidence.berths), default=None)
    last = max((s.departed_at for s in evidence.berths), default=None)
    return {
        "generated": datetime.now(UTC).date().isoformat(),
        "window": {"from": first and _day(first), "to": last and _day(last)},
        "rules": asdict(rules),
        "zones": zones,
        "rejected": rejected,
        "merges": [choices[key] for key in sorted(choices)],
    }


def choose_merge_points(db: duckdb.DuckDBPyConnection, pairs: list[DuplicatePair],
                        previous: Path = INFERRED_FILE) -> dict[str, dict]:
    """For each duplicate pair, keep the point of the row around which more port calls were
    detected (the UN/LOCODE one on a tie), with the larger radius. Choices of pairs already
    merged in the registry are carried over from ``previous``."""
    ids = [p.port_id for pair in pairs for p in (pair.wpi, pair.locode)]
    calls = {row["port_id"]: row["n"] for row in read_rows(
        db, """SELECT port_id, count(*) AS n FROM port_calls
               WHERE port_id IN (SELECT unnest(?::VARCHAR[])) GROUP BY port_id""", [ids])}
    choices = dict(merge_choices(previous))
    for pair in pairs:
        wpi, un = calls.get(pair.wpi.port_id, 0), calls.get(pair.locode.port_id, 0)
        kept = pair.wpi if wpi > un else pair.locode
        choices[pair.locode.port_id] = {
            "port_id": pair.locode.port_id, "name": pair.locode.name,
            "absorbs": pair.wpi.port_id, "absorbed_name": pair.wpi.name,
            "rule": pair.rule, "distance_m": round(pair.meters),
            "point": "wpi" if kept is pair.wpi else "unlocode",
            "latitude": kept.latitude, "longitude": kept.longitude,
            "radius_m": max(pair.wpi.geofence_radius_m, pair.locode.geofence_radius_m),
            "evidence": {"calls_unlocode": un, "calls_wpi": wpi},
        }
    return choices


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--database", type=Path, required=True,
                        help="a read-only copy of the hot buffer")
    parser.add_argument("--since", type=date.fromisoformat, help="first day of Gold stays")
    parser.add_argument("--write", action="store_true",
                        help=f"write {INFERRED_FILE.name} and docs/{REPORT_FILE.name}")
    parser.add_argument("--output", type=Path, default=INFERRED_FILE)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    db = duckdb.connect(str(args.database), read_only=True)
    try:
        since = datetime.combine(args.since, datetime.min.time()) if args.since else None
        result = run(db, previous=args.output, since=since)
    finally:
        db.close()
    stored = {key: result[key] for key in ("generated", "window", "rules", "zones", "merges")}
    text = json.dumps(stored, indent=1, ensure_ascii=False) + "\n"
    if args.write:
        args.output.write_text(text)
        write_report(REPORT_FILE, result)
        logger.info("Wrote %d zones to %s", len(result["zones"]), args.output)
    else:
        print(json.dumps(result, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
