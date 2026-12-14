# Data sources and attribution

Every data source used by this project, with its licence, the credit text to show, and how the data is retrieved. The first table matches the About page (`frontend/src/pages/About.tsx`) and the README. Credit text must stay visible wherever the data is shown or republished. Check each provider's current terms before reuse; the licence column is a summary, not legal advice.

## Sources shown on the About page

| Source | Used for | Licence | Required credit | Retrieval |
| --- | --- | --- | --- | --- |
| [Fintraffic / Digitraffic](https://www.digitraffic.fi/en/terms-of-service/) | Live AIS positions, Finland and surrounding Baltic waters | CC BY 4.0 | Source: Fintraffic / digitraffic.fi. | MQTT stream and REST, no account. |
| [BarentsWatch / Norwegian Coastal Administration](https://developer.barentswatch.no/docs/AIS/live-ais-api/) | Live AIS positions, Norwegian economic zone, Svalbard, Jan Mayen | NLOD (Norwegian Licence for Open Government Data) | Data delivered by BarentsWatch, data owner the Norwegian Coastal Administration. | Streaming API with an OAuth client (`BARENTSWATCH_CLIENT_ID`, `BARENTSWATCH_CLIENT_SECRET`). The open service omits fishing vessels under 15 m and leisure vessels under 45 m. History is limited to 14 days. Contact BarentsWatch before high-traffic use. |
| [Kystverket / BarentsWatch Historic AIS](https://developer.barentswatch.no/docs/AIS/historic-ais-api) | Historic AIS near Norwegian ports, used only to derive earlier port calls | NLOD 2.0 | Contains data from the Norwegian Coastal Administration (Kystverket), delivered by BarentsWatch. The data was processed to derive port calls. | Historic AIS API with the same OAuth client. Raw positions are not stored. |
| [Danish Maritime Authority AIS data](https://www.dma.dk/safety-at-sea/navigational-information/ais-data) | Daily AIS files for Danish waters, used only to derive earlier port calls | Danish public data conditions | Contains data from the Danish Maritime Authority that is used in accordance with the conditions for the use of Danish public data. | Daily CSV files from `aisdata.ais.dk`. Raw positions are not stored. Class B, leisure and military vessels are dropped. |
| [Open Waters](https://openwaters.io/api/ais/) | AIS positions from a global receiver network, selected port approaches outside Finland and Norway | Open Waters API terms and limits (personal use by default) | Used under the Open Waters API terms and limits. | WebSocket with an API key (`OPENWATERS_API_KEY`). Personal-tier data is not commercial-safe: set `OPENWATERS_TIER=commercial` only with a commercial entitlement. Box area and MMSI quotas depend on the token. |
| [NGA World Port Index](https://msi.nga.mil/Publications/WPI) | Port locations and names | U.S. government publication (Pub. 150) | Publication 150 of the U.S. National Geospatial-Intelligence Agency. | Manual download of `UpdatedPub150.csv`, loaded with `make seed-ports`. |
| [UNECE UN/LOCODE](https://unlocode.unece.org/) | Standard port and location codes | UNECE terms on the UN/LOCODE site | Published by UNECE. | Manual download of the production release CSV, loaded with `make seed-ports`. |
| [EMSA THETIS-MRV](https://mrv.emsa.europa.eu/#public/emission-report) | Verified annual CO₂ reports of large ships calling at EU/EEA ports, used to calibrate emission estimates | Public report of the European Maritime Safety Agency | Public annual report of the European Maritime Safety Agency (EMSA). | Annual public XLSX download, loaded with `make import-mrv`. |
| [OpenFreeMap / OpenStreetMap](https://openfreemap.org/) | Navy and Chart basemaps | ODbL (data), OpenFreeMap tile service terms | © OpenStreetMap contributors (ODbL). Tiles by OpenFreeMap. | Vector tiles and styles from `tiles.openfreemap.org`, fetched by the browser. |
| [GEBCO](https://www.gebco.net/) | Bathymetry shading on the Chart basemap | GEBCO terms of use | © GEBCO. | WMS from `wms.gebco.net`, fetched by the browser. |
| [OpenSeaMap](https://www.openseamap.org/) | Seamark overlay (buoys, beacons, lights) | ODbL (OpenStreetMap data) | © OpenSeaMap contributors. | Raster tiles from `tiles.openseamap.org`, fetched by the browser. |
| [EOX Sentinel-2 cloudless](https://s2maps.eu/) | Satellite basemap | CC BY-NC-SA 4.0 (non-commercial, share-alike) | Sentinel-2 cloudless by EOX, CC BY-NC-SA 4.0. Contains modified Copernicus Sentinel data. | WMTS tiles from `tiles.maps.eox.at`, fetched by the browser. Not usable commercially. |

## Used by the code but missing from the About page

These need a row on the About page and the README table before the repository goes public, so that the About page, README and this file match.

| Source | Used for | Licence | Required credit | Retrieval |
| --- | --- | --- | --- | --- |
| [OpenSanctions maritime dataset](https://www.opensanctions.org/) | Sanctions flags on vessels (`backend/app/ingestion/enrichment.py`, URL in `OPENSANCTIONS_CSV_URL`) | CC BY-NC 4.0 for non-commercial use; commercial use needs an OpenSanctions licence | Data from OpenSanctions.org, with the dataset names shown. Confirm the exact wording on the dataset page. | CSV fetched from `data.opensanctions.org` by the backend. |

## Development and reference data (not shown in production)

| Source | Used for | Notes |
| --- | --- | --- |
| NOAA AIS GeoParquet extracts | Replay of recorded AIS in development (`app/ingestion/replay.py`) | U.S. government data. Only used if a file is supplied manually. |
| ITU MID allocation table | Flag state from the MMSI country code (`app/engines/mid_table.py`) | Facts from the ITU MID list, reproduced as a lookup table. |
| EU Implementing Regulation 2023/2449 | Vessel class labels in `app/engines/recognition.py` | EUR-Lex, reuse under the EU's reuse policy. |
| Test fixtures `backend/tests/fixtures/ports/` | Unit tests for the port seeder | Small excerpts of NGA WPI and UN/LOCODE, same terms as above. |

## Third-party software, fonts and icons

- Runtime dependencies are listed in `backend/uv.lock` and `frontend/package-lock.json`. They are permissive (MIT, BSD, Apache-2.0, ISC) apart from build-time and bundled-trust-store exceptions (`lightningcss`, `certifi`: MPL-2.0, unmodified). No GPL or AGPL dependency is used.
- The frontend bundles no font files and no icon packs. `Inter` is named in the CSS and falls back to system fonts.
- The logo wordmarks under `docs/brand/` are outlined from Noto Sans Bold, © The Noto Project Authors, licensed under the SIL Open Font License 1.1 (https://openfontlicense.org). The font itself is not distributed.
- The map is rendered with MapLibre GL JS (BSD-3-Clause) and Deck.gl (MIT).

## Changing this file

When a source is added or its terms change, update this file, the `sources` list in `frontend/src/pages/About.tsx` and the README table together.
