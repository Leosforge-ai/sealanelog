"""Analysis aggregates: stays and their ports, cleared calls, CO2 in port, windows, small cells,
heat map; and the move of stored legs to emission method version 2."""

from datetime import datetime, timedelta

import duckdb
import pytest

from app.db import analytics
from app.db.connection import migrate
from app.db.drift_pipeline import ensure_schema as ensure_drift_schema
from app.db.emission_method import apply_emission_method
from app.db.gold import ensure_gold_schema
from app.engines.emissions import METHOD_VERSION, estimate_ttw, estimate_ttw_v1
from app.engines.voyages import leg_emissions
from app.schemas import VesselStatic

T0 = datetime(2026, 12, 15)
NOW = T0 + timedelta(days=3)
SHIPS = [230000101 + i for i in range(7)]  # 0-2 on cleared feeds, 3-6 on Open Waters personal
TUG = 230000201
BLOCKED = 230000199
CLEARED_SHIPS = 3
LENGTH = 250  # container 2,000-7,999 TEU class, Table 17 bin 3,000-4,999 TEU
PORTS = {
    "UN:NLAAA": ("Alpha", "NL", 52.0, 4.0),
    "UN:NLTRM": ("Alpha terminal", "NL", 52.02, 4.0),
    "UN:BEBBB": ("Beta", "BE", 51.0, 3.0),
    "UN:HKHKG": ("Hong Kong", "HK", 22.3, 114.2),
}
CF, AUX, BOIL = 3.151, 0.195, 0.340
CF_MGO, AUX_MGO, BOIL_MGO = 3.206, 0.185, 0.320


def call_id(mmsi, port, arrival):
    return f"{mmsi}:{port}:{arrival.isoformat()}"


def add_call(db, mmsi, port, arrival, departure, source="LOCAL_GEOFENCE", parent=None):
    cid = call_id(mmsi, port, arrival)
    db.execute(
        "INSERT INTO port_calls (call_id, mmsi, port_id, arrival_ts, departure_ts, dwell_hours,"
        " detection_source) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [cid, mmsi, port, arrival, departure,
         (departure - arrival).total_seconds() / 3600 if departure else None, source],
    )  # fmt: skip
    db.execute("INSERT INTO port_call_parents VALUES (?, ?, ?, ?)",
               [cid, port, parent or port, "hand" if parent else None])  # fmt: skip
    return cid


def add_leg(db, mmsi, origin, dest, departure, arrival, t_co2, safe, nm=80.0, phases=None):
    voyage_id = f"{origin}>{dest}"
    db.execute(
        "INSERT INTO voyages (voyage_id, mmsi, origin_port_id, dest_port_id, departure_ts,"
        " arrival_ts, actual_sailed_km, actual_sailed_nm, ais_coverage_pct,"
        " estimated_voyage_ttw_t_co2, ttw_kg_co2_per_nm, intensity_source, commercial_safe)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1.0, ?, ?, 'AIS_PHYSICS', ?)",
        [voyage_id, mmsi, origin.split(":")[1] + ":" + origin.split(":")[2],
         dest.split(":")[1] + ":" + dest.split(":")[2], departure, arrival, nm * 1.852, nm,
         t_co2, t_co2 * 1000 / nm, safe],
    )  # fmt: skip
    if phases:
        db.execute(
            "INSERT INTO voyage_emissions VALUES (?, 2, 'assembled', ?, 0, ?, 0, ?, 0, NULL, ?)",
            [voyage_id, phases[0], phases[1], 2.0, NOW],
        )
    return voyage_id


def silver(db, mmsi, ts, lat, lon, sog, source, kind="underway", stay=None, nav=0):
    db.execute(
        "INSERT INTO silver_ais_positions (mmsi, ts, latitude, longitude, sog_knots, nav_status,"
        " source, record_kind, stay_entered_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [mmsi, ts, lat, lon, sog, nav, source, kind, stay],
    )


def stay(db, mmsi, entered, departed, lat, lon, kind, source):
    db.execute(
        "INSERT INTO gold_stationary_stays (mmsi, entered_at, departed_at, duration_s,"
        " centroid_lat, centroid_lon, max_swing_m, ping_count, stay_type, is_open)"
        " VALUES (?, ?, ?, ?, ?, ?, 10, 10, ?, FALSE)",
        [mmsi, entered, departed, (departed - entered).total_seconds(), lat, lon, kind],
    )
    silver(db, mmsi, entered, lat, lon, 0, source, "arrival", entered,
           5 if kind == "berth" else 1)  # fmt: skip


@pytest.fixture
def db():
    connection = duckdb.connect(":memory:")
    scenario(connection)
    yield connection
    connection.close()


