"""Open Waters port boxes in south, west, north, east order."""

GLOBAL_PORTS_NON_NORDIC = (
    # North Sea, Northwest Europe and Atlantic
    (50, 3, 52, 5),          # Rotterdam / Antwerp
    (53, 8, 55, 10),         # Hamburg / Bremerhaven
    (50, 0, 52, 2),          # Dover / Felixstowe / London
    (48, -1, 50, 1),         # Le Havre
    (51, -6, 53, -4),        # Milford Haven
    (42, -4, 44, -2),        # Bilbao
    (37, -10, 39, -8),       # Lisbon / Sines
    (52, -7, 54, -5),        # Dublin
    # Mediterranean and Red Sea
    (35, -6, 37, -4),        # Gibraltar / Tangier Med
    (38, -1, 40, 1),         # Valencia
    (40, 1, 42, 3),          # Barcelona
    (42, 4, 44, 6),          # Marseille / Fos
    (43, 8, 45, 10),         # Genoa
    (44, 12, 46, 14),        # Trieste
    (37, 22, 39, 24),        # Piraeus
    (40, 28, 42, 30),        # Bosporus
    (29.5, 31, 31.5, 33),        # Port Said / southern Suez Canal
    (20, 38, 22, 40),        # Jeddah
    (11, 42, 13, 44),        # Bab el-Mandeb
    # Middle East and South Asia
    (24, 54, 26, 56),        # Jebel Ali
    (16, 53, 18, 55),        # Salalah
    (23, 66, 25, 68),        # Karachi
    (18, 72, 20, 74),        # Mumbai
    (6, 79, 8, 81),          # Colombo
    (12, 79, 14, 81),        # Chennai
    (21, 90, 23, 92),        # Chittagong
    # East and Southeast Asia
    (0, 102.25, 2, 104.25),        # Singapore / southeast Malacca Strait
    (2, 100, 4, 102),        # Port Klang / central Malacca Strait
    (-7, 105, -5, 107),      # Jakarta
    (12, 100, 14, 102),      # Laem Chabang
    (9, 106, 11, 108),       # Ho Chi Minh City
    (21.5, 112.5, 23.5, 114.5),  # Hong Kong / Shenzhen / Guangzhou
    (29.5, 121, 31.5, 123),      # Shanghai approaches / Ningbo
    (35, 119, 37, 121),      # Qingdao
    (38, 117, 40, 119),      # Tianjin
    (34, 128, 36, 130),      # Busan
    (34, 139, 36, 141),      # Tokyo / Yokohama
    # Americas
    (33, -119, 35, -117),    # Los Angeles
    (37, -123, 39, -121),    # Oakland
    (46, -123, 48, -121),    # Seattle / Tacoma
    (48, -124, 50, -122),    # Vancouver
    (29, -96, 31, -94),      # Houston
    (28, -91, 30, -89),      # New Orleans
    (31, -81.5, 33, -79.5),  # Savannah / Charleston
    (39, -75, 41, -73),      # New York
    (45, -74, 47, -72),      # Montreal
    (18, -105, 20, -103),    # Manzanillo, Mexico
    (8, -81, 10, -79),       # Panama Canal
    (-25, -47, -23, -45),    # Santos
    (-36, -59, -34, -57),    # Buenos Aires
    (9, -76, 11, -74),       # Cartagena
    (-13, -78, -11, -76),    # Callao
    # Africa (Tangier Med is in the Gibraltar box)
    (5, 2, 7, 4),            # Lagos
    (-35, 17, -33, 19),      # Cape Town
    (-31, 30, -29, 32),      # Durban
    (-5, 38, -3, 40),        # Mombasa
    # Oceania
    (-35, 150, -33, 152),    # Sydney
    (-39, 144, -37, 146),    # Melbourne
    (-28, 152, -26, 154),    # Brisbane
    (-38, 174, -36, 176),    # Auckland
)

