"""Bring the CO2 of stored legs to the current emission method version, once per version.

Versions 3 and 4 replace missing sections and update distance and CO2 on affected legs; version 4
recomputes the legs version 3 repaired from their unrepaired values, so no estimate counts twice.
Version 2 kept stored distance, times and positions. Only ``estimated_voyage_ttw_t_co2`` and
``ttw_kg_co2_per_nm`` change (same names, same units), in ``voyages`` and in ``fact_voyage``.
The value before the change and the basis of the new one are kept in ``voyage_emissions``.

The old and the new method are both run on the same positions, and the stored value is
multiplied by their ratio. That isolates the method change from any difference between the
positions the leg was first computed from (raw Bronze) and the ones still at hand:

- **positions**: the leg lies inside the cleaned Silver track (kept up to 90 days). Silver keeps
  every moving fix and compresses a stationary stay to a few points, so both versions count
  stationary segments by their hours.
- **class_ratio**: no Silver positions (legs before Silver started, legs derived from historic
  AIS that was never stored). The median ratio of the legs of the same vessel class with
  positions is used, or the median of all of them; the phase split takes the class's median
  shares.

``fact_voyage`` is published once and not rewritten, with two recorded exceptions: removals and
this method change. Earlier Gold snapshots keep the old values. Run by the Silver/Gold job; a
dry run on a copy: ``uv run python -m app.db.emission_method --database copy.duckdb``.
"""

import argparse
import json
import logging
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from statistics import median

import duckdb

from app.db.connection import migrate
from app.db.writer import apply_repairs, phase_row, table_exists
from app.engines.emissions import METHOD_VERSION, class_key
from app.engines.recognition import infer_glec_vessel_class
from app.engines.sea_gap import port_index, utc
from app.engines.voyages import (
    KM_PER_NM,
    LegEmissions,
    _track_points,
    leg_emissions,
    segment_kg,
)
from app.schemas import VesselEmissionsMRV, VesselStatic

logger = logging.getLogger(__name__)
BATCH = 2000
PHASES = ("sea_kg", "manoeuvring_kg", "anchored_kg", "berthed_kg")
Serialized = Callable[[Callable[[duckdb.DuckDBPyConnection], object]], object]


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _vessels(db, mmsis: list[int]) -> dict[int, VesselStatic]:
    rows = db.execute("SELECT * FROM vessels WHERE mmsi IN (SELECT unnest(?))", [mmsis])
    columns = [column[0] for column in rows.description]
    return {
        row[0]: VesselStatic.model_validate(dict(zip(columns, row, strict=True)))
        for row in rows.fetchall()
    }


def _mrv(db, imos: list[int]) -> dict[int, VesselEmissionsMRV]:
    rows = db.execute(
        """SELECT * FROM vessel_emissions_mrv
           WHERE imo IN (SELECT unnest(?)) AND ttw_kg_co2_per_nm > 0 AND isfinite(ttw_kg_co2_per_nm)
           QUALIFY row_number() OVER (PARTITION BY imo ORDER BY reporting_year DESC) = 1""",
        [imos],
    )
    columns = [column[0] for column in rows.description]
    return {
        row[0]: VesselEmissionsMRV.model_validate(dict(zip(columns, row, strict=True)))
        for row in rows.fetchall()
    }


def _vessel_for(leg: dict, vessels: dict, mrvs: dict) -> tuple[VesselStatic, VesselEmissionsMRV]:
    """The vessel and MRV record as ``assemble_leg`` sees them."""
    vessel = vessels.get(leg["mmsi"]) or VesselStatic(mmsi=leg["mmsi"])
    imo = leg["imo"] or vessel.imo
    if imo and vessel.imo and imo != vessel.imo:
        vessel = VesselStatic(mmsi=leg["mmsi"], imo=imo)
    mrv = mrvs.get(imo) if imo else None
    if mrv and mrv.mrv_ship_type and not vessel.glec_vessel_class:
        vessel = vessel.model_copy(update={"glec_vessel_class": infer_glec_vessel_class(
            vessel.ais_ship_type, vessel.length_m, vessel.beam_m, mrv_ship_type=mrv.mrv_ship_type,
        )})  # fmt: skip
    return vessel, mrv


