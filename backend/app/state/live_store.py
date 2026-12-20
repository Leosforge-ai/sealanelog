from array import array
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from math import isnan, nan
from typing import NamedTuple

from app.db.connection import read_rows
from app.db.writer import BatchWriter
from app.engines.drift import DriftConfig, TrackRow, VesselDrift, clean_track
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
from app.privacy import PrivacyFilter
from app.schemas import (
    AISPosition,
    Port,
    PortCall,
    VesselEmissionsMRV,
    VesselLatestState,
    VesselStatic,
    as_utc,
)

TRACK_WINDOW = timedelta(hours=24)
# A 24h track of every fix from every feed as pydantic objects (~2 KB each) reached 14 GB
# RSS. Tracks keep one 32-byte point per vessel per interval, capped per vessel.
TRACK_MIN_INTERVAL_US = 30_000_000
TRACK_MAX_POINTS = 2880
HYDRATE_CHUNK = 50_000
HELD_MAX = 50_000  # vessels of unknown ship type kept in memory, newest last
# Feeds that relay the same receivers (BarentsWatch and the Kystverket raw stream) send one AIS
# report twice. A fix from another feed within this time and distance of a recent one is that
# report again and is not stored twice.
DUPLICATE_WINDOW_US = 30_000_000
DUPLICATE_DEGREES = 1e-4  # about 11 m
RECENT_FIXES = 4
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_US = timedelta(microseconds=1)


class TrackPoint(NamedTuple):
    ts: datetime
    longitude: float
    latitude: float
    sog_knots: float | None


def _micros(ts: datetime) -> int:
    return ((ts if ts.tzinfo else ts.replace(tzinfo=UTC)) - _EPOCH) // _US


class _Track:
    """Time-ordered, thinned fixes for one vessel, stored as packed machine arrays."""

    __slots__ = ("ts", "lon", "lat", "sog", "nav")

    def __init__(self) -> None:
        self.ts = array("q")
        self.lon = array("d")
        self.lat = array("d")
        self.sog = array("d")
        self.nav = array("b")  # AIS navigational status, -1 when not reported

    def add(
        self, ts: int, lon: float, lat: float, sog: float | None, nav: int | None = None,
    ) -> bool:
        """Keep the fix unless it is within the thinning interval; True if it became the newest."""
        times = self.ts
        index = len(times) if not times or ts > times[-1] else bisect_left(times, ts)
        if index and ts - times[index - 1] < TRACK_MIN_INTERVAL_US:
            return False
        if index < len(times) and times[index] - ts < TRACK_MIN_INTERVAL_US:
            return False
        for column, value in zip(
            (times, self.lon, self.lat, self.sog, self.nav),
            (ts, lon, lat, nan if sog is None else sog, -1 if nav is None else nav),
            strict=True,
        ):
            column.insert(index, value)
        if len(times) > TRACK_MAX_POINTS:
            self.trim(len(times) - TRACK_MAX_POINTS)
        return index == len(times) - 1

    def trim(self, count: int) -> None:
        if count:
            for column in (self.ts, self.lon, self.lat, self.sog, self.nav):
                del column[:count]

    def rows(self, cutoff: int) -> list[TrackRow]:
        start = bisect_left(self.ts, cutoff)
        return [
            (
                _EPOCH + self.ts[i] * _US, self.lat[i], self.lon[i],
                None if isnan(self.sog[i]) else self.sog[i],
                None if self.nav[i] < 0 else self.nav[i],
            )
            for i in range(start, len(self.ts))
        ]  # fmt: skip

    def points(self, cutoff: int) -> list[TrackPoint]:
        start = bisect_left(self.ts, cutoff)
        return [
            TrackPoint(
                _EPOCH + self.ts[i] * _US,
                self.lon[i],
                self.lat[i],
                None if isnan(self.sog[i]) else self.sog[i],
            )
            for i in range(start, len(self.ts))
        ]


class _Held:
    """What a feed sent for a vessel whose ship type is not yet known. Never stored."""

    __slots__ = ("position", "static")

    def __init__(self) -> None:
        self.position: AISPosition | None = None
        self.static: tuple[VesselStatic, str | None, str | None] | None = None


