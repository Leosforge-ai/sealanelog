# Completed-leg route repair · TTW method 5

A repair describes a missing passage between two fixes within a finished port-to-port leg.
No estimated fix enters AIS storage, live vessel state, replay, observed position counts or coverage.
The general track statistics still describe the observed data.

Real positions always take precedence over estimates. An estimate fills only the stretch
between two consecutive real positions of a finished leg; it never replaces, overlaps or
contradicts a real position. Live tracks and unfinished legs show real positions only. The map
draws the real track above the dashed estimate and leaves out an estimate wherever the
displayed track holds a real position between its two ends. The map uses dashes when both
endpoints of a stored repair fall in the displayed window and the leg is among the last 200.

## Decision and uncertainty

1. Check movements of at least 2 km separated by at least one hour. Ignore shorter
   intervals even when the join crosses land. Sample land about every kilometre along the
   line. Narrow islands or channels may be missed.
2. Keep clear direct passages unchanged and unstamped, also when an endpoint lies in a port
   that GSHHG counts as land or the chord is faster than the ship (a position error, not a gap).
   Only a line over land is a gap to repair. For a land crossing, use
   the shortest path on the available maritime graph, including connectors to the actual fixes.
   Every part of the route, the network's own edges included, must keep 0.5 km from GSHHG land
   outside the allowed passage areas (below), along the whole edge and round both its ends, so
   the full 0.5 km holds at every vertex too. The test uses the GSHHG polygons themselves (the
   ones roaring-landmask answers from): their boundary near the join, sampled every 5 m, is
   tested out to the margin plus 2.5 m, so every boundary point within 0.5 km lies within 2.5 m of
   a tested sample; land with no boundary that close covers the join and is found on its centre
   line (every 100 m). Where a join meets the land of an allowed area, the edge of the area's
   corridor can cut through land with no coastline near the join, so there the land cells of
   roaring-landmask's raster mask within reach are also scanned on a 10 m grid (out to the margin
   plus 7 m). No coastline closer than 0.5 km outside the allowed areas can pass, also a cape tip
   thinner than any raster. (A 100 m grid missed GSHHG land 491 m from an edge off Donegal, a
   10 m grid a tip 499.0 m from a join off Port Said.) Only a join from one of the ship's real fixes narrows the
   margin towards that fix (to the distance from it), and a port approach from 5 km out. Method 4
   trusted interior network edges; on the 28 December copy 650 stored routes crossed land or the
   margin outside today's areas (Cape Spartel, Chuí, the Ionian islands, Marmara Island, Cape
   Malea, islets off north Sumatra). A whole graph edge is checked once per process. An edge over
   land is replaced by a detour: a waypoint beside it, where it first meets land, 1 to 30 km off
   on the side away from the land first, nearest first, whose two legs keep the margin (one leg
   may be bent once more); the edge is closed for that gap and its detour may replace it. Each gap
   is searched on its own: what earlier gaps found closes nothing for it, so a result never
   depends on the order of the legs. The shortest path is then searched again,
   up to 60 times per gap. When no path is left the gap is `route_crosses_land`; the speed,
   detour, overlap and run-back checks below still apply to the route found. Dropping an edge
   without a detour sent routes far round (Singapore to Colombo 666 km longer for an islet off
   Weh); the detour keeps them within a few kilometres of the graph.
   A fix on GSHHG land inside an allowed passage area counts as on water. Any other fix on
   mapped land is allowed a connection only inside an active port geofence or terminal zone. Record the matched port in `snaps` and include the whole connection
   in the estimated distance. This straight connector approximates the river or estuary
   approach. It cannot reproduce every bend. The approach may cross the coarse shoreline only
   within 5 km of the port fix, and it is rejected when longer than 30 km: the graph does not
   reach that port, and the straight line would cut across land (Barranquilla to Santa Marta,
   Grand-Couronne to Dieppe).
   searoute joins each fix to its nearest graph node, which can lie behind the ship, so the
   route ran back over water the ship had already sailed with real positions (SICILIA, Palma
   to Valencia on 26 December: a Z east of Ibiza, 148.6 km for a 78 km gap). Each fix now
   joins the graph at the point furthest along the path, within 300 km along it (also inside a
   longer edge), that it sees over water, also part way along an edge; the end fix may also
   join the start's own connection. A fix snapped to a port counts land only beyond 5 km from
   it. A join from a fix to the graph keeps a 0.5 km sea margin: it is sampled on
   a grid 100 m apart along the line and across it out to the margin; near the fix it narrows to
   the distance from it, so a fix may lie close to the shore. It cannot clip a cape or an islet
   (the north-east tip of Ibiza clipped by 0.1 km in an earlier version).
   Real positions take precedence: an estimate may not come within 0.3 km of the real track on
   either side of the gap (up to ten positions less than an hour apart; another gap's straight
   line is no real track), except within 2 km of its ends. Such a gap is rejected as
   `overlaps_track` and keeps its straight line. On the 27 December data
   this shortened 2,616 repaired legs by 37,268 km in total and cut heading reversals of
   more than 120 degrees from 1,026 to 271 gaps; those left are bends around land and port
   approaches.
   Reject unknown land endpoints, other connectors crossing land, antimeridian jumps,
   missing paths, detours above five times the chord and implied speeds above 1.25 times
   the fastest SOG reported on the leg (floor 15 kn, cap 60 kn). Keep the original distance
   and mark rejected gaps as unrepaired. A route must increase the measured distance by more than one metre
   to count as a repair. The network lacks the Kiel Canal; it is added as a route of its
   allowed area (below), so a canal transit is no longer drawn around Skagen or left unrepaired.
   A ship too large for a size-limited area (its reported length, beam or draught above the
   limit) cannot use it; when no other route is left, or the way round is too long or too fast,
   the gap is `ship_too_large_for_passage`. An unknown dimension does not close an area.