def scenario(connection: duckdb.DuckDBPyConnection) -> None:
    """Seven container ships from Alpha (NL) to Beta (BE), three on cleared feeds; a tug; a
    Hong Kong list call; a blocked ship; ship 0 also visits Alpha's terminal."""
    migrate(connection)
    ensure_drift_schema(connection)
    ensure_gold_schema(connection)
    analytics.ensure_schema(connection)
    for port_id, (name, country, lat, lon) in PORTS.items():
        connection.execute(
            "INSERT INTO ports (port_id, unlocode, name, country_code, latitude, longitude,"
            " harbor_size, geofence_radius_m, source) VALUES (?, ?, ?, ?, ?, ?, 'L', 3000, 'X')",
            [port_id, port_id[3:], name, country, lat, lon],
        )
    for mmsi in [*SHIPS, BLOCKED]:
        connection.execute(
            "INSERT INTO vessels (mmsi, imo, flag_iso2, vessel_category, glec_vessel_class,"
            " length_m) VALUES (?, ?, 'MT', 'Cargo', 'container_2000_8000_teu', ?)",
            [mmsi, mmsi - 221000000, LENGTH],
        )
    connection.execute(
        "INSERT INTO vessels (mmsi, flag_iso2, vessel_category, glec_vessel_class, length_m)"
        " VALUES (?, 'NL', 'Tug', 'other', 30)", [TUG],
    )
    for index, mmsi in enumerate([*SHIPS, BLOCKED]):
        source = "digitraffic" if index < CLEARED_SHIPS else "openwaters_personal"
        a = add_call(connection, mmsi, "UN:NLAAA", T0, T0 + timedelta(hours=10))
        b = add_call(connection, mmsi, "UN:BEBBB", T0 + timedelta(hours=24),
                     T0 + timedelta(hours=30))  # fmt: skip
        add_leg(connection, mmsi, a, b, T0 + timedelta(hours=10), T0 + timedelta(hours=24),
                10.0, index < CLEARED_SHIPS, phases=(8000.0, 2000.0))  # fmt: skip
        stay(connection, mmsi, T0 + timedelta(hours=1), T0 + timedelta(hours=9), 52.0, 4.0,
             "berth", source)  # fmt: skip
        # At anchor 11 km off Beta, ending 2 h before the call: waiting.
        stay(connection, mmsi, T0 + timedelta(hours=20), T0 + timedelta(hours=22), 51.1, 3.0,
             "anchorage", source)  # fmt: skip
        stay(connection, mmsi, T0 + timedelta(hours=24), T0 + timedelta(hours=30), 51.0, 3.0,
             "berth", source)  # fmt: skip
        for minutes in (-30, -20, -10):
            silver(connection, mmsi, T0 + timedelta(minutes=minutes), 52.05, 4.0, 10, source)
        for step in range(61):  # 10 h at 10 kn, every 10 minutes
            silver(connection, mmsi, T0 + timedelta(hours=10, minutes=10 * step),
                   52.0 - 0.015 * step, 4.0, 10, source)  # fmt: skip
        for minutes in (30, 40, 50):
            silver(connection, mmsi, T0 + timedelta(hours=23, minutes=minutes), 51.02, 3.0, 10,
                   source)  # fmt: skip
        silver(connection, mmsi, T0 + timedelta(hours=30), 51.0, 3.0, 10, source)
    # Ship 0 also moves to the terminal of Alpha: a shift inside one port, never a lane.
    ship = SHIPS[0]
    t = add_call(connection, ship, "UN:NLTRM", T0 + timedelta(hours=40),
                 T0 + timedelta(hours=44), parent="UN:NLAAA")  # fmt: skip
    b = call_id(ship, "UN:BEBBB", T0 + timedelta(hours=24))
    add_leg(connection, ship, b, t, T0 + timedelta(hours=30), T0 + timedelta(hours=40), 5.0, True)
    add_leg(connection, ship, t, call_id(ship, "UN:NLAAA", T0 + timedelta(hours=50)),
            T0 + timedelta(hours=44), T0 + timedelta(hours=50), 0.1, True, nm=1.0)
    add_call(connection, ship, "UN:NLAAA", T0 + timedelta(hours=50), T0 + timedelta(hours=52))
    # The tug calls at Alpha; a Hong Kong list call has no stays.
    add_call(connection, TUG, "UN:NLAAA", T0 + timedelta(hours=2), T0 + timedelta(hours=5))
    add_call(connection, SHIPS[1], "UN:HKHKG", T0 + timedelta(hours=60),
             T0 + timedelta(hours=72), source="HK_MARDEP")  # fmt: skip
    connection.execute("INSERT INTO mmsi_blocklist (mmsi, reason) VALUES (?, 'test')", [BLOCKED])


def run(db):
    return analytics.run_analysis(lambda operation: operation(db), NOW)


def one(db, sql, params=None):
    return db.execute(sql, params).fetchone()


def test_stays_get_the_port_of_their_call_and_waiting_is_linked(db):
    analytics.attribute_stays(db, NOW)
    ship = SHIPS[0]
    ports = dict(db.execute(
        "SELECT entered_at, port_id FROM gold_stationary_stays WHERE mmsi = ?", [ship]
    ).fetchall())  # fmt: skip
    assert ports[T0 + timedelta(hours=1)] == "UN:NLAAA"
    assert ports[T0 + timedelta(hours=24)] == "UN:BEBBB"
    assert ports[T0 + timedelta(hours=20)] is None  # at anchor outside the port area
    waiting = db.execute(
        "SELECT call_id, hours FROM stay_ports WHERE mmsi = ? AND relation = 'waiting'", [ship]
    ).fetchall()
    assert waiting == [(call_id(ship, "UN:BEBBB", T0 + timedelta(hours=24)), 2.0)]


