# Data analysis page: research and design (phase 1)

Status: design only, nothing built. Written 2026-12-23 on `main` at `4290ed6`. Every count below comes from a read-only copy of the production hot buffer taken on 2026-12-23 at 22:20 UTC; the copy was deleted afterwards. Mockup: [`analysis-page-mockup.html`](analysis-page-mockup.html). Open it in a browser; its numbers are for illustration only.

Goal: a public page at `/analysis` with charts for lanes, ports, the fleet and estimated emissions, including emissions at berth, alongside the per-ship vessel panel that already exists. Every modelled, inferred or default value on the page is marked and carries an uncertainty range, and every source is credited.

---

## 1. Inventory: what we hold and what we compute

### 1.1 Volumes (production copy, 2026-12-23)

| Table | Rows | Span | Notes |
| --- | --- | --- | --- |
| `ais_positions` (Bronze, hot) | 17.2 M | last 48 h | 6.1 M Open Waters personal, 5.6 M BarentsWatch, 5.5 M Digitraffic |
| `silver_ais_positions` | 28.8 M | from 2026-12-14 10:00 | cleaned tracks, stays compressed |
| `gold_stationary_stays` | 231 k | from 2026-12-14 | 171 k berth, 44 k anchorage (closed); `port_id` is **never filled** (see 1.4) |
| `port_calls` | 83.7 k | from 2026-12-01 | 66.2 k live geofence (from 12-12), 13.2 k BarentsWatch historic and 4.2 k DMA backfill (12-01 to 12-12), 85 HK MARDEP |
| `voyages` (legs) | 43.5 k | from 2026-12-01 | 19.9 k start and end at the same port, 1.7 k under 1 nm, only 726 over 500 nm |
| `vessels` | 45.2 k | n/a | IMO 61 %, length 96 %, draught 78 %, flag 99 %, **gross tonnage 0 %**, no DWT or TEU column |
| `ports` | 14.2 k | n/a | WPI and UN/LOCODE, hand corrections, inferred zones and parent ports |
| `vessel_emissions_mrv` | 17.5 k | reporting year 2025 only | 11.3 k with a tonne-nm transport-work intensity |
| `fact_voyage` / `fact_stay` / `fact_port_call` | 44.1 k / 227 k / 72.2 k | n/a | Gold; only 17.5 k port-call facts carry a `source_key` (the backfilled ones) |
| `agg_port_activity` | 201 cells | one week (2026-11-30) | 1,681 cells suppressed under the 5-vessel rule |

### 1.2 Positions and coverage

- **Sources.** Digitraffic (Finland and the Baltic; 970 ships in 48 h), BarentsWatch (Norwegian EEZ; 3,943 ships), Open Waters personal tier (selected port approaches worldwide, about 400 square degrees; 25,686 ships). DMA and BarentsWatch historic data were used only to derive port calls from 1 to 12 December; their raw positions were not stored.
- **Where data is thin.** Outside Finland and Norway we only see Open Waters boxes around port approaches. Open sea between those boxes is mostly dark. Legs between two Open Waters ports therefore have gaps: the median `ais_coverage_pct` of the MRV-calibrated, non-commercial-safe legs is 0.51, against 1.0 for the Nordic feeds. The busiest 10° cells outside the Nordics are the Channel and North Sea, the Singapore Strait, the Pacific Northwest, eastern Australia, Spain, Japan and the Bosporus.
- **Time.** Port calls start on 2026-12-01 (backfill: Norway and Denmark only until 12-12). Live worldwide collection starts on 12-12/13. Silver and stays start on 12-14. MRV covers 2025.
- **Retention (to confirm).** The brief says raw positions are kept 90 days. The code and `docs/DATA_MODEL.md` say something else: Bronze 48 h in the hot buffer (`HOT_BUFFER_RETENTION_HOURS=48`), 30 days in the lake (`LAKE_RETENTION_DAYS=30`), Silver up to 90 days (`SILVER_RETENTION_DAYS`, capped at 90). Gold facts are kept with no fixed end. **Design consequence:** every aggregate on the page must be built from facts and port calls, which are kept, or must be computed from Silver before it expires (speed profiles). Nothing on the page may need raw positions older than 30 days.
- **What is never ingested.** Class B, leisure and sailing craft, military vessels, non-vessel MMSIs (`backend/app/privacy.py`) and blocklisted MMSIs. The page inherits this, and every query also excludes `mmsi_blocklist`.

