import duckdb
import pytest

from app.config import Settings
from app.db.writer import BatchWriter
from app.schemas import (
    AISPosition,
    LakeWatermark,
    Port,
    PortCall,
    VesselAnomaly,
    VesselEmissionsMRV,
    VesselLatestState,
    VesselStatic,
    Voyage,
)

TABLE_MODELS = {
    "ais_positions": AISPosition,
    "lake_watermarks": LakeWatermark,
    "port_calls": PortCall,
    "ports": Port,
    "vessel_anomalies": VesselAnomaly,
    "vessel_emissions_mrv": VesselEmissionsMRV,
    "vessel_latest_state": VesselLatestState,
    "vessels": VesselStatic,
    "voyages": Voyage,
}
# Side tables added after the schema freeze; the nine frozen tables above keep their columns.
SIDE_TABLES = {
    "port_call_provenance", "port_call_backfill_days", "mmsi_blocklist", "voyage_port_areas",
    "port_parents", "port_call_parents", "voyage_emissions", "emission_method_runs", "mrv_berth",
    "voyage_repairs",
}


@pytest.mark.parametrize("with_r2", [False, True])
def test_frozen_schema_and_extensions(tmp_path, with_r2):
    path = tmp_path / "test.duckdb"
    r2 = (
        dict(
            r2_account_id="account",
            r2_access_key_id="key",
            r2_secret_access_key="secret",
            r2_bucket="test-bucket",
        )
        if with_r2
        else dict(r2_account_id="")
    )
    settings = Settings(duckdb_path=path, **r2)
    for _ in range(2):
        with BatchWriter.open(settings).db as db:
            tables = {name for (name,) in db.execute("SHOW TABLES").fetchall()}
            assert tables == TABLE_MODELS.keys() | SIDE_TABLES
            for table, model in TABLE_MODELS.items():
                columns = db.execute(f"DESCRIBE {table}").fetchall()
                assert {row[0] for row in columns} == model.model_fields.keys()
            extensions = db.execute("""
                SELECT extension_name FROM duckdb_extensions()
                WHERE loaded AND extension_name IN ('spatial', 'httpfs')
            """).fetchall()
            assert set(extensions) == {("httpfs",), ("spatial",)}
            secrets = db.execute("""
                SELECT type, persistent FROM duckdb_secrets() WHERE name = 'r2_lake'
            """).fetchall()
            assert secrets == ([("r2", False)] if with_r2 else [])
            assert settings.lake_base_uri == (
                "r2://test-bucket" if with_r2 else str(path.parent / "lake")
            )
            with pytest.raises(duckdb.ConstraintException):
                db.execute("INSERT INTO ais_positions (mmsi) VALUES (230031000)")