def test_anchorage_too_far_or_too_early_is_not_waiting(db):
    ship = SHIPS[0]
    db.execute("DELETE FROM gold_stationary_stays WHERE stay_type = 'anchorage'")
    stay(db, ship, T0 + timedelta(hours=20), T0 + timedelta(hours=22), 51.5, 3.0, "anchorage",
         "digitraffic")  # 55 km away  # fmt: skip
    stay(db, ship, T0 + timedelta(hours=12), T0 + timedelta(hours=14), 51.1, 3.0, "anchorage",
         "digitraffic")  # 10 h before arrival  # fmt: skip
    analytics.attribute_stays(db, NOW)
    assert one(db, "SELECT count(*) FROM stay_ports WHERE relation = 'waiting'")[0] == 0


def test_calls_are_cleared_by_source_or_by_their_positions(db):
    analytics.decide_call_sources(db, NOW)
    decided = dict(db.execute("SELECT call_id, cleared FROM call_sources").fetchall())
    assert decided[call_id(SHIPS[0], "UN:NLAAA", T0)] is True
    assert decided[call_id(SHIPS[5], "UN:NLAAA", T0)] is False
    assert decided[call_id(SHIPS[1], "UN:HKHKG", T0 + timedelta(hours=60))] is True
    rules = dict(db.execute("SELECT call_id, rule FROM call_sources").fetchall())
    assert rules[call_id(SHIPS[1], "UN:HKHKG", T0 + timedelta(hours=60))] == "source"
    assert rules[call_id(TUG, "UN:NLAAA", T0 + timedelta(hours=2))] == "no_positions"
    # Decided once: a second run adds nothing.
    assert analytics.decide_call_sources(db, NOW) == 0


def test_co2_in_port_from_stays_with_gas_oil_at_eu_berths(db):
    analytics.attribute_stays(db, NOW)
    analytics.compute_call_emissions(db, NOW)
    rows = {row[0]: row[1:] for row in db.execute(
        "SELECT call_id, basis, berth_fuel, berth_h, anchored_h, other_h, waiting_h,"
        " berth_kg_low, berth_kg_central, berth_kg_high, other_kg_central FROM call_emissions"
    ).fetchall()}  # fmt: skip
    ship = SHIPS[0]
    basis, fuel, berth_h, anchored_h, other_h, waiting_h, low, central, high, other = rows[
        call_id(ship, "UN:NLAAA", T0)
    ]
    assert (basis, fuel, berth_h, anchored_h, other_h, waiting_h) == ("stays", "MGO", 8, 0, 2, 0)
    aux, boiler = 8 * 1100 * AUX_MGO * CF_MGO, 8 * 480 * BOIL_MGO * CF_MGO
    assert central == pytest.approx(aux + boiler)
    assert low == pytest.approx((aux * 0.5 + boiler * 0.5) * 0.9 * 0.95)
    assert high == pytest.approx((aux * 1.5 + boiler * 1.5) * 1.1 * 1.05)
    # The rest of the call counts at anchored loads on VLSFO.
    assert other == pytest.approx(2 * (1350 * AUX + 480 * BOIL) * CF)
    assert rows[call_id(ship, "UN:BEBBB", T0 + timedelta(hours=24))][5] == 2  # waiting hours
    # Same ship modelled at berth: matches the engine's berth rate.
    vessel = VesselStatic(mmsi=ship, glec_vessel_class="container_2000_8000_teu", length_m=LENGTH)
    assert central == pytest.approx(8 * estimate_ttw(vessel, 0, "BERTHED", fuel="MGO").kg_per_hour)
    # A tug is not modelled; a Hong Kong list call counts its whole time at berth loads.
    assert rows[call_id(TUG, "UN:NLAAA", T0 + timedelta(hours=2))][0] == "not_modelled"
    assert rows[call_id(TUG, "UN:NLAAA", T0 + timedelta(hours=2))][7] is None
    hk = rows[call_id(SHIPS[1], "UN:HKHKG", T0 + timedelta(hours=60))]
    assert hk[:3] == ("dwell_only", "VLSFO", 12)
    assert hk[7] == pytest.approx(12 * (1100 * AUX + 480 * BOIL) * CF)
    assert hk[6] == pytest.approx(12 * (1100 * AUX * 0.5 + 480 * BOIL * 0.5) * CF * 0.7 * 0.95)


def test_blocked_ship_is_left_out_everywhere(db):
    run(db)
    assert one(db, "SELECT count(*) FROM call_emissions WHERE call_id LIKE ?",
               [f"{BLOCKED}:%"])[0] == 0  # fmt: skip
    ships = one(db, "SELECT ships FROM agg_an_summary WHERE window_id = '7d' AND variant = 'all'")
    assert ships == (len(SHIPS) + 1,)  # seven ships and the tug


