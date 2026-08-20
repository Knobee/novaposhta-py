"""Offline tests for the derived layer: regions, the joined view, and geo.

Nothing here touches the network. The client takes a fake opener, and the
directories are small fixtures rather than the real 26,774 rows.
"""

import json
import os
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from novaposhta import NovaPoshtaClient, haversine_km  # noqa: E402
from novaposhta.credentials import (  # noqa: E402
    resolve_cache_dir,
    resolve_cache_ttl_hours,
)
from novaposhta.geo import to_float  # noqa: E402

KYIV = (50.4501, 30.5234)
KHARKIV = (49.9935, 36.2304)

SETTLEMENT_AREAS = [
    {"Ref": "area-kharkiv", "Description": "Харківська", "RegionType": "область"},
    {"Ref": "area-kyiv", "Description": "Київська", "RegionType": "область"},
]

REGIONS = {
    "area-kharkiv": [
        {"Ref": "reg-lozivskyi", "Description": "Лозівський",
         "RegionType": "район"},
        {"Ref": "reg-lozivska", "Description": "Лозівська",
         "RegionType": "міська рада"},
    ],
    "area-kyiv": [
        {"Ref": "reg-brovarskyi", "Description": "Броварський",
         "RegionType": "район"},
    ],
}

SETTLEMENTS = [
    {"Ref": "s-kharkiv", "Description": "Харків", "DescriptionRu": "Харьков",
     "DescriptionTranslit": "Kharkiv", "SettlementTypeDescription": "місто",
     "Area": "area-kharkiv", "AreaDescription": "Харківська",
     "Region": "reg-lozivskyi", "RegionsDescription": "Лозівський",
     "Latitude": "49.9935", "Longitude": "36.2304",
     "IndexCOATSU1": "6310100000", "Index1": "61000",
     "Warehouse": "1", "AddressDeliveryAllowed": True},
    {"Ref": "s-lozova", "Description": "Лозова", "DescriptionRu": "Лозовая",
     "DescriptionTranslit": "Lozova", "SettlementTypeDescription": "місто",
     "Area": "area-kharkiv", "AreaDescription": "Харківська",
     "Region": "reg-lozivska", "RegionsDescription": "Лозівська",
     "Latitude": "48.8875", "Longitude": "36.3197",
     "IndexCOATSU1": "6311000000", "Index1": "64600",
     "Warehouse": "1", "AddressDeliveryAllowed": True},
    {"Ref": "s-brovary", "Description": "Бровари", "DescriptionRu": "Бровары",
     "DescriptionTranslit": "Brovary", "SettlementTypeDescription": "місто",
     "Area": "area-kyiv", "AreaDescription": "Київська",
     "Region": "reg-brovarskyi", "RegionsDescription": "Броварський",
     "Latitude": "50.5110", "Longitude": "30.7900",
     "IndexCOATSU1": "3210600000", "Index1": "07400",
     "Warehouse": "0", "AddressDeliveryAllowed": False},
    # No coordinate. It must stay out of the index rather than land at 0,0.
    {"Ref": "s-nowhere", "Description": "Безкоординатне", "DescriptionRu": "",
     "DescriptionTranslit": "Bezkoordynatne",
     "SettlementTypeDescription": "село",
     "Area": "area-kharkiv", "AreaDescription": "Харківська",
     "Region": "", "RegionsDescription": "",
     "Latitude": "", "Longitude": "",
     "IndexCOATSU1": "", "Index1": "",
     "Warehouse": "0", "AddressDeliveryAllowed": False},
]


def envelope(data):
    return {"success": True, "data": data, "errors": [], "warnings": [],
            "info": {"totalCount": len(data)}, "messageCodes": [],
            "errorCodes": [], "warningCodes": [], "infoCodes": []}


class FakeResponse:
    def __init__(self, payload):
        self._raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def routed_opener(counter):
    """Answer each method from the fixtures above, and count the requests."""

    def opener(request, timeout=None):
        body = json.loads(request.data.decode("utf-8"))
        method = body["calledMethod"]
        properties = body["methodProperties"]
        counter.append(method)
        if method == "getSettlementAreas":
            return FakeResponse(envelope(SETTLEMENT_AREAS))
        if method == "getSettlementCountryRegion":
            return FakeResponse(envelope(REGIONS.get(properties["AreaRef"], [])))
        if method == "getSettlements":
            page = int(properties.get("Page", "1"))
            return FakeResponse(envelope(SETTLEMENTS if page == 1 else []))
        return FakeResponse(envelope([]))

    return opener


class DerivedTestCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.requests = []
        self.client = NovaPoshtaClient(
            api_key="x", phone="", cache_dir=self.directory.name,
            page_delay=0, opener=routed_opener(self.requests))


class TestNamespaceGuardrail(DerivedTestCase):
    """A city-namespace Ref returns zero rows and no error. Refuse it."""

    def test_a_wrong_namespace_ref_raises(self):
        with self.assertRaises(ValueError) as caught:
            self.client.address_general.regions(
                area_ref="71508137-9b87-11de-822f-000c2965ae0e")
        message = str(caught.exception)
        self.assertIn("settlement-namespace", message)
        self.assertIn("getSettlementAreas", message)

    def test_a_correct_ref_is_accepted(self):
        rows = self.client.address_general.regions(area_ref="area-kharkiv")
        self.assertEqual([row["Description"] for row in rows],
                         ["Лозівський", "Лозівська"])


class TestRegionDirectory(DerivedTestCase):
    def test_regions_walks_every_area(self):
        rows = self.client.address_general.regions()
        self.assertEqual(len(rows), 3)
        self.assertEqual({row["AreaDescription"] for row in rows},
                         {"Харківська", "Київська"})

    def test_the_region_directory_caches(self):
        self.client.address_general.regions()
        before = len(self.requests)
        self.client.address_general.regions()
        self.assertEqual(len(self.requests), before)

    def test_region_type_separates_a_raion_from_a_city_council(self):
        """RegionsDescription mixes both. Only RegionType tells them apart."""
        by_name = {row["Description"]: row
                   for row in self.client.address_general.regions()}
        self.assertEqual(by_name["Лозівський"]["RegionType"], "район")
        self.assertEqual(by_name["Лозівська"]["RegionType"], "міська рада")

    def test_find_regions_filters_by_type(self):
        found = self.client.address_general.find_regions(
            "Лозів", oblast="Харківська", region_type="район")
        self.assertEqual([row["Description"] for row in found], ["Лозівський"])


class TestJoinedView(DerivedTestCase):
    def test_the_record_has_the_agreed_keys(self):
        record = self.client.address.joined_settlements()[0]
        self.assertEqual(set(record), {
            "ref", "name", "name_ru", "name_latin", "type",
            "oblast", "oblast_ref", "raion", "raion_ref", "raion_type",
            "latitude", "longitude", "koatuu", "postal_index",
            "has_warehouse", "address_delivery"})

    def test_coordinates_are_floats_and_flags_are_booleans(self):
        record = self.client.address.joined_settlements()[0]
        self.assertIsInstance(record["latitude"], float)
        self.assertIsInstance(record["longitude"], float)
        self.assertIs(record["has_warehouse"], True)

    def test_raion_type_arrives_from_the_region_directory(self):
        by_name = {r["name"]: r for r in self.client.address.joined_settlements()}
        self.assertEqual(by_name["Харків"]["raion_type"], "район")
        self.assertEqual(by_name["Лозова"]["raion_type"], "міська рада")

    def test_a_settlement_without_a_region_keeps_none(self):
        by_name = {r["name"]: r for r in self.client.address.joined_settlements()}
        self.assertIsNone(by_name["Безкоординатне"]["raion"])
        self.assertIsNone(by_name["Безкоординатне"]["raion_type"])

    def test_the_view_is_never_written_to_disk(self):
        """A stored derivative would need a staleness rule against two inputs."""
        self.client.address.joined_settlements()
        names = os.listdir(self.client.cache.path)
        self.assertNotIn("joined-settlements.json", names)

    def test_the_view_memoizes_rather_than_refetch(self):
        self.client.address.joined_settlements()
        before = len(self.requests)
        self.client.address.joined_settlements()
        self.assertEqual(len(self.requests), before)


