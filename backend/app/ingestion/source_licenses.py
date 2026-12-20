AIS_SOURCE_REGISTRY = {
    "digitraffic": True,
    "barentswatch": True,
    # Raw NMEA stream of the Norwegian Coastal Administration, NLOD 2.0, no sign-up.
    "kystverket": True,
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

# Port calls imported from port authority records, keyed by port_call_provenance.source.
# The value is the credit the licence requires wherever the data is shown; it is stored as
# port_call_provenance.source_licence. These calls carry no AIS positions, so they never change
# a voyage's commercial_safe flag.
PORT_CALL_SOURCE_LICENCES = {
    # Open Government Data License, version 1.0, as stated on data.gov.tw dataset 99641.
    "tw_mpb": "Source: Maritime and Port Bureau, MOTC, Open Government Data License 1.0",
    # DATA.GOV.HK Terms and Conditions of Use v1.2 (26 May 2025), read 2026-12-20: commercial
    # and non-commercial use, distribution and reproduction are allowed free of charge if the
    # source is identified, the Government's ownership of the data is acknowledged and the
    # Government, the Marine Department and DATA.GOV.HK are credited.
    "hk_mardep": (
        "Source: Marine Department, The Government of the Hong Kong Special Administrative "
        "Region, via DATA.GOV.HK. The Government of the HKSAR owns the intellectual property "
        "rights in the data."
    ),
}
