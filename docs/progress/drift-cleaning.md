# Silver/Gold stationary-drift cleaning

Bronze (`ais_positions`) is read-only input. `python -m app.db.drift_pipeline` (`make clean-drift`)
builds `silver_ais_positions` (compressed track), `gold_stationary_stays` (one row per stay),
plus `silver_checkpoints` and `silver_stay_state` (carry-over per window boundary). Tables are
created by the job (`app/db/silver_gold.sql`), not by `migrations.sql`. Thresholds live in
`DriftConfig` (`app/engines/drift.py`, `DRIFT_*` env overrides).

- Teleports: SQL window functions flag a ping with >50 kn on both legs whose neighbours are
  within 50 kn of each other; dropped from Silver, counted in the run stats.
- Stay: running-centroid radius (berth <=50 m, anchorage <= max(150 m, 3 x length), 350 m if
  unknown, service ship types 25 m), SOG <0.5 kn to start / <1.0 to continue (or unavailable),
  net implied speed over >=300 s below 0.8 kn, >=10 min dwell, gaps over 12 h end a stay.
- Silver keeps arrival, departure and optional heartbeat pings with `collapsed_ping_count`
  (all raw pings in the stay), centroid, `max_drift_m`, `stop_type`.
- Open stays and unconfirmed candidates are stored in `silver_stay_state` at each window end, so
  midnight or batch cutoffs never split a stay. Rerunning a window rewinds to its start and
  recomputes; rerunning earlier than the watermark needs `--rewind`.
- Changing thresholds requires rebuilding from an early checkpoint (`--rewind`).
