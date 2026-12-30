# Changelog

All notable changes, newest first. Versions follow [docs/RELEASING.md](docs/RELEASING.md).

## Unreleased

### Changed
- Deploy: the API's soft memory limit (`MemoryHigh` in `deploy/systemd/sealanelog-api.service.d/memory.conf`) is 7G, was 6G; `MemoryMax` stays 8G.
- Route repair gives back its 1.5 GB (land mask, coastline, graph) and the 0.3 GB raster copy after 10 idle minutes (`ROUTE_REPAIR_IDLE_RELEASE_MIN`, 0 = never); the edge and detour caches are bounded (20,000 and 5,000). Same results.
- Memory: DuckDB limit 2GB (was 3GB) and compaction 1GB (was 1536MB). Both now spill to `DUCKDB_TEMP_DIRECTORY` (default `data/duckdb_tmp`), capped at 5GB and 2GB. Compaction and the Silver/Gold job (and its prune) share one lock and never run together.

### Added
- A light theme. The site follows the system setting (light or dark); a switch in the layer settings (System, Light, Dark) and a button in the header of the static pages overrides it, and the choice is kept in the browser's local storage as `sln_theme` (no cookie). Light uses the brand kit's light colours: a light map (Navy becomes pale-blue sea and light land with a dark shoreline), ship-class colours re-tuned for it in all four colour modes (hull shapes unchanged), light charts and heat map, light logo files. The dark theme is unchanged. The privacy notice lists the new key.
- English and German shipping analysis and heat map pages. Fixed periods, class breakdowns, source credits, coverage, accessible tables, and ship-hours, positions and estimated CO₂ per grid cell. Publication requires five distinct ships per cell. Analysis responses cache at the edge for one hour.
- TTW method 2 records emissions by phase, links stays to ports, estimates auxiliary and boiler loads with uncertainty bands and updates stored leg estimates with an audit trail. The annual MRV importer also stores reported berth CO₂ separately.
- Port zones inferred from where ships berth (`app/ingestion/port_berths.py`, stored in `app/ingestion/port_zones.json`, listed in `docs/PORT_ZONES.md`). Gold berth stays of passenger, cargo and tanker ships that lie in no geofence are clustered; a cluster with at least 15 stays of 8 ships, not an anchorage, within the nearest port's radius plus 6 km (at most 15 km) either moves that port's point to its berths or becomes a terminal zone of the port, without overlapping other ports. Every inferred value carries its evidence and is flagged as inferred in `/api/ports` (`inferred`) and in the port panel. Inland vessels are no evidence, and clusters where ships pass straight through (locks, waiting berths) are left out. On the 14-23 December data: 14 points moved, 63 terminal zones.
- Terminal ports linked to their main port (`app/ingestion/port_parents.py`, listed in `docs/PORT_PARENTS.md`): 18 hand links (Baytown and Norsworthy to Houston; Doel, Lillo, Kallo, Berendrecht, Kieldrecht and Zandvliet to Antwerpen; Europoort, Botlek, Maassluis, Vlaardingen and Hoek van Holland to Rotterdam; Kwai Chung to Hong Kong; Tuas, Jurong, Tanjong Penjuru and Pasir Panjang Terminal to Singapore) and inferred links for small ports inside a large port's geofence. Each call stores its terminal and main port (`port_call_parents`); the API and the vessel panel show the main port with the terminal as detail, a main port's calls include its terminals', the port panel discloses the link, and a leg between two terminals of one port is a shift, not a voyage. New side tables `port_parents` and `port_call_parents`; port calls and voyages unchanged.
- Duplicate WPI and UN/LOCODE rows of the same port are now also merged when within 5 km and one name's distinctive words all appear in the other (Aratu, Port De Salvador, Keppel/Singapore and 214 more), on a seed and in DuckDB at startup, keeping the point of the row with more port calls. A referenced WPI row stays for its rows and is left out of port-call detection.

