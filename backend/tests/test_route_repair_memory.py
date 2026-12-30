"""Route repair gives its memory back when idle, never under a repair, and answers the same."""

import threading
from datetime import datetime, timedelta

import pytest

from app.config import Settings
from app.engines import coastline, passages, sea_gap
from app.engines.voyages import leg_emissions
from app.main import periodic_jobs
from app.schemas import VesselEmissionsMRV, VesselStatic

START = datetime(2026, 12, 19, 1, 11, 48)
LARGE = VesselStatic(mmsi=477764400, length_m=300, beam_m=48, draught_m=14)
MRV = VesselEmissionsMRV(imo=9579054, reporting_year=2024, ttw_kg_co2_per_nm=100)
# Skagen: a ship too large for the Kiel Canal goes round; Singapore to Colombo; Ibiza to Valencia.
LEGS = [
    ((54.041613, 8.014983), (58.355787, 20.704868), 73),
    ((1.26, 103.8), (6.95, 79.85), 100),
    ((38.9, 1.4), (39.45, -0.32), 20),
]


def _legs():
    return [
        leg_emissions(
            [(START, a[0], a[1], 12, 0), (START + timedelta(hours=hours), b[0], b[1], 12, 0)],
            LARGE, MRV,
        )
        for a, b, hours in LEGS
    ]


def _loaded():
    return {
        "land": sea_gap.land.loaded(), "graph": sea_gap.graph.loaded(),
        "passages": passages.areas.loaded(), "coastline": coastline._loaded is not None,
    }


def test_a_repair_after_the_release_gives_the_same_distance_and_path():
    before = _legs()
    assert any(leg.repairs for leg in before)  # the legs really are repaired
    freed = sea_gap.release_idle(1e-9)
    assert {"land", "coastline", "passages", "graph"} <= set(freed)
    assert not any(_loaded().values()) and sea_gap._RASTER[0] is None
    after = _legs()
    assert [(leg.nm, leg.repairs) for leg in after] == [(leg.nm, leg.repairs) for leg in before]
    assert all(_loaded().values())


def test_recent_use_keeps_the_memory_and_a_zero_setting_never_releases():
    _legs()
    assert sea_gap.release_idle(60) == []
    assert sea_gap.release_idle(0) == []
    assert all(_loaded().values())


def test_the_raster_copy_goes_alone_when_only_it_has_been_idle():
    _legs()
    sea_gap._raster(sea_gap.land())  # a scan beside a passage area reads it
    assert sea_gap._RASTER[1] is not None
    sea_gap._raster_use[0] -= 3600
    assert sea_gap.release_idle(5) == ["raster"]
    assert sea_gap._RASTER[0] is None and all(_loaded().values())


def test_nothing_is_released_under_a_running_repair(monkeypatch):
    inside, go = threading.Event(), threading.Event()
    real = sea_gap.crosses

    def slow(a, b, km):
        inside.set()
        assert go.wait(60)
        return real(a, b, km)

    monkeypatch.setattr(sea_gap, "crosses", slow)
    sea_gap.land()
    runner = threading.Thread(target=_legs)
    runner.start()
    try:
        assert inside.wait(60)
        sea_gap._last_use[0] -= 3600
        assert sea_gap.release_idle(1e-9) == []
        assert sea_gap.land.loaded()
    finally:
        go.set()
        runner.join()


def test_the_caches_are_bounded_and_an_evicted_verdict_is_the_same():
    assert sea_gap.edge_verdict.cache_info().maxsize == sea_gap.EDGE_CACHE
    assert sea_gap.detour.cache_info().maxsize == sea_gap.DETOUR_CACHE
    u, v = (10.0, 54.0), (10.2, 54.1)  # inside the Baltic: an edge over land and sea
    first = sea_gap.edge_verdict(u, v)
    sea_gap.edge_verdict.cache_clear()
    assert sea_gap.edge_verdict(u, v) == first


@pytest.mark.parametrize("minutes, listed", [(10, True), (0, False)])
def test_the_idle_release_is_a_periodic_job_unless_switched_off(minutes, listed):
    settings = Settings(_env_file=None, route_repair_idle_release_min=minutes)
    names = [job.__name__ for job, _ in _jobs(settings)]
    assert ("release_route_repair_memory" in names) is listed


def _jobs(settings):
    class Lake:
        def flush(self): ...
        def snapshot(self): ...
        def compact_niced(self): ...

    return periodic_jobs(None, settings, Lake(), threading.Event())
