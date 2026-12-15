# Silver and Gold runbook

Decisions (2026-12-15): Bronze 30 days, Silver 90 days, Gold no fixed end (to be reviewed). Gold is a small star made of views.

| Layer | Tables | Kept |
| --- | --- | --- |
| Bronze | `ais_positions` (hot buffer 48 h, lake `ais/` 30 days) | 30 days |
| Silver | `silver_ais_positions` (cleaned track: drift removed, stays collapsed), `silver_stay_state`, `silver_checkpoints` | positions 90 days (`SILVER_RETENTION_DAYS`) |
| Gold | views `dim_vessel`, `dim_port`, `dim_source`, `fact_port_call`, `fact_stay`, `fact_voyage`, over `vessels`, `ports`, `port_calls`, `gold_stationary_stays`, `voyages` | no fixed end |

`dim_vessel` leaves out `owner_name`. `dim_source` carries `commercial_safe` per source, so rows from sources that are not cleared for commercial use (`openwaters_personal`) can be filtered out in a later, commercial project.

## What exists today

- The cleaning job (`app/db/drift_pipeline.py`) and the Gold views (`app/db/gold.py`) are built and tested, **off by default**. Production has no Silver or Gold tables yet.
- The removal purge (`make purge-blocklist`, `make block-mmsi`) now also deletes the vessel's rows from Silver and Gold, when those tables exist.
- Silver is pruned after 90 days by the job itself.
- Gold lives only in the local DuckDB file. It is not exported to the lake yet, so it is not backed up off the server. Add a Parquet export (for example `gold/` once a day) before relying on it.

## Before enabling (checklist)

1. Publish the privacy notice change below, in German and English, and update the About page "Coverage" section. Deploy first, enable second.
2. Back up `data/hot_buffer.duckdb` (stop the API briefly and copy the file).
3. Set `SILVER_GOLD_ENABLED=true` in `.env` and restart `sealanelog-api`. The first run processes the hot buffer (about 48 hours of Bronze) and then continues every `SILVER_GOLD_INTERVAL_MIN` minutes. Run it more often than every 48 hours, or Bronze rows leave the hot buffer unprocessed.
4. Check the log for `Silver/Gold run`, then query the views, for example `SELECT count(*) FROM fact_stay`.

## Notice text to publish when enabling

English: "Raw positions are deleted after 30 days. Cleaned positions (with drift removed) are kept for 90 days. Derived records (stays, port calls and voyages) are kept without a fixed end. Any vessel can be removed on request."

German: "Rohpositionen werden nach 30 Tagen gelöscht. Bereinigte Positionen (ohne Positionsrauschen) werden 90 Tage aufbewahrt. Abgeleitete Datensätze (Liegezeiten, Hafenanläufe und Reisen) werden ohne feste Frist aufbewahrt. Jedes Schiff kann auf Anfrage entfernt werden."

Also change the "Retention" sections (12 in the privacy notice) and the README sentence on retention.

## Open points

- Gold retention is "no fixed end" for now. Review it when the second project starts, and again if sources or rules change.
- Vessel attributes (name, flag, class) are the current ones; an old call shows today's name. A history table is only needed if that matters.