def test_summary_counts_and_phases(db):
    run(db)
    row = db.execute(
        "SELECT calls, legs, all_legs, ports, sea_t, leg_anchored_t, berth_t, berth_t_low,"
        " berth_t_high, cleared_share FROM agg_an_summary"
        " WHERE window_id = '7d' AND variant = 'all'"
    ).fetchone()
    calls, legs, all_legs, ports, sea_t, anchored_t, berth_t, low, high, cleared = row
    assert calls == len(SHIPS) * 2 + 2 + 1 + 1  # A and B, terminal and Alpha again, tug, HK
    assert legs == len(SHIPS) + 1  # Beta to Alpha's terminal; terminal to Alpha is a shift
    assert all_legs == len(SHIPS) + 2
    assert ports == 3
    # Phases: sea 8 t and anchored 2 t per leg with a split; legs without one count at sea.
    assert sea_t == pytest.approx(len(SHIPS) * 8 + 5 + 0.1)
    assert anchored_t == pytest.approx(len(SHIPS) * 2)
    assert low < berth_t < high
    # Three cleared ships: the cleared summary is withheld, not merely hidden by the API.
    assert one(db, "SELECT count(*) FROM agg_an_summary WHERE variant = 'cleared'") == (0,)
    cleared_row = one(
        db, "SELECT (SELECT count(*) FROM an_calls WHERE cleared),"
            " (SELECT count(*) FROM an_legs WHERE cleared AND kind = 'voyage')",
    )  # fmt: skip
    # Ship 0's terminal and second Alpha calls have no positions around them: not cleared.
    assert cleared_row == (CLEARED_SHIPS * 2 + 1, CLEARED_SHIPS + 1)
    assert 0 < cleared < 1


def test_lanes_need_five_ships_and_skip_shifts(db):
    run(db)
    lanes = db.execute(
        "SELECT variant, lane_a, lane_b, legs, ships, h_p50 FROM agg_an_lanes"
        " WHERE window_id = '7d' ORDER BY variant"
    ).fetchall()
    assert lanes == [("all", "UN:BEBBB", "UN:NLAAA", len(SHIPS) + 1, len(SHIPS), 14.0)]
    hidden = one(db, "SELECT cells FROM agg_an_suppressed WHERE table_name = 'agg_an_lanes'")[0]
    assert hidden >= 1  # the cleared variant's lane has three ships


def test_ports_with_waiting_and_small_cells_folded(db):
    run(db)
    port = db.execute(
        "SELECT calls, ships, berth_h_median, waiting_h_median, waiting_share, waiting_t"
        " FROM agg_an_ports WHERE window_id = '7d' AND variant = 'all'"
        " AND main_port_id = 'UN:BEBBB'"
    ).fetchone()
    assert port[:4] == (len(SHIPS), len(SHIPS), 6.0, 2.0)
    assert port[4] == 1.0
    assert port[5] == pytest.approx(len(SHIPS) * 2.0)  # anchored CO2 of the arriving legs
    assert one(db, "SELECT count(*) FROM agg_an_ports WHERE main_port_id = 'UN:HKHKG'")[0] == 0
    classes = db.execute(
        "SELECT vessel_class, ships FROM agg_an_port_classes WHERE window_id = '7d'"
        " AND variant = 'all' AND main_port_id = 'UN:NLAAA'"
    ).fetchall()
    assert classes == [("container_2000_8000_teu", len(SHIPS))]  # the tug alone is hidden
    terminals = db.execute("SELECT count(*) FROM agg_an_terminals").fetchone()[0]
    assert terminals == 0  # one ship at the terminal


def test_fleet_and_emissions_by_class(db):
    run(db)
    fleet = dict(db.execute(
        "SELECT dimension || ':' || key, ships FROM agg_an_fleet"
        " WHERE window_id = '7d' AND variant = 'all'"
    ).fetchall())  # fmt: skip
    assert fleet == {"class:container_2000_8000_teu": 7, "length_band:200-300 m": 7, "flag:MT": 7}
    sea, anchored, berth = db.execute(
        "SELECT sea_t, anchored_t, berth_t FROM agg_an_emissions_class"
        " WHERE window_id = '7d' AND variant = 'all'"
    ).fetchone()
    assert sea == pytest.approx(len(SHIPS) * 8 + 5.1)
    assert anchored == pytest.approx(len(SHIPS) * 2)
    assert berth == pytest.approx(
        one(db, "SELECT sum(berth_kg_central) / 1000 FROM call_emissions")[0]
    )


def test_daily_series_and_windows(db):
    run(db)
    ids = [row[0] for row in db.execute("SELECT window_id FROM analysis_windows").fetchall()]
    assert ids == ["7d", "30d", "all", "2026-12"]
    daily = db.execute(
        "SELECT day, calls, ships FROM agg_an_daily WHERE variant = 'all'"
        " AND vessel_class IS NULL ORDER BY day"
    ).fetchall()
    assert daily[0] == (T0.date(), len(SHIPS) + 1, len(SHIPS) + 1)  # arrivals at Alpha, tug
    assert all(ships >= analytics.MIN_SHIPS for _, _, ships in daily)


