# Changelog

All notable changes, newest first. Versions follow [docs/RELEASING.md](docs/RELEASING.md).

## Unreleased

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
