import json
import math
import random
from datetime import datetime, timedelta

import duckdb
import pytest

from app.db.connection import migrate
from app.db.drift_pipeline import DriftPipeline, report
from app.db.writer import BatchWriter
from app.engines.drift import DriftConfig, VesselDrift, _ping_json

T0 = datetime(2026, 12, 10, 18, 0)
LAT, LON = 60.0, 24.0
M_PER_DEG = 111_195.0
MMSI = 230000001


def offset(north_m: float, east_m: float, lat=LAT, lon=LON) -> tuple[float, float]:
    return lat + north_m / M_PER_DEG, lon + east_m / (M_PER_DEG * math.cos(math.radians(lat)))


def ping(t, north=0.0, east=0.0, sog=0.1, **extra):
    latitude, longitude = offset(north, east)
    return {"ts": T0 + timedelta(seconds=t), "latitude": latitude, "longitude": longitude,
            "sog_knots": sog, **extra}  # fmt: skip


def jitter(rng, radius):
    angle = rng.uniform(0, 2 * math.pi)
    distance = radius * math.sqrt(rng.random())
    return distance * math.cos(angle), distance * math.sin(angle)


def still(rng, start_s, end_s, step=60, radius=15.0, sog=0.1, centre=(0.0, 0.0)):
    return [
        ping(t, centre[0] + (j := jitter(rng, radius))[0], centre[1] + j[1], sog)
        for t in range(start_s, end_s, step)
    ]


def sail(start_s, end_s, step=30, knots=8.0, north0=0.0):
    speed = knots * 0.514444
    return [
        ping(t, north0 + (t - start_s) * speed, 0.0, knots) for t in range(start_s, end_s, step)
    ]


@pytest.fixture
def writer():
    db = duckdb.connect(":memory:")
    migrate(db)
    yield BatchWriter(db)
    db.close()


def load(writer, pings, mmsi=MMSI, *, length=None, ship_type=None):
    writer.db.executemany(
        "INSERT INTO ais_positions (mmsi, ts, latitude, longitude, sog_knots, cog_deg, "
        "heading_deg, nav_status, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (mmsi, p["ts"], p["latitude"], p["longitude"], p["sog_knots"], p.get("cog"),
             None, p.get("nav"), p.get("source", "digitraffic"))
            for p in pings
        ],
    )  # fmt: skip
    if length or ship_type:
        writer.db.execute(
            "INSERT OR REPLACE INTO vessels (mmsi, length_m, ais_ship_type) VALUES (?, ?, ?)",
            [mmsi, length, ship_type],
        )


def pipeline(writer, **config):
    return DriftPipeline(writer, DriftConfig(heartbeat_s=0, **config))


def run(writer, hours, *, window=24, rewind=False, start=T0, **config):
    return pipeline(writer, **config).run(
        start, start + timedelta(hours=hours), window=timedelta(hours=window), rewind=rewind
    )


def silver(writer, mmsi=MMSI):
    return writer.db.execute(
        "SELECT * FROM silver_ais_positions WHERE mmsi = ? ORDER BY ts", [mmsi]
    ).fetchall()


def gold(writer, mmsi=MMSI):
    return writer.db.execute(
        "SELECT * FROM gold_stationary_stays WHERE mmsi = ? ORDER BY entered_at", [mmsi]
    ).fetchall()


def kinds(writer, mmsi=MMSI):
    return [row[9] for row in silver(writer, mmsi) if row[9] != "underway"]


def leave(start_s, n=4):
    """Sail away so the preceding stay is closed by data rather than left open."""
    return sail(start_s, start_s + n * 30, north0=400.0)