# Port calls first: one box per port or cluster of neighbouring ports, holding the port, its
# outer anchorage and about 0.5 degree of approach on every side; where two boxes would overlap
# they meet halfway. Only ports Open Waters receivers hear (7-day coverage map, December 2026),
# and none of the waters Digitraffic (north of 57.25 N, 17-32.5 E) or BarentsWatch (north of
# 56.25 N, east of 1.5 E) already cover live. 140 boxes, 399.3825 square degrees.
GLOBAL_PORTS_WIDE = (
    # Channel / southern North Sea
    (50.25, 0.25, 53, 5.5),         # Rotterdam / Antwerp / Zeebrugge / Thames / Dover
    (48.75, -2.5, 51.5, 0.25),      # Le Havre / Southampton / Portsmouth
    # German Bight / western Baltic / Esbjerg
    (52.75, 6.25, 54.9, 10.25),     # Hamburg / Bremerhaven / Wilhelmshaven / Elbe
    (53.35, 10.25, 54.9, 12.8),     # Lubeck / Rostock / western Baltic
    (54.9, 7.6, 56.1, 9.1),         # Esbjerg
    # UK east coast / Scotland
    (53, -2, 55.35, 1.25),          # Humber / Tees
    (56.6, -2.7, 57.75, -1.45),     # Aberdeen
    (55.4, -4, 56.6, -2.4),         # Forth
    (55.25, -5.6, 56.55, -4.1),     # Clyde
    # Irish Sea / Ireland
    (52.5, -7, 54.05, -2.25),       # Liverpool / Holyhead / Dublin
    (54.05, -6.75, 55.25, -4.75),   # Belfast
    (50.95, -6, 52.35, -4.25),      # Milford Haven
    (51.2, -8.95, 52.4, -7.6),      # Cork
    # Southern Baltic / Danish straits / Kattegat
    (53.25, 13.25, 55.1, 19.75),    # Szczecin-Swinoujscie / Gdansk / Gdynia
    (54.95, 20.25, 56.4, 21.75),    # Klaipeda
    (55.1, 11.75, 56.75, 13.75),    # Copenhagen / Malmo / Oresund
    (55.4, 9.4, 56.9, 11.25),       # Aarhus
    (56.9, 10.75, 58.45, 12.6),     # Gothenburg
    # French Atlantic
    (47.75, -5.25, 48.95, -3.85),   # Brest
    (46.55, -3.05, 47.85, -1.45),   # Nantes / Saint-Nazaire
    (44.95, -1.85, 46.25, -0.35),   # Bordeaux / Gironde
    # Spain north coast
    (42.8, -9.25, 44.25, -7.4),     # A Coruna / Ferrol
    (42.9, -6.6, 44.3, -4.9),       # Gijon / Aviles
    (42.75, -4.6, 44.25, -1.25),    # Santander / Bilbao / Pasaia
    # Portugal / Vigo / Azores
    (40.4, -9.75, 42.8, -8),        # Leixoes / Vigo
    (37.1, -10.1, 39.4, -8.1),      # Lisbon / Setubal / Sines
    (37.2, -26.25, 38.3, -25.05),   # Ponta Delgada
    # Gulf of Cadiz / Strait of Gibraltar / Morocco
    (35.85, -7.75, 37.8, -6),       # Huelva / Cadiz
    (35.2, -6, 37.35, -3.65),       # Algeciras / Gibraltar / Tangier Med / Malaga
    (32.95, -8.35, 34.3, -6.85),    # Casablanca
    # Spain Mediterranean / Balearics
    (36.8, -1.85, 37.95, -0.1),     # Cartagena (Spain)
    (38.8, -1.05, 40.5, 0.85),      # Valencia / Sagunto / Castellon
    (40.5, 0.35, 42.05, 3.1),       # Tarragona / Barcelona
    (38.8, 1.75, 40.2, 3.4),        # Palma
    (37.95, -1.15, 38.8, 0.2),      # Alicante
    (36.25, -3.05, 37.4, -1.85),    # Almeria
    # Canary Islands
    (28.35, -14.15, 29.55, -12.95), # Arrecife
    (27.3, -17.05, 29.15, -14.6),   # Las Palmas / Santa Cruz de Tenerife
    # Gulf of Lion / Ligurian Sea
    (42.4, 4, 44.05, 6.6),          # Marseille / Fos / Toulon
    (43.8, 7.7, 45, 10.55),         # Genoa / Savona / La Spezia
    (42.8, 9.5, 43.8, 11),          # Livorno
    # Tyrrhenian / Sicily / Malta / Taranto
    (39.95, 13.35, 41.45, 15.35),   # Naples / Salerno
    (37.9, 15.05, 39.2, 16.55),     # Gioia Tauro
    (36.55, 14.45, 37.9, 16),       # Augusta / Catania
    (35.15, 13.7, 36.55, 15.3),     # Malta
    (38.45, 8.4, 39.75, 9.75),      # Cagliari / Sarroch
    (39.85, 16.5, 41, 17.8),        # Taranto
    (41.45, 11.1, 42.7, 12.4),      # Civitavecchia
    # Adriatic
    (43.8, 11.6, 46.35, 15.1),      # Venice / Trieste / Koper / Rijeka / Ravenna
    # Greece
    (37.05, 22.65, 38.6, 24.35),    # Piraeus / Elefsis
    (39.85, 22.05, 41.2, 23.6),     # Thessaloniki
    (37.65, 21.05, 38.85, 22.35),   # Patras
    # Turkey
    (40.05, 27.9, 41.8, 30.5),      # Istanbul / Ambarli / Izmit
    (37.85, 26.05, 39.4, 27.7),     # Aliaga / Izmir
    (35.95, 33.85, 37.4, 35.45),    # Mersin
    # Levant / Cyprus
    (31.05, 33.8, 33.55, 35.6),     # Ashdod / Haifa
    (34.05, 32.4, 35.25, 33.75),    # Limassol
    # Arabian Gulf
    (23.8, 53.7, 25.95, 56.05),     # Jebel Ali / Khalifa / Abu Dhabi
    # India west coast
    (21.95, 68.9, 23.6, 70.85),     # Mundra / Kandla
    (18.15, 72.05, 19.65, 73.55),   # Mumbai / JNPT
    (9.25, 75.45, 10.65, 76.85),    # Kochi
    # Sri Lanka
    (6.2, 79.05, 7.65, 80.5),       # Colombo
    # Singapore Strait
    (0.35, 102.7, 2.05, 105),       # Singapore / Tanjung Pelepas / Batam
    # Indonesia
    (-6.75, 106.05, -5.25, 107.65), # Jakarta
    (-7.85, 111.95, -6.35, 113.45), # Surabaya
    # Thailand / Vietnam
    (12.35, 99.95, 14.15, 101.55),  # Laem Chabang / Bangkok
    (9.65, 106.15, 11.35, 107.85),  # Ho Chi Minh City / Cai Mep / Vung Tau
    (19.95, 106.05, 21.55, 107.65), # Haiphong
    # Philippines / Taiwan
    (13.85, 120.05, 15.3, 121.55),  # Manila
    (21.85, 119.45, 23.35, 120.95), # Kaohsiung
    (23.55, 119.75, 24.7, 121.2),   # Taichung
    (24.7, 120.65, 25.9, 122.4),    # Keelung / Taipei
    # Hong Kong / Pearl River
    (21.35, 112.9, 23.4, 115.05),   # Hong Kong / Shenzhen / Nansha
    # Korea
    (34.35, 128.15, 36.15, 130.1),  # Busan / Ulsan
    (37.1, 125.65, 38.1, 127.25),   # Incheon
    (36.35, 126.1, 37.1, 127.45),   # Pyeongtaek
    # Japan / Vladivostok
    (34.35, 138.95, 36.25, 140.75), # Tokyo / Yokohama / Chiba
    (33.8, 134.35, 35.3, 136),      # Osaka / Kobe
    (33.25, 130.1, 34.6, 131.6),    # Kitakyushu
    (42.35, 131.05, 43.7, 132.75),  # Vladivostok / Nakhodka approach
    # US West Coast / Hawaii
    (33.1, -119.05, 34.35, -117.45),# Los Angeles / Long Beach
    (37.05, -123.3, 38.6, -121.65), # Oakland / San Francisco
    (46.7, -124.15, 49.95, -121.65),# Seattle / Tacoma / Vancouver / Juan de Fuca
    (45.6, -124.7, 46.7, -123.2),   # Columbia River
    (32.05, -117.85, 33.1, -116.55),# San Diego
    (20.7, -158.65, 21.9, -157.25), # Honolulu
    # US Gulf
    (28.55, -95.75, 30.3, -94.2),   # Houston / Galveston
    (27.05, -97.95, 28.45, -96.35), # Corpus Christi
    (28.95, -94.2, 30.35, -92.65),  # Port Arthur / Beaumont / Lake Charles
    (28.25, -90.7, 30.55, -88.55),  # New Orleans / Southwest Pass
    (26.95, -83.45, 28.45, -81.85), # Tampa
    # US Southeast
    (33.3, -78.6, 34.75, -77.35),   # Wilmington NC
    (25.15, -80.8, 26.7, -79.45),   # Miami / Port Everglades
    (29.7, -82.15, 31.05, -80.65),  # Jacksonville
    (31.35, -81.7, 33.45, -79.05),  # Savannah / Charleston
    (36.2, -77.05, 37.65, -75.35),  # Norfolk / Hampton Roads
    # US Northeast / Canada
    (38.35, -77.2, 39.85, -75.75),  # Baltimore
    (39.8, -74.85, 41.3, -73.2),    # New York / New Jersey
    (41.65, -71.65, 43, -70.2),     # Boston
    (43.85, -64.25, 45.25, -62.85), # Halifax
    (44.65, -66.65, 45.8, -65.45),  # Saint John NB
    (44.85, -74.2, 46.3, -72.8),    # Montreal
    # Caribbean
    (24.45, -78, 25.65, -76.7),     # Nassau
    (17.85, -70.45, 19, -69.05),    # Santo Domingo / Caucedo
    (25.85, -79.45, 27.15, -78.05), # Freeport
    (9.75, -62.25, 11.25, -60.85),  # Point Lisas
    # Panama Canal
    (8.05, -80.6, 10.05, -78.8),    # Panama Canal, both ends
    # Colombia
    (9.65, -76.25, 11.05, -75.2),   # Cartagena (Colombia)
    (10.35, -75.2, 11.9, -73.6),    # Barranquilla / Santa Marta
    # Salvador
    (-13.75, -39.45, -12.05, -37.8),# Salvador / Aratu / Madre de Deus
    # Santos
    (-24.9, -47.05, -23.15, -44.8), # Santos / Sao Sebastiao and their anchorages
    # Rio de Janeiro / Espirito Santo
    (-23.7, -44.8, -22.2, -42.4),   # Rio de Janeiro / Niteroi / Itaguai / Angra
    (-21, -40.95, -19.55, -39.5),   # Vitoria / Tubarao
    (-22.55, -41.65, -21.15, -40.25),# Acu
    # South Brazil
    (-27.55, -49.35, -24.85, -47.65),# Paranagua / Sao Francisco do Sul / Itapoa / Itajai
    # North Brazil
    (-3.3, -45.05, -1.75, -43.65),  # Sao Luis / Itaqui
    (-4.2, -39.5, -2.9, -38.15),    # Pecem
    # River Plate
    (-35.25, -59.05, -33.75, -57.35),# Buenos Aires
    (-35.65, -56.95, -34.25, -55.35),# Montevideo
    # West Africa
    (14, -18.15, 15.35, -16.75),    # Dakar
    # South Africa
    (-30.6, 30.35, -29.3, 31.85),   # Durban
    (-29.3, 31.4, -28.1, 32.85),    # Richards Bay
    (-34.65, 17.65, -33.15, 19.15), # Cape Town
    # Indian Ocean islands
    (-20.75, 56.85, -19.55, 58.1),  # Port Louis
    (-21.5, 54.7, -20.35, 55.95),   # Reunion
    # Australia east
    (-34.7, 150.45, -33.4, 152),    # Sydney / Botany
    (-33.4, 151.05, -32.2, 152.6),  # Newcastle
    (-28.05, 152.45, -26.35, 154.05),# Brisbane
    (-24.55, 150.55, -23.05, 152.15),# Gladstone
    (-19.8, 146.25, -18.6, 147.5),  # Townsville
    # Australia south / west
    (-38.95, 143.75, -37.25, 145.55),# Melbourne / Geelong
    (-32.85, 114.95, -31.35, 116.4),# Fremantle
    (-21.05, 117.75, -19.45, 119.35),# Port Hedland
    (-21.3, 115.95, -19.9, 117.5),  # Dampier
    (-35.55, 137.65, -34.05, 139.1),# Adelaide
    # New Zealand / Pacific
    (-37.55, 174.15, -36.05, 175.6),# Auckland
    (-38.3, 175.6, -36.95, 176.9),  # Tauranga
    (-22.85, 165.8, -21.7, 167),    # Noumea
    (-41.9, 174.15, -40.65, 175.45),# Wellington
    (-18.1, -150.2, -16.95, -149),  # Papeete
)


