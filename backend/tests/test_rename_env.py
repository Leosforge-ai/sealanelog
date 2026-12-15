import logging

import pytest

from app import config
from app.config import Settings


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for name in ("SEALANELOG_PUBLIC_ORIGIN", "OPENSEAWATCH_PUBLIC_ORIGIN"):
        monkeypatch.delenv(name, raising=False)
    config._warned_legacy.clear()


def make() -> Settings:
    return Settings(_env_file=None)


def test_new_name_is_read(monkeypatch):
    monkeypatch.setenv("SEALANELOG_PUBLIC_ORIGIN", "https://new.example")
    assert make().public_origin == "https://new.example"


def test_legacy_name_is_a_fallback_and_warns_once_without_value(monkeypatch, caplog):
    monkeypatch.setenv("OPENSEAWATCH_PUBLIC_ORIGIN", "https://old.secret-value.example")
    with caplog.at_level(logging.WARNING, logger="app.config"):
        assert make().public_origin == "https://old.secret-value.example"
        make()
    warnings = [r for r in caplog.records if "deprecated" in r.getMessage()]
    assert len(warnings) == 1
    assert "SEALANELOG_PUBLIC_ORIGIN" in warnings[0].getMessage()
    assert "secret-value" not in caplog.text


def test_new_name_wins_and_does_not_warn(monkeypatch, caplog):
    monkeypatch.setenv("SEALANELOG_PUBLIC_ORIGIN", "https://new.example")
    monkeypatch.setenv("OPENSEAWATCH_PUBLIC_ORIGIN", "https://old.example")
    with caplog.at_level(logging.WARNING, logger="app.config"):
        assert make().public_origin == "https://new.example"
    assert not [r for r in caplog.records if "deprecated" in r.getMessage()]


def test_unset_gives_none():
    assert make().public_origin is None


def test_default_log_file_and_user_agents():
    from app.ingestion import digitraffic, openwaters

    assert str(Settings.model_fields["log_file"].default) == "data/logs/sealanelog.log"
    assert digitraffic.USER_HEADER["Digitraffic-User"].startswith("Sealanelog/")
    assert "sealanelog.leosforge.xyz" in openwaters.USER_AGENT
