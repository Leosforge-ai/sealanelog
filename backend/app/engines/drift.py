"""Stationary-drift detection: one vessel's pings in, Silver rows and Gold stays out.

This is a pure state machine with no database access, so the batched pipeline in
``app.db.drift_pipeline`` can resume it across window boundaries via ``to_state``.

A *stay* is a run of pings that stays inside a spatial gate around its running centroid, with
a slow reported speed (or none) and a slow implied speed, for at least ``min_dwell_s``.
Interior pings of a confirmed stay are dropped; the first ping (arrival), last ping
(departure) and optional heartbeats are kept with the stay's metadata.

Once a stay is confirmed it ends when the vessel leaves its area, not when it reports speed:
moving pings inside the area are held, and dropped as interior if the vessel comes to rest
again. A ship that reports at anchor or moored while it swings round its anchor or works at
its berth is held for as long as it stays inside the area (see ``departure_confirm_s``).
"""

import json
from dataclasses import dataclass, field
from datetime import datetime
from math import asin, cos, hypot, radians, sin, sqrt

from pydantic_settings import BaseSettings, SettingsConfigDict

M_PER_DEG = 111_195.0  # 2 * pi * mean Earth radius / 360, matching app.geo
KN_PER_MS = 1 / 0.514444
SOG_UNAVAILABLE_KN = 102.3

# AIS ship types doing low-speed work around ports: fishing is excluded on purpose.
# 31/32 tow, 33 dredging, 34 diving, 50 pilot, 51 SAR, 52 tug, 53 port tender,
# 54 anti-pollution, 55 law enforcement, 58 medical transport.
SERVICE_SHIP_TYPES = frozenset({31, 32, 33, 34, 50, 51, 52, 53, 54, 55, 58})
# The version of the rules below. Raise it when a change alters stays already derived: the
# Silver/Gold job then rebuilds Silver, the stays and fact_stay once (app.db.gold).
# 1: 0.1.0. 2: 0.2.0, a stay ends when the vessel leaves its area; the status holds and names it.
STAY_RULES = 2
# AIS navigational status that declares the vessel stationary, and the stop it names.
HELD_NAV_STATUS = {1: "anchorage", 5: "berth"}  # 1 at anchor, 5 moored


class DriftConfig(BaseSettings):
    """Every threshold in one place; override with DRIFT_* environment variables."""

    model_config = SettingsConfigDict(env_prefix="DRIFT_", extra="ignore")

    # Pre-filter: a lone ping implying more than this and snapping back is a GPS glitch.
    teleport_speed_kn: float = 50.0
    teleport_min_jump_m: float = 500.0
    # Speed gate. Starting a stay needs a tighter SOG than continuing one (hysteresis).
    sog_start_kn: float = 0.5
    sog_continue_kn: float = 1.0
    # Net displacement over at least this baseline must stay below the implied speed cap,
    # which catches transponders stuck on 0.0 and gives meaning to 102.3 (unavailable).
    implied_baseline_s: float = 300.0
    implied_max_kn: float = 0.8
    # Spatial gate, measured from the running centroid (and 2R from the first ping).
    berth_radius_m: float = 50.0
    anchorage_min_radius_m: float = 150.0
    anchorage_length_factor: float = 3.0
    anchorage_max_radius_m: float = 1500.0
    anchorage_fallback_radius_m: float = 350.0
    service_radius_m: float = 25.0
    min_dwell_s: float = 600.0
    # Departure confirmation inside a confirmed stay. Pings the stay does not admit are held:
    # if the vessel comes back to rest inside the area they were strays (dropped, the stay
    # continues). Two pings in a row outside the spatial gate, a gap over max_gap_s, or
    # moving for longer than departure_confirm_s confirm the departure, and the first held
    # ping is kept as the first underway ping. Off, the first ping not admitted departs.
    # While every held ping reports at anchor or moored, only leaving the area or a gap
    # confirm it, and those pings stay in the stay: a swinging ship makes 1-1.5 kn for hours
    # without going anywhere. The status never starts a stay.
    stray_tolerance: bool = True
    departure_confirm_s: float = 1800.0
    # A gap longer than this ends a stay at its last ping instead of bridging it.
    max_gap_s: float = 12 * 3600.0
    # Keep a presence ping inside long stays; 0 disables.
    heartbeat_s: float = 6 * 3600.0
    # Pings this far past a window end are read only to judge the last pings for glitches.
    teleport_lead_s: float = 600.0

    def radius_m(self, length_m: float | None, ship_type: int | None) -> tuple[float, bool]:
        """Admission radius and whether the vessel is a service vessel."""
        if ship_type in SERVICE_SHIP_TYPES:
            return self.service_radius_m, True
        if not length_m or length_m <= 0:
            return self.anchorage_fallback_radius_m, False
        radius = max(self.anchorage_min_radius_m, self.anchorage_length_factor * length_m)
        return min(radius, self.anchorage_max_radius_m), False


