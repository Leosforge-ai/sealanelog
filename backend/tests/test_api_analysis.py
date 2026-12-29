"""The analysis API: windows, variants, sources and credits, small cells, caching, no ids."""

import asyncio
import functools
import json
from contextlib import asynccontextmanager

import duckdb
import httpx
import pytest

from app.config import Settings
from app.db import analytics
from app.engines.emissions import METHOD_VERSION
from app.main import create_app
from tests.test_analytics import BLOCKED, NOW, SHIPS, TUG, scenario

ENDPOINTS = ("/meta", "/summary", "/lanes", "/ports", "/fleet", "/emissions", "/daily",
             "/coverage", "/heatmap", "/methods")  # fmt: skip


def sync(test):
    """Run an async test body (the suite has no asyncio plugin)."""

    @functools.wraps(test)
    def run(*args, **kwargs):
        return asyncio.run(test(*args, **kwargs))

    return run


@pytest.fixture
def settings(tmp_path):
    path = tmp_path / "test.duckdb"
    db = duckdb.connect(str(path))
    scenario(db)
    analytics.run_analysis(lambda operation: operation(db), NOW)
    db.close()
    return Settings(analysis_all_sources=True,
                    duckdb_path=path, lake_path=tmp_path / "lake", r2_account_id="",
                    enable_digitraffic=False)  # fmt: skip


@asynccontextmanager
async def api(settings):
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield client


async def get(client, path, **params):
    response = await client.get("/api/analysis" + path, params=params)
    assert response.status_code == 200, response.text
    return response.json()


@sync
async def test_every_endpoint_answers_without_vessel_identities(settings):
    async with api(settings) as client:
        for path in ENDPOINTS:
            for variant in ("cleared", "all"):
                params = {} if path in ("/meta", "/methods", "/coverage") else {"variant": variant}
                if path == "/heatmap":
                    params["window"] = "7d"
                response = await client.get("/api/analysis" + path, params=params)
                assert response.status_code == 200, (path, response.text)
                text = response.text
                for mmsi in (*SHIPS, TUG, BLOCKED):
                    assert str(mmsi) not in text, (path, mmsi)
                    assert str(mmsi - 221000000) not in text  # IMO
                body = json.loads(text)
                assert body["built_at"] == NOW.isoformat(timespec="seconds") + "Z"
                assert body["method_version"] == METHOD_VERSION
                assert body["min_ships_per_cell"] == 5
                assert body["legs_on_previous_method"] == 0


@sync
async def test_default_variant_is_cleared_and_credits_follow_the_variant(settings):
    async with api(settings) as client:
        meta = await get(client, "/meta")
        assert meta["default_variant"] == "cleared"
        assert meta["variants"] == ["cleared", "all"]
        assert meta["retention"] == {"raw_positions_days": 30, "cleaned_positions_days": 90}
        assert [w["id"] for w in meta["windows"]][:3] == ["7d", "30d", "all"]
        cleared = await get(client, "/summary", window="7d")
        assert cleared["variant"] == "cleared"
        keys = {source["key"] for source in cleared["sources"]}
        assert "openwaters_personal" not in keys and "digitraffic" in keys
        assert all(source["credit"] for source in cleared["sources"])
        assert cleared["licence_notice"] is None and cleared["not_for_commercial_reuse"] is False
        everything = await get(client, "/summary", window="7d", variant="all")
        assert "openwaters_personal" in {source["key"] for source in everything["sources"]}
        assert "ODbL" in everything["licence_notice"]
        assert everything["not_for_commercial_reuse"] is True
        assert everything["summary"]["calls"] == 18
        assert cleared["summary"] is None  # below the disclosure threshold


@sync
async def test_all_sources_view_can_be_switched_off(settings):
    settings = settings.model_copy(update={"analysis_all_sources": False,
                                           "analysis_default_variant": "all"})  # fmt: skip
    async with api(settings) as client:
        meta = await get(client, "/meta")
        assert meta["variants"] == ["cleared"] and meta["default_variant"] == "cleared"
        response = await client.get("/api/analysis/summary", params={"variant": "all"})
        assert response.status_code == 404
        assert (await get(client, "/summary"))["variant"] == "cleared"
        coverage = await get(client, "/coverage")
        assert "openwaters_personal" not in json.dumps(coverage)
        assert not coverage["cells_5deg"]  # only three Nordic ships
        assert not coverage["by_source"]


@sync
async def test_lanes_ports_and_small_cells(settings):
    async with api(settings) as client:
        lanes = await get(client, "/lanes", window="7d", variant="all")
        assert [(lane["a_name"], lane["b_name"], lane["ships"]) for lane in lanes["lanes"]] == [
            ("Beta", "Alpha", len(SHIPS))
        ]
        lane = lanes["lanes"][0]
        assert lane["a_latitude"] == 51.0 and lane["b_longitude"] == 4.0
        assert lane["t_sum_low"] < lane["t_sum"] < lane["t_sum_high"]
        assert (await get(client, "/lanes", window="7d"))["lanes"] == []  # 3 cleared ships
        ports = await get(client, "/ports", window="7d", variant="all")
        alpha = next(port for port in ports["ports"] if port["name"] == "Alpha")
        assert alpha["classes"] == [
            {"vessel_class": "container_2000_8000_teu", "calls": 9, "ships": 7}
        ]
        assert ports["waiting_rule"] == {"max_hours_before_arrival": 6.0, "max_distance_km": 30}


