import json
import sys
from base64 import b64decode
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import get_args

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.engines import cv_classifier
from app.engines.mid_table import MID_TO_ISO2
from app.engines.recognition import (
    ais_category,
    detect_identity_mismatch,
    detect_position_anomalies,
    flag_iso2,
    infer_glec_vessel_class,
)
from app.main import create_app
from app.schemas import AISPosition, GLECVesselClass, VesselStatic

MMSI = 230031000
START = datetime(2026, 12, 10, tzinfo=UTC)
PNG = b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABAQAAAAA3bvkkAAAACklEQVQI12NgAAAAAgAB4iG8MwAAAABJRU5ErkJggg=="
)
JPEG = b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAMCAgICAgMCAgIDAwMDBAYEBAQEBAgGBgUGCQgKCgkICQkKDA8MCgsO"
    "CwkJDRENDg8QEBEQCgwSExIQEw8QEBD/wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAACf/EABQQAQAA"
    "AAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q=="
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CV_MODEL_PATH", "")
    return TestClient(
        create_app(
            Settings(
                api_port=8005,
                duckdb_path=tmp_path / "test.duckdb",
                enable_digitraffic=False,
                r2_account_id="",
            )
        )
    )


def test_mid_lookup():
    assert len(MID_TO_ISO2) == 292
    assert {mmsi: flag_iso2(mmsi) for mmsi in (MMSI, 306123456, 353136000, 416123456)} == {
        MMSI: "FI",
        306123456: "NL",
        353136000: "PA",
        416123456: "TW",
    }
    assert flag_iso2(775123456) == "VE"
    assert flag_iso2(217123456) is None
    assert flag_iso2(23012345) is None
    assert flag_iso2(970230000) is None


@pytest.mark.parametrize(
    ("ship_type", "expected"),
    [
        (79, "Cargo"),
        (80, "Tanker"),
        (60, "Passenger"),
        (30, "Fishing"),
        (31, "Tug"),
        (32, "Tug"),
        (52, "Tug"),
        (36, "Pleasure"),
        (37, "Pleasure"),
        (49, "HighSpeed"),
        (35, "Military"),
        (51, "Other"),
        (None, "Other"),
    ],
)
def test_ais_category(ship_type, expected):
    assert ais_category(ship_type) == expected


@pytest.mark.parametrize(
    ("mrv", "ship_type", "length", "beam", "expected"),
    [
        ("Container ship", 80, 179, None, "container_lt_2000_teu"),
        ("Container ship", 80, 180, None, "container_2000_8000_teu"),
        ("Container ship", 80, 300, None, "container_gt_8000_teu"),
        ("Bulk carrier", 70, 300, 40, "bulk_carrier"),
        ("Oil tanker", 70, None, None, "oil_tanker"),
        ("Chemical tanker", 80, None, None, "chemical_tanker"),
        (" LNG carrier ", 80, None, None, "lng_carrier"),
        ("Container / Ro-ro cargo ship", 70, 250, 32, "roro"),
        ("General cargo ship", 70, 300, 40, "general_cargo"),
        ("Ro-pax ship", 70, 180, 30, "passenger_ferry"),
        ("Gas carrier", 80, 150, 25, "other"),
        (None, 70, 250, 32, "container_2000_8000_teu"),
        (None, 70, 200, 33, "bulk_carrier"),
        (None, 70, 200, None, "general_cargo"),
        (None, 70, None, None, "general_cargo"),
        (None, 80, None, None, "oil_tanker"),
        (None, 60, None, None, "passenger_ferry"),
        (None, 35, None, None, "other"),
    ],
)
def test_glec_class_rules(mrv, ship_type, length, beam, expected):
    actual = infer_glec_vessel_class(ship_type, length, beam, mrv_ship_type=mrv)
    assert actual in get_args(GLECVesselClass)
    assert actual == expected


def position(*, minutes=0, longitude=0, sog=4):
    return AISPosition(
        mmsi=MMSI,
        ts=START + timedelta(minutes=minutes),
        latitude=0,
        longitude=longitude,
        sog_knots=sog,
        source="test",
    )


def event_types(previous, current, **context):
    return {event.event_type for event in detect_position_anomalies(previous, current, **context)}


def test_impossible_speed():
    previous = position()
    current = position(minutes=5, longitude=0.1)
    assert event_types(previous, current) == {"IMPOSSIBLE_SPEED"}
    assert event_types(previous, current, ship_type=51) == set()
    assert event_types(previous, current, ship_type=49) == set()
    assert event_types(None, position(sog=61), ship_type=51) == {"IMPOSSIBLE_SPEED"}
    assert event_types(None, position(sog=60)) == set()
    assert event_types(current, previous) == set()
    assert event_types(previous, previous) == set()
    assert event_types(previous, current.model_copy(update={"mmsi": 353136000})) == set()


def test_spoof_jump_and_antimeridian():
    assert event_types(position(), position(minutes=9, longitude=0.5), ship_type=41) == {
        "SPOOF_JUMP"
    }
    assert event_types(position(), position(minutes=10, longitude=0.5), ship_type=41) == set()
    assert event_types(
        position(longitude=179.99), position(minutes=9, longitude=-179.99)
    ) == set()


