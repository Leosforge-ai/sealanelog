from collections import defaultdict
from collections.abc import Iterator
from itertools import product
from math import asin, cos, floor, radians, sin, sqrt
from typing import NamedTuple, Protocol

EARTH_RADIUS_M = 6_371_008.8


class Coordinates(Protocol):
    latitude: float
    longitude: float


class Point(NamedTuple):
    latitude: float
    longitude: float


def distance_m(a: Coordinates, b: Coordinates) -> float:
    lat_a = radians(a.latitude)
    lat_b = radians(b.latitude)
    delta_lon = radians(b.longitude - a.longitude)
    h = sin((lat_b - lat_a) / 2) ** 2 + cos(lat_a) * cos(lat_b) * sin(delta_lon / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(min(1, sqrt(h)))


class SphereGrid[T]:
    """Items bucketed in cubes of ``cell_m`` on the unit sphere's chord space.

    A spherical grid has no seam at the antimeridian and no narrow polar cells. ``near`` yields
    every item in the 27 cubes around a point, a superset of the items within ``cell_m``.
    """

    NEIGHBORS = tuple(product((-1, 0, 1), repeat=3))

    def __init__(self, cell_m: float):
        self.cell_size = max(cell_m, 1) / EARTH_RADIUS_M
        self.cells: dict[tuple[int, int, int], list[T]] = defaultdict(list)

    def cell(self, latitude: float, longitude: float) -> tuple[int, int, int]:
        lat = radians(latitude)
        lon = radians(longitude)
        return (
            floor(cos(lat) * cos(lon) / self.cell_size),
            floor(cos(lat) * sin(lon) / self.cell_size),
            floor(sin(lat) / self.cell_size),
        )

    def add(self, latitude: float, longitude: float, item: T) -> None:
        self.cells[self.cell(latitude, longitude)].append(item)

    def near(self, latitude: float, longitude: float) -> Iterator[T]:
        x, y, z = self.cell(latitude, longitude)
        for dx, dy, dz in self.NEIGHBORS:
            yield from self.cells.get((x + dx, y + dy, z + dz), ())
