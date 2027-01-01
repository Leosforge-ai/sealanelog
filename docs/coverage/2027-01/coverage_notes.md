# SeaLaneLog coverage and shadow areas, December 2026

Images: `sealanelog-coverage-master-{light,dark}.png` (4800 px wide; the light master also as `.pdf`), LinkedIn crops `sealanelog-coverage-linkedin-1200x1200-*.png` and `-1080x1350-*.png`, and a `*-greyscale-check.png` of each. Numbers: `coverage_stats.json`. Scripts: `sealanelog_coverage_{extract,analyze,render}.py` (standalone `uv run`, inline dependencies, no product dependency).

## Period and data

- Positions: Silver `silver_ais_positions`, 2026-12-14 10:00 to 2026-12-29 21:00 UTC (16 days, the whole Silver history), **48 761 629 positions, 58 144 ships**. Sources: Open Waters 19.3 M, Digitraffic 20.2 M, BarentsWatch 9.2 M.
- Read from the backup taken 2026-12-29 22:35 UTC with the API stopped (`~/sealanelog-backups/pre-pr25-...`), read-only DuckDB, 1 GB, 2 threads, spill on the main disk. The live service and its database were not opened. The 2 days after 29 Dec are not in the study.
- Gold legs: 75 936 legs 1 to 29 Dec; leg statistics use the 63 711 legs that departed 15 to 28 Dec (Silver starts 14 Dec, and repairs of the last day lag).
- Grids: 0.05 deg extract, 0.5 deg (about 55 km) for traffic evidence and reception, 1 deg (world) and 0.1 deg (insets) for drawing.

## Measured and estimated

| Measured | Estimated |
| --- | --- |
| Received positions per cell, ships, days | Receiver areas (no station data exists) |
| Track gaps: 3 h or more between two fixes, over 15 km, implied speed 3 kn or more, neither end a port heartbeat (25 532 gaps) | Where a gap's ship sailed (great circle between the two fixes, land points dropped) |
| Gold gap segments (22 658, 5 738 gap-filled, 16 920 not repaired) | Shadow corridors (evidence cells plus 0.9 deg, minus land and cells we receive) |
| Subscription boxes (the 140 boxes of `GLOBAL_PORTS_WIDE`, 399.4 of 400 square degrees; 99.3 % of Open Waters positions fall inside them, which confirms the preset is live) | Reference lanes (six well-known routes, drawn from public geography, not from our data) |

**The feeds have no receiver field.** Open Waters frames carry id, mmsi, time, position and the AIS message; Digitraffic and BarentsWatch are national aggregates. Our `ais_positions` schema stores none.

### Receiver areas (estimated)

Greedy density-peak picking on Open Waters cells: peaks need 3 000 positions within 20 km and are 70 km apart; each cell belongs to the nearest peak within 150 km. Result: **162 estimated receiver areas**. Markers are snapped to a 55 km grid (about +-40 km), never a station. p50 and p95 are the distance of the received positions from the unsnapped estimate, weighted by positions. Limits: a density peak is where ships and reception meet (a port), not the antenna; p95 is a lower bound of radio range because it is capped by where ships are and by the box edge (48 of 162 areas have at least 5 % of their positions at a box edge on the sea side); the dotted 100 km ring is theory only (station on a hill, ship antenna 10 m). Rings are drawn at the snapped marker with the unsnapped radii. Digitraffic and BarentsWatch are national networks: pooled, no receivers estimated.

**Offshore reception: satellite or ship relay is not visible.** Open Waters positions: p95 40 km and p99 62 km from the coast, 0.02 % beyond 100 km, none beyond 200 km. Digitraffic p95 51 km. BarentsWatch reaches further (p95 144 km, 2.0 % beyond 200 km, Norwegian offshore fields; likely satellite or offshore stations, not separable here). The Open Waters number is mostly the subscription, not the radio: boxes end about 0.5 deg from the ports.

## Main finding

Shadows are a subscription effect more than a radio effect. Of the named shadow corridors, **under 1 % of their area lies inside a subscribed box** (0 to 1.6 % each). The 400 square degree limit is used (399.4). Where we subscribe, reception is good; outside the boxes there is nothing to receive. Separate from that, 17 boxes (31.1 square degrees together) hold under 1 000 positions in 16 days, among them Pecem and Noumea with none, Sao Luis 84, Jacksonville 832 (15 at sea), Salvador 469.

## Coverage by region

Evidence cells: 0.5 deg cells crossed by at least 3 track gaps, or by a reference lane, or holding a large or medium port (10 965 cells; 1 259 = 11.5 % have 20 or more positions). Receiver p50 and p95 are medians over the region's receiver areas (km).

| Region | Evidence cells received | Positions | Receiver areas | p50 / p95 (median) | Legs (origin) | Legs with gap | Legs gap-filled |
| --- | --- | --- | --- | --- | --- | --- | --- |
| North Sea and Baltic | 48.7 % | 35.0 M | 40 (+ Digitraffic, BarentsWatch) | 13 / 45 | 33 314 | 16 % | 5 % |
| Mediterranean | 23.9 % | 2.8 M | 35 | 20 / 49 | 5 210 | 23 % | 14 % |
| North Atlantic | 3.7 % | 0.36 M | 8 | 19 / 44 | 229 | 17 % | 13 % |
| South Atlantic (Brazil) | 6.2 % | 0.48 M | 11 | 22 / 51 | 606 | 25 % | 10 % |
| Salvador (own area) | 40 % (5 cells) | 469 | 0 (no peak reaches 3 000) | n/a | 2 | 50 % | 50 % |
| Indian Ocean | 2.4 % | 0.28 M | 6 | 10 / 46 | 651 | 18 % | 5 % |
| East Asia (incl. Hong Kong) | 5.7 % | 5.3 M | 18 | 14 / 53 | 13 877 | 25 % | 8 % |
| Pacific and Oceania | 4.1 % | 1.6 M | 13 | 14 / 35 | 1 406 | 16 % | 3 % |
| Americas coasts | 7.6 % | 2.9 M | 31 | 8 / 41 | 8 416 | 27 % | 6 % |

