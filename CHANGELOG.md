# Changelog

All notable changes, newest first. Versions follow [docs/RELEASING.md](docs/RELEASING.md).

## Unreleased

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