3. Sum great-circle distances along accepted segments. Vessel draught, traffic rules, locks,
   ice, weather and the actual passage remain unknown. The graph approximates channels and
   straits. Estimates can err in either direction and must never guide navigation.

## Allowed passage areas

`backend/app/engines/passages.json` (version 1) lists canals, rivers, port channels and narrow
straits where the coarse GSHHG shoreline hides navigable water. Inside them land does not block a
route. An area is a box and a corridor: a land sample is ignored only inside the box and within the
area's width of one of its lines. The lines are the searoute-py graph edges through the box, and for
the Kiel Canal, which the graph lacks, its own line, added to the graph as a route: the centre line
of the OpenStreetMap ways `waterway=canal`, `name=Nord-Ostsee-Kanal` (Overpass API, OSM data as of
2026-12-28T14:00:50Z), from the Brunsbüttel lock exit to Kiel-Holtenau, 100.7 km, simplified to 58
points within 50 m (© OpenStreetMap contributors, ODbL 1.0), then through the Kiel Fjord to the graph
node in Kiel Bay along a shortest path over GSHHG water (8 points), and joined to the graph
nodes on the Elbe by straight lines.

The list was derived from where stored method 4 routes crossed land on the 28 December 2026
production copy: every edge within 0.5 km of land was clustered, and each cluster that is a canal,
river, port channel or narrow strait became an area; capes, islands and graph shortcuts across land
did not (Cape Spartel, Chuí, the Ionian islands, Marmara Island, Cape Malea, the Gaspar Strait islets,
the Johor causeway, which closes the Johor Strait to ships, the Llŷn peninsula west of the Menai
Strait). The areas named in the brief are included even without a crossing in the data (Suez, Weser,
Gironde). Evidence: stored method 4 routes with land inside the area / method 5 routes through it, on
that copy.

