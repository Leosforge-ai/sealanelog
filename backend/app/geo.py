from math import asin, cos, radians, sin, sqrt
from typing import Protocol

EARTH_RADIUS_M = 6_371_008.8


class Coordinates(Protocol):
    latitude: float
    longitude: float


def distance_m(a: Coordinates, b: Coordinates) -> float:
    lat_a = radians(a.latitude)
    lat_b = radians(b.latitude)
    delta_lon = radians(b.longitude - a.longitude)
    h = sin((lat_b - lat_a) / 2) ** 2 + cos(lat_a) * cos(lat_b) * sin(delta_lon / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(min(1, sqrt(h)))