def test_berth_jitter_collapses_to_arrival_departure(writer):
    pings = still(random.Random(1), 0, 6 * 3600, radius=25.0)
    load(writer, pings + leave(6 * 3600), length=180, ship_type=70)
    run(writer, 7)
    assert kinds(writer) == ["arrival", "departure"]
    first, last = (row for row in silver(writer) if row[9] != "underway")
    assert first[1] == pings[0]["ts"] and last[1] == pings[-1]["ts"]
    assert first[11] == last[11] == len(pings)
    assert first[15] == "berth" and first[14] <= 50
    assert abs(first[12] - LAT) < 1e-3
    (stay,) = gold(writer)
    assert stay[0:3] == (MMSI, pings[0]["ts"], pings[-1]["ts"])
    assert stay[3] == (len(pings) - 1) * 60
    assert stay[7] == len(pings) and stay[8] == "berth" and stay[9] is False
    assert stay[10:] == (None, None, None)


def test_anchor_swing_is_anchorage(writer):
    pings = [
        ping(t, 220 * math.cos(t / 5400), 220 * math.sin(t / 5400), sog=0.3)
        for t in range(0, 8 * 3600, 60)
    ]
    load(writer, pings + leave(8 * 3600, 4), length=150, ship_type=70)
    run(writer, 9)
    assert kinds(writer) == ["arrival", "departure"]
    (stay,) = gold(writer)
    assert stay[8] == "anchorage" and 150 < stay[6] <= 450


def test_anchor_dragging_breaks_the_stop(writer):
    # 0.4 kn steady drift: each ping moves ~12 m, yet the vessel leaves its radius.
    pings = [ping(t, t * 0.4 * 0.514444, 0.0, sog=0.3) for t in range(0, 8 * 3600, 60)]
    load(writer, pings)
    run(writer, 9)
    stays = gold(writer)
    assert len(stays) > 1
    assert all(stay[6] <= 350 for stay in stays)
    assert all(stay[3] < 3 * 3600 for stay in stays)
    rows = silver(writer)
    assert rows[0][1] == pings[0]["ts"]
    path = sum(abs(b[2] - a[2]) for a, b in zip(rows, rows[1:], strict=False)) * M_PER_DEG
    assert path > 0.9 * (pings[-1]["latitude"] - LAT) * M_PER_DEG


def test_single_ping_teleport_does_not_split_stay(writer):
    pings = still(random.Random(2), 0, 4 * 3600)
    bad = ping(7200, 25_000.0, 0.0)
    pings[120] = bad
    load(writer, pings + leave(4 * 3600))
    stats = run(writer, 5)
    assert stats.glitches == 1
    assert len(gold(writer)) == 1
    assert all(row[1] != bad["ts"] for row in silver(writer))
    assert kinds(writer) == ["arrival", "departure"]


def test_stuck_zero_sog_while_moving_is_not_collapsed(writer):
    fast = [ping(t, t * 3.0, 0.0, sog=0.0) for t in range(0, 3600, 30)]  # ~5.8 kn
    slow = [ping(t, t * 0.8, 0.0, sog=0.0) for t in range(0, 3600, 30)]  # ~1.6 kn
    for track in (fast, slow):  # a candidate stay stays pending until later pings resolve it
        track += [ping(3600, 20_000.0, 0.0, sog=8.0), ping(3630, 20_100.0, 0.0, sog=8.0)]
    load(writer, fast)
    load(writer, slow, mmsi=MMSI + 1)
    run(writer, 2)
    for mmsi, pings in ((MMSI, fast), (MMSI + 1, slow)):
        assert gold(writer, mmsi) == []
        assert len(silver(writer, mmsi)) == len(pings)


def test_unavailable_sog_stationary_collapses_and_moving_does_not(writer):
    load(writer, still(random.Random(3), 0, 3 * 3600, sog=102.3) + leave(3 * 3600))
    load(writer, [ping(t, t * 3.0, 0.0, sog=102.3) for t in range(0, 3600, 30)], mmsi=MMSI + 1)
    run(writer, 4)
    assert kinds(writer) == ["arrival", "departure"]
    assert gold(writer, MMSI + 1) == []


def test_brief_slow_pass_is_not_collapsed(writer):
    pings = sail(0, 1800, north0=-14_000) + still(random.Random(4), 1800, 1800 + 8 * 60, step=30)
    pings += sail(1800 + 8 * 60, 3600, north0=0.0)
    load(writer, pings)
    run(writer, 2)
    assert gold(writer) == []
    assert len(silver(writer)) == len(pings)