| Id | Area | Kind | Why it is navigable | Evidence | Size limits |
| --- | --- | --- | --- | --- | --- |
| `kiel_canal` | Kiel Canal (Nord-Ostsee-Kanal), Brunsbüttel to Kiel-Holtenau | canal | Ship canal between the Elbe and Kiel Bay, about 98 km. The graph lacks it, so its line is added as a route. | 27 / 55 · named | length 235 m, beam 32.5 m, draught 9.5 m |
| `corinth_canal` | Corinth Canal | canal | Ship canal across the Isthmus of Corinth, 6.3 km, 24.6 m wide at sea level; GSHHG counts it as land. | 2 / 3 · named | beam 22.5 m, draught 6.5 m |
| `menai_strait` | Menai Strait | strait | Tidal strait between Anglesey and mainland Wales, with the Swellies and two bridges. | 2 / 0 · named | length 75 m, draught 3 m |
| `suez_canal` | Suez Canal | canal | Ship canal between the Red Sea and the Mediterranean. | 0 / 1 · named | draught 20.1 m |
| `panama_canal` | Panama Canal | canal | Ship canal with locks between the Pacific and the Caribbean. | 10 / 82 · named | length 366 m, beam 51.25 m, draught 15.2 m |
| `bosporus` | Bosporus | strait | Strait between the Black Sea and the Sea of Marmara, 0.7 km wide at its narrowest. | 37 / 67 · named | – |
| `dardanelles` | Dardanelles | strait | Strait between the Aegean and the Sea of Marmara, 1.2 km wide at Çanakkale. | 42 / 66 · named | – |
| `elbe_hamburg` | Elbe, Cuxhaven to Hamburg | river | Tidal river and fairway to the port of Hamburg. | 45 / 93 · named | – |
| `weser_bremen` | Weser, Bremerhaven to Bremen | river | Tidal river and fairway to Bremerhaven and Bremen. | 0 / 0 · named | – |
| `scheldt_antwerp` | Western Scheldt to Antwerp | river | Estuary and river fairway to Vlissingen, Terneuzen and Antwerp. | 53 / 175 · named | – |
| `rotterdam` | Nieuwe Waterweg, Calandkanaal and Oude Maas, Rotterdam | port channel | Port channels and rivers of Rotterdam and Dordrecht. | 198 / 262 · named | – |
| `thames_london` | Thames to Tilbury and London | river | Tidal river to the ports of Tilbury and London Gateway. | 26 / 45 · named | – |
| `seine_rouen` | Seine, Le Havre to Rouen | river | River fairway to Rouen. | 1 / 7 · named | – |
| `gironde_bordeaux` | Gironde and Garonne to Bordeaux | river | Estuary and river fairway to Bordeaux. | 0 / 0 · named | – |
| `st_lawrence` | St Lawrence, Tadoussac to Montreal | river | River and seaway fairway to Québec and Montreal. | 3 / 17 · named | – |
| `mersey_liverpool` | Mersey to Liverpool | river | Tidal river to the port of Liverpool. | 4 / 9 | – |
| `southampton_water` | Southampton Water | port channel | Estuary channel to Southampton. | 2 / 3 | – |
| `houston_ship_channel` | Galveston Bay and Houston Ship Channel | port channel | Dredged channel through Galveston Bay to Houston. | 44 / 287 | – |
| `sabine_neches` | Sabine Pass and Sabine-Neches Waterway | port channel | Dredged channel to Port Arthur and Beaumont. | 10 / 52 | – |
| `corpus_christi` | Corpus Christi Ship Channel | port channel | Dredged channel through Aransas Pass to Corpus Christi. | 3 / 6 | – |
| `mississippi` | Mississippi, Head of Passes to Baton Rouge | river | River fairway to New Orleans and Baton Rouge. | 10 / 57 | – |
| `new_york` | New York Harbor, Kill van Kull, Arthur Kill, Hudson and East River | port channel | Port channels of New York and New Jersey. | 53 / 129 | – |
| `cape_cod_canal` | Cape Cod Canal | canal | Ship canal between Buzzards Bay and Cape Cod Bay. | 10 / 7 | – |
| `charleston` | Charleston Harbor and Cooper River | port channel | Port channel to Charleston. | 4 / 8 | – |
| `baltimore` | Patapsco River to Baltimore | river | River channel to Baltimore. | 2 / 3 | – |
| `san_francisco_bay` | San Francisco Bay and Carquinez Strait | strait | Bay channels and the Carquinez Strait to Oakland, Richmond and Benicia. | 20 / 35 | – |
| `cartagena_co` | Bocachica channel to Cartagena (Colombia) | port channel | Dredged entrance channel to Cartagena bay. | 26 / 32 | – |
| `paranagua` | Paranaguá Bay | port channel | Bay channel to Paranaguá. | 5 / 11 | – |
| `tagus_lisbon` | Tagus to Lisbon | river | River mouth and port of Lisbon. | 8 / 8 | – |
| `hong_kong_urmston` | Urmston Road and Ma Wan, Hong Kong | port channel | Western approaches to Hong Kong and the Pearl River. | 13 / 25 | – |
| `johor_strait_east` | Eastern Johor Strait to Pasir Gudang | strait | Strait between Singapore and Johor east of the causeway (the causeway at 103.77 E is closed to ships). | 50 / 66 | – |
| `johor_strait_west` | Western Johor Strait to Tanjung Pelepas | strait | Strait between Singapore and Johor west of the causeway. | 0 / 2 | – |
| `seto_inland_sea` | Seto Inland Sea | strait | Inland sea reached only through narrow straits (Akashi, Bisan Seto, Kurushima); the graph approximates its fairways. | 115 / 146 | – |
| `kanmon_strait` | Kanmon Strait | strait | Strait between Honshu and Kyushu, 0.6 km wide at its narrowest. | 50 / 53 | – |
| `salamis_elefsina` | Salamis strait (Perama) to Elefsina | strait | Strait between Salamis and Piraeus to the Bay of Elefsina. | 23 / 39 | – |
| `rio_antirrio` | Rio-Antirrio strait | strait | Strait at the entrance of the Gulf of Corinth, 2 km wide. | 5 / 5 | – |
| `oresund_helsingor` | Øresund, Helsingør narrows | strait | Strait between Denmark and Sweden, 4 km wide at Helsingør. | 0 / 1 | – |
| `great_belt` | Great Belt (Storebælt) | strait | Strait between Funen and Zealand, route T. | 10 / 31 | – |