def test_dark_gap_requires_moving_offshore_before_reappearance():
    previous = position()
    current = position(minutes=361, longitude=0.1, sog=0)
    assert event_types(previous, current, previous_nearest_port_km=21) == {"AIS_DARK_GAP"}
    assert event_types(previous, current, previous_nearest_port_km=20) == set()
    assert event_types(previous, current) == set()
    assert event_types(position(sog=3), current, previous_nearest_port_km=21) == set()
    assert event_types(previous, position(minutes=360), previous_nearest_port_km=21) == set()


def test_identity_mismatch_requires_distinct_valid_imos_for_same_mmsi():
    previous = VesselStatic(mmsi=MMSI, imo=9811000)
    current = VesselStatic(mmsi=MMSI, imo=9074729)
    event = detect_identity_mismatch(previous, current, detected_ts=START)
    assert event.event_type == "IDENTITY_MISMATCH"
    assert json.loads(event.details_json) == {"previous_imo": 9811000, "current_imo": 9074729}
    for other in (
        previous,
        VesselStatic(mmsi=MMSI, imo=9074728),
        VesselStatic(mmsi=MMSI),
        VesselStatic(mmsi=353136000, imo=9074729),
    ):
        assert detect_identity_mismatch(previous, other, detected_ts=START) is None


def test_anomalies_endpoint_filters_persisted_events(client):
    with client:
        assert client.get("/api/anomalies").json() == []
        # The running app writes on other threads; DuckDB 2.0 refuses concurrent calls on one
        # connection instead of waiting, so the test writes through the writer's lock like the app.
        client.app.state.store.writer.serialized(lambda db: db.execute(
            """
            INSERT INTO vessel_anomalies (event_id, mmsi, event_type, severity, detected_ts)
            VALUES ('older', ?, 'SPOOF_JUMP', 'HIGH', ?), ('newer', ?, 'AIS_DARK_GAP', 'MEDIUM', ?)
            """,
            [MMSI, START.replace(tzinfo=None), MMSI, datetime(2026, 12, 10, 0, 5)],
        ))
        result = client.get("/api/anomalies")
        assert [event["event_id"] for event in result.json()] == ["newer", "older"]
        assert result.json()[1]["detected_ts"] == "2026-12-10T00:00:00Z"
        filtered = client.get("/api/anomalies", params={"severity": "HIGH", "limit": 1})
        assert [event["event_id"] for event in filtered.json()] == ["older"]
        assert len(client.get("/api/anomalies", params={"limit": 1}).json()) == 1
        assert client.get("/api/anomalies", params={"severity": "INVALID"}).status_code == 422
        assert client.get("/api/anomalies", params={"limit": 0}).status_code == 422


@pytest.mark.parametrize(("mime", "data"), [("image/png", PNG), ("image/jpeg", JPEG)])
def test_image_without_weights(client, monkeypatch, mime, data):
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    response = client.post("/api/recognize/image", files={"image": ("vessel", data, mime)})
    assert response.status_code == 200
    assert response.json()["model_status"] == "weights_not_configured"
    assert "CV_MODEL_PATH" in response.json()["message"]


@pytest.mark.parametrize(
    ("mime", "data", "status"),
    [
        ("image/webp", PNG, 415),
        ("image/jpeg", PNG, 422),
        ("image/png", PNG[:-1], 422),
        ("image/png", PNG[:-1] + b"\0", 422),
        ("image/jpeg", b"\xff\xd8fake\xff\xd9", 422),
        ("image/jpeg", JPEG[:-2], 422),
        ("image/png", b"", 422),
        ("image/png", b"x" * (10 * 1024 * 1024 + 1), 413),
    ],
)
def test_image_validation(client, mime, data, status):
    response = client.post("/api/recognize/image", files={"image": ("vessel", data, mime)})
    assert response.status_code == status


def test_image_with_weights(client, monkeypatch, tmp_path):
    weights = tmp_path / "seaships.onnx"
    weights.write_bytes(b"test weights")
    monkeypatch.setenv("CV_MODEL_PATH", str(weights))
    loaded = []

    class Session:
        def __init__(self, path, *, providers):
            assert path == str(weights)
            assert providers == ["CPUExecutionProvider"]
            loaded.append(path)

        def get_inputs(self):
            return [SimpleNamespace(name="image", shape=[1, 3, 32, 48], type="tensor(float)")]

        def run(self, outputs, feed):
            assert outputs is None
            assert feed == {"image": "input tensor"}
            return [[[0, 0, 0, 4, 0, 0]]]

    def preprocess(image, width, height):
        assert image == PNG
        assert (width, height) == (48, 32)
        return "input tensor"

    monkeypatch.setitem(sys.modules, "onnxruntime", SimpleNamespace(InferenceSession=Session))
    monkeypatch.setattr(cv_classifier, "_preprocess", preprocess)
    assert loaded == []
    files = {"image": ("ship.png", PNG, "image/png")}
    for _ in range(2):
        response = client.post("/api/recognize/image", files=files)
        assert response.status_code == 200
        assert response.json() == {
            "model_status": "ready",
            "ship_class": "container ship",
            "confidence": pytest.approx(0.9161, abs=0.0001),
        }
    assert loaded == [str(weights)]


def test_image_with_unavailable_model(client, monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    monkeypatch.setenv("CV_MODEL_PATH", str(tmp_path / "missing.onnx"))
    response = client.post("/api/recognize/image", files={"image": ("ship.png", PNG, "image/png")})
    assert response.status_code == 503
    assert "CV_MODEL_PATH" in response.json()["detail"]
