"""Model namespaces.

Everything in the API is keyed on Ref UUIDs, not names. The usual flow is
search_settlements -> city Ref -> warehouses -> warehouse Ref -> price -> save.
"""

import re
from datetime import date, timedelta

DATE_FORMAT = "%d.%m.%Y"
DATETIME_FORMAT = "%d.%m.%Y %H:%M:%S"

# Verified against the live endpoint on 2026-08-19.
KYIV_CITY_REF = "8d5a980d-391c-11dd-90d9-001a92567626"
KHARKIV_CITY_REF = "db5c88e0-391c-11dd-90d9-001a92567626"
LVIV_CITY_REF = "db5c88f5-391c-11dd-90d9-001a92567626"
ODESA_CITY_REF = "db5c88d0-391c-11dd-90d9-001a92567626"
KYIV_SETTLEMENT_REF = "e718a680-4b33-11e4-ab6d-005056801329"

# TrackingStatusCode values that mean the parcel waits at the warehouse.
WAITING_STATUS_CODES = ("7", "8")

MAX_TRACKED_DOCUMENTS = 100
REF_PATTERN = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}"
                         r"-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def is_ref(text):
    """True when the text looks like a Nova Poshta Ref UUID."""
    return bool(REF_PATTERN.match(str(text)))


def describe(row):
    """Pick the best human label from a directory row.

    Most descriptions come back in Ukrainian Cyrillic. Some rows also carry
    DescriptionRu, and a few carry DescriptionTranslit.
    """
    for field in ("Description", "DescriptionRu", "DescriptionTranslit"):
        if row.get(field):
            return str(row[field])
    return ""


class _Namespace:
    """Base class. Holds the client and the model name."""

    model = ""

    def __init__(self, client):
        self.client = client

    def call(self, method, properties=None, **kwargs):
        return self.client.call(self.model, method, properties, **kwargs)

    def rows(self, method, properties=None, **kwargs):
        return self.client.rows(self.model, method, properties, **kwargs)


class Common(_Namespace):
    """Reference dictionaries. All read-only."""

    model = "Common"

    def cargo_types(self):
        return self.rows("getCargoTypes")

    def cargo_descriptions(self):
        return self.rows("getCargoDescriptionList")

    def backward_delivery_cargo_types(self):
        return self.rows("getBackwardDeliveryCargoTypes")

    def document_statuses(self):
        return self.rows("getDocumentStatuses")

    def ownership_forms(self):
        return self.rows("getOwnershipFormsList")

    def pallets(self):
        return self.rows("getPalletsList")

    def packs(self):
        return self.rows("getPackList")

    def payment_forms(self):
        return self.rows("getPaymentForms")

    def service_types(self):
        return self.rows("getServiceTypes")

    def tires_wheels(self):
        return self.rows("getTiresWheelsList")

    def trays(self):
        return self.rows("getTraysList")

    def counterparty_types(self):
        return self.rows("getTypesOfCounterparties")

    def payer_types(self):
        return self.rows("getTypesOfPayers")

    def redelivery_payer_types(self):
        return self.rows("getTypesOfPayersForRedelivery")

    def time_intervals(self, recipient_city_ref, delivery_date=None):
        """Delivery time slots. This method needs RecipientCityRef."""
        properties = {"RecipientCityRef": recipient_city_ref}
        if delivery_date:
            properties["DateTime"] = delivery_date
        return self.rows("getTimeIntervals", properties)

    def message_codes(self, refresh=False):
        """Return the full message-code dictionary, cached on disk.

        This dictionary translates every errorCode and warningCode into
        readable text. Fetch it once, then decode locally.
        """
        return self.client.cached_directory(
            "messagecodes", self.model, "getMessageCodeText", refresh=refresh
        )

    def message_code_map(self, refresh=False):
        """Return a dict of message code to text."""
        mapping = {}
        for row in self.message_codes(refresh=refresh):
            if not isinstance(row, dict):
                continue
            code = _first_value(row, ("MessageCode", "messageCode", "Code"))
            if not code:
                continue
            mapping[str(code)] = _first_value(
                row, ("MessageText", "MessageDescriptionUA",
                      "MessageDescriptionRU", "messageText", "Description")
            ) or ""
        return mapping

    def decode(self, codes):
        """Turn message codes into readable "code: text" strings."""
        if not codes:
            return []
        try:
            mapping = self.message_code_map()
        except Exception:
            mapping = {}
        decoded = []
        for code in codes:
            text = mapping.get(str(code))
            decoded.append("%s: %s" % (code, text) if text else str(code))
        return decoded