Size-limit sources: Kiel Canal, Wasserstraßen- und Schifffahrtsverwaltung des Bundes (235 m, 32.5 m,
9.5 m; ships at the largest length and beam have less draught); Corinth Canal, Corinth Canal S.A.
commercial brochure 2026 (largest breadth 22.5 m, maximum draught 6.50 m; navigable width 24.6 m,
no length limit published); Menai Strait, estimated, since no published limit was found: 75 m length
and 3.0 m draught are Caernarfon's accepted vessel size in the UK Ports Directory (another directory
lists 72 m), next to the Caernarfon Harbour Trust pilotage regulations 2023 (a pilot in the Swellies
above 50 m or 3.5 m draught); Britannia Bridge 27.4 m air draught (not in AIS); Suez Canal
Authority (66 ft, 20.1 m draught); Autoridad del Canal de Panamá, Neopanamax locks (366 m, 51.25 m,
15.2 m). The Seto Inland Sea is an area as a whole: it is reached only through narrow straits, and
its graph edges approximate the fairways between its islands.

Audit of stored routes on a copy: `uv run python -m app.engines.passages --database copy.duckdb`
counts repaired routes with land outside the areas (port approaches included, so a snapped port
fix shows within 5 km of the port) and routes through each area.

## Audit and rollout

The side table `voyage_repairs` records repaired, gap_fill (sea_route_shortest,
not_repaired or mixed), filled_km (entire replacement length), filled_share (fraction of the revised distance)
and the time bounds, original distance and either a GeoJSON-order path or rejection reason.
Only a changed distance sets repaired. A mixed leg includes both repaired and rejected gaps.
The voyage export reports the included replacement length as `estimated_route_km`. The legs endpoint
returns the stamp alongside the original fields. Eligibility and AIS coverage remain unchanged.

Version 5 checks every edge against land outside the allowed passage areas, adds the Kiel Canal
and closes size-limited areas to ships too large for them. It migrates like version 4: the next
Silver/Gold job after an approved API upgrade recomputes each stamped leg and each leg inside the
retained Silver span once from its unrepaired values (every version 4 estimate carries `extra_t`;
legs left on version 3 use `previous_t_co2`), with the same reconciliation, retries, abandonment
after eight attempts, gating of the voyage export, analysis and Gold snapshot, and disclosure of
legs left on the previous method. A repaired gap whose graph edges crossed an allowed area lists
it in `passages`.

On the 28 December 2026 production copy taken at 15:08 (66,669 legs, read-only, no lake) the
version 5 run took 12.4 min (43 min before the land test was made faster without changing a
result) and moved 11,231 legs to version 5: 2,128 legs changed distance and
2,028 CO2, totals 8,785,876.3 to 8,789,919.0 km (+4,042.6) and 976,620.03 to 977,407.48 t
(+787.44). Repaired routes 4,658 to 5,349: 1,561 changed path (1,390 bent round land, +2,801.1 km;
171 now through an area such as the Kiel Canal, -6,761.2 km), 817 newly repaired (415 were
`endpoint_on_land`, 328 `unsafe_path`, 53 `overlaps_track`; +10,042.6 km), 117 newly not repaired
(44 `overlaps_track`, 31 `unsafe_path`, 18 `route_crosses_land`, 17 `invalid_detour`, 6
`inconsistent_history`, 1 `speed`; -1,634.2 km) and 9 stamps gone (-405.8 km). 0 refused, 0
invalid, 0 abandoned. Two checks independent of the method's code: against the exact GSHHG
boundary (5 m samples), 650 stored method 4 routes had coastline within 0.5 km outside the areas
before and no version 5 route has; a 5 m raster scan of every mask cell, which also sees land
beyond a corridor edge, agrees (625 before, 0 after). 23 and 22 routes on legs still on version 4
do, all among the 196 legs waiting for positions only the lake holds (production reads the lake).
No route has a link across the antimeridian, and none uses a size-limited area its ship is too
large for.

