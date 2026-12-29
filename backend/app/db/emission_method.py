"""Bring the CO2 of stored legs to the current emission method version, once per version.

Versions 3 to 5 replace missing sections and update distance and CO2 on affected legs; versions 4
and 5 recompute the legs an older version repaired from their unrepaired values, so no estimate
counts twice.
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
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from statistics import median

import duckdb

from app.db.connection import migrate
from app.db.writer import apply_repairs, phase_row, table_exists
from app.engines.emissions import METHOD_VERSION, class_key
from app.engines.recognition import infer_glec_vessel_class
from app.engines.sea_gap import port_index
from app.engines.voyages import (
    KM_PER_NM,
    LegEmissions,
    _haversine_nm,
    leg_emissions,
    track_read,
)
from app.schemas import VesselEmissionsMRV, VesselStatic

logger = logging.getLogger(__name__)
# Attempts (one per Silver/Gold run) a leg gets before it keeps its older values.
MAX_ATTEMPTS = 8
# A source covers a leg when it reaches this close to the first and last position known.
COVER_SLACK = timedelta(minutes=15)
# A fix implying more than this to and from its neighbours is a position glitch (as in Silver).
GLITCH_KN = 50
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


def unrepaired(leg, gaps, row) -> tuple[float, float, str]:
    """Distance and CO2 of a stored leg without its stored estimates, and how they were found.

    Only values stored when the estimates were made are used, never positions read again (a
    gap may have gained a position, a speed may have been cleaned since): each estimate replaced
    its straight line (``direct_km``) by ``filled_km``; its CO2 is the stamp's ``extra_t``
    (method 4 on), or the value before the method 3 run (``previous_t_co2``). A leg the writer
    built under method 3 kept neither: its estimate is taken back at the leg's own stored
    intensity (``approximate``)."""
    old = [g for g in gaps if "path" in g]
    nm, tonnes = leg["actual_sailed_nm"], leg["estimated_voyage_ttw_t_co2"]
    if not old:
        return nm, tonnes, "exact"
    nm0 = nm - sum(g["filled_km"] - g["direct_km"] for g in old) / KM_PER_NM
    if all("extra_t" in g for g in old):
        return nm0, tonnes - sum(g["extra_t"] for g in old), "exact"
    if (row and row["basis"] == "positions" and row["method_version"] == 3
            and row["previous_t_co2"] is not None):  # fmt: skip
        return nm0, row["previous_t_co2"], "exact"
    return nm0, tonnes * nm0 / nm if nm else tonnes, "approximate"


def reconciles(leg, nm0, t0, nm, tonnes, repairs) -> str | None:
    """Why a recomputed leg may not be stored, or None.

    Hard limits: distance and CO2 positive, no estimate shorter than its straight line or
    adding negative CO2, the unrepaired values not above the stored ones, at most five times
    them after the repair, the estimated distance not longer than the leg; and the totals
    reconcile: unrepaired plus the new estimates."""
    old_nm, old_t = leg["actual_sailed_nm"], leg["estimated_voyage_ttw_t_co2"]
    if not (nm0 > 0 and t0 > 0 and nm > 0 and tonnes > 0):
        return "not_positive"
    if nm0 > old_nm * (1 + 1e-9) + 1e-9 or t0 > old_t * (1 + 1e-9) + 1e-9:
        return "unrepaired_above_stored"
    if any(g["filled_km"] < g["direct_km"] or g["extra_t"] < -1e-12 for g in repairs):
        return "negative_estimate"
    if nm > 5 * nm0 or tonnes > 5 * t0:
        return "implausible"
    filled = sum(g["filled_km"] for g in repairs)
    if filled > nm * KM_PER_NM * (1 + 1e-9) + 1e-9:
        return "estimate_longer_than_leg"
    added_nm = sum(g["filled_km"] - g["direct_km"] for g in repairs) / KM_PER_NM
    if abs(nm - nm0 - added_nm) > 1e-6 * max(1.0, nm):
        return "distance_does_not_reconcile"
    if abs(tonnes - t0 - sum(g["extra_t"] for g in repairs)) > 1e-6 * max(1.0, tonnes):
        return "co2_does_not_reconcile"
    return None


def invalid_repairs(db) -> list[str]:
    """Legs of the current version whose stored stamps contradict their stored totals."""
    rows = db.execute(
        """SELECT v.voyage_id, v.actual_sailed_nm, v.estimated_voyage_ttw_t_co2, r.segments,
                  r.filled_km, r.filled_share
           FROM voyage_repairs r JOIN voyages v USING (voyage_id)
           JOIN voyage_emissions e USING (voyage_id)
           WHERE r.repaired AND e.method_version = ?""",
        [METHOD_VERSION],
    ).fetchall()
    bad = []
    for key, nm, tonnes, segments, filled_km, share in rows:
        gaps = [g for g in json.loads(segments) if "path" in g]
        added = sum(g["filled_km"] - g["direct_km"] for g in gaps) / KM_PER_NM
        extra = sum(g.get("extra_t", float("nan")) for g in gaps)
        filled = sum(g["filled_km"] for g in gaps)
        if not (nm - added > 0 and tonnes - extra > 0 and extra >= 0 and added >= 0
                and abs(filled - filled_km) <= 1e-6 * max(1.0, filled)
                and filled <= nm * KM_PER_NM * (1 + 1e-9) and 0 <= share <= 1):  # fmt: skip
            bad.append(key)
    return bad


def _covers(points, first, last, slack=COVER_SLACK):
    return len(points) >= 2 and points[0][0] - first <= slack and last - points[-1][0] <= slack


def _merge(base, other):
    """``base`` with the real fixes of ``other`` that fall inside a possible gap of it.

    A possible gap is an interval of at least an hour over at least 2 km: there an intervening
    real fix changes the result, so it always counts. Elsewhere ``base`` is kept as it is (Silver
    compresses a stay to a few points). A fix that would imply more than 50 kn to and from the
    ends of the interval is a position glitch, as Silver treats it, and is left out."""
    merged = list(base)
    for (t1, lat1, lon1, *_), (t2, lat2, lon2, *_) in pairwise(base):
        hours = (t2 - t1).total_seconds() / 3600
        if hours < 1 or _haversine_nm(lat1, lon1, lat2, lon2) * KM_PER_NM < 2:
            continue
        for fix in other:
            t, lat, lon = fix[0], fix[1], fix[2]
            if not t1 < t < t2:
                continue
            before = _haversine_nm(lat1, lon1, lat, lon) / max((t - t1).total_seconds(), 1) * 3600
            after = _haversine_nm(lat, lon, lat2, lon2) / max((t2 - t).total_seconds(), 1) * 3600
            if before <= GLITCH_KN or after <= GLITCH_KN:
                merged.append(fix)
    merged.sort(key=lambda fix: fix[0])
    return [fix for i, fix in enumerate(merged) if i == 0 or merged[i - 1][0] != fix[0]]


def _hot_fixes(db, legs: list[dict]) -> dict[str, list[tuple]]:
    """The hot buffer's positions of each leg, one per timestamp, as ``_fixes`` reads Silver."""
    if not legs:
        return {}
    rows = db.execute(
        """SELECT v.voyage_id, s.ts, s.latitude, s.longitude, s.sog_knots, s.nav_status
           FROM (SELECT unnest(?, recursive := true)) v
           JOIN ais_positions s
             ON s.mmsi = v.mmsi AND s.ts BETWEEN v.departure_ts AND v.arrival_ts
           ORDER BY v.voyage_id, s.ts""",
        [[{"voyage_id": leg["voyage_id"], "mmsi": leg["mmsi"],
           "departure_ts": leg["departure_ts"], "arrival_ts": leg["arrival_ts"]}
          for leg in legs]],
    ).fetchall()  # fmt: skip
    fixes: dict[str, list[tuple]] = defaultdict(list)
    for voyage_id, ts, lat, lon, sog, nav in rows:
        leg_fixes = fixes[voyage_id]
        if not leg_fixes or leg_fixes[-1][0] != ts:
            leg_fixes.append((ts, lat, lon, sog, nav))
    return fixes