def test_heat_map_ship_hours_co2_and_small_cells(db):
    run(db)
    hours, co2 = db.execute(
        "SELECT sum(ship_hours), sum(co2_kg) FROM agg_an_heat_day"
        " WHERE day = ? AND variant = 'all'", [T0.date()],
    ).fetchone()
    moving = 10 + 3 / 6  # arrival ends motion even when a moving fix shares its timestamp
    assert hours == pytest.approx(len(SHIPS) * (moving + 8 + 2))
    main = 32_000 * LENGTH / 240 * 190 / 1000 * CF * (10 / 22) ** 3
    at_sea = main + 1400 * AUX * CF
    berth = (1100 * AUX + 480 * BOIL) * CF
    anchor = (1350 * AUX + 480 * BOIL) * CF
    assert co2 == pytest.approx(len(SHIPS) * (moving * at_sea + 8 * berth + 2 * anchor))
    cleared = one(db, "SELECT sum(ship_hours) FROM agg_an_heat_day WHERE variant = 'cleared'")[0]
    assert cleared == pytest.approx(CLEARED_SHIPS * (moving + 10))
    # Seven ships share every cell: kept; the cleared variant has three: all hidden.
    kept = db.execute(
        "SELECT variant, count(*), min(ships) FROM agg_an_heat WHERE window_id = '7d'"
        " AND cell_deg = 0.2 GROUP BY variant"
    ).fetchall()
    assert kept == [("all", kept[0][1], len(SHIPS))]
    windows = dict(db.execute(
        "SELECT variant, suppressed FROM agg_an_heat_windows WHERE window_id = '7d'"
        " AND cell_deg = 0.2"
    ).fetchall())  # fmt: skip
    assert windows["cleared"] > 0
    speeds = db.execute("SELECT sog_bin, hours, ships FROM agg_an_speed_day").fetchall()
    assert speeds == [(10, pytest.approx(CLEARED_SHIPS * moving), CLEARED_SHIPS)]
    # Built once per closed day.
    assert analytics.build_heat_days(db, NOW) == 0


def test_coarse_heat_cell_minus_its_fine_cells_never_isolates_a_ship(db):
    # The tug crosses the 1 degree cell of the container track alone, in 0.2 degree cells of
    # its own: those are hidden, so the 1 degree cell would give the tug's hours by subtraction.
    for minutes in (0, 10, 20):
        silver(db, TUG, T0 + timedelta(hours=12, minutes=minutes), 51.5, 4.9, 8, "digitraffic")
    run(db)
    coarse = {row[0] for row in db.execute(
        "SELECT lat_i FROM agg_an_heat WHERE window_id = '7d' AND variant = 'all'"
        " AND cell_deg = 1.0 AND lon_i = 4"
    ).fetchall()}  # fmt: skip
    assert coarse == {52}  # 52 holds one fine cell of seven ships; 51 also holds the tug's
    fine = one(db, "SELECT count(*) FROM agg_an_heat WHERE window_id = '7d' AND variant = 'all'"
                   " AND cell_deg = 0.2 AND lat_i BETWEEN 255 AND 259 AND lon_i BETWEEN 20 AND 24")
    assert fine[0] > 0  # the container cells inside it stay published
    cells, hidden = one(db, "SELECT cells, suppressed FROM agg_an_heat_windows"
                            " WHERE window_id = '7d' AND variant = 'all' AND cell_deg = 1.0")
    published = one(db, "SELECT count(*) FROM agg_an_heat WHERE window_id = '7d'"
                        " AND variant = 'all' AND cell_deg = 1.0")[0]
    assert (cells, hidden) == (published, 1)  # the withheld coarse cell is counted


def test_class_rows_never_leave_a_remainder_of_one_to_four_ships():
    db = duckdb.connect(":memory:")
    db.execute("CREATE TABLE t (window_id VARCHAR, port VARCHAR, ships INTEGER, t_co2 DOUBLE)")
    db.executemany("INSERT INTO t VALUES (?, ?, ?, ?)", [
        # 15 ships at port P: classes a 5, b 7 and c 3 (c already below five and dropped).
        ("30d", "P", 15, 150.0), ("30d:a", "P", 5, 50.0), ("30d:b", "P", 7, 70.0),
        # Port Q: classes add up exactly, nothing to withhold.
        ("30d", "Q", 10, 100.0), ("30d:a", "Q", 5, 50.0), ("30d:b", "Q", 5, 50.0),
        # Port R: the remainder is six ships already.
        ("30d", "R", 11, 110.0), ("30d:a", "R", 5, 50.0),
    ])  # fmt: skip
    assert analytics._protect_remainders(db, "t") == 1
    kept = db.execute("SELECT window_id, port FROM t ORDER BY port, window_id").fetchall()
    # P minus b alone leaves eight ships; a (the smallest) went, as 15 - 5 - 7 = 3.
    assert kept == [("30d", "P"), ("30d:b", "P"), ("30d", "Q"), ("30d:a", "Q"), ("30d:b", "Q"),
                    ("30d", "R"), ("30d:a", "R")]  # fmt: skip


def test_rerun_is_stable(db):
    first = run(db)
    second = run(db)
    assert first["aggregates"] == second["aggregates"]
    assert one(db, "SELECT count(*) FROM analysis_runs")[0] == 1


# --- emission method version 2 ----------------------------------------------------------------