class Address(_Namespace):
    """Geography. Areas, cities, settlements, streets, and warehouses."""

    model = "Address"

    def areas(self):
        return self.rows("getAreas")

    def cities(self, refresh=False, on_page=None):
        """The full city directory, cached on disk. About 11,000 rows."""
        return self.client.cached_directory(
            "cities", self.model, "getCities", refresh=refresh, on_page=on_page
        )

    def settlements(self, refresh=False, on_page=None):
        """The full settlement directory, cached on disk. About 27,000 rows."""
        return self.client.cached_directory(
            "settlements", self.model, "getSettlements",
            refresh=refresh, on_page=on_page
        )

    def find_cities(self, substring, limit=None):
        """Filter the cached city directory locally, with no request."""
        needle = str(substring).casefold()
        matches = [
            row for row in self.cities()
            if needle in describe(row).casefold()
            or needle in str(row.get("DescriptionRu", "")).casefold()
        ]
        return matches[:limit] if limit else matches

    def city_ref(self, text):
        """Resolve a city name to a Ref. Pass a Ref through unchanged.

        Return (ref, description, alternatives). Alternatives is empty when
        the name matched exactly.
        """
        if is_ref(text):
            return str(text), str(text), []
        needle = str(text).casefold()
        rows = self.cities()
        exact = [row for row in rows
                 if describe(row).casefold() == needle
                 or str(row.get("DescriptionRu", "")).casefold() == needle]
        if exact:
            return exact[0].get("Ref"), describe(exact[0]), []
        partial = [row for row in rows if needle in describe(row).casefold()]
        if not partial:
            return None, None, []
        return partial[0].get("Ref"), describe(partial[0]), partial[1:]

    def search_settlements(self, city_name, limit=50):
        """Server-side settlement search.

        This method nests its rows as data[0].Addresses, not a flat data list.
        The client handles that shape, so this returns plain rows.
        """
        return self.rows("searchSettlements",
                         {"CityName": city_name, "Limit": limit})

    def search_settlement_streets(self, settlement_ref, street_name, limit=50):
        """Street search inside a settlement.

        Note that a settlement Ref lives in a different namespace from a city
        Ref. Use a settlement Ref here, not a city Ref.
        """
        return self.rows("searchSettlementStreets",
                         {"SettlementRef": settlement_ref,
                          "StreetName": street_name, "Limit": limit})

    def streets(self, city_ref, find_by_string, limit=50):
        return self.rows("getStreet", {"CityRef": city_ref,
                                       "FindByString": find_by_string,
                                       "Limit": limit})

    def warehouses(self, city_ref, refresh=False, on_page=None):
        """Every warehouse in one city, cached per city."""
        return self.client.cached_directory(
            "warehouses", self.model, "getWarehouses",
            properties={"CityRef": city_ref}, refresh=refresh, on_page=on_page
        )

    def warehouse_types(self):
        return self.rows("getWarehouseTypes")

    def nearest_warehouse(self, search_strings):
        """Find the nearest warehouse.

        This method wants SearchStringArray, not CityRef. Several client
        libraries document it wrongly.
        """
        if isinstance(search_strings, str):
            search_strings = [search_strings]
        return self.rows("findNearestWarehouse",
                         {"SearchStringArray": list(search_strings)})


class TrackingDocument(_Namespace):
    """Public tracking. It works without an account."""

    model = "TrackingDocument"

    def status(self, numbers, phone=None):
        """Track up to 100 waybills in one request.

        A phone from the waybill unlocks the full detail on parcels that do
        not belong to the account behind the key. The client falls back to the
        account phone when the caller gives none.
        """
        if isinstance(numbers, str):
            numbers = [numbers]
        numbers = list(numbers)
        if len(numbers) > MAX_TRACKED_DOCUMENTS:
            raise ValueError(
                "getStatusDocuments takes %d documents maximum"
                % MAX_TRACKED_DOCUMENTS
            )
        if phone is None:
            phone = self.client.phone
        documents = []
        for number in numbers:
            document = {"DocumentNumber": number}
            if phone:
                document["Phone"] = phone
            documents.append(document)
        return self.rows("getStatusDocuments", {"Documents": documents})


