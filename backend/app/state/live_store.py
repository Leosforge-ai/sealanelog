from datetime import UTC, datetime, timedelta

from app.db.connection import read_rows
from app.db.writer import BatchWriter
from app.engines.emissions import estimate_ttw, has_mrv_intensity
from app.engines.port_calls import PortCallDetector
from app.engines.recognition import (
    ais_category,
    detect_identity_mismatch,
    detect_position_anomalies,
    flag_iso2,
    infer_glec_vessel_class,
)
from app.geo import distance_m
from app.schemas import (
    AISPosition,
    Port,
    PortCall,
    VesselEmissionsMRV,
    VesselLatestState,
    VesselStatic,
)

TRACK_WINDOW = timedelta(hours=24)


class LiveStore:
    """Live state mutated only by tasks on the server event loop."""

    def __init__(self, writer: BatchWriter, *, historical: bool = False):
        self.writer = writer
        self.historical = historical
        self._track_time = datetime.now(UTC)
        self.latest: dict[int, VesselLatestState] = {}
        self.vessels: dict[int, VesselStatic] = {}
        self.mrv_types: dict[int, str] = {}
        self.mrv_intensities: dict[int, VesselEmissionsMRV] = {}
        self.tracks: dict[int, dict[tuple[datetime, str], AISPosition]] = {}
        self.navigation: dict[int, tuple[str | None, str | None]] = {}
        self.active_feeds: set[str] = set()
        self._next_prune = datetime.min.replace(tzinfo=UTC)
        self.port_calls = PortCallDetector(())

    def hydrate(self) -> None:
        db = self.writer.db
        for row in read_rows(db, "SELECT * FROM vessel_emissions_mrv ORDER BY reporting_year DESC"):
            record = VesselEmissionsMRV.model_validate(row)
            if record.mrv_ship_type:
                self.mrv_types.setdefault(record.imo, record.mrv_ship_type)
            if has_mrv_intensity(record):
                self.mrv_intensities.setdefault(record.imo, record)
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
        self.port_calls = PortCallDetector(
            (Port.model_validate(row) for row in read_rows(db, "SELECT * FROM ports")),
            latest=self.latest.values(),
            open_calls=(
                PortCall.model_validate(row)
                for row in read_rows(
                    db, """SELECT * FROM port_calls WHERE departure_ts IS NULL
                           AND detection_source IN ('LOCAL_GEOFENCE', 'DIGITRAFFIC')"""
                )
            ),
        )
        for mmsi, track in self.port_calls.tracks.items():
            saved = self.latest[mmsi]
            self.latest[mmsi] = track.latest
            if track.latest != saved:
                self.writer.snapshot(track.latest)
            last_fix = self.tracks.get(mmsi, {}).get((saved.ts, saved.source))
            eta = (
                last_fix.eta_raw if last_fix and last_fix.destination == saved.destination else None
            )
            if saved.destination is not None or eta is not None:
                self.navigation[mmsi] = (saved.destination, eta)
            if mmsi not in self.vessels:
                vessel = self._recognize(
                    VesselStatic(
                        mmsi=mmsi,
                        first_seen_at=saved.ts,
                        data_sources="AIS",
                    )
                )
                self.vessels[mmsi] = vessel
                self.writer.vessel(vessel)
        for mmsi, vessel in self.vessels.items():
            recognized = self._recognize(vessel)
            if recognized != vessel:
                self.vessels[mmsi] = recognized
                self.writer.vessel(recognized)
            if track := self.port_calls.tracks.get(mmsi):
                snapshot = self._with_emissions(track.latest, recognized)
                if snapshot != track.latest:
                    track.latest = self.latest[mmsi] = snapshot
                    self.writer.snapshot(snapshot)

    def _recognize(self, vessel: VesselStatic, *, reclassify: bool = False) -> VesselStatic:
        mrv_type = self.mrv_types.get(vessel.imo)
        return vessel.model_copy(
            update={
                "flag_iso2": vessel.flag_iso2 or flag_iso2(vessel.mmsi),
                "vessel_category": (
                    ais_category(vessel.ais_ship_type)
                    if vessel.ais_ship_type is not None
                    else vessel.vessel_category or "Other"
                ),
                "glec_vessel_class": (
                    infer_glec_vessel_class(
                        vessel.ais_ship_type, vessel.length_m, vessel.beam_m,
                        mrv_ship_type=mrv_type,
                    )
                    if mrv_type or reclassify or vessel.glec_vessel_class is None
                    else vessel.glec_vessel_class
                ),
            }
        )

    def _with_emissions(
        self, snapshot: VesselLatestState, vessel: VesselStatic,
    ) -> VesselLatestState:
        mode = snapshot.port_state
        if snapshot.nav_status == 5:
            mode = "BERTHED"
        elif mode == "APPROACHING" or (mode == "UNDERWAY" and snapshot.nav_status == 1):
            mode = "MANEUVERING"
        if snapshot.sog_knots is None and mode == "UNDERWAY":
            return snapshot.model_copy(update={
                "live_ttw_kg_co2_hr": None, "live_ttw_kg_co2_nm": None, "emissions_basis": None,
            })
        rate = estimate_ttw(
            vessel, snapshot.sog_knots or 0, mode, self.mrv_intensities.get(vessel.imo),
        )
        return snapshot.model_copy(update=rate.snapshot_fields())

    def position(self, position: AISPosition) -> None:
        if navigation := self.navigation.get(position.mmsi):
            destination, eta = navigation
            position = position.model_copy(
                update={"destination": destination, "eta_raw": eta},
            )
        latest = self.latest.get(position.mmsi)
        if latest is None or position.ts > latest.ts:
            vessel = self.vessels.get(position.mmsi)
            if vessel is None:
                vessel = self._recognize(
                    VesselStatic(
                        mmsi=position.mmsi,
                        first_seen_at=position.ts,
                        data_sources="AIS",
                    )
                )
                self.vessels[position.mmsi] = vessel
                self.writer.vessel(vessel)
            # Only long offshore gaps need a full nearest-port distance.
            nearest_km = None
            if (
                latest
                and (latest.sog_knots or 0) > 3
                and (position.ts - latest.ts) > timedelta(hours=6)
            ):
                nearest_km = min(
                    (
                        distance_m(latest, port) / 1000
                        for port in self.port_calls.index.by_id.values()
                    ),
                    default=None,
                )
            for anomaly in detect_position_anomalies(
                latest,
                position,
                ship_type=vessel.ais_ship_type,
                previous_nearest_port_km=nearest_km,
            ):
                self.writer.anomaly(anomaly)
            snapshot, call = self.port_calls.observe(position, imo=vessel.imo)
            snapshot = self._with_emissions(snapshot, vessel)
            self.port_calls.tracks[position.mmsi].latest = snapshot
            self.latest[position.mmsi] = snapshot
            self.writer.snapshot(snapshot)
            if call:
                self.writer.call(call)
        now = position.ts if self.historical else datetime.now(UTC)
        self._track_time = now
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
            and info.last_updated_at <= previous.last_updated_at
        ):
            return
        update.update(info.model_dump(exclude_none=True, exclude={"sanctioned", "data_sources"}))
        if previous and previous.first_seen_at and info.first_seen_at:
            update["first_seen_at"] = min(previous.first_seen_at, info.first_seen_at)
        sources = (previous.data_sources or "").split(",") if previous else []
        update["data_sources"] = ",".join(
            dict.fromkeys([source for source in sources if source] + [info.data_sources or "AIS"])
        )
        vessel = VesselStatic.model_validate(update)
        inputs = ("imo", "ais_ship_type", "length_m", "beam_m")
        vessel = self._recognize(
            vessel,
            reclassify=(
                previous is not None
                and info.glec_vessel_class is None
                and any(getattr(previous, key) != getattr(vessel, key) for key in inputs)
            ),
        )
        if previous and info.last_updated_at:
            anomaly = detect_identity_mismatch(previous, vessel, detected_ts=info.last_updated_at)
            if anomaly:
                self.writer.anomaly(anomaly)
        self.vessels[vessel.mmsi] = vessel
        self.navigation[vessel.mmsi] = (destination, eta)
        self.writer.vessel(vessel)
        if track := self.port_calls.tracks.get(vessel.mmsi):
            snapshot = self._with_emissions(
                track.latest.model_copy(update={"destination": destination}), vessel,
            )
            if snapshot != track.latest:
                track.latest = self.latest[vessel.mmsi] = snapshot
                self.writer.snapshot(snapshot)
            if track.open_call and track.open_call.imo is None and vessel.imo:
                track.open_call = track.open_call.model_copy(update={"imo": vessel.imo})
                self.writer.call(track.open_call)

    def track(self, mmsi: int) -> list[AISPosition]:
        now = self._track_time if self.historical else datetime.now(UTC)
        cutoff = now - TRACK_WINDOW
        points = self.tracks.get(mmsi, {}).values()
        return sorted((point for point in points if point.ts >= cutoff), key=lambda point: point.ts)