def _pending(db, version=2) -> list[dict]:
    rows = db.execute(
        """SELECT v.voyage_id, v.mmsi, v.imo, v.origin_port_id, v.dest_port_id,
                  v.departure_ts, v.arrival_ts, v.actual_sailed_nm,
                  v.estimated_voyage_ttw_t_co2
           FROM voyages v LEFT JOIN voyage_emissions e USING (voyage_id)
           WHERE (e.method_version IS NULL OR e.method_version < ?)
             AND v.estimated_voyage_ttw_t_co2 IS NOT NULL
           ORDER BY v.voyage_id""",
        [version],
    )
    columns = [column[0] for column in rows.description]
    return [dict(zip(columns, row, strict=True)) for row in rows.fetchall()]


def _silver_span(db) -> tuple[datetime | None, datetime | None]:
    if not table_exists(db, "silver_ais_positions"):
        return None, None
    return db.execute("SELECT min(ts), max(ts) FROM silver_ais_positions").fetchone()


def _fixes(db, legs: list[dict]) -> dict[str, list[tuple]]:
    rows = db.execute(
        """SELECT v.voyage_id, s.ts, s.latitude, s.longitude, s.sog_knots, s.nav_status
           FROM (SELECT unnest(?, recursive := true)) v
           JOIN silver_ais_positions s
             ON s.mmsi = v.mmsi AND s.ts BETWEEN v.departure_ts AND v.arrival_ts
           ORDER BY v.voyage_id, s.ts, s.record_kind""",
        [[{"voyage_id": leg["voyage_id"], "mmsi": leg["mmsi"],
           "departure_ts": leg["departure_ts"], "arrival_ts": leg["arrival_ts"]}
          for leg in legs]],
    ).fetchall()  # fmt: skip
    fixes: dict[str, list[tuple]] = defaultdict(list)
    for voyage_id, ts, lat, lon, sog, nav in rows:
        leg_fixes = fixes[voyage_id]
        if not leg_fixes or leg_fixes[-1][0] != ts:  # one fix per timestamp
            leg_fixes.append((ts, lat, lon, sog, nav))
    return fixes


def _write(db, updates: list[dict], phases: list[dict]) -> None:
    db.begin()
    try:
        db.execute(
            """UPDATE voyages SET estimated_voyage_ttw_t_co2 = u.new_t,
                      ttw_kg_co2_per_nm = u.new_t * 1000 / nullif(voyages.actual_sailed_nm, 0)
               FROM (SELECT unnest(?, recursive := true)) u
               WHERE voyages.voyage_id = u.voyage_id""",
            [updates],
        )
        if table_exists(db, "fact_voyage"):
            db.execute(
                """UPDATE fact_voyage SET estimated_voyage_ttw_t_co2 = u.new_t,
                          ttw_kg_co2_per_nm
                              = u.new_t * 1000 / nullif(fact_voyage.actual_sailed_nm, 0)
                   FROM (SELECT unnest(?, recursive := true)) u
                   WHERE fact_voyage.voyage_key = substr(sha256(u.voyage_id), 1, 16)""",
                [updates],
            )
        db.execute(
            "INSERT OR REPLACE INTO voyage_emissions BY NAME SELECT unnest(?, recursive := true)",
            [phases],
        )
        db.commit()
    except BaseException:
        db.rollback()
        raise


def _rescale_with_positions(serialized: Serialized, legs: list[dict]) -> int:
    done = 0
    for first in range(0, len(legs), BATCH):
        batch = legs[first:first + BATCH]

        def read(db, batch=batch):
            mmsis = sorted({leg["mmsi"] for leg in batch})
            vessels = _vessels(db, mmsis)
            imos = sorted({leg["imo"] or getattr(vessels.get(leg["mmsi"]), "imo", None) or 0
                           for leg in batch} - {0})  # fmt: skip
            return _fixes(db, batch), vessels, _mrv(db, imos)

        fixes, vessels, mrvs = serialized(read)
        updates, phases = [], []
        for leg in batch:
            points = fixes.get(leg["voyage_id"], [])
            if len(points) < 2:
                continue
            vessel, mrv = _vessel_for(leg, vessels, mrvs)
            old = leg_emissions(points, vessel, mrv, 1, count_stationary=True)
            new = leg_emissions(points, vessel, mrv, 2)
            if old.co2_kg <= 0 or new.co2_kg <= 0:
                continue
            previous = leg["estimated_voyage_ttw_t_co2"]
            # Stale navigation status and sparse tracks can switch a whole leg
            # between propulsion models. Treat extreme ratios as missing evidence.
            ratio = new.co2_kg / old.co2_kg
            if not 0.25 <= ratio <= 4:
                continue
            new_t = previous * ratio
            updates.append({"voyage_id": leg["voyage_id"], "new_t": new_t})
            phases.append(phase_row(leg["voyage_id"], new, "positions",
                                    scale=new_t * 1000 / new.co2_kg, previous_t_co2=previous))
        if updates:
            serialized(lambda db, u=updates, p=phases: _write(db, u, p))
        done += len(updates)
    return done