def test_service_vessels_use_tight_radius(writer):
    swing = [ping(t, 100 * math.cos(t / 1800), 100 * math.sin(t / 1800), sog=0.2)
             for t in range(0, 3 * 3600, 60)]  # fmt: skip
    load(writer, swing, mmsi=MMSI, ship_type=52, length=30)  # tug
    load(writer, swing + leave(3 * 3600), mmsi=MMSI + 1, ship_type=70, length=30)  # cargo
    load(writer, still(random.Random(5), 0, 3 * 3600, radius=10.0) + leave(3 * 3600),
         mmsi=MMSI + 2, ship_type=31)  # fmt: skip
    run(writer, 4)
    tug_stays = gold(writer, MMSI)
    assert all(stay[8] == "berth" and stay[6] <= 25 for stay in tug_stays)
    assert all(stay[3] < 1800 for stay in tug_stays)  # never one long collapsed stay
    (cargo_stay,) = gold(writer, MMSI + 1)
    assert cargo_stay[8] == "anchorage" and cargo_stay[3] == 3 * 3600 - 60
    assert len(silver(writer, MMSI)) > 3 * len(silver(writer, MMSI + 1))
    # a tug holding station within 25 m is a berth stay
    (tug_stay,) = gold(writer, MMSI + 2)
    assert tug_stay[8] == "berth"


def test_midnight_batch_carry_over_gives_one_stay(writer):
    start = datetime(2026, 12, 10, 21, 0)
    rng = random.Random(6)
    pings = [dict(p, ts=p["ts"] - T0 + start) for p in still(rng, 0, 6 * 3600)]
    tail = [dict(p, ts=p["ts"] - T0 + start) for p in leave(6 * 3600)]
    load(writer, pings + tail, length=200, ship_type=70)
    stats = run(writer, 7, window=3, start=start)
    assert stats.windows == 3  # 21-00, 00-03 and 03-04 UTC: the stay spans midnight
    (stay,) = gold(writer)
    assert stay[1] == pings[0]["ts"] and stay[2] == pings[-1]["ts"] and stay[9] is False
    assert kinds(writer) == ["arrival", "departure"]
    assert all(row[11] == len(pings) for row in silver(writer) if row[9] != "underway")
    # identical to a single-window run
    split_silver, split_gold = silver(writer), gold(writer)
    other = duckdb.connect(":memory:")
    migrate(other)
    fresh = BatchWriter(other)
    load(fresh, pings + tail, length=200, ship_type=70)
    run(fresh, 7, window=24, start=start)
    assert silver(fresh) == split_silver and gold(fresh) == split_gold
    other.close()


def test_open_stay_is_carried_then_closed_without_duplicates(writer):
    pings = still(random.Random(7), 0, 5 * 3600) + sail(5 * 3600, 6 * 3600)
    load(writer, pings, length=100, ship_type=70)
    first = run(writer, 3)
    (open_stay,) = gold(writer)
    assert open_stay[9] is True and open_stay[2] <= T0 + timedelta(hours=3)
    assert kinds(writer) == ["arrival"]
    assert first.windows == 1
    pipeline(writer).run(window=timedelta(hours=24), end=T0 + timedelta(hours=7))
    (closed,) = gold(writer)
    assert closed[9] is False and closed[1] == open_stay[1]
    assert kinds(writer).count("arrival") == 1 and kinds(writer).count("departure") == 1


def test_rerun_is_idempotent(writer):
    rng = random.Random(8)
    pings = (
        still(rng, 0, 4 * 3600) + sail(4 * 3600, 5 * 3600 + 600, north0=0.0)
        + still(rng, 5 * 3600 + 700, 9 * 3600, centre=(20_000.0, 0.0), radius=30.0)
        + sail(9 * 3600, 9 * 3600 + 120, north0=20_500.0)
    )  # fmt: skip
    load(writer, pings, length=120, ship_type=70)
    run(writer, 10, window=3)
    before = (silver(writer), gold(writer))
    marks = writer.db.execute("SELECT * FROM silver_checkpoints ORDER BY as_of").fetchall()
    run(writer, 10, window=3)
    assert (silver(writer), gold(writer)) == before
    assert writer.db.execute("SELECT * FROM silver_checkpoints ORDER BY as_of").fetchall() == marks
    # recomputing from the middle gives the same output too
    pipeline(writer).run(
        T0 + timedelta(hours=3), T0 + timedelta(hours=10), window=timedelta(hours=3)
    )
    assert (silver(writer), gold(writer)) == before
    keys = writer.db.execute(
        "SELECT count(*) - count(DISTINCT (mmsi, ts)) FROM silver_ais_positions"
    ).fetchone()
    assert keys == (0,)
    assert len(gold(writer)) == 2