class LiveStore:
    """Live state mutated only by tasks on the server event loop.

    Every position and static report passes ``privacy`` first (see ``app.privacy``); excluded
    vessels are dropped and vessels of unknown ship type wait in ``held`` (memory only) until
    static data shows they are not excluded.
    """

    def __init__(
        self, writer: BatchWriter, *, historical: bool = False,
        privacy: PrivacyFilter | None = None,
    ):
        self.writer = writer
        self.historical = historical
        self.privacy = privacy or PrivacyFilter()
        self.held: dict[int, _Held] = {}
        self._track_time = datetime.now(UTC)
        self.latest: dict[int, VesselLatestState] = {}
        self.vessels: dict[int, VesselStatic] = {}
        self.mrv_types: dict[int, str] = {}
        self.mrv_intensities: dict[int, VesselEmissionsMRV] = {}
        self.tracks: dict[int, _Track] = {}
        # The Silver stay rules run live on each track, so the map can draw a vessel that lies
        # at anchor or at a berth at the centre of its stay instead of its swinging position.
        self.drift_config = DriftConfig()
        self.stays: dict[int, VesselDrift] = {}
        self.navigation: dict[int, tuple[str | None, str | None]] = {}
        self.active_feeds: set[str] = set()
        # Per Open Waters connection: msg/s, thinning, boxes; shown in /api/health.
        self.openwaters_streams: dict[str, dict] = {}
        self.recent_fixes: dict[int, list[tuple[int, float, float, str]]] = {}
        self.cross_feed_duplicates: Counter[str] = Counter()
        self._next_prune = datetime.min.replace(tzinfo=UTC)
        self.port_calls = PortCallDetector(())

    def hydrate(self) -> None:
        db = self.writer.db
        self.privacy.blocked.update(
            row["mmsi"] for row in read_rows(db, "SELECT mmsi FROM mmsi_blocklist")
        )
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
        self._purge_stored()
        cutoff = datetime.now(UTC) - TRACK_WINDOW
        last_eta = self._hydrate_tracks(cutoff)
        for mmsi in [mmsi for mmsi in self.tracks if mmsi not in self.vessels]:
            del self.tracks[mmsi]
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
            fix = last_eta.get((mmsi, saved.source))
            matches = fix and fix[0] == _micros(saved.ts) and fix[1] == saved.destination
            eta = fix[2] if matches else None
            if saved.destination is not None or eta is not None:
                self.navigation[mmsi] = (saved.destination, eta)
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

    def _purge_stored(self) -> None:
        """Remove stored vessels that the filter excludes or that have no confirmed ship type."""
        stored = set(self.latest) | set(self.vessels)
        excluded = [
            mmsi for mmsi in stored
            if self.privacy.evaluate(
                mmsi, ship_type=self.vessels[mmsi].ais_ship_type if mmsi in self.vessels else None
            )
            or (mmsi not in self.vessels or self.vessels[mmsi].ais_ship_type is None)
        ]
        for mmsi in excluded:
            self.forget(mmsi)

    def forget(self, mmsi: int) -> None:
        """Drop all live state of a vessel and queue deletion of its stored rows."""
        self.held.pop(mmsi, None)
        known = False
        self.recent_fixes.pop(mmsi, None)
        for state in (self.latest, self.vessels, self.tracks, self.navigation, self.stays):
            known = state.pop(mmsi, None) is not None or known
        known = self.port_calls.tracks.pop(mmsi, None) is not None or known
        if known:
            self.writer.forget([mmsi])

    def apply_blocklist(self, mmsis: Iterable[int]) -> None:
        """Start blocking these MMSIs now and forget everything held about them."""
        mmsis = list(mmsis)
        self.privacy.blocked.update(mmsis)
        for mmsi in mmsis:
            self.forget(mmsi)

    def _hold(self, mmsi: int) -> _Held:
        held = self.held.pop(mmsi, None)
        if held is None:
            held = _Held()
            if len(self.held) >= HELD_MAX:
                del self.held[next(iter(self.held))]
        self.held[mmsi] = held
        self.privacy.held += 1
        return held

    def _hydrate_tracks(
        self, cutoff: datetime,
    ) -> dict[tuple[int, str], tuple[int, str | None, str]]:
        """Stream the last 24h of fixes into thinned tracks without materializing them.

        Returns the newest fix carrying an ETA per (mmsi, source) for navigation hydration.
        """
        last_eta: dict[tuple[int, str], tuple[int, str | None, str]] = {}
        cutoff_us = _micros(cutoff)
        with self.writer.db.cursor() as reader:
            reader.execute(
                """SELECT mmsi, ts, longitude, latitude, sog_knots, nav_status, source,
                          destination, eta_raw
                   FROM ais_positions WHERE ts >= ? ORDER BY mmsi, ts""",
                [cutoff],
            )
            while rows := reader.fetchmany(HYDRATE_CHUNK):
                for mmsi, ts, lon, lat, sog, nav, source, destination, eta in rows:
                    ts_us = _micros(ts)
                    if ts_us < cutoff_us:
                        continue
                    if self.tracks.setdefault(mmsi, _Track()).add(ts_us, lon, lat, sog, nav):
                        self._feed_stay(mmsi, as_utc(ts), lat, lon, sog, nav)
                    if eta is not None:
                        last_eta[(mmsi, source)] = (ts_us, destination, eta)
        return last_eta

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

    def position(self, position: AISPosition, *, class_b: bool = False) -> None:
        mmsi = position.mmsi
        vessel = self.vessels.get(mmsi)
        if self.privacy.evaluate(
            mmsi, ship_type=vessel.ais_ship_type if vessel else None, class_b=class_b
        ):
            self.forget(mmsi)
            return
        if vessel is None or vessel.ais_ship_type is None:
            held = self._hold(mmsi)
            if held.position is None or position.ts >= held.position.ts:
                held.position = position
            return
        self._position(position, vessel)

    def _duplicate(self, position: AISPosition) -> bool:
        """True if another feed already delivered this report; remembers it otherwise."""
        ts = _micros(position.ts)
        recent = self.recent_fixes.setdefault(position.mmsi, [])
        for seen_ts, lat, lon, source in recent:
            if (
                source != position.source
                and abs(seen_ts - ts) <= DUPLICATE_WINDOW_US
                and abs(lat - position.latitude) <= DUPLICATE_DEGREES
                and abs(lon - position.longitude) <= DUPLICATE_DEGREES
            ):
                self.cross_feed_duplicates[position.source] += 1
                return True
        recent.append((ts, position.latitude, position.longitude, position.source))
        if len(recent) > RECENT_FIXES:
            del recent[0]
        return False

    def _position(self, position: AISPosition, vessel: VesselStatic) -> None:
        if self._duplicate(position):
            return
        if navigation := self.navigation.get(position.mmsi):
            destination, eta = navigation
            position = position.model_copy(
                update={"destination": destination, "eta_raw": eta},
            )
        latest = self.latest.get(position.mmsi)
        if latest is None or position.ts > latest.ts:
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
            cutoff_us = _micros(cutoff)
            for mmsi, track in list(self.tracks.items()):
                track.trim(bisect_left(track.ts, cutoff_us))
                if not track.ts:
                    del self.tracks[mmsi]
                    self.stays.pop(mmsi, None)
            for mmsi in [m for m, fixes in self.recent_fixes.items() if fixes[-1][0] < cutoff_us]:
                del self.recent_fixes[mmsi]
            self._next_prune = now + timedelta(minutes=1)
        if position.ts >= cutoff and self.tracks.setdefault(position.mmsi, _Track()).add(
            _micros(position.ts), position.longitude, position.latitude, position.sog_knots,
            position.nav_status,
        ):
            self._feed_stay(
                position.mmsi, position.ts, position.latitude, position.longitude,
                position.sog_knots, position.nav_status,
            )
        self.writer.position(position)

    def vessel(
        self, info: VesselStatic, destination: str | None, eta: str | None,
        *, class_b: bool = False,
    ) -> None:
        mmsi = info.mmsi
        previous = self.vessels.get(mmsi)
        ship_type = info.ais_ship_type
        if ship_type is None and previous:
            ship_type = previous.ais_ship_type
        if self.privacy.evaluate(mmsi, ship_type=ship_type, class_b=class_b):
            self.forget(mmsi)
            return
        held = self.held.get(mmsi)
        if ship_type is None:
            held = self._hold(mmsi)
            if held.static:
                old, old_destination, old_eta = held.static
                info = old.model_copy(update=info.model_dump(exclude_none=True))
                destination, eta = destination or old_destination, eta or old_eta
            held.static = (info, destination, eta)
            return
        if held and held.static:
            old, old_destination, old_eta = held.static
            info = old.model_copy(update=info.model_dump(exclude_none=True))
            destination, eta = destination or old_destination, eta or old_eta
        self._vessel(info, destination, eta)
        if held := self.held.pop(mmsi, None):
            if held.position:
                self._position(held.position, self.vessels[mmsi])

    def _vessel(self, info: VesselStatic, destination: str | None, eta: str | None) -> None:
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

    def _feed_stay(
        self, mmsi: int, ts: datetime, lat: float, lon: float, sog: float | None, nav: int | None,
    ) -> None:
        machine = self.stays.get(mmsi)
        if machine is None:
            vessel = self.vessels.get(mmsi)
            machine = self.stays[mmsi] = VesselDrift(
                self.drift_config, mmsi,
                vessel.length_m if vessel else None, vessel.ais_ship_type if vessel else None,
            )  # fmt: skip
        machine.feed((ts, lat, lon, sog, None, None, nav, ""))
        machine.discard_output()

    def stay(self, mmsi: int) -> dict:
        """Type and centre of the stay the vessel is in now, as API fields (None if none)."""
        machine = self.stays.get(mmsi)
        current = machine.current_stay() if machine else None
        if current is None:
            return {"stay_type": None, "stay_latitude": None, "stay_longitude": None}
        lat, lon, kind = current
        return {"stay_type": kind, "stay_latitude": round(lat, 6), "stay_longitude": round(lon, 6)}

    def cleaned_track(self, mmsi: int) -> list[TrackPoint]:
        """The 24 h track with jumps dropped and every stay drawn at its centre."""
        track = self.tracks.get(mmsi)
        if not track:
            return []
        vessel = self.vessels.get(mmsi)
        rows = track.rows(_micros(self.now() - TRACK_WINDOW))
        return [
            TrackPoint(ts, lon, lat, sog)
            for ts, lat, lon, sog in clean_track(
                rows, self.drift_config,
                vessel.length_m if vessel else None, vessel.ais_ship_type if vessel else None,
            )
        ]  # fmt: skip

    def now(self) -> datetime:
        """The wall clock, or the replay clock when replaying history."""
        return self._track_time if self.historical else datetime.now(UTC)

    def track(self, mmsi: int) -> list[TrackPoint]:
        track = self.tracks.get(mmsi)
        return track.points(_micros(self.now() - TRACK_WINDOW)) if track else []
