# Completed-leg route repair · TTW method 4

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
   Check the two connections between the fixes and the nearest sea-lane nodes against
   GSHHG. Trust interior network edges through straits and channels because the coarse
   shoreline can hide navigable water. A graph error can therefore carry a route over land.
   If a fix falls on mapped land, allow its connection only inside an active port geofence
   or terminal zone. Record the matched port in `snaps` and include the whole connection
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
   to count as a repair. The network lacks the Kiel Canal, so the speed check can prevent
   an implausible detour around Skagen.
3. Sum great-circle distances along accepted segments. Vessel draught, traffic rules, locks,
   ice, weather and the actual passage remain unknown. The graph approximates channels and
   straits. Estimates can err in either direction and must never guide navigation.

## Audit and rollout

The side table `voyage_repairs` records repaired, gap_fill (sea_route_shortest,
not_repaired or mixed), filled_km (entire replacement length), filled_share (fraction of the revised distance)
and the time bounds, original distance and either a GeoJSON-order path or rejection reason.
Only a changed distance sets repaired. A mixed leg includes both repaired and rejected gaps.
The voyage export reports the included replacement length as `estimated_route_km`. The legs endpoint
returns the stamp alongside the original fields. Eligibility and AIS coverage remain unchanged.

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
- The credits also appear in the About page source table, the README and
  [DATA_SOURCES.md](DATA_SOURCES.md).

## Redistribution and display

The backend runs the packages; it does not redistribute their code or bundled data, so the
Apache 2.0 notice duty and the EUPL 1.2 and LGPL 3.0 source and share-alike duties, which
attach to distribution of the work, are not triggered. A stored and displayed repair is a short
computed polyline per gap (graph vertices plus the two fixes), not a copy of the network, and is
credited as above. Publishing the network itself, or bulk exports of repaired paths that
reconstruct it, would need the EUPL terms to be followed. GSHHG is used only as a land test.

## Memory

Loading the GSHHG mask raises the backend's resident memory by about 1.1 GB (measured on
roaring-landmask 0.12, peak 1.3 GB). It is loaded on the first finished leg with a segment of
2 km or more and stays loaded.