def _class_ratios(db) -> tuple[dict[str, tuple[float, dict]], tuple[float, dict] | None]:
    """Per vessel class: median ratio new/previous and median phase shares, from position legs."""
    shares = ", ".join(f"e.{p} / nullif(v.estimated_voyage_ttw_t_co2 * 1000, 0)" for p in PHASES)
    rows = db.execute(
        f"""SELECT v.mmsi, v.imo, v.estimated_voyage_ttw_t_co2 / e.previous_t_co2, {shares}
            FROM voyage_emissions e JOIN voyages v USING (voyage_id)
            WHERE e.basis = 'positions' AND e.method_version = ? AND e.previous_t_co2 > 0""",
        [2],
    ).fetchall()
    vessels = _vessels(db, sorted({row[0] for row in rows}))
    grouped: dict[str, list[tuple]] = defaultdict(list)
    for mmsi, _, ratio, *shares in rows:
        vessel = vessels.get(mmsi) or VesselStatic(mmsi=mmsi)
        grouped[class_key(vessel)].append((ratio, shares))

    def summary(items: list[tuple]) -> tuple[float, dict]:
        shares = {p: median(s[i] or 0 for _, s in items) for i, p in enumerate(PHASES)}
        total = sum(shares.values()) or 1
        return median(r for r, _ in items), {p: v / total for p, v in shares.items()}

    by_class = {key: summary(items) for key, items in grouped.items()}
    every = [item for items in grouped.values() for item in items]
    return by_class, summary(every) if every else None


def _rescale_by_class(serialized: Serialized, legs: list[dict]) -> int:
    by_class, overall = serialized(_class_ratios)
    if overall is None or not legs:
        return 0
    vessels = serialized(lambda db: _vessels(db, sorted({leg["mmsi"] for leg in legs})))
    updates, phases = [], []
    for leg in legs:
        vessel = vessels.get(leg["mmsi"]) or VesselStatic(mmsi=leg["mmsi"])
        ratio, shares = by_class.get(class_key(vessel), overall)
        previous = leg["estimated_voyage_ttw_t_co2"]
        new_t = previous * ratio
        updates.append({"voyage_id": leg["voyage_id"], "new_t": new_t})
        split = LegEmissions(method_version=2, phase_kg={
            "UNDERWAY": shares["sea_kg"], "MANEUVERING": shares["manoeuvring_kg"],
            "ANCHORED": shares["anchored_kg"], "BERTHED": shares["berthed_kg"],
        })  # fmt: skip
        row = phase_row(leg["voyage_id"], split, "class_ratio", scale=new_t * 1000,
                        previous_t_co2=previous)
        row["anchored_h"] = row["berthed_h"] = None
        phases.append(row)
    for first in range(0, len(updates), BATCH):
        serialized(lambda db, f=first: _write(db, updates[f:f + BATCH], phases[f:f + BATCH]))
    return len(updates)


def _totals(db) -> dict:
    rows = db.execute(
        """SELECT v.intensity_source, coalesce(e.basis, 'unchanged'), count(*),
                  sum(coalesce(e.previous_t_co2, v.estimated_voyage_ttw_t_co2)),
                  sum(v.estimated_voyage_ttw_t_co2)
           FROM voyages v LEFT JOIN voyage_emissions e USING (voyage_id)
           WHERE e.method_version = ? AND e.previous_t_co2 IS NOT NULL
           GROUP BY ALL ORDER BY ALL""",
        [METHOD_VERSION],
    ).fetchall()
    return {
        f"{source}/{basis}": {"legs": n, "before_t": round(before, 1), "after_t": round(after, 1)}
        for source, basis, n, before, after in rows
    }


def _stored_repairs(db, batch) -> dict[str, list[dict]]:
    rows = db.execute(
        "SELECT voyage_id, segments FROM voyage_repairs WHERE voyage_id IN (SELECT unnest(?))",
        [[v["voyage_id"] for v in batch]],
    ).fetchall()
    return {key: json.loads(segments) for key, segments in rows}


def _emission_rows(db, batch) -> dict[str, dict]:
    rows = db.execute(
        """SELECT voyage_id, method_version, basis, previous_t_co2 FROM voyage_emissions
           WHERE voyage_id IN (SELECT unnest(?))""",
        [[v["voyage_id"] for v in batch]],
    ).fetchall()
    return {r[0]: {"method_version": r[1], "basis": r[2], "previous_t_co2": r[3]} for r in rows}


