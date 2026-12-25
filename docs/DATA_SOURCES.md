# Data sources and attribution

Every data source used by this project, with its licence, the credit text to show, and how the data is retrieved. The first table matches the About page (`frontend/src/pages/About.tsx`) and the README. Credit text must stay visible wherever the data is shown or republished. Check each provider's current terms before reuse; the licence column is a summary, not legal advice.

## Sources shown on the About page

| Source | Used for | Licence | Required credit | Retrieval |
| --- | --- | --- | --- | --- |
| [Fintraffic / Digitraffic](https://www.digitraffic.fi/en/terms-of-service/) | Live AIS positions, Finland and surrounding Baltic waters | CC BY 4.0 | Source: Fintraffic / digitraffic.fi. | MQTT stream and REST, no account. |
| [BarentsWatch / Norwegian Coastal Administration](https://developer.barentswatch.no/docs/AIS/live-ais-api/) | Live AIS positions, Norwegian economic zone, Svalbard, Jan Mayen | NLOD (Norwegian Licence for Open Government Data) | Data delivered by BarentsWatch, data owner the Norwegian Coastal Administration. | Streaming API with an OAuth client (`BARENTSWATCH_CLIENT_ID`, `BARENTSWATCH_CLIENT_SECRET`). The open service omits fishing vessels under 15 m and leisure vessels under 45 m. History is limited to 14 days. Contact BarentsWatch before high-traffic use. |
| [Kystverket / BarentsWatch Historic AIS](https://developer.barentswatch.no/docs/AIS/historic-ais-api) | Historic AIS near Norwegian ports, used only to derive earlier port calls | NLOD 2.0 | Contains data from the Norwegian Coastal Administration (Kystverket), delivered by BarentsWatch. The data was processed to derive port calls. | Historic AIS API with the same OAuth client. Raw positions are not stored. |
| [Danish Maritime Authority AIS data](https://www.dma.dk/safety-at-sea/navigational-information/ais-data) | Daily AIS files for Danish waters, used only to derive earlier port calls | Danish public data conditions | Contains data from the Danish Maritime Authority that is used in accordance with the conditions for the use of Danish public data. | Daily CSV files from `aisdata.ais.dk`. Raw positions are not stored. Class B, leisure and military vessels are dropped. |
| [Hong Kong Marine Department vessel arrivals and departures](https://data.gov.hk/en-data/dataset/hk-md-mardep-vessel-arrivals-and-departures) | Port calls at Hong Kong from 1 December 2026 | DATA.GOV.HK Terms and Conditions of Use v1.2 (26 May 2025): commercial and non-commercial use, distribution and reproduction allowed free of charge, with the source identified, the Government's ownership acknowledged, and attribution to the Government, the Marine Department and DATA.GOV.HK | Source: Marine Department, The Government of the Hong Kong Special Administrative Region, via DATA.GOV.HK. The Government of the HKSAR owns the intellectual property rights in the data. | Three XML lists from `www.mardep.gov.hk/e_files/en/opendata/` (arrived in the last 36 h `RP05005i`, in port `RP06005i`, departed in the last 36 h `RP05505i`), polled every 20 min (`HK_MARDEP_ENABLE`, `HK_MARDEP_INTERVAL_MIN`, `backend/app/ingestion/hk_mardep.py`). The lists carry no MMSI: a vessel is matched by IMO number, then call sign, to a `vessels` row; ambiguous or unknown vessels are skipped. Times are Hong Kong time (UTC+8), stored as UTC. Calls go to `port_calls` with `detection_source = HK_MARDEP` at `UN:HKHKG` and to `port_call_provenance` (source `hk_mardep`, licence text). Agent names are not stored. A call detected from AIS for the same vessel within 30 km that overlaps wins. The lists hold no history, so calls before the first poll are only those still listed. |
| [Open Waters](https://openwaters.io/api/ais/) | AIS positions from a global receiver network, selected port approaches outside Finland and Norway | Open Waters API terms and limits (personal use by default) | Used under the Open Waters API terms and limits. | WebSocket with an API key (`OPENWATERS_API_KEY`). Personal-tier data is not commercial-safe: set `OPENWATERS_TIER=commercial` only with a commercial entitlement. Box area and MMSI quotas depend on the token. |
| [NGA World Port Index](https://msi.nga.mil/Publications/WPI) | Port locations and names | U.S. government publication (Pub. 150) | Publication 150 of the U.S. National Geospatial-Intelligence Agency. | Manual download of `UpdatedPub150.csv`, loaded with `make seed-ports`. |
| [UNECE UN/LOCODE](https://unlocode.unece.org/) | Standard port and location codes | UNECE terms on the UN/LOCODE site | Published by UNECE. | Manual download of the production release CSV, loaded with `make seed-ports`. |
| [EMSA THETIS-MRV](https://mrv.emsa.europa.eu/#public/emission-report) | Verified annual CO₂ reports of large ships calling at EU/EEA ports, used to calibrate emission estimates | Public report of the European Maritime Safety Agency | Public annual report of the European Maritime Safety Agency (EMSA). | Annual public XLSX download, loaded with `make import-mrv`. |
| [OpenSanctions](https://www.opensanctions.org/licensing/) | Sanctions flag on vessels. Dataset: maritime vessel list (`OPENSANCTIONS_CSV_URL`, default `data.opensanctions.org/datasets/latest/maritime/maritime.csv`). Fields read: `imo`/`imoNumber`, `mmsi`, `type`/`schema` (vessels only), `risk`/`topics`, `datasets`. Shown as a Sanctioned badge in the vessel panel (vessel API field `sanctioned`). | CC BY-NC 4.0, non-commercial only. Commercial use needs an OpenSanctions licence. | Data from OpenSanctions.org, https://www.opensanctions.org/, licensed CC BY-NC 4.0. | CSV fetched by the backend (`backend/app/ingestion/enrichment.py`) once every 24 h, retried after 5 min on failure. Only the list names are stored (`vessels.sanction_datasets`) plus a `SANCTIONED_MATCH` anomaly. No person or company names are stored. |
| [OpenFreeMap / OpenStreetMap](https://openfreemap.org/) | Navy and Chart basemaps | ODbL (data), OpenFreeMap tile service terms | © OpenStreetMap contributors (ODbL). Tiles by OpenFreeMap. | Vector tiles and styles from `tiles.openfreemap.org`, fetched by the browser. |
| [GEBCO](https://www.gebco.net/) | Bathymetry shading on the Chart basemap | GEBCO terms of use | © GEBCO. | WMS from `wms.gebco.net`, fetched by the browser. |
| [OpenSeaMap](https://www.openseamap.org/) | Seamark overlay (buoys, beacons, lights) | ODbL (OpenStreetMap data) | © OpenSeaMap contributors. | Raster tiles from `tiles.openseamap.org`, fetched by the browser. |
| [EOX Sentinel-2 cloudless](https://s2maps.eu/) | Satellite basemap | CC BY-NC-SA 4.0 (non-commercial, share-alike) | Sentinel-2 cloudless by EOX, CC BY-NC-SA 4.0. Contains modified Copernicus Sentinel data. | WMTS tiles from `tiles.maps.eox.at`, fetched by the browser. Not usable commercially. |

### Port registry corrections

`backend/app/ingestion/port_corrections.py` holds hand corrections to the seeded registry, each with its evidence. They are applied on every seed and, once per startup, to the registry in DuckDB, so a reseed keeps them.

| Port | Correction | Evidence |
| --- | --- | --- |
| `UN:BRSSA` Salvador | Moved from 13°00'S 38°29'W (UN/LOCODE, on land, 4.8 km from the berths) to -12.9709, -38.5164 with a 3 km geofence. Absorbs the duplicate `WPI:12770` Port De Salvador, keeping its WPI number, harbour size, type and draft. | Median of the 42 stationary ships Open Waters last saw in the port of Salvador on 22-23 December 2026, all within 2.5 km. Aratu (`UN:BRARB`) and Madre de Deus (`UN:BRMDD`) stay 16 and 22 km clear of the new geofence. |

### Duplicate WPI and UN/LOCODE rows

The seeder merges a WPI port into the UN/LOCODE row of the same port when the two lie within 15 km and their names are over 0.75 similar. That missed pairs whose names differ in form, such as `WPI:12772` Aratu and `UN:BRARB` Aratu Pt / Candeias (same point), or Port De Salvador and Salvador. A second rule (`port_corrections.pair_duplicates`) now also merges a WPI row and a UN/LOCODE row of the same country within 5 km when all distinctive words of one name appear in the other (words such as port, porto, puerto, harbour, de and ko do not count) and one shared word has at least four letters. Each row is in at most one pair, nearest first. The merged row keeps the UN/LOCODE id and takes the WPI fields as before. For this second rule it also keeps the UN/LOCODE name and point, around which port calls were detected until now, with the larger of the two radii (the first rule keeps the WPI point, as the seeder always has); the inferred zones below can still move it to the berths. In DuckDB the WPI row is deleted only while nothing refers to it; a WPI row still referenced by a port call, voyage, stay or vessel state stays in the table for those rows, carries the same WPI number as the merged row, and is left out of port-call detection and the port list; a vessel berthed there when it was merged counts as berthed at the merged port, its open call closes when it leaves, and the merged port's calls include that row's calls. Every merge is listed in [PORT_ZONES.md](PORT_ZONES.md#duplicate-rows-merged).

### Terminal ports and their main port

UN/LOCODE lists many places of one port complex as ports of their own (Doel, Lillo, Kallo and Zandvliet are docks of Antwerpen; Europoort, Botlek and Maassluis are Rotterdam), and neither it nor WPI records which main port they belong to. `backend/app/ingestion/port_parents.py` links them; port calls are still detected at the terminal. Each call stores its terminal and its main port (`port_call_parents`, as linked when the call was stored); the API returns both (`parent_port_id`, `parent_port_name` with a vessel's calls; `parent_port_id`, `parent_name`, `parent_link` and `terminal_count` with a port; a main port's calls include its terminals' calls), the map shows the main port with the terminal as detail, and a leg between two terminals of one main port is a shift inside that port, not a voyage between ports. The voyages table and the Carbon-Agents contract keep the terminal ids.

- **Hand links** (`HAND_LINKS`), terminals outside the main port's geofence: Baytown and Norsworthy to Houston; Kallo, Lillo, Berendrecht, Doel, Kieldrecht and Zandvliet to Antwerpen; Vlaardingen, Botlek, Maassluis, Europoort and Hoek van Holland to Rotterdam; Kwai Chung to Hong Kong; Pasir Panjang Terminal, Tanjong Penjuru, Jurong and Tuas to Singapore (the refinery islands Pulau Bukom, Pulau Sebarok and Jurong Island stay ports of their own).
- **Inferred links**, not registry data: a port without a WPI harbour size of medium or large whose point lies inside the geofence of a large WPI harbour of the same country belongs to it; of several, the nearest. The port panel says "inferred".

Every link is listed in [PORT_PARENTS.md](PORT_PARENTS.md) (`cd backend && uv run python -m app.ingestion.port_parents --database copy.duckdb`). The links are rewritten from the registry at every startup.

### Port zones inferred from berth stays

UN/LOCODE and WPI give one point per port, often the town or the harbour office, with a radius by harbour size (WPI) or 2 km (UN/LOCODE only). Many berths lie outside that circle, and ships moored there made no port call. `backend/app/ingestion/port_berths.py` fills this in from where ships actually berth, using the Gold stationary stays of every AIS source. **These values are inferred, not registry data.** The API returns them with the port (`inferred` in `/api/ports`) and the port panel on the map says so, with the evidence.

- **Evidence.** A Gold stay counts if the ship is a passenger ship, cargo ship or tanker (AIS types 60-89; tugs, pilots and other service craft stop anywhere), the stay is of type berth (most pings reported moored, or no status and at most 50 m of swing; most pings at anchor make it an anchorage), it lasted at least an hour and swung at most 100 m. Stays start below 0.5 kn and end when the ship leaves the area (see the Silver/Gold rules). Blocked MMSIs are left out. Inland vessels are no evidence: a ship without an IMO number (inland vessels carry an ENI number) with AIS type 69, 79 or 89, or with a barge's hull (beam up to 11.6 m, length 50-140 m).
- **Clusters.** Evidence stays inside no port geofence are grouped into discs of 1.5 km, densest first. A cluster needs at least 15 stays of at least 8 distinct ships.
- **Anchorages.** A cluster where anchorage stays of the same ship types outnumber berth stays is an anchorage and is left out.
- **Locks and waiting berths.** At a lock, or a berth where ships wait for one, ships leave the way they were going; at a terminal they turn back. For each evidence stay, the bearing from the ship's last Silver position 1-10 km before the stay (within 3 h) to the stay is compared with the bearing from the stay to its first position 1-10 km after it. A turn under 60° passes through. A cluster where at least 60% of at least 8 such stays pass through is left out. On the 14-23 December data this removed the Zandvliet/Berendrecht, Kallo, Boudewijn, Kreekrak and Volkerak locks and three waiting moorings on the Saigon river; real terminals pass through 0-25% of the time.
- **Port.** A cluster goes to the port whose point is nearest, if that is within the port's radius plus 6 km and never more than 15 km. Ports with a hand correction are left as they are.
- **Moved point or terminal zone.** When a port's largest cluster holds at least 60% of its clusters' stays and its registry geofence holds at most a tenth as many evidence stays, the port's point and radius move to that cluster. Otherwise each cluster becomes a terminal zone, an extra circle of the port's area. A moved port keeps its registry geofence as a zone, so a stop there still makes a call.
- **No overlap.** Zones are placed largest first and shrink to keep clear of other ports' geofences and zones; a zone that would fall below 500 m or lose half its stays is dropped.
- **Radius.** The 90th percentile of the cluster's distances from its median point plus 500 m, between 1 and 3 km.

The result is stored in `backend/app/ingestion/port_zones.json` with each zone's evidence (stays, distinct ships, first and last day, and the registry point of a moved port) and listed in [PORT_ZONES.md](PORT_ZONES.md). Moved points are applied on every seed and at startup like the hand corrections; terminal zones are used by port-call detection only and are not written to the ports table. The file is regenerated on purpose, on a read-only copy of the hot buffer: `cd backend && uv run python -m app.ingestion.port_berths --database copy.duckdb --write`. A rerun on the same stays gives the same result, also after its moved points were applied.

## Development and reference data (not shown in production)

| Source | Used for | Notes |
| --- | --- | --- |
| NOAA AIS GeoParquet extracts | Replay of recorded AIS in development (`app/ingestion/replay.py`) | U.S. government data. Only used if a file is supplied manually. |
| ITU MID allocation table | Flag state from the MMSI country code (`app/engines/mid_table.py`) | Facts from the ITU MID list, reproduced as a lookup table. |
| EU Implementing Regulation 2023/2449 | Vessel class labels in `app/engines/recognition.py` | EUR-Lex, reuse under the EU's reuse policy. |
| Test fixtures `backend/tests/fixtures/ports/` | Unit tests for the port seeder | Small excerpts of NGA WPI and UN/LOCODE, same terms as above. |

## Third-party software, fonts and icons

- Runtime dependencies are listed in `backend/uv.lock` and `frontend/package-lock.json`. They are permissive (MIT, BSD, Apache-2.0, ISC) apart from build-time and bundled-trust-store exceptions (`lightningcss`, `certifi`: MPL-2.0, unmodified). No GPL or AGPL dependency is used.
- The frontend serves two font families from its own origin (`frontend/public/fonts/`, WOFF2, with their licence texts next to them): Host Grotesk © 2023 The Host Grotesk Project Authors, and Atkinson Hyperlegible Next © Braille Institute of America, both under the SIL Open Font License 1.1 (https://openfontlicense.org). No font is loaded from another host, and the frontend bundles no icon packs.
- The logo wordmark under `docs/brand/` is outlined from Host Grotesk Bold (same licence), so the SVGs need no font. The logo and marks are part of the Leosforge brand kit.
- The map is rendered with MapLibre GL JS (BSD-3-Clause) and Deck.gl (MIT).

## Changing this file

When a source is added or its terms change, update this file, the `sources` list in `frontend/src/pages/About.tsx` and the README table together.

## Planned, not connected

| Source | Status | Terms read on 2026-12-15 |
| --- | --- | --- |
| [AISHub](https://www.aishub.net/terms) | No connector exists; no AISHub data is collected, stored or shown. Listed on the About page as planned. | Access needs an operational receiver feed that meets quality standards (no access without contributing). One API request per minute. Public display and commercial use are allowed with the visible credit "Data: AISHub contributors" linking to aishub.net. Passing raw positions on to others is forbidden. Re-read before connecting. |

## What is never ingested

Leisure and sailing craft, military vessels, Class B transponders and non-vessel MMSIs are dropped at ingestion (`backend/app/privacy.py`). The About page states this under "Coverage and what is left out".


## Public shipping analysis

The public default uses the cleared source variant. The [Open Waters terms](https://openwaters.io/terms/) say “Our APIs are free for non-commercial use within their published limits.” The [licence page](https://openwaters.io/license/) says “Volunteer receptions are CC0 and the volunteer aggregate is ODbL. Other sources keep their own terms, named on every event.” Reviewed 24 December 2026.

The service terms allow non-commercial access. For public derived statistics, credit the volunteer database and offer a published derivative database under ODbL 1.0, including the machine-readable data behind rendered maps. Preserve any additional upstream terms and credit lines. Historic records identify the subscription tier but do not retain all event-level licences. Keep `ANALYSIS_ALL_SOURCES=false` and `ANALYSIS_DEFAULT_VARIANT=cleared` unless those obligations can be established for the data being published. The commercial flag on a voyage remains independent of the display setting.

Analysis uses cleaned Fintraffic/Digitraffic and BarentsWatch tracks, historic Danish and Norwegian calls and Hong Kong Marine Department records, with the credits above. Port and terminal locations use NGA WPI and UNECE UN/LOCODE plus inferred zones. Annual intensities and the separate reported at-berth comparison come from EMSA THETIS-MRV. Ship classes, size bands, flags, berth locations, waiting time and engine loads are inferred. The flag uses the ITU maritime identification digits. No sanctions statistics appear on either page.

Method 2 uses the Fourth IMO GHG Study 2020, tables 16, 17, 19 and 21 and IMO MEPC.308(73) for the light fuel oil factor. VLSFO uses 3.151 kg CO₂/kg, auxiliary 195 g/kWh and boiler 340 g/kWh. EU/EEA and UK berth calls assume marine gas oil at 3.206 kg CO₂/kg, 185 and 320 g/kWh. The methods panel shows class defaults and the sensitivity ranges. These estimates cover onboard combustion only. The heat map uses the class model without MRV calibration and VLSFO throughout. It counts motion up to the next position or arrival, capped at 30 minutes per interval, plus stationary hours at the stay centroid. Values are totals per angular cell. Cell area varies by latitude. Dates cover complete UTC days of retained Silver tracks.

**Berth CO₂ is likely overestimated.** By ship type, the model puts 17–58% of a ship’s CO₂ at berth versus roughly 5–12% in published [EU MRV reports](https://mrv.emsa.europa.eu/). These are ratios of group totals for matched ships. The partial December 2026 sample misses sea activity and may overstate boiler use and berth time on calls without confirmed stays. The published figures cover all of 2025. This comparison does not provide a correction factor.

The six-hour job uses complete UTC days. A 7-day or 30-day window ends at 00:00 UTC today, excluding today. The current month starts appearing after its first complete day. Intraday checks reuse the same publication unless a removal or block requires correction. Aligning the windows prevents intraday comparisons of partial days. Differences between distinct days can still reveal changes involving fewer than five ships.

After removals or blocks, frozen totals are rebuilt from retained data. Historical heat, speed and coverage values can disappear where the cleaned tracks have expired.

[Observable Plot](https://observablehq.com/plot/) (ISC) loads on the analysis page. The separate heat map uses MapLibre, Deck.gl and OpenFreeMap with OpenStreetMap data. Numbers and tables accompany the seven cividis lightness steps.