@sync
async def test_emissions_fleet_heatmap_and_methods(settings):
    async with api(settings) as client:
        emissions = await get(client, "/emissions", window="7d", variant="all")
        assert emissions["modelled"] is True
        assert emissions["by_class"][0]["vessel_class"] == "container_2000_8000_teu"
        assert emissions["bands"]["leg"]["AIS_PHYSICS"] == [0.6, 1.4]
        fleet = await get(client, "/fleet", window="7d", variant="all")
        assert fleet["flag"] == [{"key": "MT", "ships": 7}]
        assert fleet["flag_inferred_from_mmsi"] is True
        assert fleet["speed_profile"] == []  # three ships on the full-track feeds
        heat = await get(client, "/heatmap", window="7d", variant="all", cell=1.0)
        assert heat["columns"] == ["lat_i", "lon_i", "ship_hours", "positions", "co2_kg", "ships"]
        assert heat["cells"] and all(cell[5] >= 5 for cell in heat["cells"])
        assert (await get(client, "/heatmap", window="7d", cell=0.2))["cells"] == []
        bad = await client.get("/api/analysis/heatmap", params={"cell": 0.5})
        assert bad.status_code == 422
        methods = await get(client, "/methods")
        assert methods["co2_per_tonne_fuel"] == {"VLSFO": 3.151, "MGO": 3.206}
        assert methods["sfc_g_kwh"]["boiler"] == {"VLSFO": 340.0, "MGO": 320.0}
        tanker = next(c for c in methods["classes"] if c["class"] == "oil_tanker")
        assert tanker["size_bins"][-1]["boiler_kw"]["BERTHED"] == 7000
        assert tanker["size_bins"][-1]["below_length_m"] is None


@sync
async def test_responses_carry_an_etag_and_answer_304(settings):
    async with api(settings) as client:
        first = await client.get("/api/analysis/summary", params={"window": "7d"})
        assert first.headers["cache-control"] == analytics_cache()
        etag = first.headers["etag"]
        again = await client.get("/api/analysis/summary", params={"window": "7d"},
                                 headers={"If-None-Match": etag})  # fmt: skip
        assert again.status_code == 304 and again.content == b""
        other = await client.get("/api/analysis/summary", params={"window": "30d"})
        assert other.headers["etag"] != etag
        assert "set-cookie" not in first.headers


@sync
async def test_unknown_window_and_unbuilt_aggregates(settings, tmp_path):
    async with api(settings) as client:
        assert (await client.get("/api/analysis/summary",
                                 params={"window": "1999-01"})).status_code == 404
        assert (await client.get("/api/analysis/summary",
                                 params={"window": "nope"})).status_code == 422
    empty = Settings(duckdb_path=tmp_path / "empty.duckdb", lake_path=tmp_path / "lake2",
                     r2_account_id="", enable_digitraffic=False)  # fmt: skip
    async with api(empty) as client:
        assert (await client.get("/api/analysis/summary")).status_code == 503


def analytics_cache():
    from app.api.routes_analysis import CACHE_CONTROL

    return CACHE_CONTROL


@sync
async def test_class_filter_scopes_counts_traffic_and_percentiles(settings):
    async with api(settings) as client:
        filters = {"window": "7d", "variant": "all", "class": "container_2000_8000_teu"}
        # The lane and Beta have container ships only, so their class rows equal the totals.
        assert (await get(client, "/lanes", **filters))["lanes"][0]["legs"] == 8
        ports = (await get(client, "/ports", **filters))["ports"]
        assert [(p["main_port_id"], p["calls"]) for p in ports] == [("UN:BEBBB", 7)]
        assert (await get(client, "/fleet", **filters))["class"][0]["ships"] == 7
        assert (await get(client, "/emissions", **filters))["intensity"][0]["legs"] == 8
        # Alpha, the 7-day summary and the first day also hold the tug: the total minus the
        # container ships would give the tug's own figures, so the class rows are withheld.
        assert (await get(client, "/summary", **filters))["summary"] is None
        total = (await get(client, "/ports", window="7d", variant="all"))["ports"]
        assert ("UN:NLAAA", 9 + 1) in [(p["main_port_id"], p["calls"]) for p in total]
        days = await get(client, "/daily", **filters)
        everyone = await get(client, "/daily", variant="all", window="7d")
        assert [d["day"] for d in everyone["days"]] == ["2026-12-15", "2026-12-16"]
        assert [(d["day"], d["calls"]) for d in days["days"]] == [("2026-12-16", 8)]
        filters["class"] = "other"
        assert (await get(client, "/summary", **filters))["summary"] is None
        assert (await get(client, "/ports", **filters))["ports"] == []


@sync
async def test_details_suppress_sparse_days_and_unknown_pairs(settings):
    async with api(settings) as client:
        lane = (await get(client, "/lanes/UN:NLAAA/UN:BEBBB", variant="all"))["lanes"][0]
        assert lane["mean_knots"] > 0
        assert [(d["legs"], d["ships"]) for d in lane["days"]] == [(7, 7)]
        port = (await get(client, "/ports/UN:NLAAA", variant="all"))["ports"][0]
        assert [(d["calls"], d["ships"]) for d in port["days"]] == [(8, 8)]
        for path in ("/lanes/UN:NLAAA/UN:BEBBB", "/ports/UN:HKHKG"):
            assert (await client.get("/api/analysis" + path)).status_code == 404
