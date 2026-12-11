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

PRESETS = {"global_ports_non_nordic": GLOBAL_PORTS_NON_NORDIC}