class InternetDocument(_Namespace):
    """Waybills. Prices, delivery dates, and the parcel lists."""

    model = "InternetDocument"

    def price(self, city_sender, city_recipient, weight, cost,
              service_type="WarehouseWarehouse", cargo_type="Parcel",
              seats_amount=1, **extra):
        """Quote a shipment price.

        Watch the warnings. The API coerces bad input instead of rejecting it,
        so a quote can describe a shipment class you did not ask for.
        """
        properties = {
            "CitySender": city_sender,
            "CityRecipient": city_recipient,
            "Weight": weight,
            "Cost": cost,
            "ServiceType": service_type,
            "CargoType": cargo_type,
            "SeatsAmount": seats_amount,
        }
        properties.update(extra)
        return self.rows("getDocumentPrice", properties)

    def delivery_date(self, city_sender, city_recipient,
                      service_type="WarehouseWarehouse", send_date=None):
        properties = {
            "CitySender": city_sender,
            "CityRecipient": city_recipient,
            "ServiceType": service_type,
            "DateTime": send_date or date.today().strftime(DATE_FORMAT),
        }
        return self.rows("getDocumentDeliveryDate", properties)

    def document_list(self, date_from=None, date_to=None, days=30,
                      full_list=False, page=1, limit=100):
        """Waybills the key created.

        This method is scoped to the key, so it lists what the account sent,
        not what is addressed to it. The window cannot exceed three months.
        """
        today = date.today()
        properties = {
            "DateTimeFrom": date_from or (today - timedelta(days=days)).strftime(DATE_FORMAT),
            "DateTimeTo": date_to or today.strftime(DATE_FORMAT),
            "Page": page,
            "Limit": limit,
        }
        if full_list:
            properties["GetFullList"] = "1"
        return self.rows("getDocumentList", properties)

    def document(self, ref):
        return self.rows("getDocument", {"Ref": ref})

    def parcels(self, days=180, limit=100, direction=None, waiting=False):
        """Parcels tied to the account phone, in both directions.

        This is the only way to enumerate parcels addressed to you.
        getDocumentList returns what the key created. This method is scoped to
        the phone on the account instead, so it also finds parcels that other
        senders addressed to you. You pass no phone. Nova Poshta reads it from
        the account behind the key.

        The rows arrive as data[0].result, a third response shape. Each row
        carries TypeOfDocument, either Incoming or Outgoing.
        """
        today = date.today()
        properties = {
            "DateFrom": (today - timedelta(days=days)).strftime(DATE_FORMAT) + " 00:00:00",
            "DateTo": (today + timedelta(days=1)).strftime(DATE_FORMAT) + " 00:00:00",
            "Limit": limit,
            "Page": 1,
        }
        rows = self.rows("getIncomingDocumentsByPhone", properties)
        if direction in ("in", "Incoming"):
            rows = [row for row in rows if row.get("TypeOfDocument") == "Incoming"]
        elif direction in ("out", "Outgoing"):
            rows = [row for row in rows if row.get("TypeOfDocument") == "Outgoing"]
        if waiting:
            rows = [row for row in rows
                    if str(row.get("TrackingStatusCode")) in WAITING_STATUS_CODES]
        return rows

    def incoming(self, **kwargs):
        """Parcels addressed to the account phone."""
        kwargs.setdefault("direction", "in")
        return self.parcels(**kwargs)

    def outgoing(self, **kwargs):
        """Parcels sent from the account phone."""
        kwargs.setdefault("direction", "out")
        return self.parcels(**kwargs)


class Counterparty(_Namespace):
    """Senders and recipients on the account. All account-scoped."""

    model = "Counterparty"

    def list(self, counterparty_property="Sender", page=1):
        return self.rows("getCounterparties",
                         {"CounterpartyProperty": counterparty_property,
                          "Page": page})

    def addresses(self, ref, counterparty_property="Sender"):
        return self.rows("getCounterpartyAddresses",
                         {"Ref": ref,
                          "CounterpartyProperty": counterparty_property})

    def contact_persons(self, ref, page=1):
        return self.rows("getCounterpartyContactPersons",
                         {"Ref": ref, "Page": page})

    def options(self, ref):
        return self.rows("getCounterpartyOptions", {"Ref": ref})

    def by_edrpou(self, edrpou, city_ref):
        """Look up a company by its EDRPOU code. Not account-scoped."""
        return self.rows("getCounterpartyByEDRPOU",
                         {"EDRPOU": edrpou, "CityRef": city_ref})


class AdditionalService(_Namespace):
    """Returns, waybill changes, and redirects."""

    model = "AdditionalService"

    def return_reasons(self):
        return self.rows("getReturnReasons")

    def return_reason_subtypes(self, reason_ref):
        return self.rows("getReturnReasonSubtypes", {"ReasonRef": reason_ref})

    def return_orders(self, page=1, limit=50):
        return self.rows("getReturnOrdersList", {"Page": page, "Limit": limit})

    def change_orders(self, page=1, limit=50):
        return self.rows("getChangeEWOrdersList", {"Page": page, "Limit": limit})

    def redirection_orders(self, page=1, limit=50):
        return self.rows("getRedirectionOrdersList",
                         {"Page": page, "Limit": limit})

    def can_return(self, number):
        return self.rows("checkPossibilityCreateReturn", {"Number": number})

    def can_change(self, number):
        return self.rows("checkPossibilityChangeEW", {"IntDocNumber": number})

    def can_redirect(self, number):
        return self.rows("checkPossibilityForRedirecting", {"Number": number})


def _first_value(row, fields):
    for field in fields:
        if row.get(field):
            return str(row[field])
    return ""