# Expected message share of each GLOBAL_PORTS_WIDE box, in the same order (per mille, at least
# 1): half the 22 December 1 h side-run events, half the last 24 h of Open Waters positions in
# the box. Used to balance the boxes over OPENWATERS_STREAMS connections.
GLOBAL_PORTS_WIDE_WEIGHTS = (
    271, 11, 47, 2, 1, 1, 2, 1, 3, 12, 1, 1, 3, 5, 1, 10, 1, 3, 1, 1,
    1, 3, 1, 8, 1, 2, 1, 1, 8, 1, 1, 6, 20, 2, 1, 1, 4, 1, 2, 2,
    1, 1, 7, 3, 1, 1, 1, 2, 4, 8, 1, 1, 23, 1, 1, 1, 1, 13, 6, 1,
    1, 1, 128, 2, 2, 1, 4, 1, 1, 1, 1, 1, 10, 2, 1, 1, 29, 1, 1, 1,
    5, 4, 104, 6, 1, 1, 7, 1, 3, 19, 3, 3, 16, 1, 3, 1, 1, 8, 5, 3,
    1, 1, 1, 1, 1, 3, 7, 1, 1, 1, 2, 14, 1, 1, 1, 1, 1, 1, 8, 5,
    4, 1, 2, 1, 1, 45, 2, 12, 1, 1, 2, 1, 1, 1, 1, 2, 1, 1, 2, 1,
)

PRESETS = {
    "global_ports_non_nordic": GLOBAL_PORTS_NON_NORDIC,
    "global_ports_wide": GLOBAL_PORTS_WIDE,
}

PRESET_WEIGHTS = {"global_ports_wide": GLOBAL_PORTS_WIDE_WEIGHTS}
