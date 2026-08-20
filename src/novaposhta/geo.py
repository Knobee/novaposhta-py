"""Local geography over the cached settlement directory.

Nova Poshta gives every settlement a coordinate — 26,773 of 26,774 rows — but
it has no reverse geocode. findNearestWarehouse takes SearchStringArray, which
is text, not a point. So a point-to-place lookup has to run locally, and it
can, because the whole directory already sits on disk.

Accuracy is settlement-centre, not building-level. The API returns 15 decimal
places, which is spurious precision.

    for km, place in client.geo.nearest(49.9935, 36.2304, limit=3):
        print(km, place["name"], place["raion"], place["raion_type"])

    client.geo.within(49.9935, 36.2304, km=25)
    client.geo.distance((50.45, 30.52), (49.99, 36.23))

Results are joined records, the same snake_case shape that
Address.joined_settlements returns.
"""

import math

EARTH_RADIUS_KM = 6371.0
DEGREES_TO_RADIANS = math.pi / 180.0

# One index cell, in degrees. At Ukrainian latitudes a 0.5 degree cell is
# roughly 55 km north to south and 35 km east to west.
CELL_DEGREES = 0.5

# Ukraine, minus Crimea, as the directory covers it.
LATITUDE_RANGE = (44.0, 53.0)
LONGITUDE_RANGE = (21.0, 41.0)


def haversine_km(latitude_a, longitude_a, latitude_b, longitude_b):
    """Great-circle distance between two points, in kilometres."""
    delta_latitude = (latitude_b - latitude_a) * DEGREES_TO_RADIANS
    delta_longitude = (longitude_b - longitude_a) * DEGREES_TO_RADIANS
    inner = (math.sin(delta_latitude / 2) ** 2
             + math.cos(latitude_a * DEGREES_TO_RADIANS)
             * math.cos(latitude_b * DEGREES_TO_RADIANS)
             * math.sin(delta_longitude / 2) ** 2)
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(inner))


