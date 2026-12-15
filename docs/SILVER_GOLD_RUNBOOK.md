# Silver and Gold runbook

Decisions (2026-12-15): Bronze 30 days, Silver 90 days, Gold no fixed end (to be reviewed). Gold is a small star: versioned vessel dimension and event facts, written as dated snapshots.

| Layer | Tables | Kept |
| --- | --- | --- |
| Bronze | `ais_positions` (hot buffer 48 h, lake `ais/` 30 days) | 30 days |
| Silver | `silver_ais_positions` (cleaned track: drift removed, stays collapsed), `silver_stay_state`, `silver_checkpoints` | positions 90 days (`SILVER_RETENTION_DAYS`) |
| Gold | `dim_vessel` (versions), `dim_port`, `dim_source`, facts `fact_port_call`, `fact_stay`, `fact_voyage`; weekly dated snapshots in the lake | no fixed end |

`dim_vessel` has no owner column. `dim_source` carries `commercial_safe` per source, so rows from sources that are not cleared for commercial use (`openwaters_personal`) can be filtered out in a later, commercial project.

## Gold design (built on branch `feature/gold-history-snapshots`; off in production)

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

## Owner decisions of the second review (2026-12-15)

1. **One kind of key everywhere.** Every dimension and fact has a surrogate key, a 16-character hex hash (first half of a SHA-256), named after the table: `vessel_key`, `port_key`, `source_key`, `port_call_key`, `stay_key`, `voyage_key`. Hashes do not shift when rows are deleted and say nothing about the vessel. Natural ids (`port_id`, the source name, `unlocode`) are ordinary columns of the dimensions. Facts reference `vessel_key`, `port_key` (voyages: `origin_port_key`, `dest_port_key`) and, for backfilled port calls, `source_key`.
2. **Tombstone keeps type and size.** A removal empties `imo`, `mmsi`, `name` and `callsign`, and keeps `flag_iso2`, `vessel_category`, `glec_vessel_class`, `length_m`, `beam_m`, `gross_tonnage` and `draught_m`, so analysis stays meaningful. This is the owner's decision. Type, size and flag together with time and port could still single out a ship, so it is a legal question to confirm, and the safer alternative is the `delete` mode.
3. **No invented start.** A vessel's first version is valid from the first time we saw it (`vessels.first_seen_at`, else the moment it was recorded). An event dated before that attaches to the earliest version and is marked `vessel_match = 'earliest_known'` (`exact` when a version was valid at the event, `stub` when the version is a stub). **Bought historical data** will be compiled from all sources and then added to Gold as history; the vessel versions are rebuilt with their real start dates and the `earliest_known` marks disappear. No code for that yet.
4. **No event without a vessel.** An event whose MMSI has no vessel row gets a **stub version** (MMSI only; name, category and size empty; valid from the vessel's earliest event). A weekly **static-data backfill** (`app/ingestion/vessel_backfill.py`, setting `ENRICH_BACKFILL_INTERVAL_DAYS`, default 7, runs when `SILVER_GOLD_ENABLED`) asks Digitraffic's open AIS vessels endpoint (`/api/ais/v1/vessels/{mmsi}`, CC BY 4.0) for name, IMO, call sign, type and size of stub or incomplete vessels. No website is scraped. Small batches (`ENRICH_BACKFILL_BATCH`, 200), one request per `ENRICH_BACKFILL_DELAY_S` (1 s), timeouts, a stop on HTTP 429 or 5xx, and no repeat of an MMSI inside `ENRICH_BACKFILL_RETRY_DAYS` (28). Blocklisted vessels are never asked about, and answers go through the live store, so the privacy filter (Class B, leisure, military, non-vessels) and the single writer apply. The source is pluggable (`StaticSource`); another source needs its terms checked first. Outcomes are in `enrichment_attempts`.
5. **Removal requests carry a scope.** The CLI and the register take `--mmsi` and/or `--imo` (one is required) and `--since` / `--until` (UTC date or time; empty since = from the beginning, empty until = ongoing). The vessel is resolved to every MMSI known for it: by IMO through the vessel history; by MMSI to its IMO when known and then the whole ship. **If the IMO is unknown, only the MMSI given is covered**, and a version under another MMSI of the same ship stays until the IMO is known; the request form therefore asks for the IMO when there is one, and the register stores both numbers and the resolved MMSI list. Bronze and Silver rows, port calls, voyages and anomalies are deleted only inside the period (the vessel row and its latest state only when the period covers the present, and raw lake partitions are rewritten inside the period). The MMSI is added to `mmsi_blocklist` (so ingestion is blocked) only while the period is ongoing or ends in the future; a closed period purges without blocking.

## What exists today

Built and tested, **off by default** (`SILVER_GOLD_ENABLED=false`); production has no Silver or Gold tables yet.

| Piece | Where | Notes |
| --- | --- | --- |
| `vessel_history`, versioned `dim_vessel` view | `app/db/gold.py` | New row when MMSI, name, call sign, flag or category changes; chain by IMO (else MMSI); sizes refreshed in place on the latest version; first version valid from first seen |
| Stubs | `ensure_stub_vessels` | MMSI-only version for an event vessel without a row |
| Facts `fact_port_call`, `fact_stay`, `fact_voyage` | `app/db/gold.py` | Tables. Closed events only, never rewritten; hashed keys; `vessel_match`; no MMSI/IMO |
| Weekly snapshot | `build_snapshot` | `gold/snapshot=YYYY-MM-DD/<table>.parquet` (local lake path, or R2 through the existing DuckDB secret), manifest in `gold_snapshot`; an existing date is never rewritten; `GOLD_SNAPSHOT_INTERVAL_DAYS` (7) |
| Silver prune guard | `prune_silver` in `app/db/writer.py` | Deletes only rows older than `SILVER_RETENTION_DAYS` **and** older than the newest snapshot's `data_through`; no snapshot, no deletion |
| Scoped purge | `purge_mmsis(..., windows)` in `app/db/writer.py`, `LakeFlusher.purge_mmsis(..., windows)` | Rows inside the periods only; without periods everything goes |
| Removal register and handling | `app/db/removal.py`, `python -m app.blocklist add --mode ...` | `removal_requests` (with the period and the resolved MMSIs); modes `tombstone` (default) and `delete`; stored snapshot files rewritten; requester contact and free text cleared by `prune_requester_data` (3 years, not scheduled) |
| Static-data backfill | `app/ingestion/vessel_backfill.py` | Weekly, open endpoint only, polite, privacy-filtered |
| Job | `make_silver_gold_job` | clean Bronze, record vessel changes, stubs, publish closed events, snapshot when due, prune Silver |

Removal examples (justified requests):

```sh
# a company asks to remove its ship from a date on, ongoing
cd backend && uv run python -m app.blocklist add --imo 9000001 --since 2026-11-20 \
  --reason "owner request" --source email --mode tombstone \
  --justification-category owner_request --verification "ownership confirmed by email" \
  --requester-contact owner@example.org

# a closed period (the ship was chartered out then): purge and delete, no ingestion block
cd backend && uv run python -m app.blocklist add --mmsi 230000001 --since 2026-05-01 \
  --until 2026-06-01 --reason "charter" --source email --mode delete \
  --justification-category personal_data
```

Categories: `owner_request`, `personal_data`, `legal_obligation`, `other`. `delete` removes the facts inside the period and the dimension versions that lie wholly inside it; a version that only overlaps the period is tombstoned, because a version is the smallest unit Gold can empty (it also loses its identity for the part outside the period). While the API runs, the request is queued and applied within a minute.

Limits and known gaps:

- Snapshot writing and rewriting for **R2** goes through the same `COPY` code as the existing lake exports but is only tested against the local lake path.
- Removal by MMSI alone does not find another MMSI of the same ship when the IMO is unknown (see decision 5).
- Snapshot files are rewritten, but a copy of the bucket made by someone else is out of reach.
- A tombstoned event is pseudonymised, not proven anonymous.
- The versions of a partly removed vessel form their own chain in `dim_vessel`, so `valid_to` and `is_current` look odd for it.
- The backfill runs as its own task next to the Silver/Gold job (not inside it), because it must use the live store on the event loop; it is checked hourly and runs when a week has passed.
- Gold lives in the DuckDB file and, once the job runs, in the dated snapshots in the lake; there is no automatic restore tool yet.
- The privacy notice does not describe Silver, Gold or the register yet; see the checklist.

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
- Owners stay empty until a licensed source with a clear licence is chosen.