All regions: 20.0 % of legs hold a track gap, 6.6 % were gap-filled (shortest sea route), 13.4 % were left unrepaired; mean `ais_coverage_pct` 0.82. Reference lanes, share of the lane with reception: Suez to Malacca 0.6 %, Cape route 4.0 %, Transatlantic 0.9 %, Transpacific 1.8 %, Europe to Brazil 4.5 %, Panama to Asia 0.2 %. Regional `positions` include Digitraffic and BarentsWatch. Salvador: 469 positions in 16 days, 37 of 1 122 box cells; the box was placed from 42 stationary ships, yet almost nothing arrives.

Ports: of 570 large and medium ports, 258 have no positions within 25 km. Large ports with none include Shanghai, Tianjin, Dalian, Qingdao, Abidjan, Alger, Odesa, Novorossiysk, Kolkata, Rio Grande; all but Manchester lie outside every subscribed box (Shanghai is not in the preset).

## Named shadow areas (numbers as on the map)

Size = area of the corridor (km2, land and received cells removed). Cost = Gold gap segments whose midpoint lies inside (segments, filled = shortest-sea-route fill) and the share of all filled kilometres (2.81 M km). "Evidence" = track gaps with midpoint inside (median duration).

| # | Area | Size km2 | Evidence | Gold segments (filled / not repaired) | Share of filled km |
| --- | --- | --- | --- | --- | --- |
| 1 | North Pacific crossing | 10.1 M | 12 gaps (median 191 h) plus the Transpacific lane | 0 / 3 | 0 % |
| 2 | Central North Atlantic | 6.6 M | 70 gaps (233 h), Transatlantic lane | 5 / 6 | 0.7 % |
| 3 | Southwest Indian Ocean | 5.7 M | 73 gaps (225 h), Cape route | 3 / 4 | 0.6 % |
| 4 | Malacca Strait to South China Sea | 4.2 M | 3 287 gaps (8 h) | 667 / 4 337 | 10.8 % |
| 5 | Tasman, Coral Sea, Australia | 4.2 M | 311 gaps (31 h) | 66 / 280 | 3.3 % |
| 6 | South Atlantic, Brazil to Africa | 4.2 M | 298 gaps (8 h), Europe to Brazil | 21 / 37 | 0.7 % |
| 7 | Gulf of Guinea and Angola | 3.1 M | 25 gaps (244 h), Cape route | 3 / 0 | 0.7 % |
| 8 | Caribbean | 3.0 M | 533 gaps (56 h) | 104 / 427 | 4.6 % |
| 9 | US East Coast offshore, Newfoundland | 3.0 M | 368 gaps (16 h) | 195 / 920 | 3.5 % |
| 10 | East China Sea, Korea, Japan | 2.6 M | 2 313 gaps (9 h) | 824 / 560 | 10.5 % |
| 11 | Western approaches, Bay of Biscay | 0.57 M | 1 595 gaps | 285 / 33 | 10.3 % |

Areas 1 to 3 and 7 rest mostly on reference lanes and few, very long gaps (ships that disappeared for 8 to 10 days): real but thin evidence, and almost no product cost because few legs cross oceans between two detected ports. The product cost sits in 4, 10 and 11 (about 32 % of all filled kilometres). Area 11 is named although it is the 20th by size, because it is among the three costliest.

## What would close the 3 most valuable shadows

1. **Malacca Strait to South China Sea (10.8 %).** The boxes cover Singapore and the Hong Kong / Pearl River approaches, not the lane between (Vietnam coast, Natuna, Taiwan Strait, Luzon Strait). Add box strips along the lane (the budget would have to come from the 17 near-silent boxes, 31 square degrees together) or feed a volunteer receiver at Con Dao, Natuna or Pratas-side coasts, or buy satellite AIS for the strip.
2. **East China Sea, Korea, Japan (10.5 %).** Shanghai, Qingdao, Tianjin and Dalian are not subscribed (the preset has no box there) and four are unreceived large ports. A Shanghai / Yangtze box and a Korea Strait strip would capture the largest unserved traffic.
3. **Western approaches and Bay of Biscay (10.3 %).** Ships between Ushant, the Channel and Galicia leave the Brest, Nantes and A Coruna boxes. Extend the boxes offshore (Ouessant traffic separation scheme) or add a receiver on Ushant or the Galician cape; the French and Spanish national feeds are the alternative source if they become open.

Whole-ocean shadows (1 to 3, 5 to 7) need satellite AIS or a ship-relay source; no box or coastal receiver covers them.

## Limits

16 days, a December sample (seasonal traffic). Reception is thresholded at 20 positions per 0.5 deg cell. Gap great circles can be wrong where ships sailed around land; land points are dropped. A gap can be a ship that switched AIS off, not a shadow. Sector frames that name the shadows are hand-drawn; shapes come from data. `openwaters_personal` is the personal tier, not cleared for commercial use (`dim_source.commercial_safe = false`): publishing these maps or a post built on them is the owner's decision. The maps show aggregates only (no MMSI, no vessel, no feeder id). The backup is dated 29 Dec, not the live database of 1 Jan.

Polish round: labels sit in free space with leader lines, inset titles sit above the frames, and all image text is set in Host Grotesk because Atkinson Hyperlegible Next only has a slashed zero. LinkedIn images share one layout (logo, two-line title, Equal Earth world map centred on 10 E, latitudes -58 to 84, three numbers, legend row, credit line).
