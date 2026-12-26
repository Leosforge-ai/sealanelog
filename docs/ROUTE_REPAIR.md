# Completed-leg route repair · TTW method 3

A repair describes a missing passage between two fixes within a finished port-to-port leg.
No estimated fix enters AIS storage, live vessel state, replay, observed position counts or coverage.
The general track statistics still describe the observed data. The map uses dashes when both
endpoints of a stored repair fall in the displayed window and the leg is among the last 200.

## Decision and uncertainty

1. Ignore displacement under 2 km, nonpositive elapsed time and antimeridian jumps.
   Check for at least 3 hours, 50 km, or land sampled about every kilometre along the line.
   These are local detection thresholds. Narrow islands or channels may be missed.
2. For gaps of at least 50 km, consider the 12 most recent earlier commercially eligible legs
   on that directed port pair, excluding blocked vessels. Match the nearest fixes in order,
   with endpoint connectors and consecutive hops at most 3 nautical miles and intervals
   at most 30 minutes. Group by midpoint fix rounded to a quarter degree. Require at least
   three matching passages and a strict majority of qualifying tracks. Use a representative
   passage from that group if clear of sampled land.
3. Otherwise use a direct open-water segment when clear. For a land crossing, use the
   shortest path on the available maritime graph, including connectors to the actual fixes.
   Reject sampled land crossings, antimeridian jumps, detours above five times the chord
   and implied speeds above 60 knots. Rejected gaps retain the original measurement.
   A clear direct gap may be flagged without changing distance.
4. Sum great-circle distances along accepted segments. Vessel draught, traffic rules, locks,
   ice, weather and the actual passage remain unknown. The graph approximates channels and
   straits. Estimates can err in either direction and must never guide navigation.

## Audit and rollout

The side table `voyage_repairs` records repaired, gap_fill (sea_route_common, sea_route_shortest,
or mixed), filled_km (entire replacement length), filled_share (fraction of the revised distance)
and the time bounds, original distance and GeoJSON-order path of each gap. The legs endpoint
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
  [GSHHG](https://www.soest.hawaii.edu/pwessel/gshhg/) provider (Wessel and Smith, GNU LGPL).
