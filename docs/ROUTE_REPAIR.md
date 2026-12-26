# Completed-leg route repair · TTW method 3

A repair describes a missing passage between two fixes within a finished port-to-port leg.
No estimated fix enters AIS storage, live vessel state, replay, observed position counts or coverage.
The general track statistics still describe the observed data. The map uses dashes when both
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
   approach. It cannot reproduce every bend. An approach longer than 30 km is rejected: the
   graph does not reach that port, and the straight line would cut across land (Barranquilla
   to Santa Marta, Grand-Couronne to Dieppe).
   searoute joins each fix to its nearest graph node, which can lie behind the ship. At a fix
   on water, nodes are skipped while the straight join to the next node stays clear of land,
   so the route does not run back to that node first. On the 26 December snapshot this
   backtracking had added about 82,000 km.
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

Version 3 keeps version 2 TTW rates and phase rules. It uses repaired nautical miles where
the rate is distance-based and keeps measured hours for hourly rates. GLEC distance adjustments
remain downstream. The next Silver/Gold job after an approved API upgrade checks stored legs
inside the retained Silver span, adds only the distance difference and scales stored TTW by the
ratio of the two runs over identical fixes. No position-free class extrapolation for route
repair. Legs without evidence retain their prior version. Previously published daily snapshots
remain historical. The job updates current voyage facts, invalidates the voyage export watermark
and rebuilds analysis. Verify the version 3 run and the next export, then publish the frontend
and refresh cached analysis and legs responses. Never run the offline migration on the live file.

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