def test_earlier_window_rerun_requires_rewind(writer):
    load(writer, still(random.Random(9), 0, 4 * 3600))
    run(writer, 8, window=4)
    with pytest.raises(ValueError, match="rewind"):
        run(writer, 4, window=4)
    run(writer, 4, window=4, rewind=True)
    assert writer.db.execute("SELECT max(as_of) FROM silver_checkpoints").fetchone()[0] == (
        T0 + timedelta(hours=4)
    )


def test_heartbeat_keeps_presence_pings(writer):
    load(writer, still(random.Random(10), 0, 8 * 3600) + leave(8 * 3600))
    DriftPipeline(writer, DriftConfig(heartbeat_s=3600)).run(
        T0, T0 + timedelta(hours=9), window=timedelta(hours=24)
    )
    assert kinds(writer) == ["arrival"] + ["heartbeat"] * 7 + ["departure"]
    assert {row[11] for row in silver(writer) if row[9] != "underway"} == {480}


def test_long_gap_ends_stay_at_last_ping(writer):
    rng = random.Random(11)
    load(writer, still(rng, 0, 3600) + still(rng, 20 * 3600, 21 * 3600))
    run(writer, 22, window=6)
    stays = gold(writer)
    assert [stay[9] for stay in stays] == [False, True]  # the second is still at its berth


def test_sentinel_and_duplicate_source_rows_are_cleaned(writer):
    pings = still(random.Random(12), 0, 3600)
    load(writer, pings + [dict(pings[5], source="barentswatch"), dict(ping(90), latitude=91.0)])
    stats = run(writer, 2)
    assert stats.bronze_rows == len(pings)
    assert len(gold(writer)) == 1


def test_report_counts_reduction(writer):
    load(writer, still(random.Random(13), 0, 3 * 3600) + leave(3 * 3600))
    stats = run(writer, 4)
    summary = report(writer.db, stats.start, stats.end, "ais_positions")
    assert summary["bronze_rows"] == 184 and summary["silver_rows"] == 6
    assert summary["reduction_pct"] == 96.74
    assert summary["stays"][0][0] == "berth"


def test_radius_rules():
    config = DriftConfig()
    assert config.radius_m(None, 70) == (350.0, False)
    assert config.radius_m(30, 70) == (150.0, False)
    assert config.radius_m(200, 70) == (600.0, False)
    assert config.radius_m(900, 70) == (1500.0, False)
    assert config.radius_m(200, 52) == (25.0, True)


def stray_at(pings, index, north=700.0, sog=0.1):
    stray = ping(0, north, 0.0, sog)
    return [*pings[:index], dict(stray, ts=pings[index]["ts"]), *pings[index + 1 :]]


@pytest.mark.parametrize("sog", [0.1, 4.0])
def test_one_stray_ping_does_not_split_the_stay(writer, sog):  # A-B-A
    pings = still(random.Random(20), 0, 3 * 3600)
    bad = stray_at(pings, 100, sog=sog)
    load(writer, bad + leave(3 * 3600), length=100, ship_type=70)
    stats = run(writer, 4)
    assert stats.strays == 1 and stats.glitches == 0
    (stay,) = gold(writer)
    assert stay[1] == pings[0]["ts"] and stay[2] == pings[-1]["ts"]
    assert stay[7] == len(pings) - 1 and stay[6] <= 50  # the stray adds neither pings nor swing
    assert all(row[1] != bad[100]["ts"] for row in silver(writer))
    assert kinds(writer) == ["arrival", "departure"]


