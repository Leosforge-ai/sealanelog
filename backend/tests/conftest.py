import pytest


@pytest.fixture(autouse=True)
def disable_external_enrichment(monkeypatch):
    monkeypatch.setenv("OPENSANCTIONS_CSV_URL", "")
    monkeypatch.setenv("OPENWATERS_API_KEY", "")
    monkeypatch.setenv("BARENTSWATCH_ENABLE", "false")
    monkeypatch.setenv("HK_MARDEP_ENABLE", "false")
    monkeypatch.setenv("LOG_FILE", "")
    for name in ("R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "R2_ENDPOINT_URL"):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("OPENWATERS_TIER", "personal")
    monkeypatch.setenv("ROUTE_REPAIR_PRELOAD", "false")