def test_stored_legs_move_to_version_2_by_the_ratio_on_the_same_positions(db):
    db.execute("DELETE FROM voyage_emissions")
    leg = db.execute(
        "SELECT voyage_id, departure_ts, arrival_ts FROM voyages WHERE mmsi = ?"
        " ORDER BY departure_ts LIMIT 1", [SHIPS[0]],
    ).fetchone()
    db.execute(
        "INSERT INTO fact_voyage (voyage_key, vessel_key, vessel_match, origin_port_key,"
        " dest_port_key, departure_ts, arrival_ts, actual_sailed_nm,"
        " estimated_voyage_ttw_t_co2, published_at)"
        " VALUES (substr(sha256(?), 1, 16), 'v', 'exact', 'o', 'd', ?, ?, 80, 10, ?)",
        [leg[0], leg[1], leg[2], NOW],
    )
    db.execute("INSERT INTO lake_watermarks VALUES ('voyages', ?, 'x', 1, ?)", [NOW, NOW])
    summary = apply_emission_method(lambda operation: operation(db), NOW)
    fixes = [tuple(row) for row in db.execute(
        "SELECT ts, latitude, longitude, sog_knots, nav_status FROM silver_ais_positions"
        " WHERE mmsi = ? AND ts BETWEEN ? AND ? ORDER BY ts, record_kind",
        [SHIPS[0], leg[1], leg[2]],
    ).fetchall()]  # fmt: skip
    fixes = [fix for i, fix in enumerate(fixes) if i == 0 or fixes[i - 1][0] != fix[0]]
    vessel = VesselStatic(mmsi=SHIPS[0], glec_vessel_class="container_2000_8000_teu",
                          length_m=LENGTH, vessel_category="Cargo", imo=SHIPS[0] - 221000000)
    old = leg_emissions(fixes, vessel, None, 1, count_stationary=True).co2_kg
    new = leg_emissions(fixes, vessel, None, 2).co2_kg
    stored = one(db, "SELECT estimated_voyage_ttw_t_co2, ttw_kg_co2_per_nm FROM voyages"
                     " WHERE voyage_id = ?", [leg[0]])  # fmt: skip
    assert stored[0] == pytest.approx(10 * new / old)
    assert stored[1] == pytest.approx(stored[0] * 1000 / 80)
    assert one(db, "SELECT estimated_voyage_ttw_t_co2 FROM fact_voyage")[0] == pytest.approx(
        stored[0]
    )
    row = one(db, "SELECT basis, previous_t_co2, method_version, sea_kg + manoeuvring_kg"
                  " + anchored_kg + berthed_kg FROM voyage_emissions WHERE voyage_id = ?",
              [leg[0]])  # fmt: skip
    stamp = one(db, "SELECT count(*), bool_or(repaired) FROM voyage_repairs WHERE voyage_id = ?",
                [leg[0]])  # fmt: skip
    if stamp[0]:
        # The method run then stamped a gap it could not repair: the value is unchanged and
        # the leg moves to the current version, keeping the method 2 value as the one before.
        assert not stamp[1] and row[0] == "positions" and row[2] == METHOD_VERSION
        assert row[1] == pytest.approx(stored[0])
    else:
        assert row[:3] == ("positions", 10.0, 2)
    assert row[3] == pytest.approx(stored[0] * 1000)  # phases add up to the stored total
    assert one(db, "SELECT count(*) FROM lake_watermarks WHERE dataset = 'voyages'")[0] == 0
    assert summary["positions"] >= 1
    # The blocked ship's leg has positions too; legs without any take the class ratio.
    without = one(db, "SELECT count(*) FROM voyage_emissions WHERE basis = 'class_ratio'")[0]
    assert without == summary["class_ratio"] > 0
    # Once per version.
    assert apply_emission_method(lambda operation: operation(db), NOW) is None


def test_new_legs_assembled_under_version_2_are_not_rescaled(db):
    # The fixture's split rows carry version 2: nothing to do for those legs.
    before = dict(db.execute(
        "SELECT voyage_id, estimated_voyage_ttw_t_co2 FROM voyages"
        " WHERE voyage_id IN (SELECT voyage_id FROM voyage_emissions)"
    ).fetchall())  # fmt: skip
    # The two unversioned shifts have no track and no migrated reference legs.
    with pytest.raises(ValueError, match="No reference legs"):
        apply_emission_method(lambda operation: operation(db), NOW)
    assert one(db, "SELECT finished_at FROM emission_method_runs")[0] is None
    after = dict(db.execute(
        "SELECT voyage_id, estimated_voyage_ttw_t_co2 FROM voyages"
        " WHERE voyage_id IN (SELECT voyage_id FROM voyage_emissions WHERE basis = 'assembled')"
    ).fetchall())  # fmt: skip
    assert after == {key: value for key, value in before.items() if key in after}
    assert len(after) == len(before)


