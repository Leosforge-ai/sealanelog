AIS_SOURCE_REGISTRY = {
    "digitraffic": True,
    "barentswatch": True,
    "dma_replay": True,
    "dma_ais": True,
    "barentswatch_historic": True,
    "noaa_replay": True,
    # Not connected: no AISHub ingestion exists yet. Terms read 2026-12-15: commercial use and
    # public display need the credit "Data: AISHub contributors"; passing raw positions on to
    # others is forbidden. Re-check the terms before connecting.
    "aishub": True,
    "openwaters_commercial": True,
    "openwaters_personal": False,
}
COMMERCIAL_SAFE_SOURCES = frozenset(source for source, safe in AIS_SOURCE_REGISTRY.items() if safe)