def test_two_outside_pings_confirm_departure_at_first_moving_ping(writer):  # A-B-B
    pings = still(random.Random(21), 0, 3 * 3600)
    leaving = [ping(3 * 3600, 300.0, 0.0, 5.0), ping(3 * 3600 + 30, 400.0, 0.0, 5.0)]
    load(writer, pings + leaving + sail(3 * 3600 + 60, 3 * 3600 + 600, north0=500.0))
    stats = run(writer, 4)
    assert stats.strays == 0
    (stay,) = gold(writer)
    assert stay[2] == pings[-1]["ts"] and stay[9] is False
    after = [row for row in silver(writer) if row[1] > stay[2]]
    assert after[0][1] == leaving[0]["ts"] and after[0][9] == "underway"
    assert len(after) == 2 + 18  # nothing after the stay is dropped


@pytest.mark.parametrize("stray_index", [179, 180])  # last ping of window one, first of two
def test_stray_at_a_window_edge_carries_over(writer, stray_index):
    pings = still(random.Random(22), 0, 6 * 3600)
    bad = stray_at(pings, stray_index) + leave(6 * 3600)
    load(writer, bad, length=100, ship_type=70)
    stats = run(writer, 7, window=3)
    assert stats.strays == 1
    (stay,) = gold(writer)
    assert stay[7] == len(pings) - 1 and stay[9] is False
    split = silver(writer), gold(writer)
    fresh_db = duckdb.connect(":memory:")
    migrate(fresh_db)
    fresh = BatchWriter(fresh_db)
    load(fresh, bad, length=100, ship_type=70)
    run(fresh, 7, window=24)
    assert split == (silver(fresh), gold(fresh))
    fresh_db.close()


def test_departure_straddling_a_window_edge_keeps_first_moving_ping(writer):  # A-B | B
    pings = still(random.Random(23), 0, 3 * 3600 - 60)
    moving = [ping(3 * 3600 - 60, 300.0, 0.0, 5.0), ping(3 * 3600, 400.0, 0.0, 5.0)]
    load(writer, pings + moving + sail(3 * 3600 + 30, 3 * 3600 + 400, north0=500.0))
    run(writer, 4, window=3)
    (stay,) = gold(writer)
    assert stay[2] == pings[-1]["ts"] and stay[9] is False
    assert moving[0]["ts"] in {row[1] for row in silver(writer) if row[9] == "underway"}


def test_tolerance_can_be_disabled(writer):
    pings = still(random.Random(24), 0, 3 * 3600)
    load(writer, stray_at(pings, 100) + leave(3 * 3600), length=100, ship_type=70)
    run(writer, 4, stray_tolerance=False)
    assert len(gold(writer)) == 2


def test_ping_outside_an_unconfirmed_candidate_is_kept_not_dropped(writer):
    pings = still(random.Random(25), 0, 3 * 3600)
    bad = stray_at(pings, 3, sog=4.0)  # still pending (3 min in), so nothing is a stay yet
    load(writer, bad + leave(3 * 3600), length=100, ship_type=70)
    stats = run(writer, 4)
    assert stats.strays == 0
    assert bad[3]["ts"] in {row[1] for row in silver(writer) if row[9] == "underway"}


