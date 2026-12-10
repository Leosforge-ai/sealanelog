import pytest


@pytest.fixture(autouse=True)
def disable_external_enrichment(monkeypatch):
    monkeypatch.setenv("OPENSANCTIONS_CSV_URL", "")
    monkeypatch.setenv("OPENWATERS_API_KEY", "")
    monkeypatch.setenv("GFW_API_TOKEN", "")
