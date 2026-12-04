"""Offline tests. Nothing here touches the network."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from novaposhta import (  # noqa: E402
    ApiError,
    ConfigError,
    DirectoryCache,
    NovaPoshtaClient,
    extract_records,
    is_ref,
    redact,
    status_group,
    status_text,
    stringify,
)
from novaposhta.credentials import read_env_file  # noqa: E402
from novaposhta.models import KYIV_CITY_REF  # noqa: E402


def envelope(data, success=True, errors=None, warnings=None, info=None,
             error_codes=None):
    return {
        "success": success,
        "data": data,
        "errors": errors or [],
        "warnings": warnings or [],
        "info": info or {},
        "messageCodes": [],
        "errorCodes": error_codes or [],
        "warningCodes": [],
        "infoCodes": [],
    }


class FakeResponse:
    def __init__(self, payload):
        self._raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_opener(payloads):
    """Return an opener that yields each payload in turn, and records bodies."""
    sent = []
    queue = list(payloads)

    def opener(request, timeout=None):
        sent.append(json.loads(request.data.decode("utf-8")))
        return FakeResponse(queue.pop(0) if len(queue) > 1 else queue[0])

    opener.sent = sent
    return opener


class TestStringify(unittest.TestCase):
    """Type strictness differs between methods, so everything goes as a string."""

    def test_scalars_become_strings(self):
        self.assertEqual(stringify({"Page": 1, "Limit": 50}),
                         {"Page": "1", "Limit": "50"})

    def test_booleans_become_one_or_zero(self):
        self.assertEqual(stringify({"Full": True, "Empty": False}),
                         {"Full": "1", "Empty": "0"})

    def test_none_becomes_empty_string(self):
        self.assertEqual(stringify({"Note": None}), {"Note": ""})

    def test_nested_lists_and_dicts_recurse(self):
        result = stringify({"Documents": [{"DocumentNumber": 20450000000000}]})
        self.assertEqual(result, {"Documents": [{"DocumentNumber": "20450000000000"}]})


class TestExtractRecords(unittest.TestCase):
    """The API uses three different response shapes."""

    def test_flat_data_with_total_from_info(self):
        rows, total = extract_records(
            envelope([{"Ref": "a"}, {"Ref": "b"}], info={"totalCount": 11134}))
        self.assertEqual(len(rows), 2)
        self.assertEqual(total, 11134)

    def test_info_sent_as_a_list_is_tolerated(self):
        payload = envelope([{"Ref": "a"}])
        payload["info"] = []
        self.assertEqual(extract_records(payload), ([{"Ref": "a"}], 1))

    def test_total_falls_back_to_row_count(self):
        _rows, total = extract_records(envelope([{"Ref": "a"}]))
        self.assertEqual(total, 1)

    def test_search_methods_nest_under_addresses(self):
        rows, total = extract_records(envelope(
            [{"Addresses": [{"Present": "м. Київ"}], "TotalCount": 9}]))
        self.assertEqual(rows, [{"Present": "м. Київ"}])
        self.assertEqual(total, 9)

    def test_parcel_list_nests_under_result(self):
        rows, total = extract_records(envelope(
            [{"result": [{"Number": "20450000000002"}]}]))
        self.assertEqual(rows, [{"Number": "20450000000002"}])
        self.assertEqual(total, 1)

    def test_a_single_ordinary_row_is_not_mistaken_for_a_nested_shape(self):
        rows, _total = extract_records(envelope([{"Ref": "a", "Cost": "90"}]))
        self.assertEqual(rows, [{"Ref": "a", "Cost": "90"}])


class TestFailureHandling(unittest.TestCase):
    """A failed call still returns HTTP 200, so success is the only signal."""

    def test_success_false_raises_even_though_transport_succeeded(self):
        client = NovaPoshtaClient(
            api_key="x", opener=fake_opener([envelope(
                [], success=False, errors=["CityRef is not specified"],
                error_codes=["20000900767"])]))
        with self.assertRaises(ApiError) as caught:
            client.call("Address", "getWarehouses", {})
        self.assertEqual(caught.exception.error_codes, ["20000900767"])
        self.assertFalse(caught.exception.is_auth_failure)

    def test_rate_limit_is_retried_after_a_pause(self):
        limited = envelope([], success=False, errors=["To many requests"])
        opener = fake_opener([limited, envelope([{"Ref": "a"}])])
        client = NovaPoshtaClient(api_key="x", opener=opener, warning_handler=lambda *a: None)
        with mock.patch("novaposhta.client.time.sleep") as sleep:
            rows = client.rows("Address", "getWarehouses")
        self.assertEqual(rows, [{"Ref": "a"}])
        sleep.assert_called_once_with(10.0)

    def test_rate_limit_gives_up_after_the_retries(self):
        limited = envelope([], success=False, errors=["To many requests"])
        opener = fake_opener([limited, limited, limited])
        client = NovaPoshtaClient(api_key="x", opener=opener, warning_handler=lambda *a: None)
        with mock.patch("novaposhta.client.time.sleep"):
            with self.assertRaises(ApiError) as caught:
                client.call("Address", "getWarehouses")
        self.assertTrue(caught.exception.is_rate_limited)
        self.assertEqual(len(opener.sent), 3)

    def test_user_is_undefined_reports_an_auth_failure(self):
        client = NovaPoshtaClient(
            api_key="", opener=fake_opener([envelope(
                [], success=False, errors=["User is undefined"])]))
        with self.assertRaises(ApiError) as caught:
            client.call("Counterparty", "getCounterparties", {})
        self.assertTrue(caught.exception.is_auth_failure)

    def test_missing_key_raises_config_error(self):
        client = NovaPoshtaClient(api_key="")
        with self.assertRaises(ConfigError):
            client.require_key()


class TestWarnings(unittest.TestCase):
    """Success can still carry a warning, because the API coerces bad input."""

    def test_coercion_warning_reaches_the_handler(self):
        seen = []
        client = NovaPoshtaClient(
            api_key="x",
            warning_handler=lambda m, method, w: seen.append(w),
            opener=fake_opener([envelope(
                [{"Cost": "90"}], warnings=["CargoType is changed to Parcel"])]))
        client.internet_document.price(KYIV_CITY_REF, KYIV_CITY_REF, 1, 500,
                                       cargo_type="Cargo")
        self.assertEqual(seen, ["CargoType is changed to Parcel"])

    def test_quiet_suppresses_the_handler(self):
        seen = []
        client = NovaPoshtaClient(
            api_key="x",
            warning_handler=lambda m, method, w: seen.append(w),
            opener=fake_opener([envelope([], warnings=["noisy"])]))
        client.call("Common", "getCargoTypes", {}, quiet=True)
        self.assertEqual(seen, [])


class TestRequestShape(unittest.TestCase):
    def test_body_carries_the_key_and_stringified_properties(self):
        opener = fake_opener([envelope([])])
        client = NovaPoshtaClient(api_key="secret", opener=opener)
        client.call("Address", "getCities", {"Page": 1})
        body = opener.sent[0]
        self.assertEqual(body["apiKey"], "secret")
        self.assertEqual(body["modelName"], "Address")
        self.assertEqual(body["calledMethod"], "getCities")
        self.assertEqual(body["methodProperties"], {"Page": "1"})

    def test_preview_masks_the_key(self):
        client = NovaPoshtaClient(api_key="secret")
        preview = client.preview("InternetDocument", "save", {"Weight": "1"})
        self.assertNotIn("secret", preview)
        self.assertIn("***REDACTED***", preview)


class TestPaging(unittest.TestCase):
    def test_paging_stops_on_a_short_page(self):
        pages = [envelope([{"Ref": str(n)} for n in range(3)],
                          info={"totalCount": 5}),
                 envelope([{"Ref": "x"}, {"Ref": "y"}], info={"totalCount": 5})]
        client = NovaPoshtaClient(api_key="x", page_delay=0,
                                  opener=fake_opener(pages))
        rows = client.paged("Address", "getCities", limit=3)
        self.assertEqual(len(rows), 5)

    def test_max_records_truncates(self):
        client = NovaPoshtaClient(
            api_key="x", page_delay=0,
            opener=fake_opener([envelope([{"Ref": str(n)} for n in range(10)],
                                         info={"totalCount": 100})]))
        rows = client.paged("Address", "getCities", limit=10, max_records=4)
        self.assertEqual(len(rows), 4)


class TestParcels(unittest.TestCase):
    """Incoming and sent parcels come from two different phone-scoped lists."""

    incoming_rows = [
        {"Number": "1", "TypeOfDocument": "Incoming", "TrackingStatusCode": "7"},
        {"Number": "2", "TypeOfDocument": "Incoming", "TrackingStatusCode": "6"},
    ]
    # Nova Poshta leaves TypeOfDocument out of the outgoing rows.
    outgoing_rows = [{"Number": "3", "TrackingStatusCode": "9"}]

    def _client(self, payloads):
        opener = fake_opener([envelope([{"result": rows}]) for rows in payloads])
        return NovaPoshtaClient(api_key="x", opener=opener), opener

    def test_incoming_asks_only_the_incoming_list(self):
        client, opener = self._client([self.incoming_rows])
        rows = client.internet_document.incoming()
        self.assertEqual([row["Number"] for row in rows], ["1", "2"])
        self.assertEqual([body["calledMethod"] for body in opener.sent],
                         ["getIncomingDocumentsByPhone"])

    def test_outgoing_asks_the_outgoing_list_and_labels_its_rows(self):
        client, opener = self._client([self.outgoing_rows])
        rows = client.internet_document.outgoing()
        self.assertEqual([(row["Number"], row["TypeOfDocument"]) for row in rows],
                         [("3", "Outgoing")])
        self.assertEqual([body["calledMethod"] for body in opener.sent],
                         ["getOutgoingDocumentsByPhone"])

    def test_both_directions_merge_and_waiting_keeps_seven_and_eight(self):
        client, _ = self._client([self.incoming_rows, self.outgoing_rows])
        rows = client.internet_document.parcels()
        self.assertEqual([row["Number"] for row in rows], ["1", "2", "3"])
        client, _ = self._client([self.incoming_rows, self.outgoing_rows])
        rows = client.internet_document.parcels(waiting=True)
        self.assertEqual([row["Number"] for row in rows], ["1"])


class TestTimeline(unittest.TestCase):
    movement = {"number": "1", "movement": {
        "passed": [{"Event": "ArrivalSenderPostomat",
                    "EventDescription": "Прийняли у поштоматі 12345",
                    "ArrivalTime": "2026-12-03T13:53:52Z"}],
        "now": [{"Event": "ArrivalDestinationDepot",
                 "EventDescription": "Прибула в депо",
                 "ArrivalTime": "2026-12-04T06:48:22Z"}],
        "future": [{"Event": "InCityRecipientPlanFuture",
                    "EventDescription": "Прибуде до відділення",
                    "ArrivalTime": "2026-12-05T12:00:00Z"}],
    }}

    def _client(self):
        opener = fake_opener([envelope([self.movement])])
        return NovaPoshtaClient(api_key="x", opener=opener), opener

    def test_timeline_is_flat_oldest_first_without_the_false_utc_marker(self):
        client, opener = self._client()
        entries = client.internet_document.timeline("1")
        self.assertEqual(opener.sent[0]["methodProperties"],
                         {"Number": "1", "NewFormat": "1"})
        self.assertEqual([entry["state"] for entry in entries],
                         ["passed", "now", "future"])
        self.assertEqual(entries[0]["time"], "2026-12-03T13:53:52")
        self.assertEqual(entries[1]["description"], "Прибула в депо")

    def test_timeline_in_english(self):
        client, _ = self._client()
        entries = client.internet_document.timeline("1", english=True)
        self.assertEqual([entry["description"] for entry in entries], [
            "Accepted at parcel locker 12345",
            "Arrived at the depot",
            "Will arrive at the branch",
        ])


class TestSending(unittest.TestCase):
    """waybill() only reads; send() saves a missing contact, then the waybill."""

    def _lookups(self, recipient_contacts):
        return [
            envelope([{"Ref": "sender"}]),
            envelope([{"Ref": "sender-contact", "Phones": "380500000001"}]),
            envelope([{"Ref": "recipients"}]),
            envelope(recipient_contacts),
            envelope([{"Ref": "branch-17"}]),
            envelope([{"Ref": "branch-222"}]),
        ]

    def _waybill(self, opener):
        client = NovaPoshtaClient(api_key="x", opener=opener)
        body, new_contact = client.internet_document.waybill(
            "city-a", "17", "city-b", "222", "Шевченко Тарас", "+38 050 000 0002",
            "0.5", "200", "Books")
        return client, body, new_contact

    def test_an_existing_contact_is_reused_and_nothing_is_written(self):
        opener = fake_opener(self._lookups([{"Ref": "known", "Phones": "380500000002"}]))
        _, body, new_contact = self._waybill(opener)
        self.assertIsNone(new_contact)
        self.assertEqual((body["ContactRecipient"], body["SenderAddress"],
                          body["RecipientAddress"], body["RecipientsPhone"]),
                         ("known", "branch-17", "branch-222", "380500000002"))
        self.assertNotIn("save", [sent["calledMethod"] for sent in opener.sent])

    def test_send_saves_a_new_contact_first(self):
        opener = fake_opener(self._lookups([]) + [
            envelope([{"Ref": "new-contact"}]),
            envelope([{"Ref": "waybill", "IntDocNumber": "20450000000003"}]),
        ])
        client, body, new_contact = self._waybill(opener)
        self.assertEqual((new_contact["LastName"], new_contact["FirstName"]),
                         ("Шевченко", "Тарас"))
        created = client.internet_document.send(body, new_contact)
        self.assertEqual(created["IntDocNumber"], "20450000000003")
        self.assertEqual([(sent["modelName"], sent["calledMethod"]) for sent in opener.sent[-2:]],
                         [("ContactPerson", "save"), ("InternetDocument", "save")])
        self.assertEqual(opener.sent[-1]["methodProperties"]["ContactRecipient"], "new-contact")


class TestPackaging(unittest.TestCase):
    def test_the_seat_takes_the_packaging_size_in_centimetres(self):
        from novaposhta import PACKAGING
        opener = fake_opener([envelope([
            {"Ref": "other", "Description": "Something else"},
            {"Ref": "flat-box", "Description": PACKAGING["box_0_5_flat"],
             "Length": "240.0", "Width": "170.0", "Height": "49.0"},
        ])])
        client = NovaPoshtaClient(api_key="x", opener=opener)
        seat = client.internet_document._packed_seat("box_0_5_flat", "0.5")
        self.assertEqual(seat, {
            "weight": "0.5", "volumetricLength": "24", "volumetricWidth": "17",
            "volumetricHeight": "4.9", "volumetricVolume": "0.0020",
            "packRef": "flat-box"})


class TestStatusGroups(unittest.TestCase):
    def test_groups_and_english(self):
        self.assertEqual([status_group(code) for code in ("1", 6, "7", "9", "102")],
                         ["in_transit", "in_transit", "waiting", "received", None])
        self.assertEqual(status_text("8", "Прибув"), "Arrived at the parcel locker")
        self.assertEqual(status_text("999", "Невідомий"), "Невідомий")


class TestLoyaltyUser(unittest.TestCase):
    def test_the_account_phone_is_sent_and_required(self):
        opener = fake_opener([envelope([{"Barcode": "1", "DataType": "Sender"}])])
        client = NovaPoshtaClient(api_key="x", phone="380971234567", opener=opener)
        rows = client.loyalty_user.unclosed_documents()
        self.assertEqual(rows[0]["DataType"], "Sender")
        self.assertEqual(opener.sent[0]["methodProperties"]["Phone"], "380971234567")
        with self.assertRaises(ValueError):
            NovaPoshtaClient(api_key="x", phone="").loyalty_user.messages()


class TestTracking(unittest.TestCase):
    def test_phone_is_attached_to_every_document(self):
        opener = fake_opener([envelope([])])
        client = NovaPoshtaClient(api_key="x", phone="380971234567",
                                  opener=opener)
        client.tracking.status(["20450000000000", "20450000000001"])
        documents = opener.sent[0]["methodProperties"]["Documents"]
        self.assertEqual(len(documents), 2)
        self.assertTrue(all(d["Phone"] == "380971234567" for d in documents))

    def test_more_than_one_hundred_documents_is_rejected(self):
        client = NovaPoshtaClient(api_key="x", phone="")
        with self.assertRaises(ValueError):
            client.tracking.status([str(n) for n in range(101)])


class TestCredentials(unittest.TestCase):
    def test_env_file_parses_quotes_and_export(self):
        with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False,
                                         encoding="utf-8") as handle:
            handle.write('# comment\nexport NP_API_KEY="abc123"\nNP_PHONE=380971234567\n')
            path = handle.name
        try:
            variables = read_env_file(path)
            self.assertEqual(variables["NP_API_KEY"], "abc123")
            self.assertEqual(variables["NP_PHONE"], "380971234567")
        finally:
            os.unlink(path)

    def test_environment_beats_the_env_file(self):
        with mock.patch.dict(os.environ, {"NOVAPOSHTA_API_KEY": "from-env"}):
            client = NovaPoshtaClient()
            self.assertEqual(client.api_key, "from-env")

    def test_redact_masks_only_the_key(self):
        text = json.dumps({"apiKey": "secret", "modelName": "Address"})
        masked = redact(text)
        self.assertNotIn("secret", masked)
        self.assertIn("Address", masked)


class TestCache(unittest.TestCase):
    def test_the_key_never_enters_a_cache_path(self):
        cache = DirectoryCache(path="/tmp/np-test-cache")
        path = cache.file_for("warehouses", {"CityRef": KYIV_CITY_REF})
        self.assertNotIn(KYIV_CITY_REF, path)
        self.assertTrue(path.endswith(".json"))

    def test_store_then_load_round_trips_cyrillic(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = DirectoryCache(path=directory)
            cache.store("cities", [{"Description": "Харків"}])
            self.assertEqual(cache.load("cities"),
                             [{"Description": "Харків"}])

    def test_stale_entries_do_not_load(self):
        with tempfile.TemporaryDirectory() as directory:
            cache = DirectoryCache(path=directory, ttl=-1)
            cache.store("cities", [{"Description": "Харків"}])
            self.assertIsNone(cache.load("cities"))


class TestHelpers(unittest.TestCase):
    def test_is_ref_accepts_a_uuid_and_rejects_a_name(self):
        self.assertTrue(is_ref(KYIV_CITY_REF))
        self.assertFalse(is_ref("Київ"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
