import pytest

from app.config import Settings


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.delenv("SEALANELOG_PUBLIC_ORIGIN", raising=False)


def make() -> Settings:
    return Settings(_env_file=None)


def test_public_origin_is_read(monkeypatch):
    monkeypatch.setenv("SEALANELOG_PUBLIC_ORIGIN", "https://new.example")
    assert make().public_origin == "https://new.example"


def test_unset_gives_none():
    assert make().public_origin is None


def test_default_log_file_and_user_agents():
    from app.ingestion import digitraffic, openwaters

    assert str(Settings.model_fields["log_file"].default) == "data/logs/sealanelog.log"
    assert digitraffic.USER_HEADER["Digitraffic-User"].startswith("Sealanelog/")
    assert "sealanelog.leosforge.xyz" in openwaters.USER_AGENT