# ts, lat, lon, sog, cog, heading, nav_status, source
Ping = tuple[datetime, float, float, float | None, float | None, float | None, int | None, str]

SILVER_COLUMNS = (
    "mmsi", "ts", "latitude", "longitude", "sog_knots", "cog_deg", "heading_deg", "nav_status",
    "source", "record_kind", "stay_entered_at", "collapsed_ping_count", "centroid_lat",
    "centroid_lon", "max_drift_m", "stop_type",
)  # fmt: skip
GOLD_COLUMNS = (
    "mmsi", "entered_at", "departed_at", "duration_s", "centroid_lat", "centroid_lon",
    "max_swing_m", "ping_count", "stay_type", "is_open", "port_id", "anchorage_id", "h3_cell",
)  # fmt: skip


def _ping_json(ping: Ping) -> list:
    return [ping[0].isoformat(), *ping[1:]]


def _ping_from_json(raw: list) -> Ping:
    return (datetime.fromisoformat(raw[0]), *raw[1:])  # type: ignore[return-value]


def _sog_known(sog: float | None) -> bool:
    return sog is not None and 0 <= sog < SOG_UNAVAILABLE_KN


@dataclass
class VesselDrift:
    config: DriftConfig
    mmsi: int
    length_m: float | None = None
    ship_type: int | None = None

    phase: str | None = None  # None | 'pending' | 'stay'
    first: Ping | None = None
    last: Ping | None = None
    count: int = 0
    sum_e: float = 0.0
    sum_n: float = 0.0
    max_drift: float = 0.0
    radius: float = 0.0
    service: bool = False
    ref: tuple[datetime, float, float] | None = None
    last_emit: datetime | None = None
    pending: list[Ping] = field(default_factory=list)
    # The newest accepted ping, even outside a stay, used as teleport context.
    context: tuple[datetime, float, float] | None = None
    # Pings not admitted by the confirmed stay, held until the departure is confirmed or the
    # vessel is back at rest; outside_run counts the newest of them outside the spatial gate.
    suspects: list[Ping] = field(default_factory=list)
    outside_run: int = 0
    suspects_held: bool = True  # every held ping reports at anchor or moored
    strays: int = 0
    # Pings of the current stay that reported at anchor / moored.
    nav_anchor: int = 0
    nav_moored: int = 0

    silver: list[tuple] = field(default_factory=list)
    gold: list[tuple] = field(default_factory=list)
    meta: dict[tuple[int, datetime], tuple] = field(default_factory=dict)
    kinds: list[tuple] = field(default_factory=list)
    stays_closed: int = 0
    underway: int = 0

    # --- geometry -------------------------------------------------------------------------

    def _offset(self, lat: float, lon: float) -> tuple[float, float]:
        origin = self.first
        dlon = (lon - origin[2] + 180.0) % 360.0 - 180.0
        return (
            dlon * M_PER_DEG * cos(radians(origin[1])),
            (lat - origin[1]) * M_PER_DEG,
        )

    def _centroid(self) -> tuple[float, float]:
        n = self.count
        lat = self.first[1] + self.sum_n / n / M_PER_DEG
        scale = M_PER_DEG * max(cos(radians(self.first[1])), 1e-6)
        lon = (self.first[2] + self.sum_e / n / scale + 180.0) % 360.0 - 180.0
        return lat, lon

    def _stop_type(self) -> str:
        """The status most pings reported, else the swing: GPS jitter at a berth can exceed
        the berth radius, and a ship on a short anchor chain can stay inside it."""
        if 2 * self.nav_anchor > self.count:
            return "anchorage"
        if 2 * self.nav_moored > self.count:
            return "berth"
        if self.service:
            return "berth"
        return "berth" if self.max_drift <= self.config.berth_radius_m else "anchorage"

    def _count_nav(self, ping: Ping) -> None:
        kind = HELD_NAV_STATUS.get(ping[6])
        self.nav_anchor += kind == "anchorage"
        self.nav_moored += kind == "berth"

    # --- gates ----------------------------------------------------------------------------

    def _can_start(self, ping: Ping) -> bool:
        sog = ping[3]
        return not _sog_known(sog) or sog < self.config.sog_start_kn

    def _gap(self, ping: Ping) -> bool:
        return (ping[0] - self.last[0]).total_seconds() > self.config.max_gap_s

    def _inside(self, east: float, north: float) -> bool:
        """The spatial gate: within 2R of the first ping and R of the running centroid."""
        if hypot(east, north) > 2 * self.radius:
            return False
        centroid_distance = hypot(east - self.sum_e / self.count, north - self.sum_n / self.count)
        return centroid_distance <= self.radius

    def _admits(self, ping: Ping) -> bool:
        cfg = self.config
        if self._gap(ping):
            return False
        east, north = self._offset(ping[1], ping[2])
        if not self._inside(east, north):
            return False
        if _sog_known(ping[3]) and ping[3] >= cfg.sog_continue_kn:
            return False
        dt = (ping[0] - self.ref[0]).total_seconds()
        if dt >= cfg.implied_baseline_s:
            distance = hypot(east - self.ref[1], north - self.ref[2])
            if distance / dt * KN_PER_MS > cfg.implied_max_kn:
                return False
        return True

    # --- emission -------------------------------------------------------------------------

    def _row(self, ping: Ping, kind: str, with_stay: bool) -> tuple:
        extra: tuple = (None,) * 6
        if with_stay:
            lat, lon = self._centroid()
            extra = (
                self.first[0], self.count, lat, lon, round(self.max_drift, 2), self._stop_type()
            )
        return (self.mmsi, ping[0], ping[1], ping[2], ping[3], ping[4], ping[5], ping[6],
                ping[7], kind, *extra)  # fmt: skip

    def _emit_underway(self, ping: Ping) -> None:
        self.silver.append(self._row(ping, "underway", False))
        self.underway += 1

    def _record_meta(self) -> None:
        lat, lon = self._centroid()
        self.meta[(self.mmsi, self.first[0])] = (
            self.count, lat, lon, round(self.max_drift, 2), self._stop_type()
        )  # fmt: skip

    def _gold_row(self, is_open: bool) -> tuple:
        lat, lon = self._centroid()
        return (
            self.mmsi, self.first[0], self.last[0],
            (self.last[0] - self.first[0]).total_seconds(), lat, lon,
            round(self.max_drift, 2), self.count, self._stop_type(), is_open, None, None, None,
        )  # fmt: skip

    def _heartbeat(self, ping: Ping) -> None:
        interval = self.config.heartbeat_s
        if interval > 0 and (ping[0] - self.last_emit).total_seconds() >= interval:
            self.silver.append(self._row(ping, "heartbeat", True))
            self.last_emit = ping[0]

    # --- transitions ----------------------------------------------------------------------

    def _begin(self, ping: Ping) -> None:
        self.phase = "pending"
        self.first = self.last = ping
        self.count = 1
        self.sum_e = self.sum_n = self.max_drift = 0.0
        self.nav_anchor = self.nav_moored = 0
        self._count_nav(ping)
        self.radius, self.service = self.config.radius_m(self.length_m, self.ship_type)
        self.ref = (ping[0], 0.0, 0.0)
        self.last_emit = ping[0]
        self.pending = [ping]

    def _join(self, ping: Ping) -> None:
        east, north = self._offset(ping[1], ping[2])
        drift = hypot(east - self.sum_e / self.count, north - self.sum_n / self.count)
        self.max_drift = max(self.max_drift, drift)
        self.count += 1
        self._count_nav(ping)
        self.sum_e += east
        self.sum_n += north
        if (ping[0] - self.ref[0]).total_seconds() >= self.config.implied_baseline_s:
            self.ref = (ping[0], east, north)
        self.last = ping
        if self.phase == "pending":
            self.pending.append(ping)
            if (ping[0] - self.first[0]).total_seconds() >= self.config.min_dwell_s:
                self._confirm()
        else:
            self._heartbeat(ping)

    def _confirm(self) -> None:
        self.phase = "stay"
        self.silver.append(self._row(self.first, "arrival", True))
        for ping in self.pending[1:]:
            self._heartbeat(ping)
        self.pending = []

    def _close(self) -> None:
        """Finish the current stay or give back its pings as underway."""
        if self.phase == "pending":
            for ping in self.pending:
                self._emit_underway(ping)
        elif self.phase == "stay":
            if self.last[0] != self.first[0]:
                if self.last_emit == self.last[0]:
                    self.kinds.append((self.mmsi, self.last[0], "departure"))
                else:
                    self.silver.append(self._row(self.last, "departure", True))
            self._record_meta()
            self.gold.append(self._gold_row(False))
            self.stays_closed += 1
        self.phase = None
        self.first = self.last = self.ref = self.last_emit = None
        self.pending = []

    def _hold(self, ping: Ping) -> None:
        """Hold a ping the confirmed stay does not admit; end the stay once the held pings
        confirm the departure. A gap ends it at once, at its last ping."""
        if self._gap(ping):
            self._release()
            self._place(ping)
            return
        inside = self._inside(*self._offset(ping[1], ping[2]))
        self.outside_run = 0 if inside else self.outside_run + 1
        self.suspects_held = (not self.suspects or self.suspects_held) and (
            ping[6] in HELD_NAV_STATUS
        )
        self.suspects.append(ping)
        moving_s = (ping[0] - self.suspects[0][0]).total_seconds()
        limit = self.config.max_gap_s if self.suspects_held else self.config.departure_confirm_s
        if self.outside_run >= 2 or moving_s > limit:
            self._release()

    def _release(self) -> None:
        """Close the stay and place the held pings after it. Leading held pings that report at
        anchor or moored inside the area still belong to the stay: a ship swings until it
        weighs anchor, and a status left on "moored" delays the departure by at most the time
        it takes to cross its own area."""
        held, self.suspects, self.outside_run = self.suspects, [], 0
        kept = 0  # judged against the area as it was before the vessel moved
        for suspect in held:
            if suspect[6] not in HELD_NAV_STATUS or self._gap(suspect):
                break
            if not self._inside(*self._offset(suspect[1], suspect[2])):
                break
            kept += 1
        for suspect in held[:kept]:
            self._join(suspect)
        self._close()
        for suspect in held[kept:]:
            self._place(suspect)

    def feed(self, ping: Ping) -> None:
        """Consume one non-glitch ping; pings must arrive in time order."""
        self.context = (ping[0], ping[1], ping[2])
        if not self.suspects:
            self._place(ping)
        elif self._admits(ping):  # back at rest inside the area: the held pings were strays
            self.strays += len(self.suspects)
            self.suspects, self.outside_run = [], 0
            self._join(ping)
        else:
            self._hold(ping)

    def _place(self, ping: Ping) -> None:
        while True:
            if self.phase is None:
                if self._can_start(ping):
                    self._begin(ping)
                else:
                    self._emit_underway(ping)
                return
            if self._admits(ping):
                self._join(ping)
                return
            if self.config.stray_tolerance and self.phase == "stay":
                self._hold(ping)
                return
            self._close()

    def finish_window(self, window_end: datetime, *, context_s: float = 3600.0) -> dict | None:
        """Close what has gone silent and return the state to carry, or None if nothing."""
        if self.phase and (window_end - self.last[0]).total_seconds() > self.config.max_gap_s:
            self._release()
        if self.phase == "stay":
            self._record_meta()
            self.gold.append(self._gold_row(True))
        keep_context = (
            self.context is not None
            and (window_end - self.context[0]).total_seconds() <= context_s
        )
        if not self.phase and not keep_context:
            return None
        state = {"mmsi": self.mmsi, "phase": self.phase}
        if self.context is not None:
            state |= dict(zip(("last_ts", "last_lat", "last_lon"), self.context, strict=True))
        if self.phase:
            state |= {
                "first_ts": self.first[0],
                "origin_lat": self.first[1],
                "origin_lon": self.first[2],
                "ping_count": self.count,
                "sum_east_m": self.sum_e,
                "sum_north_m": self.sum_n,
                "max_drift_m": self.max_drift,
                "nav_anchor": self.nav_anchor,
                "nav_moored": self.nav_moored,
                "radius_m": self.radius,
                "service": self.service,
                "ref_ts": self.ref[0],
                "ref_east_m": self.ref[1],
                "ref_north_m": self.ref[2],
                "last_emit_ts": self.last_emit,
                "last_ping": json.dumps(_ping_json(self.last)),
                "pending": json.dumps([_ping_json(p) for p in self.pending]),
            }
            if self.suspects:
                state["suspect"] = json.dumps([_ping_json(p) for p in self.suspects])
                state["suspect_ts"] = self.suspects[0][0]
        return state

    @classmethod
    def resume(
        cls,
        config: DriftConfig,
        mmsi: int,
        length_m: float | None,
        ship_type: int | None,
        state: dict | None,
    ) -> "VesselDrift":
        machine = cls(config, mmsi, length_m, ship_type)
        if not state:
            return machine
        if state["last_ts"] is not None:
            machine.context = (state["last_ts"], state["last_lat"], state["last_lon"])
        if state["phase"]:
            machine.phase = state["phase"]
            machine.last = _ping_from_json(json.loads(state["last_ping"]))
            machine.pending = [_ping_from_json(p) for p in json.loads(state["pending"] or "[]")]
            # The origin is the first ping; its offsets are zero by construction, so only
            # the coordinates and time are needed to reproduce every later offset.
            machine.first = (
                state["first_ts"], state["origin_lat"], state["origin_lon"],
                None, None, None, None, "",
            )  # fmt: skip
            if machine.pending:
                machine.first = machine.pending[0]
            machine.count = state["ping_count"]
            machine.sum_e = state["sum_east_m"]
            machine.sum_n = state["sum_north_m"]
            machine.max_drift = state["max_drift_m"]
            machine.nav_anchor = state.get("nav_anchor") or 0
            machine.nav_moored = state.get("nav_moored") or 0
            machine.radius = state["radius_m"]
            machine.service = state["service"]
            machine.ref = (state["ref_ts"], state["ref_east_m"], state["ref_north_m"])
            machine.last_emit = state["last_emit_ts"]
            if state.get("suspect"):
                held = json.loads(state["suspect"])
                if held and isinstance(held[0], str):  # one ping, as stored before 0.2.0
                    held = [held]
                machine.suspects = [_ping_from_json(p) for p in held]
                machine.suspects_held = all(p[6] in HELD_NAV_STATUS for p in machine.suspects)
                # The stay's geometry is frozen while pings are held, so the run is exact.
                for suspect in machine.suspects:
                    inside = machine._inside(*machine._offset(suspect[1], suspect[2]))
                    machine.outside_run = 0 if inside else machine.outside_run + 1
        return machine

    def drain(self) -> tuple[list[tuple], list[tuple]]:
        silver, gold = self.silver, self.gold
        self.silver, self.gold = [], []
        return silver, gold

    def current_stay(self) -> tuple[float, float, str] | None:
        """Centre and type of the confirmed stay the vessel is in now; None while it is
        underway, only a candidate, or has a held ping outside the area."""
        if self.phase != "stay" or self.outside_run:
            return None
        lat, lon = self._centroid()
        return lat, lon, self._stop_type()

    def discard_output(self) -> None:
        """Drop the rows a live machine produced; it is only asked for ``current_stay``."""
        self.silver.clear()
        self.gold.clear()
        self.meta.clear()
        self.kinds.clear()


