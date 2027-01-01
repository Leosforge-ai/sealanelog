# What the source itself covers (Open Waters, Digitraffic, BarentsWatch)

Question from the owner (1 Jan 2027): not what SeaLaneLog receives through its 140 boxes, but what the *source* covers, if we were streamed everything or paid for it. Images: `sealanelog-source-coverage-master-{light,dark}.png` (4800 px; the light master also as PDF), `sealanelog-source-coverage-1200x1200-{light,dark}.png`, and a `*-greyscale-check.png` of each. Numbers: `source_coverage_stats.json`. Scripts: `sealanelog_source_tiles.py`, `_source_analyze.py`, `_source_render.py`, `_source_table.py`.

## Answer in short

1. **A full stream would add little.** Open Waters' own published coverage layer (7 days to 31 Dec 2026) hears 17 % of the traffic-evidence cells of the first study in its fixed network, we receive 11 %. Of our 11 named shadow areas, under 5 % of the area is heard by the source, and of the three costliest, Malacca to South China Sea and East China Sea are 0.1 % and 0.2 % heard by the source's current network; only the Bay of Biscay is partly heard (35 % of its area, outside our boxes). Raising our limit from 400 square degrees (`personal`) to unlimited (contributor, World plan) would let us subscribe where the network already hears ships, but the network does not hear most of where our gaps are.
2. **Half of what the source covered until now has just gone.** AISHub ended its supply to Open Waters on 1 Jan 2027 and aisstream.io has closed. 50 % of the source's covered hexagons (3 054 of 6 124) were heard only by those two feeds in the layer's window. East Asia is hit hardest (16 % of evidenced cells were heard only by them, 2 % by anything else). The published layer still includes them, so it overstates the future. Source: https://openwaters.io/updates/ais-coverage-is-changing/ (read 2027-01-01) and the source's `/v1/stats` (2027-01-01 15:53 UTC: `aishub` last heard 16 h ago, `aisstream` 2 days ago, 0 events in 24 h).
3. **No tier of Open Waters adds satellite.** "A plan raises the limits and covers commercial use. It does not add receivers." (https://openwaters.io/ais/pricing/, read 2027-01-01). The only satellite element in our sources is in BarentsWatch's open feed (Norwegian satellites, inside the Norwegian economic zone).
4. **Sea over 150 km from any coast stays dark to every terrestrial tier**: 50 % of our traffic-evidence cells lie there (76 % in the North Atlantic, 82 % South Atlantic, 79 % Pacific). Only satellite AIS hears them. Ships that carry an own receiver show up offshore in the layer for a day or two; that is not network coverage.

## Access levels (public pages, text extraction only, read 2027-01-01)

| Tier | Area | Streams, rate | History | Commercial use | Price | Coverage it adds |
| --- | --- | --- | --- | --- | --- | --- |
| Anonymous (no token) | 100 sq deg | 2 per address, 20 msg/s, 10 MMSI | 7 days | no | free | none |
| Personal (free token) — our tier today | 400 sq deg | 2, 50 msg/s, 50 MMSI | all, with an account; 100 older tracks per 30 days | no (non-commercial only) | free | none |
| Contributor (feed a receiver: 1 000 messages the network had not heard in a rolling 24 h) | unlimited | 5, 200 msg/s, 200 MMSI, IMO lookup, raw NMEA | all | yes, within contributor limits | free; receiver kit at cost, price by quote | the receiver itself adds a local footprint |
| Fleet | by vessel only | 5, unlimited msg | up to 366 days a request, no older-track cap | yes | USD 14/month or 140/year, 500 vessel IDs | none |
| Region | 2 500 sq deg | 10, unlimited | as above | yes | USD 24/month or 240/year, 2 000 vessel IDs | none |
| World | any area | 10, unlimited | as above | yes | USD 49/month or 490/year, unlimited vessels | none |
| Custom | custom | custom | custom | yes, SLA | from USD 499/month | none |

Sources: https://openwaters.io/ais/pricing/ (plans, prices, trial, "Does a paid plan add coverage? No"), https://openwaters.io/api/ais/ (Limits table, contributor rule, read 2027-01-01), https://openwaters.io/ais/contribute/ (how to qualify, kit "at cost"), https://openwaters.io/terms/ and https://openwaters.io/terms/commercial-use/ (commercial use: a business's own use needs a plan or contributor access; non-profit and government use counts as commercial). Paid plans need a card and start with a 30-day trial with full limits. Licence terms of the data: https://openwaters.io/license/ and https://openwaters.io/ais/faq/license/ (volunteer receptions CC0, aggregate ODbL, open feeds keep their own licence; source field must travel with each record).

**Our position:** the `openwaters_personal` label and the 400 square degree cap (we use 399.4) mean today's tier is *Personal*, which the terms limit to non-commercial use. Any commercial product needs Fleet/Region/World (paid) or contributor access. Contributor access is free but needs a working antenna; its limits are unlimited area and 5 streams. No tier changes what the network hears.

### Digitraffic and BarentsWatch

- **Digitraffic (Fintraffic).** We subscribe to `vessels-v2/+/location` and `vessels-v2/+/metadata` (all vessels; `backend/app/ingestion/digitraffic.py`), so we already take the whole open feed. Published: free, no registration, CC BY 4.0; "provides A class position and metadata messages. Some AIS-messages are filtered or modified" (https://www.digitraffic.fi/en/marine-traffic/ais/, read 2027-01-01); endpoints https://meri.digitraffic.fi/api/ais/v1/locations and `/vessels`. The geographic boundary is not stated on the pages we read: **unknown by publication**; measured by us, the feed covers the Baltic north of about 57 N (p95 51 km from the coast).
- **BarentsWatch / Norwegian Coastal Administration.** We take `/v1/latest/combined` plus the stream without an area filter, so we take the whole open feed. Published: sources are the Coastal Administration's shore stations in Norway and Svalbard, offshore stations organised by Equinor, and Norwegian satellites; limited to the Norwegian economic zone, the fisheries protection zone at Svalbard and the protection zone at Jan Mayen; no fishing vessels under 15 m, no leisure craft or sailing vessels under 45 m; nothing older than 14 days (https://developer.barentswatch.no/docs/AIS/live-ais-api, read 2027-01-01). Shore network: about 90 base stations, 40 to 60 nautical miles from the coast; five AIS satellites pass every 90 minutes (https://www.kystverket.no/en/sea-transport-and-ports/ais/ais-norge/, read 2027-01-01). Licence NLOD 2.0. This is the only part of our sources with satellite data.

## The source's own coverage: published, measured, unknown

**Published by the source.** Open Waters publishes, without a token, a vector-tile coverage layer: "where there are vessel positions from any source, live or historical, for the last 7 complete days, UTC, as vector tiles of H3 hexagons", with days heard, vessels a day and the number of stations per cell (https://ais.openwaters.io/v1/coverage/tiles.json, documented at https://openwaters.io/api/ais/, read 2027-01-01; window 2026-12-25 to 2026-12-31). We read it once: 1 024 tiles at zoom 5 (H3 resolution 4, about 1 900 km2 a hexagon), one request at a time with a User-Agent naming the study, about 4 minutes, far below the documented 600 requests a minute. No token, no account. Station ids in the tiles were used only to tell open government feeds from volunteers and from the two ended feeds, and were not kept. Station positions are not drawn (and `/v1/stations` was not read). The source's network page and `/v1/stats` give the size: 185 active volunteer stations (248 seen in 30 days), 66 321 vessels in 24 h, 297 M messages in 7 days (read 2027-01-01 15:53 UTC). Network: https://openwaters.io/ais/network.

**Measured by us.** Positions received inside our boxes and the Nordic feeds, 14 to 29 Dec 2026 (the first study). A hexagon counts as "received by us" with at least 100 of our positions inside. 64 % of the 1 573 hexagons that lie mostly inside our boxes are received.

**Estimated.** The 150 km line (Kystverket: shore stations cover 40 to 60 nautical miles, 74 to 111 km; 150 km leaves room for ducting and hilltops). **Unknown to us.** What the source hears where the layer has no persistent hexagon: the layer shows where vessels *were heard*, so an empty hexagon near a coast means either no receiver or no ship, and the layer cannot say which. Those areas are blank on the map and labelled unknown. Hexagons heard on fewer than 4 of the 7 days (7 838 of 13 962, mostly ships carrying their own receiver or passing traffic, 4 720 of them over 150 km offshore) are not network coverage and are not drawn.

| Class (hexagons, persistent = heard on 4 or more of 7 days) | Hexagons | Area |
| --- | --- | --- |
| Heard by the source and received by us | 1 512 | 2.29 M km2 |
| Heard by the source (fixed network now), not received by us (outside our boxes) | 1 558 | 2.66 M km2 |
| Heard only by AISHub or aisstream.io (ended 1 Jan 2027) | 3 054 | 5.39 M km2 |
| Heard on fewer than 4 days (not drawn) | 7 838 | 16.2 M km2 |

Offshore: only 1 618 persistent hexagons (11.6 % of all) lie over 150 km from a coast, 622 of them still supplied (113 by the Nordic open feeds, 509 volunteer-only), 996 only by the ended feeds. Volunteer receivers do hear some ships far out (island and ship-borne stations), but not along the lanes we care about.

## Region table

Shares are of the traffic-evidence cells of the first study (0.5 degree cells crossed by at least 3 track gaps, a reference lane or a large/medium port; 10 965 cells). Thresholds: covered 60 % or more, partly 20 to 60 %, not covered below 20 %. "Unknown" where 25 % or more of the evidence cells are near a coast with no persistent source cell.

| Region | Personal tier today (our boxes + Nordic feeds) | Full stream of the same source (fixed network now) | With satellite or another source |
| --- | --- | --- | --- |
| North Sea and Baltic | partly covered (49%) | covered (70%); 10% only via ended feeds | shore range covers most; 24% beyond it (satellite) |
| Mediterranean | partly covered (24%) | partly covered (45%); 19% only via ended feeds; unknown 27% | shore range covers most; 11% beyond it (satellite) |
| North Atlantic | not covered (4%) | not covered (15%); 9% only via ended feeds | 76% of traffic evidence is beyond shore range: satellite only, coverage claim unverified |
| South Atlantic (Brazil) | not covered (6%) | not covered (13%); 19% only via ended feeds | 82% of traffic evidence is beyond shore range: satellite only, coverage claim unverified |
| Salvador | box almost silent, 469 positions | unknown: too few traffic-evidence cells | unknown |
| Indian Ocean | not covered (2%) | not covered (1%); 5% only via ended feeds; unknown 31% | 63% of traffic evidence is beyond shore range: satellite only, coverage claim unverified |
| East Asia (incl. Hong Kong) | not covered (6%) | not covered (2%); 16% only via ended feeds; unknown 52% | shore range covers most; 30% beyond it (satellite) |
| Pacific and Oceania | not covered (4%) | not covered (6%); 5% only via ended feeds | 79% of traffic evidence is beyond shore range: satellite only, coverage claim unverified |
| Americas coasts | not covered (8%) | not covered (9%); 10% only via ended feeds; unknown 33% | 48% of traffic evidence is beyond shore range: satellite only, coverage claim unverified |

Read the last column as: how much of the traffic evidence lies beyond what shore receivers can hear (over 150 km from a coast). Satellite AIS covers it by design, but we could not verify any vendor's coverage or price from public pages (see the market table). The shadows of the first study against the source: Malacca/SCS 0.1 % heard by the current network (4 % only by ended feeds), East China Sea 0.2 % (5 %), Bay of Biscay 35.4 % (4 % only by ended feeds; outside our boxes), Canaries to Cape Verde and West Africa 24 % (details in `source_coverage_stats.json`). Of all gap-filled kilometres (2.81 M km), about 7 % (about 198 000 km, an estimate: shadow area share times filled km) lie in cells a full stream would newly cover, mostly the Bay of Biscay (about 103 000 km) and the western Mediterranean (about 58 000 km); the rest stays dark to the source.

## Probe plan for the owner's approval (nothing was done)

The published layer settles *where the network hears ships*, but not whether an area that shows no persistent hexagon (Shanghai and Yangtze, Korea Strait, Vietnam coast, Gulf of Guinea, Gulf of Aden: all "unknown") is silent for lack of receivers or lack of traffic. A probe answers that.

- **Option A, no change to the live service (recommended first).** Anonymous, read-only snapshots of the public API for each candidate area (`GET /v1/vessels?bbox=...`, at most 100 square degrees, 20 queries a minute without a token, no account): once an hour for 48 hours, counting distinct ships heard in the last 30 minutes. Cost: none to the product; the source's own terms allow anonymous reading. Not done, because the instruction was to propose.
- **Option B, swap boxes on the live subscription.** Use the 16 near-silent boxes (31.1 square degrees, Salvador excluded 28.3 square degrees, which held 0.3 % of port calls: 307 of 101 936 in 16 days, about 19 a day) for candidate areas of about 5 square degrees each: Shanghai/Yangtze (30.5 N, 121.5 E to 32.5 N, 123.5 E), Korea Strait (33.5, 128 to 35.5, 130.5), Malacca to Vietnam lane (1.5, 103.5 to 3.5, 106), Ushant/Biscay (47.5, -6 to 49.5, -3.5), Gulf of Guinea (3, 0 to 5, 2.5), Mona passage (17.5, -69 to 19.5, -66.5), Cape Verde lane (14, -25 to 16, -22.5). Six at a time, two waves of 24 to 48 hours (4 days end to end), each wave needs a configuration change and a restart of the ingest, about minutes each. Cost: at most 19 port calls a day of the silent boxes (0.02 % of all), plus a short gap at each restart. Decision rule: an area counts as heard when at least 20 distinct ships arrive in 24 hours where the first study's gap lines show traffic.
- **What not to do:** no second connection with the live credentials, no new account, no payment, no token request.

## Market context (public pages only; "unverified" = not confirmed from a primary page)

| Source | Coverage type | Access condition | Price public? | Note |
| --- | --- | --- | --- | --- |
| Open Waters AIS (volunteers plus open feeds) | terrestrial, about 185 stations, mostly Europe and US; no satellite | anonymous, free token, contributor (feed a receiver), paid plans | yes (USD 14 to 49 a month; Custom from 499) | https://openwaters.io/ais/pricing/ |
| Digitraffic (Fintraffic) | terrestrial, Baltic/Finland, Class A | open, no account, CC BY 4.0 | free | already in use |
| BarentsWatch / Kystverket | terrestrial (about 90 shore stations, 40 to 60 nm), offshore Equinor stations, satellite, Norwegian economic zone, Svalbard, Jan Mayen | free registration, NLOD 2.0, 14-day window, vessel-size filters | free | already in use; the only satellite element we have |
| Kystverket full AIS Norway (beyond the open feed) | same network, all ship types | application to the Coastal Administration | unverified | https://www.kystverket.no/en/sea-transport-and-ports/ais/access-to-ais-data/ (page read, terms not extracted) |
| Danish Maritime Authority | terrestrial, Danish waters, daily files | open, Danish public data conditions | free | historic only, used by us for port-call backfill (docs/DATA_SOURCES.md) |
| AISHub | terrestrial volunteer exchange: you feed an antenna and receive the pooled stream | own receiver meeting quality rules (10 vessels, 90 % uptime), one request a minute; raw redistribution not allowed | free, in return for a feed | https://www.aishub.net/join-us (read 2027-01-01); its supply to Open Waters ended 1 Jan 2027 |
| Other exchange networks (AIS-catcher community, AIS Friends, Airframes, ShipXplorer and others) | volunteer, terrestrial | feed an antenna; contributor API conditional on uptime and message volume | mostly free for feeders; many terms unconfirmed | https://openwaters.io/ais/compare/ (Open Waters' own comparison, a competitor's summary, "unconfirmed" where they could not verify) |
| MarineTraffic / Kpler | terrestrial plus satellite | quote or feeder arrangement | unverified | Kpler owns MarineTraffic, FleetMon and the Spire maritime business (search result, April 2025 closing); Open Waters says Kpler folded FleetMon away and discontinued the Spire APIs; no primary page read |
| Satellite AIS (Spire Maritime, now under Kpler; ORBCOMM; exactEarth lineage) | global, including open ocean, by design; latency of minutes to hours | commercial contract | not public (quote based); a guide states "priced by usage and feed scope" | unverified; vendor claims of coverage not checked |
| Global Fishing Watch | satellite AIS processed for fishing activity | public map and datasets | free | moved its AIS provider to Kpler on 22 Apr 2026 (search result, unverified from the primary page) |

## Limits

- The layer is a 7-day window in the week after Christmas, shortly before two feeds ended; 4-day persistence is a choice (3 or 5 days changes the class sizes, not the picture). The window may understate traffic in low-season areas.
- The layer counts where *vessels were heard*: silence is not proof of no receiver. It is also a count of cells, not of reception quality, latency or completeness, and it includes Class A and B.
- "Received by us" uses our data after our privacy filter (no Class B, leisure or military), so the source hears more than we can show even inside our boxes.
- The dark-sea line (150 km) and the traffic-evidence cells are our construction; the cells come from our own gap tracks and six reference lanes. Evidence cells near boxes we do not hold are under-represented in gaps we could see.
- Licence: a map built from the Open Waters volunteer aggregate must carry the ODbL notice and, if published, may oblige us to offer the derived cell table; the derived hexagon table was kept out of the repository. Decision for the owner before publishing.
- Market facts come from search snippets and one competitor's comparison page; only the Open Waters, Digitraffic, BarentsWatch, Kystverket and AISHub pages were read directly.
