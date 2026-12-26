# CONTRACT_CARBON_AGENTS.md — Locked Interface (v1.2)

This contract governs data exchanged between **OpenSeaWatch** (producer) and **Carbon-Agents** (consumer).
**Boundary Rule:** OpenSeaWatch outputs **Tank-to-Wheel (TTW)** vessel activity only. Carbon-Agents owns all **GLEC v3.3 / ISO 14083** math (WTT uplift, SFD routing, TEU/mass allocation, reefer surcharges, and logistics hub factors).

## 1. Shared Constants & Invariants
- **Timestamps:** UTC ISO-8601 strings in JSON (`YYYY-MM-DDTHH:MM:SSZ`); UTC `TIMESTAMP` in Parquet.
- **Ports:** Uppercase 5-character `UN/LOCODE` (e.g., `CNSHA`, `NLRTM`, `SGSIN`); `null` if WPI-only.
- **Distance Units:** Explicit `_km` (kilometers) and `_nm` (nautical miles, `1 nm = 1.852 km`).
- **Emissions Boundary:** Always `"TTW"`. Never pre-apply WTT factors.

### Locked `glec_vessel_class` Enum
`container_lt_2000_teu` | `container_2000_8000_teu` | `container_gt_8000_teu` | `bulk_carrier` | `oil_tanker` | `chemical_tanker` | `lng_carrier` | `roro` | `general_cargo` | `passenger_ferry` | `other`

### Locked `intensity_source` Enum
`EU_THETIS_MRV` | `AIS_PHYSICS`

### Locked `data_tier` Enum
`MODELLED` (actual voyage + MRV or AIS physics) | `VESSEL_REFERENCE` (vessel specs/MRV found, voyage not captured) | `NOT_FOUND` (Carbon-Agents falls back to GLEC default trade lane)

---

## 2. REST Endpoint Contract

`GET /api/voyages/context`

### Query Parameters
- `imo` (int, optional — required if `mmsi` omitted)
- `mmsi` (int, optional — required if `imo` omitted)
- `origin` (string, optional — 5-char `UN/LOCODE`)
- `dest` (string, optional — 5-char `UN/LOCODE`)
- `date` (string, optional — `YYYY-MM-DD` target arrival date; matches within ±30 days)

- `commercial_safe_only` (bool, default `true`) filters voyage candidates before matching and stitching. A filtered leg breaks the chain. Set to `false` to opt in to restricted or unverified voyages.

`GET /api/voyages` also accepts `commercial_safe_only`, with default `false`. Each listed leg includes its boolean `commercial_safe` value.
`actual_sailed_km` includes the estimated sea route through repaired AIS gaps.
`estimated_route_km` is the included length in kilometres, zero for legs without a repair.
It is the full replacement distance, not the increase over the straight line. The context
sums this field over the matched legs. Do not add it again. Rejected gaps retain their
straight-line distance and contribute zero to this field.

Machine callers behind Cloudflare Access can send a service token in the `CF-Access-Client-Id` and `CF-Access-Client-Secret` request headers. Keep the token server-side.

### Response (`200 OK` — Always returns structured JSON, even on partial matches)
```json
{
  "contract_version": "1.2",
  "match_status": "EXACT",
  "vessel": {
    "imo": 9811000,
    "mmsi": 353136000,
    "name": "EXAMPLE VESSEL",
    "flag_iso2": "PA",
    "glec_vessel_class": "container_gt_8000_teu",
    "length_m": 399.0,
    "beam_m": 59.0,
    "fuel_type_assumed": "VLSFO"
  },
  "voyage_tce": {
    "voyage_ids": ["v_001", "v_002"],
    "origin_unlocode": "CNSHA",
    "dest_unlocode": "NLRTM",
    "intermediate_hubs": ["SGSIN"],
    "departure_ts": "2026-10-12T08:15:00Z",
    "arrival_ts": "2026-11-14T19:40:00Z",
    "actual_sailed_km": 22480.5,
    "estimated_route_km": 0.0,
    "actual_sailed_nm": 12138.5,
    "avg_sog_knots": 16.4,
    "ais_coverage_pct": 0.91
  },
  "emissions_ttw": {
    "boundary": "TTW",
    "data_tier": "MODELLED",
    "intensity_source": "EU_THETIS_MRV",
    "mrv_reporting_year": 2025,
    "ttw_kg_co2_per_nm": 182.4,
    "ttw_g_co2_per_transport_work": 8.9,
    "transport_work_unit": "g_co2_per_m_tonnes_nm",
    "estimated_voyage_ttw_tonnes_co2": 2214.2
  },
  "provenance": {
    "sources": ["AIS_OPENWATERS_COMMERCIAL", "EU_THETIS_MRV_2025", "UN_LOCODE"],
    "commercial_safe": true,
    "parquet_uri": "r2://openseawatch-data/events/voyages.parquet",
    "generated_at": "2026-12-10T13:00:00Z"
  }
}
```

