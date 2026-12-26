"""Legs between port calls, as the vessel panel shows them.

A leg is a row of ``voyages`` (from one port call to the next). The stored voyages, their Gold
facts and the Carbon-Agents contract are never changed here; this module only decides how a leg
is labelled:

- **Shift.** Two port areas can overlap, and a ship lying in the overlap flips from one port
  call to the other: Antwerp to Kallo, 0.05 nm in two minutes. A leg between two different ports
  is a shift when none of its positions lies outside both port areas. That is decided once per
  leg while its positions exist (hot buffer or lake) and stored in ``voyage_port_areas``. Legs
  without positions (before live collection, or past the lake's 30 days) are shifts when the two
  areas overlap and less than ``SHIFT_FALLBACK_NM`` was sailed; on the 16 December data that band
  was a shift by the positions in 36 of 36 legs. The port calls a shift joins are labelled with
  the most important of their ports (harbour size, then port calls), and the shift keeps its own
  distance, time and CO2, so totals over legs stay complete.
- **Terminals of one port.** A leg between two terminal-level ports of the same main port
  (``port_call_parents``, see app/ingestion/port_parents.py) is a shift inside that port, and
  every call is labelled with its main port, the terminal shown as the original.
- **Round trip.** A leg that starts and ends at the same (labelled) port.
- **Voyage.** Every other leg.
"""

import json
from datetime import UTC, datetime, timedelta

import duckdb

from app.db.bronze import lake_hours
from app.db.connection import read_rows

SHIFT_FALLBACK_NM = 0.5
HARBOUR_SIZE_RANK = {"L": 4, "M": 3, "S": 2, "V": 1}
EARTH_RADIUS_M = 6_371_008.8


def _haversine(lat1: str, lon1: str, lat2: str, lon2: str) -> str:
    return (
        f"(2 * {EARTH_RADIUS_M} * asin(least(1, sqrt("
        f"pow(sin(radians({lat2} - {lat1}) / 2), 2) + cos(radians({lat1})) * cos(radians({lat2}))"
        f" * pow(sin(radians({lon2} - {lon1}) / 2), 2)))))"
    )


def _classify(db: duckdb.DuckDBPyConnection, bronze: str, voyage_ids: list[str], params=()) -> int:
    """Count each leg's positions and those outside both port areas, from ``bronze``."""
    if not voyage_ids:
        return 0
    outside = (
        f"{_haversine('a.latitude', 'a.longitude', 'p.latitude', 'p.longitude')}"
        " > coalesce(a.geofence_radius_m, 5000) AND "
        f"{_haversine('b.latitude', 'b.longitude', 'p.latitude', 'p.longitude')}"
        " > coalesce(b.geofence_radius_m, 5000)"
    )
    before = db.execute("SELECT count(*) FROM voyage_port_areas").fetchone()[0]
    db.execute(
        f"""INSERT INTO voyage_port_areas
            SELECT v.voyage_id, count(p.ts), count(p.ts) FILTER (WHERE {outside}), ?
            FROM voyages v
            JOIN ports a ON a.port_id = v.origin_port_id
            JOIN ports b ON b.port_id = v.dest_port_id
            LEFT JOIN ({bronze}) p
              ON p.mmsi = v.mmsi AND p.ts BETWEEN v.departure_ts AND v.arrival_ts
            WHERE v.voyage_id IN (SELECT unnest(?::VARCHAR[]))
              AND v.voyage_id NOT IN (SELECT voyage_id FROM voyage_port_areas)
            GROUP BY v.voyage_id""",
        [datetime.now(UTC).replace(tzinfo=None), *params, voyage_ids],  # placeholder order
    )
    return db.execute("SELECT count(*) FROM voyage_port_areas").fetchone()[0] - before


