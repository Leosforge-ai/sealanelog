from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from pydantic import Field
from pydantic_settings import BaseSettings

from app.config import Settings
from app.geo import Coordinates, SphereGrid, distance_m
from app.schemas import Port, PortCall, VesselLatestState, VesselPosition

EXIT_MULTIPLIER = 1.25


class PortCallSettings(BaseSettings):
    model_config = Settings.model_config

    port_call_min_dwell_min: float = Field(default=15, gt=0, allow_inf_nan=False)


@dataclass(frozen=True)
class PortZone:
    """One circle of a port's area: its geofence, or a terminal away from its reference point
    (see ``app.ingestion.port_berths``)."""

    port_id: str
    latitude: float
    longitude: float
    radius_m: float


class PortIndex:
    def __init__(self, ports: Iterable[Port], zones: Iterable[PortZone] = ()):
        self.by_id = {port.port_id: port for port in ports}
        self.areas: dict[str, list[PortZone]] = {
            port.port_id: [
                PortZone(port.port_id, port.latitude, port.longitude, port.geofence_radius_m)
            ]
            for port in self.by_id.values()
        }
        for zone in zones:
            if zone.port_id in self.areas:
                self.areas[zone.port_id].append(zone)
        every = [zone for areas in self.areas.values() for zone in areas]
        self.max_radius = max((zone.radius_m for zone in every), default=0)
        self.grid: SphereGrid[PortZone] = SphereGrid(self.max_radius)
        for zone in every:
            self.grid.add(zone.latitude, zone.longitude, zone)

    def nearest(self, position: Coordinates) -> tuple[Port, float] | None:
        """The port with an area around the position; of several, the nearest area centre."""
        nearest = min(
            (
                (meters, zone.port_id)
                for zone in self.grid.near(position.latitude, position.longitude)
                if (meters := distance_m(position, zone)) < zone.radius_m
            ),
            default=None,
        )
        if nearest is None:
            return None
        meters, port_id = nearest
        return self.by_id[port_id], meters

    def inside(self, port_id: str, position: Coordinates, factor: float = 1.0) -> bool:
        return any(
            distance_m(position, zone) < zone.radius_m * factor for zone in self.areas[port_id]
        )


@dataclass
class VesselTrack:
    latest: VesselLatestState
    slow_since: datetime | None = None
    open_call: PortCall | None = None


def is_slow(position: VesselPosition) -> bool:
    return position.nav_status in (1, 5) or (
        position.sog_knots is not None and position.sog_knots <= 1.0
    )


class PortCallDetector:
    def __init__(
        self,
        ports: Iterable[Port],
        *,
        zones: Iterable[PortZone] = (),
        settings: PortCallSettings | None = None,
        latest: Iterable[VesselLatestState] = (),
        open_calls: Iterable[PortCall] = (),
        aliases: dict[str, str] | None = None,
    ):
        self.index = PortIndex(ports, zones)
        self.min_dwell = timedelta(minutes=(settings or PortCallSettings()).port_call_min_dwell_min)
        # A port row merged into another (app.ingestion.port_corrections.retired_aliases) is that
        # port now: a vessel berthed there stays berthed there, and its open call closes as usual.
        aliases = aliases or {}
        calls = {
            (call.mmsi, aliases.get(call.port_id, call.port_id)): call
            for call in sorted(open_calls, key=lambda call: call.arrival_ts)
            if call.departure_ts is None and call.detection_source == "LOCAL_GEOFENCE"
        }
        self.tracks: dict[int, VesselTrack] = {}
        for point in latest:
            if point.current_port_id in aliases:
                point = point.model_copy(
                    update={"current_port_id": aliases[point.current_port_id]})
            if point.port_state == "UNDERWAY" or point.current_port_id not in self.index.by_id:
                point = point.model_copy(update={"current_port_id": None, "port_state": "UNDERWAY"})
            call = None
            if point.port_state == "BERTHED":
                call = calls.get((point.mmsi, point.current_port_id))
                if call is None:
                    point = point.model_copy(update={"port_state": "APPROACHING"})
            self.tracks[point.mmsi] = VesselTrack(point, open_call=call)
        # An open call at a merged row whose vessel lost its berthed state resumes it: the
        # next move out of the port closes the call instead of leaving it open for ever.
        for (mmsi, port_id), call in calls.items():
            track = self.tracks.get(mmsi)
            if (call.port_id in aliases and port_id in self.index.by_id and track is not None
                    and track.open_call is None):
                track.latest = track.latest.model_copy(
                    update={"current_port_id": port_id, "port_state": "BERTHED"})
                track.open_call = call
                track.slow_since = None

    def observe(
        self, position: VesselPosition, *, imo: int | None = None
    ) -> tuple[VesselLatestState, PortCall | None]:
        """Return the vessel snapshot and any call row to insert or update."""
        track = self.tracks.get(position.mmsi)
        if track and position.ts <= track.latest.ts:
            return track.latest, None

        fields = position.model_dump(include=set(VesselPosition.model_fields))
        if track is None:
            track = VesselTrack(VesselLatestState(**fields))
            self.tracks[position.mmsi] = track
        snapshot = track.latest.model_copy(update=fields)
        state = snapshot.port_state
        port_id = snapshot.current_port_id
        event = None
        if state == "UNDERWAY":
            nearest = self.index.nearest(position)
            if nearest:
                port_id = nearest[0].port_id
                state = "APPROACHING"
                track.slow_since = position.ts if is_slow(position) else None
        else:
            assert port_id is not None
            inside = self.index.inside(port_id, position)
            if state == "APPROACHING" and not inside and (nearest := self.index.nearest(position)):
                # Past the edge of the port it approached and inside a neighbour's area: the
                # ship approaches the neighbour now, or a stop there would make no call.
                port_id, inside = nearest[0].port_id, True
                track.slow_since = None
            outside_exit = not self.index.inside(port_id, position, EXIT_MULTIPLIER)
            if state == "APPROACHING":
                if inside and is_slow(position):
                    track.slow_since = track.slow_since or position.ts
                    if position.ts - track.slow_since >= self.min_dwell:
                        arrival = track.slow_since
                        event = PortCall(
                            call_id=f"{position.mmsi}:{port_id}:{arrival.isoformat()}",
                            mmsi=position.mmsi,
                            imo=imo,
                            port_id=port_id,
                            arrival_ts=arrival,
                            detection_source="LOCAL_GEOFENCE",
                        )
                        track.open_call = event
                        track.slow_since = None
                        state = "BERTHED"
                else:
                    track.slow_since = None
                    if outside_exit:
                        state, port_id = "UNDERWAY", None
            elif outside_exit and position.sog_knots is not None and position.sog_knots >= 2.0:
                call = track.open_call
                assert call is not None
                event = call.model_copy(
                    update={
                        "departure_ts": position.ts,
                        "dwell_hours": (position.ts - call.arrival_ts).total_seconds() / 3600,
                    }
                )
                track.open_call = None
                state, port_id = "UNDERWAY", None

        track.latest = snapshot.model_copy(update={"current_port_id": port_id, "port_state": state})
        return track.latest, event