def _choose(silver, raw, bounds):
    """The positions covering the leg as far as all of them and the stored gaps reach, with the
    other source's real fixes inside possible gaps merged in; None when none covers it."""
    times = [p[0] for p in (*silver, *raw)] + bounds
    first, last = min(times), max(times)
    if _covers(silver, first, last):
        return _merge(silver, raw)
    if _covers(raw, first, last):
        return _merge(raw, silver)
    return None


def _points(db, leg, silver, hot, gaps, lake, earliest_hot):
    """The positions to recompute a stamped leg from, and whether the read was complete.

    Silver and the hot buffer are read for every stamped leg; Silver drops raw fixes only in
    hours it processed, as glitches, so the hot buffer holds every recent real fix it may lack.
    One source must cover the leg from start to end as far as both and the stored gaps reach
    (Silver first, as a clean run uses it); real fixes the other holds inside a possible gap are
    merged in, so an intervening real position always counts. When neither covers the leg the
    lake is read as well, as the writer read it. A read error, or a lake needed but missing,
    leaves the leg for a retry. A complete read with no positions at all rolls the leg back."""
    bounds = [datetime.fromisoformat(g[key]).astimezone(UTC).replace(tzinfo=None)
              for g in gaps if "path" in g for key in ("start", "end")]  # fmt: skip
    if silver or hot:
        chosen = _choose(silver, hot, bounds)
        if chosen is not None:
            return chosen, True
    if lake is None:
        # Without a lake the hot buffer is all the writer had: complete unless the leg began
        # before it.
        if earliest_hot is not None and leg["departure_ts"] < earliest_hot:
            return [], False
        return ([], True) if not silver and not hot else ([], False)
    try:
        points, _, complete = track_read(db, leg["mmsi"], leg["departure_ts"],
                                         leg["arrival_ts"], lake)  # fmt: skip
    except Exception:  # noqa: BLE001 - IO, a lake row failing validation: all are retries
        logger.warning("Lake read for leg %s failed", leg["voyage_id"], exc_info=True)
        complete = False
    if not complete:
        logger.warning("Positions of leg %s unreadable, retried next run", leg["voyage_id"])
        return [], False
    raw = [(p.ts.replace(tzinfo=None), p.latitude, p.longitude, p.sog_knots, p.nav_status)
           for p in points]  # fmt: skip
    if not silver and not raw:
        return [], True
    chosen = _choose(silver, raw, bounds)
    return (chosen, True) if chosen is not None else ([], False)


