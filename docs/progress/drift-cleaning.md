# Silver/Gold stationary-drift cleaning

Bronze (`ais_positions`) is read-only input. `python -m app.db.drift_pipeline` (`make clean-drift`)
builds `silver_ais_positions` (compressed track), `gold_stationary_stays` (one row per stay),
plus `silver_checkpoints` and `silver_stay_state` (carry-over per window boundary). Tables are
created by the job (`app/db/silver_gold.sql`), not by `migrations.sql`. Thresholds live in
`DriftConfig` (`app/engines/drift.py`, `DRIFT_*` env overrides).

- Teleports: SQL window functions flag a ping with >50 kn on both legs whose neighbours are
  within 50 kn of each other; dropped from Silver, counted in the run stats.
- Stay: running-centroid radius (anchorage <= max(150 m, 3 x length), 350 m if unknown,
  service ship types 25 m), SOG <0.5 kn to start / <1.0 to continue (or unavailable), net
  implied speed over >=300 s below 0.8 kn, >=10 min dwell, gaps over 12 h end a stay.
- Stop type: the AIS navigational status most of the stay's pings reported (1 at anchor ->
  anchorage, 5 moored -> berth), otherwise berth if the swing stayed within 50 m.
- Silver keeps arrival, departure and optional heartbeat pings with `collapsed_ping_count`
  (all raw pings in the stay), centroid, `max_drift_m`, `stop_type`.
- Open stays and unconfirmed candidates are stored in `silver_stay_state` at each window end, so
  midnight or batch cutoffs never split a stay. Rerunning a window rewinds to its start and
  recomputes; rerunning earlier than the watermark needs `--rewind`.
- Changing thresholds requires rebuilding from an early checkpoint (`--rewind`). A change that
  alters stays already derived raises `STAY_RULES` (`app/engines/drift.py`): the Silver/Gold
  job then rebuilds Silver, the stays and `fact_stay` once (`apply_stay_rules` in
  `app/db/gold.py`, recorded in `silver_rules`), reading hours that left the hot buffer back
  from the lake.

## A stay ends when the vessel leaves its area (rules version 2, release 0.2.0)

Inside a confirmed stay, every ping the stay does not admit (too fast, implied speed too high,
or outside the spatial gate) is held. If the vessel comes back to rest inside the area, the
held pings were strays: they are dropped from Silver, counted in `silver_checkpoints.strays`,
and the stay continues; its swing and ping count ignore them. The departure is confirmed by
two held pings in a row outside the spatial gate, a gap over 12 h, or moving for longer than
`departure_confirm_s` (30 min). The stay then closes at its last admitted ping and the first
held ping is the first underway ping, so departure time and distance are those of the move.
Held pings at a window end are carried in `silver_stay_state.suspect` (a JSON list).
Unconfirmed candidates are not tolerant. `DRIFT_STRAY_TOLERANCE=false` makes the first ping
not admitted a departure.

While every held ping reports at anchor (1) or moored (5), only leaving the area or a gap
confirm the departure, and those leading held pings inside the area are kept in the stay: a
ship swinging round its anchor reports 1 to 1.5 kn for hours without going anywhere. A status
left on "moored" while leaving therefore delays the departure by at most the time it takes to
cross the stay's own area. The status never starts a stay.

Rules version 1 (0.1.0) held only one ping and treated any two non-admitted pings in a row as a
departure, so reported speed alone split stays. Measured on the 16 December copy (14.1 million
Bronze rows, 14 Dec 10:00 to 16 Dec 10:00 UTC):

| | Version 1 | Version 2 |
| --- | ---: | ---: |
| Stays | 54,571 | 52,854 |
| Splits where the ship never left the area (gap pings and next centroid within its radius, next stay within 12 h) | 1,821 | 297 |
| "At anchor" reports below 2 kn outside any stay | 19,788 of 275,129 | 8,404 |
| Stays whose type disagrees with the status most of their pings reported | 3,478 | 2 |
| IKARIA ANGEL (MMSI 357321000), at anchor 14 Dec 17:39 to 16 Dec 09:58 | 6 stays | 1 stay |

Of the 52,763 stays both versions found, 49,105 keep the same departure time; 1,200 end later
because a split piece was merged back, and 2,449 end a median 4.3 minutes later because their
last reports said moored or at anchor inside the area. The remaining 297 splits follow the
rules: canal ferries crossing about 190 m, and service vessels drifting out of their 25 m
radius. Known cost: a stay still open at the end of data keeps its newest held pings unresolved
until the next ping arrives, so `departed_at` of an open stay can lag.

## Live stays (release 0.3.0)

`LiveStore` runs a `VesselDrift` per vessel on the thinned 24 h track (one point per 30 s), fed
when a fix becomes the newest track point and during hydration. `current_stay()` gives the
centre and type of a confirmed stay while no held ping is outside the area; the API sends it as
`stay_type`, `stay_latitude`, `stay_longitude`, and the map draws the vessel there.
`clean_track` (`app/engines/drift.py`) runs the same rules over a track on request (single-ping
jumps dropped by the `WINDOW_SQL` rule, each stay at its final centre) for `cleaned_track`.
Differences from Silver: the live input is thinned to 30 s and the jump filter cannot see the
next ping, so a live stay can differ slightly from the Silver stay of the same hours. Measured on
the 16 December copy: hydration 24 s to 35 s, +40 MB; 11,998 of 21,410 tracked vessels in a stay;
0.6 ms per cleaned track.
