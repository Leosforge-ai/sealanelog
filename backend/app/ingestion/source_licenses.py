AIS_SOURCE_REGISTRY = {
    "digitraffic": True,
    "barentswatch": True,
    "dma_replay": True,
    "dma_ais": True,
    "barentswatch_historic": True,
    "noaa_replay": True,
    "aishub": True,
    "openwaters_commercial": True,
    "openwaters_personal": False,
}
COMMERCIAL_SAFE_SOURCES = frozenset(source for source, safe in AIS_SOURCE_REGISTRY.items() if safe)
