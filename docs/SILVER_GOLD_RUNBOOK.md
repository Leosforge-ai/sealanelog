# Silver and Gold runbook

Decisions (2026-12-15): Bronze 30 days, Silver 90 days, Gold no fixed end (to be reviewed). Gold is a small star made of views.

| Layer | Tables | Kept |
| --- | --- | --- |
| Bronze | `ais_positions` (hot buffer 48 h, lake `ais/` 30 days) | 30 days |
| Silver | `silver_ais_positions` (cleaned track: drift removed, stays collapsed), `silver_stay_state`, `silver_checkpoints` | positions 90 days (`SILVER_RETENTION_DAYS`) |
| Gold | views `dim_vessel`, `dim_port`, `dim_source`, `fact_port_call`, `fact_stay`, `fact_voyage`, over `vessels`, `ports`, `port_calls`, `gold_stationary_stays`, `voyages` | no fixed end |

`dim_vessel` leaves out `owner_name`. `dim_source` carries `commercial_safe` per source, so rows from sources that are not cleared for commercial use (`openwaters_personal`) can be filtered out in a later, commercial project.

## Gold design, revised (2026-12-15; proposed, not built yet)

Diagram: `docs/diagrams/gold-star.png` (source `gold-star.mmd`).

- **Vessel history (SCD type 2).** A ship's identity is its IMO number; the MMSI changes when the flag changes and can be reused by another ship. `vessel_history` is an append-only log: a new row whenever the name, flag, call sign or category of a vessel changes (checked by the job). `dim_vessel` has one row per version (`vessel_key`, `valid_from`, `valid_to`, `is_current`), and every fact points to the version that was valid when the event happened.
- **Dated snapshots instead of live views.** Views change when the code or data is fixed, so Gold is built weekly into an immutable snapshot: Parquet files under `gold/snapshot=YYYY-MM-DD/` in the lake, plus a manifest row (`gold_snapshot`: built_at, data_through, row counts). A correction produces the next snapshot; old ones stay. The snapshots are also the Gold backup. After Bronze and Silver are pruned, the snapshot is the only copy of older events.
- **Silver prune guard.** Silver positions are deleted only if they are older than 90 days **and** a successful Gold snapshot already covers them (same idea as the Bronze rule: no deletion before the export is recorded).
- **Removal requests (when justified).** The purge also rewrites the affected snapshot files without that vessel, like it already does for raw lake partitions.

## Decisions added later the same day

- **Owner (companies only).** Companies such as Maersk or MSC may be tracked, natural persons may not. No current source provides owners: the 2025 THETIS-MRV public report has no owner or company column (its names are the verifiers). Owners stay empty until a licensed source is chosen. When one is added: store `owner_company` only when the name carries a legal-form marker (A/S, AG, GmbH, Ltd, SA, Pte, Inc and similar) and is not a sole-trader form (e.K., Einzelunternehmen); ambiguous names are left empty and listed for review. Changes go through `vessel_history` like any other attribute.
- **History starts when recording starts.** Bought historical data can later be loaded with back-dated `valid_from`, its own `dim_source` row and its own licence limits.
- **Gold changes only when legally required, and the index stays.** The default is a tombstone: identifying columns (MMSI, IMO, name, call sign, owner) are nulled, the keys (`vessel_key`, `call_id`, `voyage_id`, `stay_id`), the timing and the port stay, and a `redaction_id` points at the register. A tombstoned event is pseudonymised, not proven anonymous (time, port and distance could be matched against public AIS). A full row deletion is used when the request or the law calls for it. Bronze and Silver positions of the vessel are always deleted.
- **Silver prune.** Yes, with the snapshot guard described above.
- **Removal register.** A new append-only table `removal_requests` (request id, MMSI and IMO, received and decided dates, decision, justification category, how ownership was verified, redaction run). `mmsi_blocklist` keeps enforcing. Keep indefinitely: the blocked MMSI/IMO, the dates, the decision and the reason category, because dropping them would let the vessel come back in. Keep for a limited time only (suggestion: three years, the German regular limitation period): the requester's name and contact data and the free-text justification. Do not keep copies of proof-of-ownership documents; record only "verified". Describe the register in the privacy notice. Confirm the retention period with the data protection authority if in doubt; this is not legal advice.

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