class TestGeoIndex(DerivedTestCase):
    def test_a_row_without_a_coordinate_stays_out(self):
        """A missing coordinate must not default to 0,0 off West Africa."""
        self.assertEqual(self.client.geo.size, 3)

    def test_the_grid_agrees_with_a_brute_force_scan(self):
        records = [r for r in self.client.address.joined_settlements()
                   if r["latitude"] is not None]
        brute = sorted(
            (haversine_km(KHARKIV[0], KHARKIV[1], r["latitude"], r["longitude"]),
             r["name"]) for r in records)
        grid = [(distance, record["name"])
                for distance, record in self.client.geo.nearest(*KHARKIV,
                                                                limit=len(records))]
        self.assertEqual([name for _d, name in brute],
                         [name for _d, name in grid])

    def test_nearest_returns_joined_records(self):
        _distance, record = self.client.geo.nearest(*KHARKIV, limit=1)[0]
        self.assertEqual(record["name"], "Харків")
        self.assertEqual(record["raion_type"], "район")

    def test_within_excludes_anything_past_the_radius(self):
        near = self.client.geo.within(*KHARKIV, km=10)
        self.assertEqual([r["name"] for _d, r in near], ["Харків"])

    def test_nearest_with_warehouse_skips_places_without_one(self):
        """Бровари is the closest place to Kyiv here, and it has no branch."""
        plain = self.client.geo.nearest(*KYIV, limit=1)
        self.assertEqual(plain[0][1]["name"], "Бровари")
        found = self.client.geo.nearest_with_warehouse(*KYIV, limit=1,
                                                       max_km=600)
        self.assertNotEqual(found[0][1]["name"], "Бровари")
        self.assertEqual(found[0][1]["name"], "Харків")

    def test_the_search_gives_up_rather_than_loop(self):
        """nearest() widens to 400 km and then stops.

        Бровари has no branch, and the two that do sit past that ceiling from
        Kyiv. An empty answer is correct here, not a failure.
        """
        self.assertEqual(
            self.client.geo.nearest_with_warehouse(*KYIV, limit=1), [])

    def test_distance_matches_a_known_pair(self):
        """Kyiv to Kharkiv is about 409 km."""
        self.assertAlmostEqual(
            self.client.geo.distance(KYIV, KHARKIV), 409.1, delta=1.0)

    def test_distance_accepts_records_as_well_as_pairs(self):
        records = {r["name"]: r
                   for r in self.client.address.joined_settlements()}
        by_record = self.client.geo.distance(records["Харків"],
                                             records["Лозова"])
        by_pair = self.client.geo.distance(KHARKIV, (48.8875, 36.3197))
        self.assertAlmostEqual(by_record, by_pair, places=3)

    def test_in_oblast_and_in_raion_label_a_point(self):
        self.assertEqual(self.client.geo.in_oblast(*KHARKIV), "Харківська")
        self.assertEqual(self.client.geo.in_raion(*KHARKIV),
                         ("Лозівський", "район"))

    def test_bounding_box_covers_the_indexed_points(self):
        box = self.client.geo.bounding_box()
        self.assertLessEqual(box["min_latitude"], 48.8875)
        self.assertGreaterEqual(box["max_latitude"], 50.5110)


class TestCacheLocation(unittest.TestCase):
    """The directories are about 15 MB, so a deployment may relocate them."""

    def test_the_environment_sets_the_cache_directory(self):
        with unittest.mock.patch.dict(os.environ,
                                      {"NP_CACHE_DIR": "/tmp/np-test-dir"}):
            self.assertEqual(NovaPoshtaClient(api_key="x").cache.path,
                             "/tmp/np-test-dir")

    def test_an_explicit_argument_beats_the_environment(self):
        with unittest.mock.patch.dict(os.environ,
                                      {"NP_CACHE_DIR": "/tmp/np-test-dir"}):
            client = NovaPoshtaClient(api_key="x", cache_dir="/tmp/explicit")
            self.assertEqual(client.cache.path, "/tmp/explicit")

    def test_the_environment_sets_the_cache_lifetime(self):
        with unittest.mock.patch.dict(os.environ,
                                      {"NP_CACHE_TTL_HOURS": "6"}):
            self.assertEqual(NovaPoshtaClient(api_key="x").cache.ttl, 6 * 3600)

    def test_a_bad_lifetime_falls_back_rather_than_crash(self):
        with unittest.mock.patch.dict(os.environ,
                                      {"NP_CACHE_TTL_HOURS": "not-a-number"}):
            self.assertEqual(NovaPoshtaClient(api_key="x").cache.ttl, 24 * 3600)

    def test_helpers_return_the_default_when_unset(self):
        with unittest.mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(resolve_cache_dir(env_paths=["/nonexistent"],
                                               default="/fallback"), "/fallback")
            self.assertIsNone(resolve_cache_ttl_hours(env_paths=["/nonexistent"]))


class TestToFloat(unittest.TestCase):
    def test_blank_and_zero_become_none(self):
        self.assertIsNone(to_float(""))
        self.assertIsNone(to_float(None))
        self.assertIsNone(to_float("0"))
        self.assertEqual(to_float("49.9935"), 49.9935)


if __name__ == "__main__":
    unittest.main(verbosity=2)