def classify_pending(db: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """Decide the open legs whose positions are all at hand: in the hot buffer, or in lake hours
    that are all recorded. Legs with an hour missing wait; past the lake they use the fallback."""
    pending = db.execute(
        """SELECT voyage_id, departure_ts, arrival_ts FROM voyages
           WHERE origin_port_id <> dest_port_id
             AND voyage_id NOT IN (SELECT voyage_id FROM voyage_port_areas)"""
    ).fetchall()
    if not pending:
        return {"hot": 0, "lake": 0}
    hot_start, hot_end = db.execute("SELECT min(ts), max(ts) FROM ais_positions").fetchone()
    in_hot = [v for v, dep, arr in pending if hot_start and dep >= hot_start and arr <= hot_end]
    hot = _classify(db, "SELECT mmsi, ts, latitude, longitude FROM ais_positions", in_hot)

    lake = lake_hours(db)
    wanted, files = [], set()
    for voyage_id, dep, arr in pending:
        if hot_start and dep >= hot_start:
            continue  # in the hot buffer, or still to arrive there
        hour, hours = dep.replace(minute=0, second=0, microsecond=0), []
        while hour <= arr and (hot_start is None or hour < hot_start):
            hours.append(hour)
            hour += timedelta(hours=1)
        if hours and all(h in lake for h in hours):
            wanted.append(voyage_id)
            files.update(lake[h] for h in hours)
    lake_count = 0
    if wanted:
        lake_count = _classify(
            db,
            "SELECT mmsi, ts, latitude, longitude FROM read_parquet(?)"
            " UNION ALL SELECT mmsi, ts, latitude, longitude FROM ais_positions",
            wanted, [sorted(files)],
        )
    return {"hot": hot, "lake": lake_count}


def eta_text(raw: str | None) -> str | None:
    """The declared AIS ETA as "MM-DD HH:MM" (UTC; AIS gives no year), or None if not available.

    Digitraffic sends the packed AIS field (month << 16 | day << 11 | hour << 6 | minute); Open
    Waters and BarentsWatch send month, day, hour and minute as JSON. Month 0, day 0, hour 24
    or minute 60 mean "not available" in AIS.
    """
    if not raw:
        return None
    try:
        if raw.lstrip().startswith("{"):
            parts = json.loads(raw)
            month, day, hour, minute = (int(parts[k]) for k in ("Month", "Day", "Hour", "Minute"))
        else:
            packed = int(raw)
            month, day = packed >> 16 & 0xF, packed >> 11 & 0x1F
            hour, minute = packed >> 6 & 0x1F, packed & 0x3F
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    if not (1 <= month <= 12 and 1 <= day <= 31 and 0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    return f"{month:02d}-{day:02d} {hour:02d}:{minute:02d}"


def _iso(moment: datetime | None) -> str | None:
    if moment is None:
        return None
    moment = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def vessel_legs(
    db: duckdb.DuckDBPyConnection, mmsi: int, *, navigation: tuple | None = None,
    limit: int = 200,
) -> dict:
    """The vessel's legs, newest first, and the leg it is sailing now (if it left a port).

    Reads only through cursors, so it is safe next to the single writer.
    """
    overlap = (
        f"{_haversine('po.latitude', 'po.longitude', 'pd.latitude', 'pd.longitude')}"
        " < coalesce(po.geofence_radius_m, 5000) + coalesce(pd.geofence_radius_m, 5000)"
    )
    rows = read_rows(
        db,
        f"""SELECT v.voyage_id, v.origin_port_id, v.dest_port_id, v.departure_ts, v.arrival_ts,
                   v.actual_sailed_nm, v.estimated_voyage_ttw_t_co2, v.ttw_kg_co2_per_nm,
                   v.intensity_source, v.mrv_reporting_year, v.ais_coverage_pct,
                   a.positions, a.outside,
                   r.repaired, r.gap_fill, r.filled_km, r.filled_share, r.segments,
                   coalesce({overlap}, FALSE) AS overlap
            FROM voyages v
            LEFT JOIN ports po ON po.port_id = v.origin_port_id
            LEFT JOIN ports pd ON pd.port_id = v.dest_port_id
            LEFT JOIN voyage_port_areas a USING (voyage_id)
            LEFT JOIN voyage_repairs r USING (voyage_id)
            WHERE v.mmsi = ? AND v.mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)
            ORDER BY v.departure_ts DESC, v.voyage_id LIMIT ?""",
        [mmsi, limit],
    )
    rows.reverse()  # oldest first, to join the port calls of consecutive shifts
    last_call = read_rows(
        db,
        """SELECT call_id, port_id, departure_ts FROM port_calls
           WHERE mmsi = ? AND mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)
           ORDER BY arrival_ts DESC LIMIT 1""",
        [mmsi],
    )
    call_port: dict[str, str] = {}
    for row in rows:
        origin, dest = row["voyage_id"].split(">", 1)
        row["calls"] = (origin, dest)
        call_port[origin], call_port[dest] = row["origin_port_id"], row["dest_port_id"]
    if last_call:
        call_port[last_call[0]["call_id"]] = last_call[0]["port_id"]
    # The main port of each call's terminal, as stored with the call (app/ingestion/port_parents).
    call_parent = {
        row["call_id"]: row["parent_port_id"]
        for row in read_rows(
            db,
            """SELECT call_id, parent_port_id FROM port_call_parents
               WHERE call_id IN (SELECT unnest(?::VARCHAR[]))""",
            [sorted(call_port)],
        )
    }
    call_parent = {call: call_parent.get(call, port_id) for call, port_id in call_port.items()}

    ports = {
        port["port_id"]: port
        for port in read_rows(
            db,
            """SELECT p.port_id, p.unlocode, p.name, p.country_code, p.harbor_size,
                      (SELECT count(*) FROM port_calls c WHERE c.port_id = p.port_id) AS calls
               FROM ports p WHERE p.port_id IN (SELECT unnest(?::VARCHAR[]))""",
            [sorted({*call_port.values(), *call_parent.values()})],
        )
    }

    def importance(port_id: str) -> tuple:
        port = ports.get(port_id, {})
        return (-HARBOUR_SIZE_RANK.get(port.get("harbor_size"), 0), -(port.get("calls") or 0),
                port_id)  # fmt: skip

    parent = {call: call for call in call_port}

    def root(call: str) -> str:
        while parent[call] != call:
            parent[call] = parent[parent[call]]
            call = parent[call]
        return call

    for row in rows:
        same_port = row["origin_port_id"] == row["dest_port_id"]
        if same_port:
            row["shift"], row["decided_by"] = False, None
        elif call_parent[row["calls"][0]] == call_parent[row["calls"][1]]:
            # Two terminals of one port: a move inside it, never a voyage between ports.
            row["shift"], row["decided_by"] = True, "parent_port"
        elif row["positions"]:
            row["shift"], row["decided_by"] = row["outside"] == 0, "positions"
        else:
            row["shift"] = row["overlap"] and row["actual_sailed_nm"] < SHIFT_FALLBACK_NM
            row["decided_by"] = "distance"
        if row["shift"]:
            parent[root(row["calls"][0])] = root(row["calls"][1])
    label: dict[str, str] = {}
    for call in call_port:
        port_id = call_parent[call]
        top = root(call)
        if top not in label or importance(port_id) < importance(label[top]):
            label[top] = port_id

    def port(port_id: str | None) -> dict | None:
        if port_id is None:
            return None
        info = ports.get(port_id, {})
        return {"port_id": port_id, "unlocode": info.get("unlocode"), "name": info.get("name"),
                "country_code": info.get("country_code")}  # fmt: skip

    legs = []
    for row in reversed(rows):
        origin, dest = row["calls"]
        shown_from, shown_to = label[root(origin)], label[root(dest)]
        kind = "shift" if row["shift"] else "round_trip" if shown_from == shown_to else "voyage"
        legs.append({
            "voyage_id": row["voyage_id"],
            "kind": kind,
            "shift_decided_by": row["decided_by"] if row["shift"] else None,
            "from": port(shown_from),
            "to": port(shown_to),
            "from_original": port(row["origin_port_id"]) if shown_from != row["origin_port_id"]
            else None,
            "to_original": port(row["dest_port_id"]) if shown_to != row["dest_port_id"] else None,
            "departed": _iso(row["departure_ts"]),
            "arrived": _iso(row["arrival_ts"]),
            "elapsed_s": (row["arrival_ts"] - row["departure_ts"]).total_seconds(),
            "sailed_nm": row["actual_sailed_nm"],
            "repaired": bool(row["repaired"]), "gap_fill": row["gap_fill"],
            "filled_km": row["filled_km"] or 0, "filled_share": row["filled_share"] or 0,
            "segments": [g for g in json.loads(row["segments"] or "[]") if "path" in g],
            "ttw_t_co2": row["estimated_voyage_ttw_t_co2"],
            "ttw_kg_co2_per_nm": row["ttw_kg_co2_per_nm"],
            "basis": row["intensity_source"],
            "mrv_reporting_year": row["mrv_reporting_year"],
            "ais_coverage_pct": row["ais_coverage_pct"],
        })  # fmt: skip

    under_way = None
    if last_call and last_call[0]["departure_ts"] is not None:
        call = last_call[0]["call_id"]
        destination, eta = navigation or (None, None)
        under_way = {
            "from": port(label[root(call)]),
            "from_original": port(last_call[0]["port_id"])
            if label[root(call)] != last_call[0]["port_id"] else None,
            "departed": _iso(last_call[0]["departure_ts"]),
            "destination_declared": destination,
            "eta_declared": eta_text(eta),
        }
    return {"legs": legs, "under_way": under_way}
