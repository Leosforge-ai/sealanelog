from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import product
from math import cos, floor, radians, sin

from pydantic import Field
from pydantic_settings import BaseSettings

from app.config import Settings
from app.geo import EARTH_RADIUS_M, distance_m
from app.schemas import Port, PortCall, VesselLatestState, VesselPosition

EXIT_MULTIPLIER = 1.25
NEIGHBORS = tuple(product((-1, 0, 1), repeat=3))


class PortCallSettings(BaseSettings):
    model_config = Settings.model_config

    port_call_min_dwell_min: float = Field(default=15, gt=0, allow_inf_nan=False)


class PortIndex:
    def __init__(self, ports: Iterable[Port]):
        self.by_id = {port.port_id: port for port in ports}
        self.max_radius = max((port.geofence_radius_m for port in self.by_id.values()), default=0)
        self.cell_size = max(self.max_radius, 1) / EARTH_RADIUS_M
        self.cells: dict[tuple[int, int, int], list[Port]] = defaultdict(list)
        for port in self.by_id.values():
            self.cells[self._cell(port)].append(port)

    def _cell(self, point: Port | VesselPosition) -> tuple[int, int, int]:
        # A spherical grid has no seam at the antimeridian and no narrow polar cells.
        lat = radians(point.latitude)
        lon = radians(point.longitude)
        return (
            floor(cos(lat) * cos(lon) / self.cell_size),
            floor(cos(lat) * sin(lon) / self.cell_size),
            floor(sin(lat) / self.cell_size),
        )

    def nearest(self, position: VesselPosition) -> tuple[Port, float] | None:
        """Find the nearest port within the largest indexed geofence radius."""
        x, y, z = self._cell(position)
        candidates = (
            (distance_m(position, port), port.port_id, port)
            for dx, dy, dz in NEIGHBORS
            for port in self.cells.get((x + dx, y + dy, z + dz), ())
        )
        nearest = min(candidates, default=None)
        if nearest and nearest[0] <= self.max_radius:
            meters, _, port = nearest
            return port, meters
        return None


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
        settings: PortCallSettings | None = None,
        latest: Iterable[VesselLatestState] = (),
        open_calls: Iterable[PortCall] = (),
    ):
        self.index = PortIndex(ports)
        self.min_dwell = timedelta(minutes=(settings or PortCallSettings()).port_call_min_dwell_min)
        calls = {
            (call.mmsi, call.port_id): call
            for call in sorted(open_calls, key=lambda call: call.arrival_ts)
            if call.departure_ts is None and call.detection_source == "LOCAL_GEOFENCE"
        }
        self.tracks: dict[int, VesselTrack] = {}
        for point in latest:
            if point.port_state == "UNDERWAY" or point.current_port_id not in self.index.by_id:
                point = point.model_copy(update={"current_port_id": None, "port_state": "UNDERWAY"})
            call = None
            if point.port_state == "BERTHED":
                call = calls.get((point.mmsi, point.current_port_id))
                if call is None:
                    point = point.model_copy(update={"port_state": "APPROACHING"})
            self.tracks[point.mmsi] = VesselTrack(point, open_call=call)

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
            if nearest and nearest[1] < nearest[0].geofence_radius_m:
                port_id = nearest[0].port_id
                state = "APPROACHING"
                track.slow_since = position.ts if is_slow(position) else None
        else:
            assert port_id is not None
            port = self.index.by_id[port_id]
            meters = distance_m(position, port)
            outside_exit = meters > port.geofence_radius_m * EXIT_MULTIPLIER
            if state == "APPROACHING":
                if meters < port.geofence_radius_m and is_slow(position):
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