### Changed
- Port-call detection takes the nearest port whose area holds the position (it took the nearest point, then gave up if that port's geofence did not hold it), and a ship approaching one port that stops in a neighbour's area makes its call there.
- Port registry corrections (`app/ingestion/port_corrections.py`), applied on every seed and at startup. The first one: Salvador (`UN:BRSSA`) moves from its UN/LOCODE point on land to the berths (-12.9709, -38.5164, 3 km geofence) and absorbs the duplicate WPI 12770 Port De Salvador. Salvador's port calls can now be detected. Evidence in `docs/DATA_SOURCES.md`.
- `OPENWATERS_STREAMS` (default 1): the Open Waters boxes shared over several connections with the same token, balanced by expected message rate (`GLOBAL_PORTS_WIDE_WEIGHTS` for the wide preset, area otherwise). Never more connections than the welcome frame's `conns`, all streams together within its `area`, repeats heard on two streams ingested once, and each stream's msg/s and thinning in `/api/health` (`openwaters_streams`). Welcome and thinning log lines name the stream.
- `OPENWATERS_PRESET=global_ports_wide`: 140 Open Waters boxes, 399.3825 square degrees, about 200 ports, each box with its port or neighbouring ports, the outer anchorage and about 0.5 degree of approach. It covers only ports that Open Waters receivers hear, includes Spain's main ports, the Canary Islands, Salvador and Aratu, and leaves out waters Digitraffic and BarentsWatch already cover live. The default preset is unchanged.
- The Open Waters welcome frame (role, feeder flag, limits; never the token or its subject) is logged at INFO on every connection. Box area is checked against the frame's area claim (an absent claim is unlimited), with 400 on the personal tier when no welcome arrives (was a fixed 390). A warning, at most once a minute, says when events reach the per-second rate where Open Waters thins the stream.
- Daily compaction of Bronze AIS in the lake: each completed UTC day becomes one `ais/dt=…/day.parquet`, sorted by MMSI then time, in 122,880-row groups, once its positions have left the hot buffer. The rows are unchanged; the daily file is verified against the hourly files before it replaces them, and every reader sees each day once, from the daily file or from its hourly files. Track and history reads over 7 and 30 days read 7 or 30 files instead of 168 or 720. Retention and the blocklist purge cover daily files. Days already in the lake were compacted at deployment.
- `DUCKDB_THREADS` (default 4, was a fixed 2) and `DUCKDB_MEMORY_LIMIT` (default 3GB, was unset, so up to 80% of RAM) for every DuckDB the app and its tools open; the compaction has its own `LAKE_COMPACTION_*` settings.
- A track window in the vessel panel: **24h** (default), **7d**, **30d** or **Custom** (a start and an end within the last 30 days). The track on the map, the AIS positions, the observed distance and the first and latest position follow the chosen window, and "Track window" names it. Each vessel opens on 24h; replay keeps its 24-hour track.
- `GET /api/vessels/{mmsi}/history?hours=N` or `?from=…&to=…` (at most the last 30 days): the track read from the hot buffer and the lake, thinned to one fix per 30 s and cleaned like `cleaned_track` (jumps dropped, stays at their centre). It returns the position count, first and last time, the distance measured on the full cleaned track, and the cleaned track simplified to at most 2,000 points. Only the `/api/vessels/{mmsi}/...` paths the public proxy already allowed are used.
- Port calls at Hong Kong from the Marine Department's arrivals, in-port and departures lists (DATA.GOV.HK), polled every 20 minutes from 1 December 2026 (`HK_MARDEP_ENABLE`, `HK_MARDEP_INTERVAL_MIN`). Vessels are matched by IMO number or call sign to ships already tracked; calls are stored with `detection_source = HK_MARDEP` and credited in `port_call_provenance`. A call detected from AIS wins over an imported one; re-imports change nothing. `python -m app.ingestion.hk_mardep --dry-run` counts without writing. They show in the vessel and port call lists; they are also exported to `events/port_calls.parquet`; legs and the Gold tables still use detected calls only.
- Credits for the Hong Kong Marine Department in the footer, on the About page (EN and DE), in the README and in `docs/DATA_SOURCES.md`.

### Unchanged
- The 24-hour panel track still comes from the live store through `/api/vessels/{mmsi}`; the in-memory track window stays at 24 hours. `/api/vessels/{mmsi}/track` is unchanged.

### Changed
- Cleaned (Silver) positions are now deleted after 90 days even when no Gold snapshot covers them, so the privacy notice's "at most 90 days" always holds. The job writes a Gold snapshot early when positions about to reach the limit are not in one yet, and logs an aggregate warning (counts and date range, no vessel) if it had to delete uncovered positions. The prune also runs after a failed job run and when the Silver/Gold job is off. `SILVER_RETENTION_DAYS` above 90 is rejected.

### Changed: the visual identity
- The Leosforge "Cut" identity: the SeaLaneLog mark (the block cut by a wave) and lockup in the header and on the static pages, new favicons, app icons and social preview image, the neutral base and blue accent of the brand kit, and Host Grotesk (headings) and Atkinson Hyperlegible Next (text), both self-hosted from `/fonts/` with their licence files. The old logo, the Inter font reference and the old navy and cyan colour definitions are gone. The name is written SeaLaneLog everywhere, as in the logo.
- Map layers, badges and states use the new palette. Basemap "Navy" now has neutral land and a deep-blue sea with a light shoreline; towns, woods and parks are a shade darker than land, so every ship-class mark keeps 3:1 contrast on all of them. The ship-class colours are unchanged except Tug, a little lighter (`#af60fa`, was `#a855f7`) to reach 3:1 on land; they must stay apart from each other in every colour-vision mode.
- Switches, basemap choice and legend filters show a tick when on, so they no longer rely on colour. The selected drawer tab is underlined.
- The red-green and blue-yellow modes' alert colour is lighter, to reach 4.5:1 for badge text.
- Link previews name the site and describe the social image (`og:site_name`, `og:url`, image size and alt text).
- The diagrams in `docs/diagrams/` use the kit's neutrals and blue instead of the old navy and cyan.
- The analysis and heat map pages, the track window picker and the port notes use the kit's neutrals and blue; the charts stay one hue with labelled values, the heat map keeps cividis (built for colour-vision deficiency) and the numbered legend. The text printed on heat steps now has 4.5:1 contrast on every step (dark text from step 4; step 4 had 3.45:1). The heat map's basemap gets the same land and sea as the live map. Figures, filters and suppression are unchanged.

### Unchanged by the identity
- API, data, analysis figures, Impressum, Datenschutz and About texts, the third-party hosts list (the fonts come from this site, not from another host).

## 0.4.0 (2026-12-16)

### Added
- A **Legs** tab in the vessel panel: every leg from one port call to the next, newest first, with the actual departure and arrival time (UTC), the time between, the distance sailed according to AIS, the tank-to-wheel CO₂ of the leg (t), its intensity (kg CO₂/nm), the basis of the estimate and the AIS coverage. The leg under way shows the destination and ETA as the crew typed them. It opens as a full table and downloads as CSV with unrounded values.
- Legs back to the same port are marked as round trips. A leg between two ports whose areas overlap, and whose positions never left both areas, is a shift in port: it and the legs around it are shown under the bigger port (harbour size, then port calls), the original port is named, and the shift keeps its own distance, time and CO₂, so totals over legs stay complete. Legs older than the stored positions count as a shift when the areas overlap and less than 0.5 nm was sailed.
- `GET /api/vessels/{mmsi}/legs` and the side table `voyage_port_areas` (filled by the Silver/Gold job from the hot buffer and the lake).

### Unchanged
- The stored voyages, `fact_voyage`, the voyage Parquet export and the cross-repository contract. The labels are derived when the legs are read.

### Measured on the 16 December copy
- 13,088 legs: 6,313 voyages, 6,119 round trips, 656 shifts (554 decided by positions, 102 by the fallback); 972 legs carry the bigger port's label. TTW CO₂ summed over all legs equals the stored total (58,246.5 t).
- 208 legs have exactly one position outside both areas and count as voyages; a single stray position therefore keeps a leg under its own ports rather than merging it.

## 0.3.0 (2026-12-16)

### Changed
- A ship lying at anchor or at a berth is drawn at the centre of its stay, as a ring, instead of at the spot its last report swung to. The live store runs the Silver stay rules on each ship's 24-hour track; the dot moves again as soon as the ship leaves the stay's area. The status label uses the stay when the AIS status says nothing.
- The track in the vessel panel and on the map shows each stay as one place, with single-ping jumps dropped, so the observed distance no longer counts the swing: IKARIA ANGEL's 24 hours at anchor read 1.2 km instead of 21.6 km. The "AIS positions" count still counts every stored report.

### Added
- `/ws/live` records and `/api/vessels` results carry `stay_type`, `stay_latitude` and `stay_longitude` (null when the ship is not in a stay). `latitude` and `longitude` stay the last reported position.
- `/api/vessels/{mmsi}` carries `cleaned_track` next to the unchanged `track`.

### Known limits
- The live stay starts from the 24 hours the API holds in memory, so after a restart a ship already lying at anchor is drawn at its centre once a report below 0.5 knots has started the stay and 10 minutes have passed.
- The stay centre is built from the reports below 1 knot; faster swinging reports are held and do not move it.

## 0.2.0 (2026-12-16)

### Changed
- **Breaking:** the live stream (`/ws/live`) and the map no longer carry vessels unheard for more than 24 hours, or 7 days when the last report said at anchor, moored or stopped. Search and the vessel panel still find them. Before, every vessel ever seen stayed on the map with its last speed and course: on 16 December 9,013 of 30,617 vessels had not reported for over a day, 7,524 of them last seen moving.
- A vessel whose last report is more than 3 hours old is drawn faded at its last known position, without a course vector, and its hover card and vessel panel say when it was last seen. The About page explains why ships go quiet: they leave receiver coverage or switch AIS off, and the data cannot tell which.
- The vessel status reads At anchor, Berthed, Stopped or Underway. It follows the AIS navigational status (at anchor or moored, believed below 2 knots), then the port detection, then the speed. Before, any ship at 0.5 knots or less was labelled Berthed, including ships at anchor offshore. The legend entry is now "At anchor, berthed or stopped", with a new entry for faded vessels.
- Stay rules (version 2): a stay ends when the ship leaves the area it has been lying in, not when it reports speed. A ship swinging round its anchor or shifting along a quay stays in one stay, and the departure is the first report of the move that took it out. The stay type follows the navigational status most of its reports gave, otherwise the swing.

### Added
- `/ws/live` records and `/api/vessels` results carry `ts` (time of the last report) and `nav_status`.
- A vessel opened from search that the map no longer streams is drawn faded at its last known position.
- `silver_rules` records which stay-rule version built Silver and the stays, and the one-off rebuild when it changes.

### Data correction
- `silver_ais_positions`, `gold_stationary_stays` and `fact_stay` are rebuilt once under the version 2 rules, from the first Silver window (14 December 2026) on. On the copy of 16 December: stays 54,571 to 52,854; splits where the ship never left its area 1,821 to 297; the anchoring of IKARIA ANGEL (MMSI 357321000) from 6 stays to 1. Of the stays both versions found, 93% keep the same departure time. Details in [docs/progress/drift-cleaning.md](docs/progress/drift-cleaning.md).
- The Gold snapshot of 2026-12-16 keeps the stays of 0.1.0. Snapshots from the next one on hold the corrected stays. Port calls and voyages are not affected.

## 0.1.0 (2026-12-16)

First public release.

### Added
- Live map of commercial shipping, mainly Nordic waters plus selected port approaches worldwide, from Fintraffic/Digitraffic, BarentsWatch and Open Waters.
- Port calls and voyages, with port calls back to 1 December 2026 from the historic Danish and Norwegian files.
- Tank-to-wheel CO₂ estimates per vessel, modelled from AIS or calibrated with EU THETIS-MRV reports, each with its method and limits.
- Bronze, Silver and Gold layers: raw positions (30 days), cleaned tracks (90 days) and a Gold star (versioned vessels, port calls, stays, voyages, anonymous weekly counts) saved as weekly dated snapshots.
- Removal requests by MMSI or IMO and period, with a register and exact deletion.
- English and German interface, About page as documentation, privacy notice, Impressum and contact form.
- Legend entry for berthed or anchored vessels (shown as a ring when zoomed in).

### Data
- Live positions stored since 13 December 2026.
- Leisure craft, military vessels, Class B transponders and non-vessel stations are never stored.