def _repair_stored(serialized, start, end, lake=None, only=None, stop=None):
    """Repair stored legs under the current method, once.

    A leg repaired by an older method already carries that repair in its distance and CO2. It is
    taken back to its unrepaired values from what was stored with it (``unrepaired``) and the
    new run is applied to those, so a repair never counts twice. Positions come from Silver, or
    for a stamped leg Silver does not hold, from the hot buffer and lake. A leg whose read
    failed or was partial is left as it is and returned for a retry. A leg that fails the
    limits of ``reconciles`` is left as it is and reported. Every leg stored gets the current
    version, also when nothing changed. When ``stop`` is set (shutdown) the run ends after the
    leg at hand, writes the legs finished so far and returns ``interrupted``."""
    from functools import cache

    ports = cache(lambda: serialized(port_index))
    stamped = set(serialized(lambda db: [r[0] for r in db.execute(
        "SELECT voyage_id FROM voyage_repairs").fetchall()]))  # fmt: skip
    legs = [
        v
        for v in serialized(lambda db: _pending(db, METHOD_VERSION))
        if (only is None or v["voyage_id"] in only)
        and (v["voyage_id"] in stamped
             or (start and start <= v["departure_ts"] and v["arrival_ts"] <= end))
    ]
    count, outcomes, retry, refused, interrupted = 0, defaultdict(int), [], {}, False
    for first in range(0, len(legs), 500):
        if interrupted:
            break
        batch = legs[first : first + 500]

        def read(db, batch=batch):
            silver = _fixes(db, batch)
            hot = _hot_fixes(db, batch)
            stored_gaps = _stored_repairs(db, batch)
            earliest_hot = db.execute("SELECT min(ts) FROM ais_positions").fetchone()[0]
            positions = {}
            for v in batch:
                key = v["voyage_id"]
                found, recent = silver.get(key, []), hot.get(key, [])
                try:
                    if key in stamped:
                        positions[key] = _points(db, v, found, recent,
                                                 stored_gaps.get(key, []), lake, earliest_hot)
                    else:
                        # A real hot position inside a gap counts for every leg.
                        positions[key] = (_merge(found, recent) if len(found) >= 2 else found,
                                          True)
                except Exception:  # noqa: BLE001 - any failure of one leg is a retry
                    logger.warning("Positions of leg %s unreadable, retried next run", key,
                                   exc_info=True)  # fmt: skip
                    positions[key] = ([], False)
            return (
                positions,
                _vessels(db, sorted({v["mmsi"] for v in batch})),
                _mrv(db, sorted({v["imo"] for v in batch if v["imo"]})),
                _stored_repairs(db, batch),
                _emission_rows(db, batch),
            )

        positions, vessels, mrvs, stored, rows = serialized(read)
        changes = []
        for v in batch:
            if stop is not None and stop.is_set():
                interrupted = True
                break
            key = v["voyage_id"]
            points, complete = positions[key]
            gaps = stored.get(key, [])
            if not complete:
                retry.append(key)
                continue
            try:
                vessel, mrv = _vessel_for(v, vessels, mrvs)
                nm0, t0, how = unrepaired(v, gaps, rows.get(key))
                if len(points) < 2:
                    if not gaps:
                        continue
                    if not any("path" in g for g in gaps):
                        # Only rejected gaps: nothing to take back, the leg keeps its stamp.
                        change = (v, LegEmissions(rejected=gaps), nm0, t0, "unchanged")
                    else:
                        # No positions left to repair again: back to the unrepaired values.
                        change = (v, LegEmissions(), nm0, t0, f"rolled_back_{how}")
                else:
                    new = leg_emissions(points, vessel, mrv, ports=ports)
                    if not new.repairs and not new.rejected and not gaps:
                        continue
                    base = leg_emissions(points, vessel, mrv, 2)
                    nm, tonnes = nm0, t0
                    revised = nm0 + (new.nm - base.nm)
                    filled = sum(g["filled_km"] for g in new.repairs)
                    if new.repairs and base.co2_kg and new.co2_kg and filled <= revised * KM_PER_NM:
                        nm, tonnes = revised, t0 * new.co2_kg / base.co2_kg
                        for gap in new.repairs:
                            gap["extra_t"] = t0 * gap["extra_kg"] / base.co2_kg
                    else:
                        # An estimate longer than the whole leg contradicts the stored distance:
                        # the gaps are disclosed, the leg keeps its unrepaired values.
                        for gap in new.repairs:
                            new.rejected.append(dict(start=gap["start"], end=gap["end"],
                                direct_km=gap["direct_km"], method="not_repaired",
                                reason="inconsistent_history", filled_km=0.0))
                        new.repairs.clear()
                    if not new.repairs:
                        new = LegEmissions(phase_kg=base.phase_kg, phase_h=base.phase_h,
                                           co2_kg=base.co2_kg, nm=base.nm, rejected=new.rejected)
                    change = (v, new, nm, tonnes, f"repaired_{how}" if gaps else "repaired")
            except Exception:  # noqa: BLE001 - any failure of one leg is a retry
                logger.warning("Leg %s not recomputed, retried next run", key, exc_info=True)
                retry.append(key)
                continue
            if why := reconciles(v, nm0, t0, change[2], change[3], change[1].repairs):
                logger.error("Leg %s not recomputed under method %s: %s", key, METHOD_VERSION, why)
                refused[key] = why
                continue
            changes.append(change)
        if changes:
            serialized(lambda db, c=changes: apply_repairs(db, c))
            count += sum(bool(change[1].repairs) for change in changes)
            for change in changes:
                outcomes[change[4]] += 1
    return count, dict(outcomes), retry, refused, interrupted