Version 4 keeps version 2 TTW rates and phase rules. It uses repaired nautical miles where
the rate is distance-based and keeps measured hours for hourly rates. GLEC distance adjustments
remain downstream. The next Silver/Gold job after an approved API upgrade checks stored legs
inside the retained Silver span, adds only the distance difference and scales stored TTW by the
ratio of the two runs over identical fixes. No position-free class extrapolation for route
repair. Legs without evidence retain their prior version. Previously published daily snapshots
remain historical. The job updates current voyage facts, invalidates the voyage export watermark
and rebuilds analysis. Verify the version 4 run and the next export, then publish the frontend
and refresh cached analysis and legs responses. Never run the offline migration on the live file.

Version 4 replaces version 3, which joined a gap to the nearest graph node even behind the ship.
A leg repaired under version 3 already holds that estimate in its distance and CO2. The version 4
run takes it back from values stored when the estimate was made, never from positions read again
(a gap may have gained a position, a speed may have been cleaned since): the distance loses each
old `filled_km` and regains its `direct_km`; the CO2 returns to the value before the version 3
run (`previous_t_co2`) for legs that run repaired. Legs the writer built under version 3 kept no
such value: their estimate is taken back at the leg's own stored intensity (`approximate`). From
version 4 on every repaired gap carries `extra_kg` and `extra_t`, the CO2 it adds to the raw run
and to the stored leg, so a later method takes it back exactly.

The new run is applied to the unrepaired values once. Before a leg is written it must reconcile:
distance and CO2 positive, no estimate shorter than its straight line or adding negative CO2, the
unrepaired values not above the stored ones, at most five times them after the repair, and the
new totals equal to the unrepaired values plus the new estimates. The estimated distance may
never exceed the leg's distance; where it would, the stored distance contradicts the positions,
the gaps are disclosed as `inconsistent_history` and the leg keeps its unrepaired values. A leg that fails keeps its
version 3 values and is listed (`refused`). After the run every version 4 stamp is checked against
its leg (`invalid`).

A stamped leg is recomputed from Silver and the hot buffer, read together (Silver drops raw fixes
only in hours it processed, as glitches, so the hot buffer holds every recent real fix it may lack).
One source must cover the leg from start to end as far as both and the stored gap bounds reach,
with 15 minutes slack: Silver first, as a clean run uses it. Real fixes the other source holds
inside a possible gap (an hour or more over 2 km) are merged in, unless they imply more than 50 kn
to and from its ends (a glitch), so an intervening real position always counts. When neither
covers the leg, the lake is read too, as the writer read it. A read error, a lake needed but not
configured, no source covering the leg, or any other failure on that leg (such as a lake row
that fails validation) leaves the leg with its version 3 values; it waits: the run stays open and
the next Silver/Gold job tries only those legs again, each attempt logged with its count. At the
eighth attempt a leg that still fails keeps its version 3 values for good and is listed
(`abandoned`), so the run always completes. Every leg written gets version 4, also when its values did not change.
Retries add to the summary of the run.

While legs wait, the analysis pages, the Gold snapshot and the voyage export
(`events/voyages.parquet`, not written while the run of the current method version is open,
checked under the same writer lock as the copy; an interrupted older run does not count) stay at the last complete
build. The Gold snapshot is deferred even when Silver rows near the retention cap: the Gold tables
stay in the database and are never pruned, the 90-day Silver cap still holds, and the first job
after completion writes the snapshot. When the run completes, the analysis is rebuilt
(a build made before is not reused) and the voyage export republished. Legs left on version 3
(after eight failed attempts, or refused by the limits) keep consistent version 3 values and are disclosed with every analysis figure
(`legs_on_previous_method`, also shown on the analysis page).

On the 27 December production copy (57,658 legs) the 9,201 legs the run moved to version 4 all
reconcile, no leg ends with a CO2 or distance at or below zero, and the result equals a clean version
4 run from the pre-version-3 backup on 50,803 of the 50,808 legs inside both Silver spans (6,109,411.25
against 6,109,410.09 km, 664,290.16 against 664,290.07 t). One of the five gained a Silver position
since the backup; the other four differ by at most 0.017 t because their vessel data (MRV calibration)
changed since the backup.

## Sources and terms