def to_float(value):
    """Parse a coordinate string. Return None when it is absent or zero."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number != 0.0 else None


def _as_point(value):
    """Accept a (latitude, longitude) pair, a joined record, or a raw row."""
    if isinstance(value, dict):
        latitude = to_float(value.get("latitude", value.get("Latitude")))
        longitude = to_float(value.get("longitude", value.get("Longitude")))
        return latitude, longitude
    latitude, longitude = value
    return float(latitude), float(longitude)


class GeoIndex:
    """A coarse grid over the settlement directory.

    A linear scan of 26,774 rows costs about 30 ms in pure Python. The grid
    brings a single lookup down to the handful of cells that can hold the
    answer, so bulk work stays cheap.
    """

    def __init__(self, client, cell_degrees=CELL_DEGREES):
        self.client = client
        self.cell_degrees = cell_degrees
        self._cells = None
        self._points = None

    # -- index ----------------------------------------------------------

    def _cell_key(self, latitude, longitude):
        return (int(math.floor(latitude / self.cell_degrees)),
                int(math.floor(longitude / self.cell_degrees)))

    def build(self, refresh=False, on_page=None):
        """Index the joined settlement view. Called on first use.

        The index holds joined records, so a result carries raion, raion_type,
        and float coordinates at the point of use. That costs the region
        directory as a dependency: a cold build fetches settlements and
        regions, about 52 requests. Both then cache for 24 hours.

        One settlement of 26,774 carries no coordinate. It stays out of the
        index rather than default to zero, which would place it off the coast
        of Africa.
        """
        if self._cells is not None and not refresh:
            return
        cells = {}
        points = []
        for record in self.client.address.joined_settlements(
                refresh=refresh, on_page=on_page):
            latitude = record.get("latitude")
            longitude = record.get("longitude")
            if latitude is None or longitude is None:
                continue
            entry = (latitude, longitude, record)
            points.append(entry)
            cells.setdefault(self._cell_key(latitude, longitude), []).append(entry)
        self._cells = cells
        self._points = points

    @property
    def size(self):
        """How many settlements carry a usable coordinate."""
        self.build()
        return len(self._points)

    # -- queries ---------------------------------------------------------

    def distance(self, first, second):
        """Kilometres between two points or two settlement rows."""
        latitude_a, longitude_a = _as_point(first)
        latitude_b, longitude_b = _as_point(second)
        if None in (latitude_a, longitude_a, latitude_b, longitude_b):
            return None
        return haversine_km(latitude_a, longitude_a, latitude_b, longitude_b)

    def _candidate_cells(self, latitude, longitude, radius_km):
        """Every cell that can hold a point inside the radius.

        A degree of latitude is about 111 km. A degree of longitude shrinks
        with latitude, so widen the longitude span by 1/cos(latitude).
        """
        latitude_span = radius_km / 111.0
        cosine = math.cos(latitude * DEGREES_TO_RADIANS)
        longitude_span = radius_km / (111.0 * max(cosine, 0.01))
        low_latitude, low_longitude = self._cell_key(latitude - latitude_span,
                                                     longitude - longitude_span)
        high_latitude, high_longitude = self._cell_key(latitude + latitude_span,
                                                       longitude + longitude_span)
        for latitude_cell in range(low_latitude, high_latitude + 1):
            for longitude_cell in range(low_longitude, high_longitude + 1):
                cell = self._cells.get((latitude_cell, longitude_cell))
                if cell:
                    yield cell

    def within(self, latitude, longitude, km, predicate=None, sort=True):
        """Every settlement inside a radius, as (distance_km, record) pairs."""
        self.build()
        found = []
        for cell in self._candidate_cells(latitude, longitude, km):
            for point_latitude, point_longitude, row in cell:
                if predicate and not predicate(row):
                    continue
                distance = haversine_km(latitude, longitude,
                                        point_latitude, point_longitude)
                if distance <= km:
                    found.append((distance, row))
        if sort:
            found.sort(key=lambda item: item[0])
        return found

    def nearest(self, latitude, longitude, limit=1, predicate=None,
                max_km=None):
        """The closest settlements to a point, as (distance_km, record) pairs.

        The search widens until it finds enough, so a point in an empty area
        still gets an answer unless max_km forbids it.
        """
        self.build()
        radius = 10.0
        ceiling = max_km or 400.0
        while radius <= ceiling:
            found = self.within(latitude, longitude, radius,
                                predicate=predicate)
            if len(found) >= limit:
                return found[:limit]
            radius *= 2
        found = self.within(latitude, longitude, ceiling, predicate=predicate)
        return found[:limit]

    def nearest_with_warehouse(self, latitude, longitude, limit=1,
                               max_km=None):
        """The closest settlements that actually have a branch.

        10,862 of the 26,774 settlements have one, so the default ceiling is
        ample in practice. Raise max_km for a sparse region.
        """
        return self.nearest(latitude, longitude, limit=limit, max_km=max_km,
                            predicate=lambda record: record["has_warehouse"])

    def in_oblast(self, latitude, longitude):
        """Name the oblast a point most likely sits in.

        This reads the nearest settlement, so it is a good guess and NOT a
        boundary test. Near an oblast border it can answer with the neighbour,
        because the nearest settlement may sit on the other side of the line.
        Use it to label, never to decide jurisdiction.
        """
        found = self.nearest(latitude, longitude, limit=1)
        if not found:
            return None
        return found[0][1].get("oblast")

    def in_raion(self, latitude, longitude):
        """Name the raion a point most likely sits in.

        The same caveat as in_oblast applies. This is a label, not a boundary
        test. Returns (raion, raion_type) or (None, None).
        """
        found = self.nearest(latitude, longitude, limit=1)
        if not found:
            return None, None
        record = found[0][1]
        return record.get("raion"), record.get("raion_type")

    def bounding_box(self):
        """The extent of the directory. Ukraine, minus Crimea."""
        self.build()
        latitudes = [point[0] for point in self._points]
        longitudes = [point[1] for point in self._points]
        return {
            "min_latitude": min(latitudes), "max_latitude": max(latitudes),
            "min_longitude": min(longitudes), "max_longitude": max(longitudes),
        }
