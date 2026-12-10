from datetime import UTC, datetime, timedelta

from app.db.connection import read_rows
from app.db.writer import BatchWriter
from app.schemas import AISPosition, VesselLatestState, VesselStatic

TRACK_WINDOW = timedelta(hours=24)


class LiveStore:
    """Live state mutated only by tasks on the server event loop."""

    def __init__(self, writer: BatchWriter):
        self.writer = writer
        self.latest: dict[int, VesselLatestState] = {}
        self.vessels: dict[int, VesselStatic] = {}
        self.tracks: dict[int, dict[tuple[datetime, str], AISPosition]] = {}
        self.navigation: dict[int, tuple[str | None, str | None]] = {}
        self.active_feeds: set[str] = set()
        self._next_prune = datetime.min.replace(tzinfo=UTC)

    def hydrate(self) -> None:
        db = self.writer.db
        for row in read_rows(db, "SELECT * FROM vessel_latest_state"):
            vessel = VesselLatestState.model_validate(row)
            self.latest[vessel.mmsi] = vessel
        for row in read_rows(db, "SELECT * FROM vessels"):
            static = VesselStatic.model_validate(row)
            self.vessels[static.mmsi] = static
        cutoff = datetime.now(UTC) - TRACK_WINDOW
        for row in read_rows(db, "SELECT * FROM ais_positions WHERE ts >= ?", [cutoff]):
            position = AISPosition.model_validate(row)
            self.tracks.setdefault(position.mmsi, {})[(position.ts, position.source)] = position

    def position(self, position: AISPosition) -> None:
        if navigation := self.navigation.get(position.mmsi):
            destination, eta = navigation
            position = position.model_copy(
                update={"destination": destination, "eta_raw": eta},
            )
        latest = self.latest.get(position.mmsi)
        if latest is None or position.ts > latest.ts:
            fields = position.model_dump(exclude={"eta_raw"})
            self.latest[position.mmsi] = (
                latest.model_copy(update=fields) if latest else VesselLatestState(**fields)
            )
        now = datetime.now(UTC)
        cutoff = now - TRACK_WINDOW
        if now >= self._next_prune:
            for mmsi, track in list(self.tracks.items()):
                recent = {key: point for key, point in track.items() if point.ts >= cutoff}
                if recent:
                    self.tracks[mmsi] = recent
                else:
                    del self.tracks[mmsi]
            self._next_prune = now + timedelta(minutes=1)
        if position.ts >= cutoff:
            track = self.tracks.setdefault(position.mmsi, {})
            track.setdefault((position.ts, position.source), position)
        self.writer.position(position)

    def vessel(self, info: VesselStatic, destination: str | None, eta: str | None) -> None:
        previous = self.vessels.get(info.mmsi)
        update = previous.model_dump() if previous else {}
        if (
            previous
            and previous.last_updated_at
            and info.last_updated_at
            and info.last_updated_at < previous.last_updated_at
        ):
            return
        update.update(info.model_dump(exclude_none=True, exclude={"sanctioned", "data_sources"}))
        if previous and previous.first_seen_at and info.first_seen_at:
            update["first_seen_at"] = min(previous.first_seen_at, info.first_seen_at)
        sources = (previous.data_sources or "").split(",") if previous else []
        update["data_sources"] = ",".join(
            dict.fromkeys([source for source in sources if source] + ["AIS"])
        )
        vessel = VesselStatic.model_validate(update)
        self.vessels[vessel.mmsi] = vessel
        self.navigation[vessel.mmsi] = (destination, eta)
        self.writer.vessel(vessel)

    def track(self, mmsi: int) -> list[AISPosition]:
        cutoff = datetime.now(UTC) - TRACK_WINDOW
        points = self.tracks.get(mmsi, {}).values()
        return sorted((point for point in points if point.ts >= cutoff), key=lambda point: point.ts)