### Match behavior and commercial provenance

- **`EXACT`** returns the vessel and matched voyage. `provenance.commercial_safe` is `true` only if all matched legs have verified commercial-safe AIS position sources. It is `false` if an opted-out request matches a restricted or unverified leg.
- **`VESSEL_ONLY`** returns a vessel reference with `voyage_tce: null`, `data_tier: "VESSEL_REFERENCE"`, and `estimated_voyage_ttw_tonnes_co2: null`. With the commercial filter enabled, this fallback uses verified EU THETIS-MRV evidence and may resolve the IMO from the registry. Carbon-Agents can pair the verified intensity with SFD distance.
- **`NOT_FOUND`** returns `null` for `vessel`, `voyage_tce`, and `emissions_ttw`. The commercial default returns this when it finds neither an eligible voyage nor an MRV reference.
- Both fallback statuses return `provenance.commercial_safe: false` because they have no matched voyage. The flag describes contributing AIS positions. Source metadata for these results describes the evidence returned.

---

## 3. Direct Cloudflare R2 Parquet Contract

Carbon-Agents may read these ZSTD Parquet files directly from `r2://<R2_BUCKET>/` with zero egress:

### `events/voyages.parquet`

Commercial consumers **must** apply `WHERE commercial_safe IS TRUE` to direct Parquet reads, including reads using a URI from a filtered API response. This file includes restricted and unverified rows. Existing voyage rows default to `false` after migration.
| Column | Type | Nullable | Notes |
| :--- | :--- | :--- | :--- |
| `voyage_id` | `VARCHAR` | No | Unique leg ID |
| `mmsi` | `BIGINT` | No | 9-digit MMSI |
| `imo` | `BIGINT` | Yes | 7-digit IMO |
| `origin_port_id` | `VARCHAR` | No | OpenSeaWatch port key |
| `origin_unlocode` | `VARCHAR` | Yes | 5-char UN/LOCODE |
| `dest_port_id` | `VARCHAR` | No | OpenSeaWatch port key |
| `dest_unlocode` | `VARCHAR` | Yes | 5-char UN/LOCODE |
| `departure_ts` | `TIMESTAMP` | No | UTC |
| `arrival_ts` | `TIMESTAMP` | No | UTC |
| `actual_sailed_km` | `DOUBLE` | No | Sum of AIS distances including repaired sea routes |
| `actual_sailed_nm` | `DOUBLE` | No | `actual_sailed_km / 1.852` |
| `avg_sog_knots` | `DOUBLE` | Yes | Mean leg speed |
| `ais_coverage_pct` | `DOUBLE` | Yes | `0.0` to `1.0` |
| `estimated_voyage_ttw_t_co2` | `DOUBLE` | Yes | Metric tonnes TTW CO2 |
| `ttw_kg_co2_per_nm` | `DOUBLE` | Yes | Effective TTW intensity |
| `intensity_source` | `VARCHAR` | No | `EU_THETIS_MRV` or `AIS_PHYSICS` |
| `mrv_reporting_year` | `INTEGER` | Yes | e.g., `2025` |
| `boundary` | `VARCHAR` | No | Always `'TTW'` |
| `commercial_safe` | `BOOLEAN` | No | True only if every contributing AIS observation had an allowed source, including observations sharing a timestamp |
| `estimated_route_km` | `DOUBLE` | No | Kilometres included in `actual_sailed_km` from repaired routes, otherwise zero |

### `reference/thetis_mrv.parquet`
Mirrors `vessel_emissions_mrv` (`imo`, `reporting_year`, `mrv_ship_type`, `total_co2_tonnes`, `total_co2eq_tonnes`, `ttw_kg_co2_per_nm`, `ttw_g_co2_per_transport_work`, `transport_work_unit`).

## Changelog

### 1.2 · 2026-12-26

Adds `estimated_route_km` to the voyage list, matched voyage context and voyage Parquet
export. It counts the kilometres already included in `actual_sailed_km` from repaired
passages, including estimated port approaches. Rejected gaps contribute zero.
The context now reports `contract_version` as `"1.2"`. All other field names, units and
`commercial_safe` rules from 1.1 remain unchanged.