def _gap_extra_kg(gap, points, vessel, mrv) -> float | None:
    """The CO2 a stored estimate added to its leg, from the stamp and the fix where it began."""
    if "extra_kg" in gap:
        return gap["extra_kg"]
    first = next((p for p in points if utc(p[0]) == gap["start"]), None)
    if first is None:
        return None
    hours = (datetime.fromisoformat(gap["end"]) - datetime.fromisoformat(gap["start"]))
    hours = hours.total_seconds() / 3600
    filled, direct = gap["filled_km"] / KM_PER_NM, gap["direct_km"] / KM_PER_NM
    return (segment_kg(vessel, mrv, 3, first[3], first[4], filled, hours)[1]
            - segment_kg(vessel, mrv, 3, first[3], first[4], direct, hours)[1])  # fmt: skip


def unrepaired(leg, gaps, row, points, vessel, mrv) -> tuple[float, float, bool]:
    """Distance and CO2 of a stored leg without its stored estimates, and whether exact.

    Taken from the stamps themselves, never by detecting the gaps again: a gap may since have
    gained a real position. Each estimate replaced its straight line (``direct_km``) by
    ``filled_km``. Its CO2 is the stamp's ``extra_t`` (method 4), or for method 3 the value
    before the method run (``previous_t_co2``) or the stamp's CO2 at the fix where it began.
    Without that fix the leg's own intensity takes the estimate back (not exact)."""
    old = [g for g in gaps if "path" in g]
    nm, tonnes = leg["actual_sailed_nm"], leg["estimated_voyage_ttw_t_co2"]
    if not old:
        return nm, tonnes, True
    nm0 = nm - sum(g["filled_km"] - g["direct_km"] for g in old) / KM_PER_NM
    if all("extra_t" in g for g in old):
        return nm0, tonnes - sum(g["extra_t"] for g in old), True
    if (row and row["basis"] == "positions" and row["method_version"] == 3
            and row["previous_t_co2"] is not None):  # fmt: skip
        return nm0, row["previous_t_co2"], True
    extras = [_gap_extra_kg(g, points, vessel, mrv) for g in old]
    if None not in extras:
        return nm0, tonnes - sum(extras) / 1000, True
    return nm0, tonnes * nm0 / nm, False