### 1.3 Port calls

- **Live geofence detection** (`engines/port_calls.py`): a call opens after 15 min slow (≤ 1 kn or nav status 1/5) inside a port area and closes on leaving 1.25 × the radius. Port areas are the registry point plus the **inferred terminal zones** from berth stays (`port_zones.json`, documented in `PORT_ZONES.md`) and hand corrections.
- **Parent ports** (`port_call_parents`): each call stores its terminal and its main port (hand links such as Kallo → Antwerpen, inferred links for small ports inside a large harbour's geofence). Analysis rolls up by the **main port** and lists terminals as detail.
- **HK MARDEP**: 85 calls at `UN:HKHKG` matched by IMO or call sign. These calls carry no positions, so they produce **no legs** (`assemble_voyage` accepts only geofence and Digitraffic origins) and no berth/anchorage split.
- **Backfill** (BarentsWatch historic, DMA): port calls only, commercial-safe sources.
- Dwell: 15.9 % of calls are still open. Quantiles of closed calls: p10 0.7 h, median 7.0 h, p90 41.8 h, p99 145 h.

### 1.4 Legs and voyages

- A leg is a `voyages` row from one port call to the next (`engines/voyages.py`): Haversine sum of the positions in between, mean speed, coverage (share of hours with a fix) and a TTW CO₂ estimate.
- **Labelling** (`db/legs.py`): shift (two overlapping port areas, or two terminals of one main port), round trip (same labelled port) or voyage. The labelling runs **per vessel in Python** for the panel. The analysis needs it set-wise for all legs (see 4.1).
- Top real lanes by legs (excluding same-port): Tanger Med ↔ Algeciras (about 180 each way), Helsinki ↔ Tallinn (about 113), Kowloon ↔ Wan Chai, Keppel ↔ Sekupang, Moss ↔ Horten. Rotterdam ↔ Botlek and Yokohama ↔ Kawasaki also rank high, but they are shifts or terminal moves, which shows why the shift rules must be applied before ranking lanes.
- `voyage_port_areas` decides shifts while positions exist, so it must keep running before the lake drops the positions after 30 days.

### 1.5 The CO₂ engine as it is today (`engines/emissions.py`)

| Aspect | Today |
| --- | --- |
| Boundary | Tank-to-wheel CO₂ only. No CH₄, N₂O, black carbon or CO₂e. No well-to-tank. |
| Classes | 11 locked vessel classes (`glec_vessel_class`, named after the GLEC Framework classes: three container size bands, bulk, oil tanker, chemical tanker, LNG, ro-ro, general cargo, passenger ferry, other) plus proxies for Fishing, Tug, Pleasure, HighSpeed. The class is **inferred** from AIS type and dimensions (`engines/recognition.py`), or from the MRV ship type, never taken from a registry. |
| Physics (`AIS_PHYSICS`) | power = main kW × (length ÷ reference length) × load + auxiliary kW[mode] + boiler kW[mode]; load = (speed ÷ service speed)³ clamped to 0.02–1; fuel = power × SFOC (190–210 g/kWh, **the main-engine value is used for auxiliaries and boilers too**); CO₂ = fuel × 3.114. |
| Factor table | One row per class: design main kW, reference length, service speed, SFOC, auxiliary and boiler kW for sea / manoeuvring / berth. The comment cites IMO Fourth GHG Study Table 17 and the EPA port inventory method and marks the design inputs as proxies. |
| MRV calibration (`MRV_CALIBRATED` / `EU_THETIS_MRV`) | Under way above 1 kn with a 2025 MRV per-distance intensity: kg/nm = MRV kg/nm × (speed ÷ service speed)². A leg is labelled `EU_THETIS_MRV` if any segment was calibrated, so the label covers mixed legs. |
| Leg integration | Per segment between fixes. Mode is MANOEUVRING when speed ≤ 1 kn or nav status 1/5, otherwise UNDER WAY. **The BERTHED mode is never used for legs**, so time between a call's arrival and departure is counted nowhere. Anchorage waiting outside the port area falls inside the leg and is charged at manoeuvring auxiliary and boiler loads. |
| Live | `vessel_latest_state.live_ttw_kg_co2_hr` / `_nm` per snapshot, BERTHED mode included (not summed anywhere). |

Totals stored today (legs since 12-01): 468 kt TTW CO₂ (AIS physics 269 kt, MRV-calibrated 199 kt). 70 % of legs are **not** commercial-safe.

**Known gaps** that the page must disclose, and that phase 2 should partly fix:

1. Emissions at berth are not counted (see section 3).
2. The CO₂ factor 3.114 is the IMO factor for HFO. The code calls the fuel VLSFO, whose IMO factor (as an LFO) is 3.151. EU/EEA rules require ≤ 0.1 % sulphur fuel at berth (MGO, 3.206). The CO₂ difference is about 1–3 %.
3. One SFOC per class for main engines, auxiliaries and boilers. In the IMO method auxiliaries burn more per kWh than the main engine (high-200s g/kWh) and boilers more still (about 300 g/kWh); the exact values come from the study's tables, to check in phase 2.
4. One fuel for every ship: LNG carriers burning boil-off gas, LNG-fuelled ships, and battery or shore-powered ferries (common in Norway, which makes up a third of our calls) are all modelled on oil. These are overestimates.
5. No draught or load correction, no weather, and linear length scaling.
6. MRV coverage differs by class. Of ships seen: chemical tanker 100 %, ro-ro 100 %, LNG 99 %, container 59–73 %, bulk 42 %, general cargo 20 %, oil tanker 14 %, passenger 11 %. MRV covers only ships over 5,000 GT calling at EU/EEA ports, and only 2025.
7. No cargo data (no gross tonnage, DWT or TEU filled), so **no leg can have a CO₂ per tonne-km**. Allocating CO₂ to cargo is also outside this repository's boundary (AGENTS rule 7). The only per-tonne-km figure we can show is the **MRV-reported annual transport-work intensity** of each ship, as reported.
8. Stays carry no `port_id`; berth time per call must be computed by overlap (90 % of calls since 12-15 have an overlapping stay).

---

## 2. Page structure

Route `/analysis` (link in the page bar next to Docs). Filters sit in one row at the top: **period** (fixed windows: last 7 days, last 30 days, each calendar month, all since 1 Dec), **region** (Nordic feeds / Open Waters approaches / all), **vessel class**. Every section has a "table" toggle and a "how this is computed" disclosure. Fixed windows, not free date ranges: the distinct-vessel counts and small-cell suppression are then exact, and every response can be cached.

Legend for "Today": ✅ computable now from stored data · 🟡 needs a new aggregate or side table from existing data · 🔴 needs new data or a new method.

The Silver/Gold job checks analysis every 6 h (`SILVER_GOLD_INTERVAL_MIN=360`). Windows cover whole UTC days and exclude the current day. Checks reuse the same publication until the next UTC day unless a removal or block requires a rebuild. Heat-map months freeze after their last complete day. Weekly Gold aggregates have a 14-day grace period.

### 2.0 Header
- KPI tiles: legs, port calls, distinct ships, ports with calls, TTW CO₂ at sea (t), at berth (t, modelled, with range). ✅/🟡
- A banner when the window includes data not cleared for commercial use (see 2.6).

### 2.1 Lanes
| Chart / table | Source | Metric definition | Today |
| --- | --- | --- | --- |
| Busiest port pairs (bar, top 15, direction-agnostic with a toggle) | `voyages` + set-wise leg labels + `port_call_parents` | legs of kind *voyage* between main ports; shifts and round trips excluded; ≥ 5 distinct ships per pair | 🟡 |
| Lane map (Deck.gl ArcLayer on the existing MapLibre basemap) | same | arc width = legs; colour = one hue by median CO₂ per leg; only pairs shown in the table | 🟡 |
| Transit time per lane (dot + p10–p90 range) | `voyages` | arrival − departure of the leg, median and p10/p90; mean speed | 🟡 |
| Traffic over time (daily legs, line, top 5 lanes as small multiples) | `voyages` | legs departing per UTC day | 🟡 |
| Lane detail table | same | legs, ships, median nm, median h, median coverage, CO₂ per leg (central, basis split MRV/physics) | 🟡 |

### 2.2 Ports
| Chart / table | Source | Metric definition | Today |
| --- | --- | --- | --- |
| Port calls by main port (bar, top 20; terminals on expand) | `port_calls` + `port_call_parents` | closed and open calls arriving in the window | ✅ |
| Dwell / turnaround distribution per port (box: p10, median, p90) | `port_calls` | departure − arrival of closed calls (call = time inside the port area, including berth shifts) | ✅ |
| Time at berth vs. anchorage waiting (stacked bar per port) | new side table `call_stay_time` (4.1) | berth h = berth-type stays overlapping the call; waiting = anchorage stays of the same ship ending ≤ 6 h before arrival within 30 km | 🟡 (from 12-14 only) |
| Ship mix per port (100 % bar by class, length bands) | `port_calls` + `vessels` | calls by class; cells < 5 ships fold into "other" | ✅ |
| Busiest terminals (table) | `port_call_parents`, inferred zones | calls per terminal; inferred zones labelled "inferred" | ✅ |
| Calls per day (line, selected port) | `port_calls` | arrivals per UTC day | ✅ |
| HK MARDEP (note) | `port_call_provenance` | calls only, credited; no berth split, no legs | ✅ |

### 2.3 Fleet
| Chart / table | Source | Metric definition | Today |
| --- | --- | --- | --- |
| Distinct ships by class (bar) | `port_calls`/`voyages` + `vessels` | ships with ≥ 1 call or leg in the window | ✅ |
| Length bands (histogram, 25 m bins) | `vessels.length_m` | AIS-reported length; 4 % unknown | ✅ |
| Flag mix (bar, top 15 + other) | `vessels.flag_iso2` | flag **derived from the MMSI MID** (not a registry); disclosed | ✅ |
| Speed profile by class (histogram of hours by 1-kn SOG bin, under way only) | Silver under-way pings, computed before expiry | hours spent per bin, Nordic feeds only, or all with a coverage note | 🟡 |
| Sanctions-flagged ships (count only) | OpenSanctions (CC BY-NC) | count, no names; NC licence noted | ✅ (optional) |

### 2.4 Emissions (TTW CO₂, estimated)
| Chart / table | Source | Metric definition | Today |
| --- | --- | --- | --- |
| At sea vs. at berth vs. anchorage (stacked bar, with uncertainty whiskers) | `voyages` + new berth estimate | t CO₂ per phase, central with low/high | 🟡/🔴 (berth) |
| By vessel class (bar) | same | t CO₂; share MRV-calibrated vs physics | ✅ sea / 🟡 berth |
| Per lane (table, from 2.1) | `voyages` | t per leg median, kg/nm median | 🟡 |
| Per port (bar: berth + anchorage CO₂ in port, top 20) | berth estimate | t CO₂ at berth and waiting, per main port | 🟡 |
| kg CO₂ per nm by class (box) | `voyages.ttw_kg_co2_per_nm` | leg intensity, voyages only | ✅ |
| Per tonne-nm (box by MRV ship type) | `vessel_emissions_mrv.ttw_g_co2_per_transport_work` where unit = tonne-nm | **as reported to EMSA for 2025, annual, per ship**; not our leg estimate; ships in our window only | ✅ |
| Basis share (bar) | `voyages.intensity_source` | share of legs and CO₂ by basis | ✅ |

### 2.5 Coverage
| Chart / table | Source | Metric | Today |
| --- | --- | --- | --- |
| Coverage map (10° or 1° grid of ships seen per day, by source) | Silver (aggregated daily before expiry) | distinct ships per cell per day | 🟡 |
| Feed timeline (what exists from when) | static + `lake_watermarks` | backfill 12-01→12-12 Norway/Denmark, live 12-12/13, Silver 12-14, MRV 2025 | ✅ |
| Leg coverage by region (box of `ais_coverage_pct`) | `voyages` | share of hours with a fix | ✅ |
| Commercial-safe share (bar per section) | `commercial_safe`, `dim_source` | share of legs and calls from cleared sources | ✅ |
| Suppressed cells (count) | aggregate builder | cells hidden under the 5-ship rule | 🟡 |

### 2.6 Methods, sources and the commercial flag
- Text block per method (leg CO₂, berth CO₂, shifts, inferred zones, parent ports, flag from MID, class inference), with the factor tables published as tables and a methodology version shown on every chart.
- Source credits: the full list from `About.tsx`/`DATA_SOURCES.md` for each source used in the visible charts (Digitraffic CC BY 4.0, BarentsWatch/Kystverket NLOD, DMA, HK MARDEP with the HKSAR wording, Open Waters, NGA WPI, UNECE, EMSA THETIS-MRV, OpenSanctions if shown, the basemap credits on the lane map).
- **What `commercial_safe = false` means on a public page.** Open Waters personal-tier data is used under Open Waters' terms for personal, non-commercial use. The site is already non-commercial (PolyForm Noncommercial) and the map already shows these positions. For the analysis page this means:
  1. Charts may include those legs and calls, but each section shows the share that comes from non-cleared sources, and the page says plainly that these numbers may not be reused commercially.
  2. No bulk download, CSV or open API of aggregates that include non-cleared data. If downloads are offered later, offer them only for the commercial-safe subset (Digitraffic, BarentsWatch, DMA, BarentsWatch historic, HK MARDEP), with that subset's credits.
  3. A toggle "cleared sources only" recomputes every chart from commercial-safe rows (a precomputed second variant, not a client-side filter).
  4. **Owner check needed:** confirm that Open Waters' terms allow public display of statistics derived from personal-tier data. If not, the default view becomes cleared sources only and the Open Waters regions disappear from the page.
- No individual ship is named or ranked on the page (no "top emitters"). Per-ship values stay in the vessel panel. Modelled CO₂ attached to named ships is a claim we cannot support with ±30–50 % uncertainty in a league table.
- Nothing on the page names or links the downstream consumer of the TTW data.

---

## 3. Emissions at berth and during cargo handling

### 3.1 Method (recommended)
The bottom-up activity method of the **IMO Fourth GHG Study 2020**, which the factor table already cites, applied to time at berth and time at anchor:

`CO₂(stay) = Σ_engine [ P(engine, class, size, phase) × t(phase) × SFC(engine, fuel) ] × CF(fuel)`

- `engine` ∈ {auxiliary engines, boilers}. The main engine is off at berth and at anchor.
- `P`: auxiliary and boiler power by ship type, size band and phase (at berth, at anchorage). The IMO study tabulates both phases. Our table has a berth column but no anchorage column, so phase 2 adds anchorage values and re-checks every row against the study's tables (the current values are "representative" and should be checked one by one).
- `SFC`: auxiliary and boiler values by fuel from the same study, kept separate from the main-engine SFOC.
- `CF` (IMO MEPC guidelines): MGO 3.206 at berth in EU/EEA/UK/Norwegian ports (≤ 0.1 % sulphur rule at berth), elsewhere the factor of the fuel we assume at sea. The fuel assumption is shown on the page.
- **Cross-checks, not replacements:** EMEP/EEA Air Pollutant Emission Inventory Guidebook, 1.A.3.d navigation, Tier 3 hotelling, and the US EPA Port Emissions Inventory Guidance (2022) hotelling loads. Both use the same structure, so the three can be compared row by row and the spread used as one input to the uncertainty band.
- **Validation against reported data:** EMSA THETIS-MRV public reports also contain each ship's annual "CO₂ emissions which occurred within ports under a Member State's jurisdiction at berth" (to confirm in the 2025 workbook; our importer does not read it yet). Compare the share of at-berth CO₂ in total CO₂ per MRV ship type with our modelled share for the same ships in EU/EEA ports. This is a plausibility check of the order of magnitude, not a calibration: MRV gives no time at berth.

### 3.2 Inputs from our data
| Input | Where | Gap |
| --- | --- | --- |
| Time at berth per call | Berth-type Gold stays overlapping the call (`gold_stationary_stays`, nav status mostly moored, or ≤ 50 m swing) | Stays exist from 12-14. Earlier calls fall back to dwell time, flagged `basis = dwell_only` with a wider band. HK MARDEP calls have no positions: arrival to departure from MARDEP, flagged. |
| Time at anchor before the call | Anchorage-type stays of the same ship ending ≤ 6 h before arrival, ≤ 30 km from the port | Threshold to calibrate on the data. Anchorage away from any call stays unattributed ("anchorage, no port"). |
| Ship type and size band | `vessels.glec_vessel_class`, `length_m` (proxy for size; no GT, DWT or TEU) | Class inferred. Size by length only. |
| Fuel and sulphur zone | Port country | Assumption, disclosed. |
| Shore power | **Not observable** | Ports and ships with shore power or batteries (many Norwegian ferry and cruise berths, some in Rotterdam, Hamburg, Kiel and elsewhere) are overestimated. Mark passenger ferries and cruise ships in those countries, or show them separately. A documented list of shore-power berths could be added later. |
| Ships in scope | AIS 60–89 (passenger, cargo, tanker) only | Tugs, fishing and service craft are not modelled at berth. Shown as "not modelled". |

### 3.3 What it can and cannot claim
- **Can:** an estimate of the ship's own fuel burnt at berth and at anchor (auxiliary engines and boilers), per port, class and phase, with a range. This includes ship-side power used during cargo work: cargo pumps on tankers (often steam-driven, which is why tanker boiler load at berth is high), the ship's own cranes on geared bulk and general cargo ships, and reefer containers plugged into the ship's power.
- **Cannot:** emissions of shore cranes, straddle carriers, terminal tractors, trucks or rail, or of shore power generation. These are terminal or grid emissions, not ship emissions, and are out of scope. Say so on the page.
- **Cannot see loading or unloading.** AIS shows that a ship is moored, not what it is doing. Waiting at the berth, bunkering, repairs and lay-up all look the same. So the page shows one figure, "at berth (hotel load and ship-side cargo handling)", never a separate "loading emissions" figure.
- **A possible later signal (🔴):** the change in AIS-declared draught between arrival and departure (entered by the crew, often stale) hints at loading (deeper) or discharging (shallower). For tankers this could choose the upper band (discharge with cargo pumps) or the lower band. It needs a new side table recording draught at each call's arrival and departure, because `vessels.draught_m` holds only the current value. It is an inference and must be labelled as one.

### 3.4 Uncertainty
Published as a low / central / high band for every berth number. The bands are our judgement, informed by the spread between IMO, EMEP/EEA and EPA, and documented with the method:

| Component | Band (indicative, to fix in phase 2) | Why |
| --- | --- | --- |
| Auxiliary power at berth | ×0.5 to ×1.5 of the table value | Varies by ship age, reefer count, hotel load. The three references differ by up to about 2× for some classes. |
| Boiler at berth, tankers | heating only (≈ 0.2×) to full discharge (1×) | Discharge with steam pumps dominates. Loading uses shore pumps. We cannot tell which. |
| Boiler, other classes | ×0.5 to ×1.5 | Heating demand depends on fuel and climate. |
| Time at berth | ±10 % with stays, ±30 % with dwell only | Stay boundaries vs call boundaries. |
| SFC and CF | ±5 % | Fuel and engine type assumed. |
| Shore power | one-sided: true value can be ~0 | Not observable. Flagged, not in the band. |

Combined per stay, roughly −50 % / +60 %. For a port total the band does not shrink with averaging, because the errors are systematic per class, so ports show the summed low and summed high. At-sea leg CO₂ gets a band too: about ±20 % for MRV-calibrated legs and ±40 % for physics legs, plus a coverage flag when `ais_coverage_pct` < 0.8. The exact rules go into the methods text.

---

## 4. Technical plan

### 4.1 Backend aggregates (new module `backend/app/db/analytics.py`, run through the single writer)
New side tables only. No existing column changes (schema freeze).

| Table | Grain | Built from |
| --- | --- | --- |
| `leg_labels` | voyage_id → kind (voyage/shift/round_trip), from/to main port | set-wise port of `legs.vessel_legs` logic (union-find per vessel in Python over all legs: 43 k rows, well under a second) |
| `call_stay_time` | call_id → berth_h, anchorage_wait_h, basis (`stays` / `dwell_only` / `mardep`) | port calls × stays by MMSI and time overlap |
| `berth_emissions` | call_id → t CO₂ berth and anchorage, low/central/high, method version | `call_stay_time` × factors |
| `agg_window_lane` | window, variant (all / cleared), origin main port, dest main port, class | legs, ships, transit p10/p50/p90, nm median, CO₂ sum and median, basis share, coverage median |
| `agg_window_port` | window, variant, main port, class, length band | calls, ships, dwell p10/p50/p90, berth h, waiting h, berth CO₂ low/central/high |
| `agg_window_fleet` | window, variant, region, class, flag, length band | distinct ships |
| `agg_day_series` | day, variant, port or lane key, metric | daily calls and legs for the line charts |
| `agg_speed_day` | day, region, class, 1-kn SOG bin | under-way hours from Silver, built for each closed day (kept after Silver expires) |
| `agg_coverage_day` | day, source, 1° cell | distinct ships, positions (from Silver, before expiry) |

- Small cells: as in `agg_port_activity`, a cell with fewer than **5 distinct ships** is folded into "other" or hidden, and the hidden count is published. A real ferry lane served by two ships would vanish under this rule (owner choice, see 6).
- No vessel keys in the aggregates. Removals and blocks invalidate the published windows. Rebuild frozen months from retained data and withdraw anonymous totals where the track has expired. Recount weekly Gold totals in the database and in dated snapshots.
- Cost estimate at 4 threads: all window aggregates come from about 130 k legs and calls plus 230 k stays, a few seconds per run. `agg_speed_day` and `agg_coverage_day` scan one day of Silver (about 3 M rows), a few seconds per day. Measure on a copy in phase 2 before merging, as for the earlier features.
- Lake: the aggregate tables are written as Parquet next to the Gold snapshot (`analytics/…`), same R2 secret and local fallback.

### 4.2 API (`backend/app/api/routes_analysis.py`, read-only cursors)
- `GET /api/analysis/summary?window=30d&variant=all`
- `GET /api/analysis/lanes?window=&variant=&class=` and `/api/analysis/lanes/{origin}/{dest}`
- `GET /api/analysis/ports?window=&variant=&class=` and `/api/analysis/ports/{port_id}`
- `GET /api/analysis/fleet`, `/api/analysis/emissions`, `/api/analysis/coverage`
- `GET /api/analysis/methods`: factor tables, bands, method version, source credits
- Every response carries `window`, `data_through`, `generated_at`, `method_version`, `sources` (with credit text), `commercial_safe_share`, `includes_non_cleared`, `suppressed_cells`, and per value `modelled: true` plus `low`/`high` where they apply.
- `_worker.js`: add `/api/analysis` and `^/api/analysis/[a-z\d_./:-]+$` to the allowlist. `/api/voyages/context` and `/api/replay` stay blocked, and a worker test asserts both.

### 4.3 Caching through the Cloudflare proxy
- The backend sends `Cache-Control: public, max-age=300, s-maxage=3600, stale-while-revalidate=86400` and an `ETag` = hash of (`generated_at`, query) on analysis routes only. It answers `If-None-Match` with 304, which the worker already forwards.
- The worker caches analysis GETs with the Workers Cache API (`caches.default`), keyed on the URL alone. Responses are identical for every visitor and carry no cookies. The Access service-token headers are added only on the origin fetch, never to the cache key. TTL 1 h, which is shorter than the 6 h rebuild. With fixed windows and variants there are only a few hundred distinct URLs.

### 4.4 Frontend
- No chart library is in use today (only MapLibre and Deck.gl). Recommendation: **Observable Plot** (ISC licence), loaded only on `/analysis` through `React.lazy`, so the map bundle does not change. It covers bars, boxes, histograms, lines and small multiples with little code. Alternatives: hand-written SVG (no dependency, more code per chart); Recharts (MIT, heavier). The lane map reuses MapLibre and Deck.gl (`ArcLayer`).
- Charts follow the site's dark theme, use one validated categorical order (vessel class colours fixed per class, never by rank), have a table view and hover tooltips, show the modelled badge and the range, and carry German strings through the existing i18n.
- `routes.ts` gets `'/analysis': 'analysis'`. Page bar: "Analysis" next to "Docs".

### 4.5 Tests
- Berth estimator: factor lookup per class and size, MGO factor in the EU zone, bands, scope (no tugs), `dwell_only` fallback (pure unit tests).
- Aggregate builders on `tmp_path` DuckDB fixtures: shifts and round trips excluded from lanes, parent-port roll-up, 5-ship suppression and hidden count, cleared variant excludes `openwaters_personal`, blocklist excluded, window boundaries, rebuild idempotent.
- API contract: fields, sources and credits present, `modelled`/`low`/`high` present for modelled values, no MMSI, IMO or name in any analysis response.
- Worker (node test): analysis paths allowed and cached; `/api/voyages/context` and `/api/replay` still 403.
- Frontend: `npm run typecheck && npm run build`, plus node tests for number and range formatting.
- The required gate: `uv run pytest -q`, `uv run ruff check .`, frontend typecheck and build.

---

## 5. Mockup and effort

Mockup: [`analysis-page-mockup.html`](analysis-page-mockup.html), a static page with no dependencies that can be shared as a file. Its numbers are partly taken from the 23 December copy and partly made up for layout. It says so on the page.

| Phase | Scope | Effort (agent days) |
| --- | --- | --- |
| 2a Data | `leg_labels`, `call_stay_time`, berth estimator with factor review (IMO table check, anchorage column, separate SFC, CF fix proposal behind a method version), window aggregates, suppression, tests, measurement on a copy | 3–4 |
| 2b MRV at-berth import | Read the at-berth CO₂ column into a side table, validation report per ship type | 0.5–1 |
| 3 API and proxy | routes, worker allowlist, cache, tests | 1.5–2 |
| 4 Frontend | route, Plot, six sections, lane map, filters, table views, methods text, German | 3–4 |
| 5 Docs and release | `DATA_SOURCES.md`, About methods, `PROGRESS.md`, changelog, privacy notice check, owner review | 1 |
| Later (optional) | draught-at-call side table (load/discharge hint), shore-power berth list, speed profiles beyond Nordic feeds | 2–3 |

Total for a first public version: about **9–12 agent days**. Phases 2a and 2b can run in parallel worktrees.

## 6. Owner decisions needed before phase 2

1. Open Waters personal tier: is public display of derived statistics allowed? Default view "all sources with a label", or "cleared sources only"?
2. Small-cell rule: keep 5 distinct ships (consistent with `agg_port_activity`; thin lanes disappear) or lower it for lanes and ports (ships here are commercial vessels; personal craft are already dropped)?
3. Retention: 30 days of raw positions (code) or 90 days (brief)? It does not block the page, but the coverage text must state the right number.
4. Fixing the CO₂ factor (3.114 → 3.151 for VLSFO) changes stored leg values. Apply it only to new legs under a new method version, or recompute? (The stored contract fields keep their names and units either way.)
5. Show sanctions counts on the page (OpenSanctions is CC BY-NC)? Recommendation: no.
