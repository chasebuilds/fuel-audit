"""Great-circle distance (haversine) in miles, and the distance from a point to a route box.

The haversine formula on a sphere of radius 3958.8 miles: for two points in degrees,
a = sin^2(dlat / 2) + cos(lat1) cos(lat2) sin^2(dlon / 2) and d = 2 R asin(sqrt(a)). It is
within about half a percent of the ellipsoid distance, far closer than any threshold here.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

EARTH_MILES = 3958.8


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_MILES * math.asin(min(1.0, math.sqrt(a)))


@dataclass(frozen=True)
class Box:
    """A telematics route bounding box for one vehicle and day."""

    min_lat: float
    min_lon: float
    max_lat: float
    max_lon: float

    def contains(self, lat: float, lon: float) -> bool:
        return self.min_lat <= lat <= self.max_lat and self.min_lon <= lon <= self.max_lon

    def distance(self, lat: float, lon: float) -> float:
        """Miles from the point to the nearest point of the box; zero inside it."""
        if self.contains(lat, lon):
            return 0.0
        clat = min(max(lat, self.min_lat), self.max_lat)
        clon = min(max(lon, self.min_lon), self.max_lon)
        return haversine(lat, lon, clat, clon)


def valid_point(lat: float, lon: float) -> bool:
    return -90 <= lat <= 90 and -180 <= lon <= 180