def _repair_stored(serialized, start, end, lake=None):
    """Repair stored legs under the current method, once.

    A leg repaired by an older method already carries that repair in its distance and CO2. It is
    taken back to its unrepaired values from the stored stamps (``unrepaired``) and the new run
    is applied to those, so a repair never counts twice. A stamped leg the retained Silver track
    does not fully cover is recomputed from the positions it was built from (hot buffer and lake,
    as the writer reads them); with none left it is rolled back to its unrepaired values. Every
    leg handled here gets the current version, also when nothing changed."""
    from functools import cache

    ports = cache(lambda: serialized(port_index))
    stamped = set(serialized(lambda db: [r[0] for r in db.execute(
        "SELECT voyage_id FROM voyage_repairs").fetchall()]))  # fmt: skip
    legs = [
        v
        for v in serialized(lambda db: _pending(db, METHOD_VERSION))
        if v["voyage_id"] in stamped
        or (start and start <= v["departure_ts"] and v["arrival_ts"] <= end)
    ]
    count, outcomes = 0, defaultdict(int)
    for first in range(0, len(legs), 500):
        batch = legs[first : first + 500]

        def read(db, batch=batch):
            vessels = _vessels(db, sorted({v["mmsi"] for v in batch}))
            fixes = _fixes(db, batch)
            for v in batch:
                if not (start and start <= v["departure_ts"] and v["arrival_ts"] <= end):
                    points, _ = _track_points(db, v["mmsi"], v["departure_ts"], v["arrival_ts"],
                                              lake)  # fmt: skip
                    fixes[v["voyage_id"]] = [(p.ts.replace(tzinfo=None), p.latitude, p.longitude,
                                              p.sog_knots, p.nav_status) for p in points]
            return (
                fixes,
                vessels,
                _mrv(db, sorted({v["imo"] for v in batch if v["imo"]})),
                _stored_repairs(db, batch),
                _emission_rows(db, batch),
            )

        fixes, vessels, mrvs, stored, rows = serialized(read)
        changes = []
        for v in batch:
            key = v["voyage_id"]
            points = fixes.get(key, [])
            gaps = stored.get(key, [])
            vessel, mrv = _vessel_for(v, vessels, mrvs)
            if len(points) < 2:
                if not gaps:
                    continue
                if not any("path" in g for g in gaps):
                    # Only rejected gaps: nothing to take back, the leg keeps its stamp.
                    changes.append((v, LegEmissions(rejected=gaps), v["actual_sailed_nm"],
                                    v["estimated_voyage_ttw_t_co2"], "unchanged"))
                    continue
                # No positions to repair again: back to the unrepaired values, stamp removed.
                nm0, t0, exact = unrepaired(v, gaps, rows.get(key), points, vessel, mrv)
                outcome = "rolled_back" if exact else "approximate"
                changes.append((v, LegEmissions(), nm0, t0, outcome))
                continue
            new = leg_emissions(points, vessel, mrv, ports=ports)
            if not new.repairs and not new.rejected and not gaps:
                continue
            base = leg_emissions(points, vessel, mrv, 2)
            nm0, t0, exact = unrepaired(v, gaps, rows.get(key), points, vessel, mrv)
            nm, tonnes = nm0, t0
            if new.repairs:
                revised = nm0 + (new.nm - base.nm)
                filled = sum(g["filled_km"] for g in new.repairs)
                if base.co2_kg and new.co2_kg and revised * KM_PER_NM + 1e-6 >= filled:
                    nm, tonnes = revised, t0 * new.co2_kg / base.co2_kg
                    for gap in new.repairs:
                        gap["extra_t"] = t0 * gap["extra_kg"] / base.co2_kg
                else:
                    for gap in new.repairs:
                        new.rejected.append(dict(start=gap["start"], end=gap["end"],
                            direct_km=gap["direct_km"], method="not_repaired",
                            reason="inconsistent_history", filled_km=0.0))
                    new.repairs.clear()
            if not new.repairs:
                new = LegEmissions(phase_kg=base.phase_kg, phase_h=base.phase_h,
                                   co2_kg=base.co2_kg, nm=base.nm, rejected=new.rejected)
            changes.append((v, new, nm, tonnes, "repaired" if exact else "approximate"))
        if changes:
            serialized(lambda db, c=changes: apply_repairs(db, c))
            count += sum(bool(change[1].repairs) for change in changes)
            for change in changes:
                outcomes[change[4]] += 1
    return count, dict(outcomes)


def apply_emission_method(
    serialized: Serialized, now: datetime | None = None, lake: str | None = None
) -> dict | None:
    """Rescale every leg stored under an older method version; None when nothing was due.

    Resumable: a leg is done once its ``voyage_emissions`` row carries the current version.
    """
    now = now or _now()

    def plan(db):
        row = db.execute(
            "SELECT finished_at FROM emission_method_runs WHERE version = ?", [METHOD_VERSION]
        ).fetchone()
        if row and row[0] is not None:
            return None
        if not row:
            db.execute("INSERT INTO emission_method_runs (version, started_at) VALUES (?, ?)",
                       [METHOD_VERSION, now])  # fmt: skip
        return _pending(db), _silver_span(db)

    planned = serialized(plan)
    if planned is None:
        return None
    legs, (start, end) = planned
    inside = [leg for leg in legs
              if start and leg["departure_ts"] >= start and leg["arrival_ts"] <= end]  # fmt: skip
    with_positions = _rescale_with_positions(serialized, inside)
    rest = serialized(_pending)
    by_class = _rescale_by_class(serialized, rest)
    if by_class != len(rest):
        raise ValueError("No reference legs yet for the method migration")

    repaired, outcomes = _repair_stored(serialized, start, end, lake)

    def finish(db):
        summary = {"repaired": repaired, "outcomes": outcomes, "method_version": METHOD_VERSION,
                   "positions": with_positions,
                   "class_ratio": by_class, "totals": _totals(db)}  # fmt: skip
        db.execute("DELETE FROM lake_watermarks WHERE dataset = 'voyages'")
        db.execute(
            "UPDATE emission_method_runs SET finished_at = ?, summary = ? WHERE version = ?",
            [_now(), json.dumps(summary, default=str), METHOD_VERSION],
        )
        return summary

    return serialized(finish)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--database", type=Path, required=True,
                        help="a copy of the hot buffer; it is changed in place")  # fmt: skip
    args = parser.parse_args()
    db = duckdb.connect(str(args.database))
    migrate(db)
    summary = apply_emission_method(lambda operation: operation(db))
    print(json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