def swing(start_s, end_s, radius=200.0, nav=1, step=60):
    """A ship swinging round its anchor: one turn per 3 h, reporting 0.3 kn for the first hour
    of every four and 1.4 kn for the other three, as wind and current turn it."""
    return [
        ping(t, radius * math.cos(t / 1700), radius * math.sin(t / 1700),
             0.3 if (t // 3600) % 4 == 0 else 1.4, nav=nav)
        for t in range(start_s, end_s, step)
    ]  # fmt: skip


def test_reported_at_anchor_holds_the_stay_while_swinging(writer):
    pings = swing(0, 12 * 3600)
    load(writer, pings + leave(12 * 3600, 4), length=180, ship_type=80)
    run(writer, 13, window=5)
    (stay,) = gold(writer)
    assert stay[1] == pings[0]["ts"] and stay[2] == pings[-1]["ts"]
    assert stay[8] == "anchorage" and stay[9] is False
    # Without the status, three hours of 1.4 kn are a departure: the stays are the slow hours.
    plain_db = duckdb.connect(":memory:")
    migrate(plain_db)
    plain = BatchWriter(plain_db)
    load(plain, [dict(p, nav=None) for p in pings] + leave(12 * 3600, 4), length=180, ship_type=80)
    run(plain, 13, window=5)
    assert len(gold(plain)) == 3 and all(row[3] < 3600 for row in gold(plain))
    plain_db.close()


def test_held_status_neither_starts_a_stay_nor_delays_a_departure(writer):
    rest = still(random.Random(30), 0, 3600)
    sailing = [dict(p, nav=5) for p in sail(3600, 7200, knots=1.8)]  # status left on "moored"
    load(writer, rest + sailing, length=100, ship_type=70)
    run(writer, 3)
    (stay,) = gold(writer)
    # The departure is late only by the time to cross the 300 m area at 1.8 kn (~5.4 min).
    late = stay[2] - sailing[0]["ts"]
    assert timedelta(0) < late <= timedelta(seconds=300 / (1.8 * 0.514444))
    underway = [row[1] for row in silver(writer) if row[9] == "underway"]
    assert underway == [p["ts"] for p in sailing if p["ts"] > stay[2]]


def test_reported_status_decides_berth_or_anchorage(writer):
    rng = random.Random(31)
    moored = [dict(p, nav=5) for p in still(rng, 0, 3 * 3600, radius=120.0)]
    load(writer, moored + leave(3 * 3600), length=150, ship_type=70)
    anchored = [dict(p, nav=1) for p in still(rng, 0, 3 * 3600, radius=10.0)]
    load(writer, anchored + leave(3 * 3600), MMSI + 1, length=150, ship_type=70)
    run(writer, 4)
    assert gold(writer)[0][6] > 50 and gold(writer)[0][8] == "berth"  # GPS jitter at a quay
    assert gold(writer, MMSI + 1)[0][8] == "anchorage"  # short chain, still at anchor


def warped(rng):
    """Three hours at a quay, five minutes moving 50 m along it at 3 kn, three hours more."""
    before = still(rng, 0, 3 * 3600)
    warp = [ping(3 * 3600 + 60 * i, 10.0 * i, 0.0, 3.0) for i in range(1, 6)]
    after = still(rng, 3 * 3600 + 360, 6 * 3600, centre=(50.0, 0.0))
    return before, warp, after


def test_moving_inside_the_area_and_resting_again_is_one_stay(writer):
    before, warp, after = warped(random.Random(32))
    load(writer, before + warp + after + leave(6 * 3600), length=150, ship_type=70)
    stats = run(writer, 7, window=3)
    (stay,) = gold(writer)
    assert stay[1] == before[0]["ts"] and stay[2] == after[-1]["ts"]
    assert stats.strays == len(warp)
    assert kinds(writer) == ["arrival", "departure"]


def test_moving_for_too_long_inside_the_area_departs_at_first_moving_ping(writer):
    rest = still(random.Random(33), 0, 3 * 3600)
    # Circling within 100 m at 2 kn for 40 minutes, longer than departure_confirm_s.
    circling = [
        ping(3 * 3600 + 60 * i, 80 * math.cos(i / 3), 80 * math.sin(i / 3), 2.0)
        for i in range(1, 41)
    ]
    load(writer, rest + circling + leave(3 * 3600 + 2460), length=150, ship_type=70)
    run(writer, 4)
    (stay,) = gold(writer)
    assert stay[2] == rest[-1]["ts"]
    underway = [row[1] for row in silver(writer) if row[9] == "underway"]
    assert underway[0] == circling[0]["ts"] and {p["ts"] for p in circling} <= set(underway)


@pytest.mark.parametrize("edge_s", [60, 180])  # the window edge falls inside the moving pings
def test_held_pings_carry_over_a_window_edge(writer, edge_s):
    before, warp, after = warped(random.Random(34))
    data = [dict(p, ts=p["ts"] - timedelta(seconds=edge_s))
            for p in before + warp + after + leave(6 * 3600)]  # fmt: skip
    load(writer, data, length=150, ship_type=70)
    run(writer, 7, window=3)
    split = silver(writer), gold(writer)
    assert len(split[1]) == 1
    fresh_db = duckdb.connect(":memory:")
    migrate(fresh_db)
    fresh = BatchWriter(fresh_db)
    load(fresh, data, length=150, ship_type=70)
    run(fresh, 7, window=24)
    assert split == (silver(fresh), gold(fresh))
    fresh_db.close()


def test_state_stored_before_0_2_0_resumes():
    old = ping(0)
    held = (old["ts"], old["latitude"], old["longitude"], 2.0, None, None, None, "digitraffic")
    machine = VesselDrift.resume(DriftConfig(), MMSI, 150, 70, {
        "last_ts": T0, "last_lat": LAT, "last_lon": LON, "phase": "stay", "first_ts": T0,
        "origin_lat": LAT, "origin_lon": LON, "ping_count": 20, "sum_east_m": 0.0,
        "sum_north_m": 0.0, "max_drift_m": 5.0, "radius_m": 450.0, "service": False,
        "ref_ts": T0, "ref_east_m": 0.0, "ref_north_m": 0.0, "last_emit_ts": T0,
        "last_ping": json.dumps(_ping_json(held)), "pending": "[]",
        "suspect": json.dumps(_ping_json(held)),  # one ping, not a list
    })  # fmt: skip
    assert machine.suspects == [held] and machine.outside_run == 0
    assert machine.nav_anchor == machine.nav_moored == 0


def test_clean_track_draws_a_stay_at_its_centre_and_drops_jumps():
    from app.engines.drift import clean_track

    rows = [(p["ts"], p["latitude"], p["longitude"], p["sog_knots"], p.get("nav"))
            for p in swing(0, 4 * 3600)]  # fmt: skip
    away = sail(4 * 3600, 4 * 3600 + 600, north0=600.0)
    jump = ping(4 * 3600 + 45, 5000.0, 0.0, 8.0)  # between the second and third ping away
    for p in [*away[:2], jump, *away[2:]]:
        rows.append((p["ts"], p["latitude"], p["longitude"], p["sog_knots"], None))
    path = clean_track(rows, DriftConfig(heartbeat_s=0), 180, 80)
    stay_points = [p for p in path if p[0] < away[0]["ts"]]
    assert len({(round(p[1], 7), round(p[2], 7)) for p in stay_points}) == 1  # one place
    assert [p[0] for p in stay_points] == [rows[0][0], rows[239][0]]  # arrival and departure
    assert all(abs(p[1] - LAT) * M_PER_DEG < 40 for p in stay_points)  # the centre of the swing
    assert jump["ts"] not in {p[0] for p in path}
    assert [p[0] for p in path if p[0] >= away[0]["ts"]] == [p["ts"] for p in away]


def test_an_open_stay_ends_its_path_at_the_centre_and_reports_current_stay():
    from app.engines.drift import VesselDrift, clean_track

    pings = still(random.Random(40), 0, 2 * 3600, radius=20.0)
    rows = [(p["ts"], p["latitude"], p["longitude"], p["sog_knots"], 5) for p in pings]
    path = clean_track(rows, DriftConfig(), 150, 70)
    assert [p[0] for p in path] == [rows[0][0], rows[-1][0]] and path[0][1:3] == path[1][1:3]
    machine = VesselDrift(DriftConfig(), MMSI, 150, 70)
    for ts, lat, lon, sog, nav in rows:
        machine.feed((ts, lat, lon, sog, None, None, nav, ""))
    lat, lon, kind = machine.current_stay()
    assert kind == "berth" and (lat, lon) == path[0][1:3]
    for p in sail(2 * 3600, 2 * 3600 + 90, north0=400.0):  # two pings outside the area
        machine.feed((p["ts"], p["latitude"], p["longitude"], p["sog_knots"], None, None, 5, ""))
    assert machine.current_stay() is None