- [Gent Halili, searoute-py 1.7.1](https://github.com/genthalili/searoute-py#license),
  [Apache 2.0](https://www.apache.org/licenses/LICENSE-2.0). Commercial use is allowed.
  Preserve notices and the licence on redistribution. The library separates code and data terms.
- Maritime graph derived from Oak Ridge National Laboratory CTA Transportation Network Group,
  Global Shipping Lane Network, World, 2000, enriched by [Eurostat SeaRoute](https://github.com/eurostat/searoute)
  and extended by searoute-py. Eurostat publishes under [EUPL 1.2](https://opensource.org/license/EUPL-1.2),
  which permits commercial use subject to its attribution, source and share-alike terms.
  The Python project does not separately document a blanket licence for every graph addition.
  Confirm those terms before commercial distribution of the bundled network.
- [roaring-landmask](https://github.com/gauteh/roaring-landmask) (MIT), using the
  [GSHHG](https://www.soest.hawaii.edu/pwessel/gshhg/) provider: Wessel, P., and W. H. F. Smith,
  A Global Self-consistent, Hierarchical, High-resolution Shoreline Database, J. Geophys. Res.,
  101, 8741-8743, 1996; GNU LGPL 3.0. Only yes/no land answers are used. The package also bundles
  an OpenStreetMap mask (ODbL), which is not used.
- Canal and strait size limits: Wasserstraßen- und Schifffahrtsverwaltung des Bundes (Kiel
  Canal), [Corinth Canal S.A.](https://corinthcanal.com/), Caernarfon Harbour Trust (Menai Strait),
  Suez Canal Authority, Autoridad del Canal de Panamá; published facts copied by hand into
  `passages.json` with their source; the Menai Strait values are estimates.
- Kiel Canal line: [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL 1.0
  (the canal ways, OSM data as of 2026-12-28T14:00:50Z); the Kiel Fjord leg follows GSHHG water.
- The credits also appear in the About page source table, the README and
  [DATA_SOURCES.md](DATA_SOURCES.md).

## Redistribution and display

The backend runs the packages; it does not redistribute their code or bundled data, so the
Apache 2.0 notice duty and the EUPL 1.2 and LGPL 3.0 source and share-alike duties, which
attach to distribution of the work, are not triggered. A stored and displayed repair is a short
computed polyline per gap (graph vertices plus the two fixes), not a copy of the network, and is
credited as above. Publishing the network itself, or bulk exports of repaired paths that
reconstruct it, would need the EUPL terms to be followed. GSHHG is used only as a land test.

## Memory, startup, shutdown

The backend loads the GSHHG mask (1.1 GB), the GSHHG coastline (one vertex array and the segment
index, about 0.33 GB kept, 0.68 GB at the peak of a 3 s load), the passage areas and the sea-lane
graph at startup, before the writer runs (`ROUTE_REPAIR_PRELOAD`, on by default; about 7 s, 1.41
GB resident after it). Each is loaded once, also when several threads ask first. No repair inside
the writer pays for a first load; a finished leg's repair then takes 0.03 to 0.5 s (Kiel Canal
transit 0.46 s, Skagen 0.31 s, Singapore to Colombo 0.37 s, measured with warm edge caches; up
to 0.72 s with cold ones). The land check of each graph edge (the latest 20,000) and each detour (5,000) is cached; both
are pure, so an evicted entry is computed again with the same answer. A seven-leg run needed 108
and 2 entries.

After `ROUTE_REPAIR_IDLE_RELEASE_MIN` minutes (10; 0 keeps everything) without a repair the
backend frees the land mask, coastline, passage areas and graph and hands the pages back to the
system (`malloc_trim`): 1.66 GB resident drops to 0.14 GB. The 0.3 GB raster copy of the mask,
which only the scan beside an allowed passage area reads, goes on its own after the same idle
time. The next repair loads them again (about 8 s, inside the writer, once); a repair under way
never loses them, and the answers are the same. While legs finish every few seconds nothing is
released, so this saves memory in quiet hours, not at the busiest ones.

At shutdown an emission method run stops after the leg at hand (0.2 s after the signal on the
copy): the legs done are written and counted, the run stays open and the next job goes on with
the same pass. Interrupted after two minutes and resumed, the copy ended identical to an
uninterrupted run (every leg's distance and CO2, every stamp, the summary).

The Silver prune runs on its own every 15 minutes, never waiting for the Silver/Gold job, and
deletes rows 30 minutes before they reach 90 days; a method run holds the writer at most 3.7 s at a
time (`docs/SILVER_GOLD_RUNBOOK.md`).