# ts, lat, lon, sog, nav_status
TrackRow = tuple[datetime, float, float, float | None, int | None]


def _distance_m(a: TrackRow, b: TrackRow) -> float:
    h = sin(radians(b[1] - a[1]) / 2) ** 2 + cos(radians(a[1])) * cos(radians(b[1])) * sin(
        radians(b[2] - a[2]) / 2
    ) ** 2
    return 2 * 6_371_008.8 * asin(min(1.0, sqrt(h)))


def _teleports(rows: list[TrackRow], config: DriftConfig) -> set[int]:
    """Single-ping jumps, by the rule of the Silver pipeline (``WINDOW_SQL``)."""
    limit = config.teleport_speed_kn / KN_PER_MS
    jumps = set()
    for i in range(1, len(rows) - 1):
        prev, here, nxt = rows[i - 1], rows[i], rows[i + 1]
        t_prev = (here[0] - prev[0]).total_seconds()
        t_next = (nxt[0] - here[0]).total_seconds()
        if t_prev <= 0 or t_next <= 0:
            continue
        d_prev, d_next = _distance_m(prev, here), _distance_m(here, nxt)
        if (
            d_prev >= config.teleport_min_jump_m and d_next >= config.teleport_min_jump_m
            and d_prev / t_prev > limit and d_next / t_next > limit
            and _distance_m(prev, nxt) / (t_prev + t_next) <= limit
        ):  # fmt: skip
            jumps.add(i)
    return jumps