def apply_emission_method(
    serialized: Serialized, now: datetime | None = None, lake: str | None = None, stop=None
) -> dict | None:
    """Rescale every leg stored under an older method version; None when nothing was due.

    Resumable: a leg is done once its ``voyage_emissions`` row carries the current version.
    ``stop`` (a ``threading.Event``, set at shutdown) ends the run after the leg at hand: the
    legs finished so far are written and counted, the run stays open and the next job goes on
    where it stopped (the same pass: all pending legs, or only those waiting for a retry).
    """
    now = now or _now()

    def plan(db):
        row = db.execute(
            "SELECT finished_at, summary FROM emission_method_runs WHERE version = ?",
            [METHOD_VERSION],
        ).fetchone()
        if row and row[0] is not None:
            return None
        if not row:
            db.execute("INSERT INTO emission_method_runs (version, started_at) VALUES (?, ?)",
                       [METHOD_VERSION, now])  # fmt: skip
        earlier = json.loads(row[1]) if row and row[1] else {}
        return _pending(db), _silver_span(db), earlier

    planned = serialized(plan)
    if planned is None:
        return None
    legs, (start, end), earlier = planned
    retries = earlier.get("retry", {})
    inside = [leg for leg in legs
              if start and leg["departure_ts"] >= start and leg["arrival_ts"] <= end]  # fmt: skip
    with_positions = _rescale_with_positions(serialized, inside)
    rest = serialized(_pending)
    by_class = _rescale_by_class(serialized, rest)
    if by_class != len(rest):
        raise ValueError("No reference legs yet for the method migration")

    # A run that left legs for a retry handles only those next time.
    repaired, outcomes, retry, refused, interrupted = _repair_stored(
        serialized, start, end, lake, set(retries) if retries else None, stop
    )
    if interrupted:
        def pause(db):
            # Counted so far, nothing else changes: the same pass resumes, without an attempt.
            merged = defaultdict(int, earlier.get("outcomes", {}))
            for key, n in outcomes.items():
                merged[key] += n
            summary = {**earlier, "method_version": METHOD_VERSION,
                       "repaired": earlier.get("repaired", 0) + repaired,
                       "outcomes": dict(merged),
                       "positions": earlier.get("positions", 0) + with_positions,
                       "class_ratio": earlier.get("class_ratio", 0) + by_class,
                       "retry": retries, "refused": {**earlier.get("refused", {}), **refused},
                       "interrupted": True}  # fmt: skip
            db.execute("UPDATE emission_method_runs SET summary = ? WHERE version = ?",
                       [json.dumps(summary, default=str), METHOD_VERSION])  # fmt: skip
            return summary

        logger.info("Emission method %s run stopped for shutdown after %s legs",
                    METHOD_VERSION, sum(outcomes.values()))  # fmt: skip
        return serialized(pause)
    counts = {key: retries.get(key, 0) + 1 for key in retry}
    abandoned = sorted(key for key, n in counts.items() if n >= MAX_ATTEMPTS)
    pending = {key: n for key, n in counts.items() if n < MAX_ATTEMPTS}
    for key, n in pending.items():
        logger.warning("Leg %s waits for its positions, attempt %s of %s", key, n, MAX_ATTEMPTS)
    for key in abandoned:
        logger.error("Leg %s kept its method %s values: positions unreadable %s times",
                     key, METHOD_VERSION - 1, MAX_ATTEMPTS)  # fmt: skip

    def finish(db):
        # A retry adds to the summary of the attempts before it.
        merged = defaultdict(int, earlier.get("outcomes", {}))
        for key, n in outcomes.items():
            merged[key] += n
        summary = {
            "repaired": earlier.get("repaired", 0) + repaired, "outcomes": dict(merged),
            "method_version": METHOD_VERSION,
            "positions": earlier.get("positions", 0) + with_positions,
            "class_ratio": earlier.get("class_ratio", 0) + by_class,
            "retry": pending,
            "abandoned": sorted(set(earlier.get("abandoned", [])) | set(abandoned)),
            "refused": {**earlier.get("refused", {}), **refused},
            "attempts": earlier.get("attempts", 0) + 1, "interrupted": False,
            "invalid": invalid_repairs(db), "totals": _totals(db),
        }
        if summary["invalid"]:
            logger.error("Stored repairs contradict their legs: %s", summary["invalid"][:20])
        if not pending:
            # Complete: the voyage export is published again from the new values. While legs
            # wait, the last complete export and analysis build stay published.
            db.execute("DELETE FROM lake_watermarks WHERE dataset = 'voyages'")
        db.execute(
            "UPDATE emission_method_runs SET finished_at = ?, summary = ? WHERE version = ?",
            [None if pending else _now(), json.dumps(summary, default=str), METHOD_VERSION],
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
