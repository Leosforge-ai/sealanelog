# Changelog

All notable changes, newest first. Versions follow [docs/RELEASING.md](docs/RELEASING.md).

## Unreleased

### Changed
- The Leosforge "Cut" identity: the SeaLaneLog mark (the block cut by a wave) and lockup in the header and on the static pages, new favicons, app icons and social preview image, the neutral base and blue accent of the brand kit, and Host Grotesk (headings) and Atkinson Hyperlegible Next (text), both self-hosted from `/fonts/` with their licence files. The old logo, the Inter font reference and the old navy and cyan colour definitions are gone. The name is written SeaLaneLog everywhere, as in the logo.
- Map layers, badges and states use the new palette. Basemap "Navy" now has neutral land and a deep-blue sea with a light shoreline; towns, woods and parks are a shade darker than land, so every ship-class mark keeps 3:1 contrast on all of them. The ship-class colours are unchanged except Tug, a little lighter (`#af60fa`, was `#a855f7`) to reach 3:1 on land; they must stay apart from each other in every colour-vision mode.
- Switches, basemap choice and legend filters show a tick when on, so they no longer rely on colour. The selected drawer tab is underlined.
- The red-green and blue-yellow modes' alert colour is lighter, to reach 4.5:1 for badge text.
- Link previews name the site and describe the social image (`og:site_name`, `og:url`, image size and alt text).
- The diagrams in `docs/diagrams/` use the kit's neutrals and blue instead of the old navy and cyan.

### Unchanged
- API, data, Impressum, Datenschutz and About texts, the third-party hosts list (the fonts come from this site, not from another host).

## 0.4.0 (2026-12-16)

### Added
- A **Legs** tab in the vessel panel: every leg from one port call to the next, newest first, with the actual departure and arrival time (UTC), the time between, the distance sailed according to AIS, the tank-to-wheel CO₂ of the leg (t), its intensity (kg CO₂/nm), the basis of the estimate and the AIS coverage. The leg under way shows the destination and ETA as the crew typed them. It opens as a full table and downloads as CSV with unrounded values.
- Legs back to the same port are marked as round trips. A leg between two ports whose areas overlap, and whose positions never left both areas, is a shift in port: it and the legs around it are shown under the bigger port (harbour size, then port calls), the original port is named, and the shift keeps its own distance, time and CO₂, so totals over legs stay complete. Legs older than the stored positions count as a shift when the areas overlap and less than 0.5 nm was sailed.
- `GET /api/vessels/{mmsi}/legs` and the side table `voyage_port_areas` (filled by the Silver/Gold job from the hot buffer and the lake).

### Unchanged
- The stored voyages, `fact_voyage`, the voyage Parquet export and the Carbon-Agents contract. The labels are derived when the legs are read.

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
