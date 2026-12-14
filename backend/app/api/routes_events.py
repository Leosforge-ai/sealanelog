from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request

from app.db.connection import read_rows
from app.schemas import VesselAnomaly

router = APIRouter(prefix="/api")


@router.get("/anomalies")
def list_anomalies(
    request: Request,
    severity: Literal["LOW", "MEDIUM", "HIGH"] | None = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 100,
) -> list[VesselAnomaly]:
    db = request.app.state.store.writer.db
    rows = read_rows(
        db,
        """
        SELECT * FROM vessel_anomalies
        WHERE (? IS NULL OR severity = ?)
          AND mmsi NOT IN (SELECT mmsi FROM mmsi_blocklist)
        ORDER BY detected_ts DESC, event_id
        LIMIT ?
        """,
        [severity, severity, limit],
    )
    return [VesselAnomaly.model_validate(row) for row in rows]