def test_version_1_and_2_differ_only_by_method_on_a_berthed_hour():
    vessel = VesselStatic(mmsi=SHIPS[0], glec_vessel_class="container_2000_8000_teu",
                          length_m=LENGTH)  # fmt: skip
    v1 = estimate_ttw_v1(vessel, 0, "BERTHED").kg_per_hour
    v2 = estimate_ttw(vessel, 0, "BERTHED").kg_per_hour
    assert v1 == pytest.approx((1100 + 480) * 190 / 1000 * 3.114)
    assert v2 == pytest.approx((1100 * AUX + 480 * BOIL) * CF)


def test_berth_validation_matches_imo_and_hides_small_classes(db):
    run(db)
    db.execute("""INSERT INTO vessel_emissions_mrv (imo, reporting_year, mrv_ship_type,
                  total_co2_tonnes) SELECT imo, 2025, 'Container', 100 FROM vessels
                  WHERE imo IS NOT NULL""")
    db.execute("INSERT INTO mrv_berth SELECT imo, 2025, 12 FROM vessel_emissions_mrv")
    assert analytics.berth_validation(db, 2025) == []  # three cleared ships
    db.execute("UPDATE an_calls SET cleared = TRUE")
    db.execute("UPDATE an_legs SET cleared = TRUE")
    [(kind, ships, reported, observed)] = analytics.berth_validation(db, 2025)
    assert (kind, ships, reported) == ("Container", 7, 12)
    assert 0 < observed < 100
    assert analytics.berth_validation(db, 2024) == []


def test_partial_first_month_grows_and_unmatched_fixes_do_not_count(db):
    run(db)
    query = """SELECT end_ts, cells FROM agg_an_heat_windows
               WHERE window_id='2026-12' AND variant='all' AND cell_deg=1"""
    end, before = one(db, query)
    assert end == T0 + timedelta(days=1)
    for i, ship in enumerate(SHIPS):
        silver(db, ship, end + timedelta(hours=12), 40, 10, 10, "digitraffic")
        silver(db, ship, end + timedelta(hours=13), 41, 10, 10, "digitraffic",
               "underway" if i < 4 else "arrival")
    silver(db, SHIPS[0], end + timedelta(days=1), 40, 10, 10, "digitraffic")
    analytics.run_analysis(lambda fn: fn(db), NOW + timedelta(days=1))
    assert one(db, query) == (end + timedelta(days=1), before + 1)


def test_reassembled_stored_leg_keeps_its_old_version(db, monkeypatch):
    from app.db import writer
    from app.engines.voyages import LegEmissions
    from app.schemas import PortCall, Voyage

    rows = db.execute("SELECT * FROM voyages WHERE voyage_id NOT IN"
                      " (SELECT voyage_id FROM voyage_emissions) ORDER BY voyage_id LIMIT 1")
    columns = [column[0] for column in rows.description]
    stored = Voyage.model_validate(dict(zip(columns, rows.fetchone(), strict=True)))
    fresh = stored.model_copy(update={"voyage_id": stored.voyage_id + "x"})
    queue = [stored, fresh]
    monkeypatch.setattr(writer, "assemble_leg", lambda *_: (
        queue.pop(0), LegEmissions(co2_kg=1.0, phase_kg={"UNDERWAY": 1.0})))
    rows = db.execute("SELECT * FROM port_calls LIMIT 1")
    columns = [column[0] for column in rows.description]
    arrival = PortCall.model_validate(dict(zip(columns, rows.fetchone(), strict=True)))
    batch = {key: [] for key in ("positions", "latest", "vessels", "calls", "anomalies")}
    writer._write(db, {**batch, "arrivals": [arrival.model_dump()] * 2}, None)
    versions = dict(db.execute(
        "SELECT voyage_id, method_version FROM voyage_emissions WHERE voyage_id IN (?, ?)",
        [stored.voyage_id, fresh.voyage_id],
    ).fetchall())  # fmt: skip
    # The stored leg was not replaced, so it stays pending for the method change.
    assert versions == {fresh.voyage_id: METHOD_VERSION}


def test_completed_days_are_identical_across_six_hour_builds(db):
    cutoff = datetime(2027, 1, 1)
    ship = SHIPS[0]
    call = add_call(db, ship, "UN:NLAAA", cutoff - timedelta(hours=2),
                    cutoff + timedelta(hours=5), source="DIGITRAFFIC")
    add_call(db, ship, "UN:BEBBB", cutoff, cutoff + timedelta(hours=1))
    first = cutoff + timedelta(hours=1)
    analytics.run_analysis(lambda fn: fn(db), first)
    assert one(db, "SELECT dwell_h FROM call_emissions WHERE call_id = ?", [call]) == (2,)
    assert one(db, "SELECT count(*) FROM an_calls WHERE arrival_ts >= ?", [cutoff]) == (0,)
    spans = {w: (s, e) for w, _, s, e in analytics.windows(db, first)}
    assert spans == {
        "7d": (cutoff - timedelta(days=7), cutoff),
        "30d": (cutoff - timedelta(days=30), cutoff),
        "all": (datetime(2026, 12, 1), cutoff),
        "2026-12": (datetime(2026, 12, 1), cutoff),
    }
    query = "SELECT calls FROM agg_an_summary WHERE window_id='all' AND variant='all'"
    before = one(db, query)[0]
    # Even a late arrival in a prior day cannot leak between intraday builds.
    add_call(db, SHIPS[1], "UN:NLAAA", cutoff - timedelta(hours=4), cutoff)
    for hour in (7, 13, 19):
        result = analytics.run_analysis(lambda fn: fn(db), cutoff + timedelta(hours=hour))
        assert result["reused"]
        assert one(db, query) == (before,)
        assert one(db, "SELECT built_at, data_through FROM analysis_runs") == (first, cutoff)
    analytics.run_analysis(lambda fn: fn(db), first + timedelta(days=1))
    assert one(db, query) == (before + 2,)
    assert one(db, "SELECT end_ts FROM analysis_windows WHERE window_id='2027-01'") == (
        cutoff + timedelta(days=1),)