def clean_track(
    rows: list[TrackRow], config: DriftConfig, length_m: float | None, ship_type: int | None
) -> list[tuple[datetime, float, float, float | None]]:
    """A track as Silver draws it: jumps dropped and every stay at its centre.

    ``rows`` are one vessel's positions in time order. Returns (ts, lat, lon, sog); the pings of
    a stay (arrival, heartbeats, departure, and the newest ping of a stay still open) are moved
    to the stay's final centre, so swinging at anchor or GPS jitter at a berth draw no path.
    """
    machine = VesselDrift(config, 0, length_m, ship_type)
    jumps = _teleports(rows, config)
    for index, (ts, lat, lon, sog, nav) in enumerate(rows):
        if index not in jumps:
            machine.feed((ts, lat, lon, sog, None, None, nav, ""))
    if not rows:
        return []
    machine.finish_window(rows[-1][0])
    tail: list[tuple] = []
    held = machine.suspects
    if machine.current_stay():  # still in the stay: held pings inside the area are drawn there
        tail.append(machine._row(held[-1] if held else machine.last, "heartbeat", True))
        held = []
    elif machine.phase == "stay":
        tail.append(machine._row(machine.last, "heartbeat", True))
    tail.extend(machine._row(p, "underway", False) for p in machine.pending + held)
    silver, _ = machine.drain()
    centres = {entered: (lat, lon) for (_, entered), (_, lat, lon, *_) in machine.meta.items()}
    out = {}
    for row in [*silver, *tail]:
        ts, lat, lon, sog, entered = row[1], row[2], row[3], row[4], row[10]
        if entered is not None:
            lat, lon = centres.get(entered, (row[12], row[13]))
        out[ts] = (ts, lat, lon, sog)
    return [out[ts] for ts in sorted(out)]