@pytest.mark.parametrize("registered", [False, True])
def test_removal_refreshes_frozen_heat_speed_and_coverage_even_within_one_day(db, registered):
    from app.db.removal import prepare_removal, purge_request
    from app.db.writer import prune_silver

    jan = datetime(2027, 1, 2)
    silver(db, SHIPS[0], jan, 60, 10, 0, "digitraffic")
    analytics.run_analysis(lambda fn: fn(db), jan)
    query = ("SELECT sum(positions), max(ships) FROM agg_an_heat "
             "WHERE window_id='2026-12' AND variant='all' AND cell_deg=0.2")
    before = one(db, query)
    assert before[1] == 7
    speed = "SELECT sum(hours) FROM agg_an_speed_day"
    coverage = "SELECT sum(positions) FROM agg_an_coverage_day WHERE source='digitraffic'"
    hours, fixes = one(db, speed)[0], one(db, coverage)[0]
    if registered:
        prep = prepare_removal(db, {"mmsi": SHIPS[0], "removal": {
            "justification_category": "owner_request"}}, jan)
        purge_request(db, prep, jan)
        assert one(db, "SELECT valid FROM analysis_publication") == (False,)
    else:
        db.execute("INSERT INTO mmsi_blocklist (mmsi, reason) VALUES (?, 'test')", [SHIPS[0]])
    analytics.run_analysis(lambda fn: fn(db), jan + timedelta(hours=6))
    assert one(db, query)[1] == 6 and one(db, query)[0] < before[0]
    assert one(db, speed)[0] < hours
    assert one(db, coverage)[0] < fixes
    # After expiry there is no track from which to rebuild a month. Withdraw it.
    prune_silver(db, retention_days=1, now=jan + timedelta(days=1))
    db.execute("INSERT INTO mmsi_blocklist (mmsi, reason) VALUES (?, 'test')", [SHIPS[1]])
    analytics.run_analysis(lambda fn: fn(db), jan + timedelta(hours=12))
    assert one(db, query) == (None, None)
    assert one(db, "SELECT count(*) FROM agg_an_heat_windows WHERE window_id='2026-12'") == (0,)
    for table in ("agg_an_speed_day", "agg_an_coverage_day", "agg_an_heat_day"):
        assert one(db, f"SELECT count(*) FROM {table}") == (0,)


def test_routine_purge_keeps_serving_and_rebuilds_at_the_next_run(db):
    from app.db.writer import purge_mmsis

    jan = datetime(2027, 1, 2)
    analytics.run_analysis(lambda fn: fn(db), jan)
    heat_days = one(db, "SELECT count(*) FROM agg_an_heat_day")[0]
    calls = "SELECT calls FROM agg_an_summary WHERE window_id = 'all' AND variant = 'all'"
    before = one(db, calls)[0]
    # A ship found not to be collected (no register entry): its rows go, the page stays up.
    assert purge_mmsis(db, [TUG])["port_calls"] == 1
    assert one(db, "SELECT valid FROM analysis_publication") == (True,)
    result = analytics.run_analysis(lambda fn: fn(db), jan + timedelta(hours=6))
    assert "reused" not in result
    assert one(db, calls) == (before - 1,)
    assert one(db, "SELECT count(*) FROM agg_an_heat_day")[0] == heat_days  # history kept
    assert analytics.run_analysis(lambda fn: fn(db), jan + timedelta(hours=12))["reused"]


def test_a_completed_method_run_means_a_new_build(db):
    # A build made while the method run was open must not be reused once it completes.
    first = run(db)
    assert "reused" not in first and run(db).get("reused")
    db.execute("INSERT OR REPLACE INTO emission_method_runs (version, started_at, finished_at,"
               " summary) VALUES (?, ?, ?, ?)",
               [METHOD_VERSION, NOW, NOW, '{"abandoned": ["x>y"]}'])  # fmt: skip
    rebuilt = run(db)
    assert "reused" not in rebuilt and rebuilt["legs_on_previous_method"] == 1


def test_refused_legs_count_as_kept_on_the_previous_method(db):
    db.execute("INSERT OR REPLACE INTO emission_method_runs (version, started_at, finished_at,"
               " summary) VALUES (?, ?, ?, ?)",
               [METHOD_VERSION, NOW, NOW,
                '{"abandoned": ["x>y"], "refused": {"p>q": "implausible"}}'])  # fmt: skip
    assert analytics.method_state(db)["legs_on_previous_method"] == 2
