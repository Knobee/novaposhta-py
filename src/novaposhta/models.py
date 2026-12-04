"""Model namespaces.

Everything in the API is keyed on Ref UUIDs, not names. The usual flow is
search_settlements -> city Ref -> warehouses -> warehouse Ref -> price -> save.
"""

import re
import time
from datetime import date, timedelta

DATE_FORMAT = "%d.%m.%Y"
DATETIME_FORMAT = "%d.%m.%Y %H:%M:%S"

# Verified against the live endpoint on 2026-08-19.
KYIV_CITY_REF = "8d5a980d-391c-11dd-90d9-001a92567626"
KHARKIV_CITY_REF = "db5c88e0-391c-11dd-90d9-001a92567626"
LVIV_CITY_REF = "db5c88f5-391c-11dd-90d9-001a92567626"
ODESA_CITY_REF = "db5c88d0-391c-11dd-90d9-001a92567626"
KYIV_SETTLEMENT_REF = "e718a680-4b33-11e4-ab6d-005056801329"

# TrackingStatusCode groups. Common.getDocumentStatuses uses a different
# numbering, so do not decode these codes with it. 2, 3, 102, 103 and 105
# (deleted, not found, refused, storage stopped) belong to no group.
IN_TRANSIT_STATUS_CODES = ("1", "4", "5", "6", "12", "41", "101", "104",
                           "111", "112")
WAITING_STATUS_CODES = ("7", "8")
RECEIVED_STATUS_CODES = ("9", "10", "11", "106")

# getDocumentList StateId of a waybill created but not handed over yet.
CREATED_STATE_ID = "1"

# Packaging Nova Poshta can put a parcel in at a branch, by short name: their
# name in Common.getPackList, spelled exactly as they do (the C of C/13 is
# Cyrillic). The same names as the Home Assistant integration's send form.
PACKAGING = {
    "envelope_small": "Конверт з ПБ плівкою С/13 (150х215) мм",
    "envelope_medium": "Конверт з ПБ плівкою D/14 (180х265) мм",
    "box_0_5_flat": "Коробка (0,5 кг) пласка з наповнювачем",
    "box_0_5": "Коробка (0,5кг) стандартна з наповнювачем",
    "box_1": "Коробка (1 кг) стандартна з наповнювачем",
    "box_2": "Коробка (2 кг) з наповнювачем",
    "box_5": "Коробка (5 кг) з наповнювачем",
    "box_10": "Коробка (10 кг) з наповнювачем",
    "locker_box_small": "Коробка для поштомату (мала)",
    "locker_box_medium": "Коробка для поштомату (середня)",
    "locker_box_large": "Коробка для поштомату (велика)",
}

MAX_TRACKED_DOCUMENTS = 100
REF_PATTERN = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}"
                         r"-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def is_ref(text):
    """True when the text looks like a Nova Poshta Ref UUID."""
    return bool(REF_PATTERN.match(str(text)))


def status_group(code):
    """Return "in_transit", "waiting", "received" or None for a status code."""
    code = str(code)
    for group, codes in (("in_transit", IN_TRANSIT_STATUS_CODES),
                         ("waiting", WAITING_STATUS_CODES),
                         ("received", RECEIVED_STATUS_CODES)):
        if code in codes:
            return group
    return None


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

    def matcher(self, refresh=False):
        """A name index over the joined settlement view.

        Built once and memoized. Use it when a written name has to reach a
        settlement, and the writer does not spell it the way Nova Poshta
        does.
        """
        if not refresh and "matcher" in self.client._derived:
            return self.client._derived["matcher"]
        from .matching import SettlementMatcher
        matcher = SettlementMatcher(
            self.joined_settlements(refresh=refresh))
        self.client._derived["matcher"] = matcher
        return matcher

    def match_settlements(self, name, oblast=None, refresh=False, **kwargs):
        """Find the settlements a written name could mean, best first.

        Handles a Russian-derived Latin spelling, a truncated stem, an
        English plural from a translated feed, and any romanization scheme.
        Returns an empty list rather than guess.

            client.address.match_settlements("Pechenegs")
            # -> [ ... Печеніги ... ]

        Pass `oblast` whenever the caller knows it. Names collide hard:
        Олександрівка appears 40 times in the directory.
        """
        found, _tier = self.matcher(refresh=refresh).match(
            name, oblast=oblast, **kwargs)
        return found

    def match_settlement(self, name, oblast=None, refresh=False, **kwargs):
        """The single best settlement for a written name, or None."""
        return self.matcher(refresh=refresh).match_one(
            name, oblast=oblast, **kwargs)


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

    def joined_settlements(self, refresh=False, on_page=None):
        """Settlements with region and oblast resolved into one record.

        A consumer otherwise has to join three directories by hand, parse the
        coordinate strings, and still cannot tell a район from a міська рада,
        because RegionsDescription mixes both.

        Each record is a plain dict, so it serializes without help:

            {"ref", "name", "name_ru", "name_latin", "type",
             "oblast", "oblast_ref", "raion", "raion_ref", "raion_type",
             "latitude", "longitude", "koatuu", "postal_index",
             "has_warehouse", "address_delivery"}

        Coordinates are floats, or None when the row carries none.

        This view is built in memory and never stored. A stored derivative
        would need its own staleness rule against two inputs, and it rebuilds
        from cache in under a second. The result memoizes on the client, so a
        long-lived process pays once.
        """
        if not refresh and "joined_settlements" in self.client._derived:
            return self.client._derived["joined_settlements"]

        regions = self.client.address_general.region_map(refresh=refresh)
        records = []
        for row in self.settlements(refresh=refresh, on_page=on_page):
            region = regions.get(row.get("Region")) or {}
            records.append({
                "ref": row.get("Ref"),
                "name": row.get("Description"),
                "name_ru": row.get("DescriptionRu"),
                "name_latin": row.get("DescriptionTranslit"),
                "type": row.get("SettlementTypeDescription"),
                "oblast": row.get("AreaDescription"),
                "oblast_ref": row.get("Area"),
                "raion": row.get("RegionsDescription") or None,
                "raion_ref": row.get("Region") or None,
                # RegionType is the field that separates a район from a
                # міська рада. It exists only in the region directory.
                "raion_type": region.get("RegionType"),
                "latitude": _to_float(row.get("Latitude")),
                "longitude": _to_float(row.get("Longitude")),
                "koatuu": row.get("IndexCOATSU1") or None,
                "postal_index": row.get("Index1") or None,
                "has_warehouse": row.get("Warehouse") == "1",
                "address_delivery": bool(row.get("AddressDeliveryAllowed")),
            })
        self.client._derived["joined_settlements"] = records
        return records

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

    def warehouse_load(self, warehouse_ref):
        """How busy a branch is. Found in the Nova Poshta app.

        Empty for the one branch tried; maybe only some branches report it.
        """
        return self.rows("getWarehouseLoad", {"Warehouse": warehouse_ref})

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

    def _phone_documents(self, method, numbers, phone):
        if isinstance(numbers, str):
            numbers = [numbers]
        return self.rows(method, {"Documents": list(numbers),
                                  "Phone": phone or self.client.phone})

    def vehicle_movement(self, numbers, phone=None):
        """Route points of the delivery vehicle. The app calls it "delivery route".

        Found in the Nova Poshta app, not in the official docs. It answers
        "No documents found" for branch and parcel locker parcels, so it is
        probably only for courier delivery to an address. Untried on those.
        """
        return self._phone_documents("getVehicleMovement", numbers, phone)

    def cargo_location(self, numbers, phone=None):
        """Where the parcel is. The app calls it "delivery location".

        Found in the Nova Poshta app. Empty for branch and parcel locker
        parcels, probably courier delivery only, like vehicle_movement.
        """
        return self._phone_documents("getCargoLocation", numbers, phone)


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
        A row with StateId CREATED_STATE_ID ("1") is a waybill created but not
        handed over yet. Those do not appear in outgoing() until Nova Poshta
        has the parcel.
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

        These are the only way to enumerate parcels addressed to you.
        getDocumentList returns what the key created. These methods are scoped
        to the phone on the account instead, so they also find parcels that
        other senders addressed to you, and parcels you sent from a branch
        without the API. You pass no phone. Nova Poshta reads it from the
        account behind the key.

        Incoming parcels come from getIncomingDocumentsByPhone and sent ones
        from getOutgoingDocumentsByPhone: neither list holds the other
        direction. The rows arrive as data[0].result, a third response shape.
        Every row gets TypeOfDocument, Incoming or Outgoing; Nova Poshta only
        sets it on the incoming ones.
        """
        today = date.today()
        properties = {
            "DateFrom": (today - timedelta(days=days)).strftime(DATE_FORMAT) + " 00:00:00",
            "DateTo": (today + timedelta(days=1)).strftime(DATE_FORMAT) + " 00:00:00",
            "Limit": limit,
            "Page": 1,
        }
        rows = []
        if direction not in ("out", "Outgoing"):
            rows += self.rows("getIncomingDocumentsByPhone", properties)
        if direction not in ("in", "Incoming"):
            for row in self.rows("getOutgoingDocumentsByPhone", properties):
                row.setdefault("TypeOfDocument", "Outgoing")
                rows.append(row)
        if waiting:
            rows = [row for row in rows
                    if str(row.get("TrackingStatusCode")) in WAITING_STATUS_CODES]
        return rows

    def archive(self, days=180, page=1, limit=100):
        """Archived parcels of the account phone. Found in the Nova Poshta app.

        Takes DateFrom and DateTo with a time, like the phone-scoped lists.
        """
        today = date.today()
        return self.rows("getArchiveDocumentsByPhone", {
            "Phone": self.client.phone,
            "DateFrom": (today - timedelta(days=days)).strftime(DATETIME_FORMAT),
            "DateTo": today.strftime(DATETIME_FORMAT),
            "Page": page,
            "Limit": limit,
        })

    def movement(self, number):
        """The trip of one parcel, as the Nova Post app shows it.

        Returns {"passed": [...], "now": [...], "future": [...]}: the stops
        behind it, where it is, and the planned ones. Each stop has Event (a
        code like ArrivalSenderCityDepot), EventDescription (Ukrainian text)
        and ArrivalTime, DepartureTime or Date. The times end in "Z" but are
        Kyiv local time. The depot fields exist and are always empty, so the
        API does not say which depot or sorting centre a stop is.
        """
        found = self.rows("getDocumentsEWMovement",
                          {"Number": number, "NewFormat": "1"})
        stops = (found[0].get("movement") or {}) if found else {}
        return {state: list(stops.get(state) or [])
                for state in ("passed", "now", "future")}

    def timeline(self, number, english=False):
        """The trip of one parcel as a flat list, oldest stop first.

        Each entry: state (passed, now or future), event, description and
        time (Kyiv local, without the misleading "Z"). english=True gives the
        description in English where a translation exists.
        """
        from .texts import event_text
        entries = []
        for state, stops in self.movement(number).items():
            for stop in stops:
                description = stop.get("EventDescription")
                time_text = (stop.get("ArrivalTime") or stop.get("DepartureTime")
                             or stop.get("Date") or "")
                entries.append({
                    "state": state,
                    "event": stop.get("Event"),
                    "description": event_text(stop.get("Event"), description)
                    if english else description,
                    "time": time_text.rstrip("Z") or None,
                })
        return entries

    def waybill(self, city_sender, branch_sender, city_recipient, branch_recipient,
                recipient_name, recipient_phone, weight, cost, description,
                payer="Sender", cargo_type="Parcel", seats=1, packaging=None):
        """Build the InternetDocument.save body for a branch to branch parcel.

        Branches and parcel lockers are given by number in a city Ref. Looks
        up your sender profile and contact, and a saved recipient contact with
        that phone. Read-only: returns (body, new_contact), where new_contact
        holds what send() must save first when no such contact exists yet.
        packaging, a key of PACKAGING, has Nova Poshta pack the parcel at the
        branch. Tested on a private person's account; see the README.
        """
        sender = self.client.rows("Counterparty", "getCounterparties",
                                  {"CounterpartyProperty": "Sender", "Page": "1"})[0]["Ref"]
        sender_contact = self.client.rows("Counterparty", "getCounterpartyContactPersons",
                                          {"Ref": sender, "Page": "1"})[0]
        recipient = self.client.rows("Counterparty", "getCounterparties",
                                     {"CounterpartyProperty": "Recipient", "Page": "1"})[0]["Ref"]
        phone_digits = "".join(character for character in str(recipient_phone)
                               if character.isdigit())
        contacts = self.client.rows("Counterparty", "getCounterpartyContactPersons",
                                    {"Ref": recipient, "Page": "1"})
        existing = [contact for contact in contacts
                    if phone_digits and phone_digits in str(contact.get("Phones") or "")]
        new_contact = None
        if not existing:
            last_name, _, first_name = str(recipient_name).strip().partition(" ")
            new_contact = {"CounterpartyRef": recipient, "LastName": last_name,
                           "FirstName": first_name or last_name, "Phone": phone_digits}
        body = {
            "PayerType": payer, "PaymentMethod": "Cash",
            "DateTime": date.today().strftime(DATE_FORMAT),
            "CargoType": cargo_type, "Weight": weight, "SeatsAmount": seats,
            "ServiceType": "WarehouseWarehouse", "Description": description,
            "Cost": cost,
            "CitySender": city_sender, "Sender": sender,
            "SenderAddress": self._branch_ref(city_sender, branch_sender),
            "ContactSender": sender_contact["Ref"],
            "SendersPhone": sender_contact.get("Phones") or self.client.phone,
            "CityRecipient": city_recipient, "Recipient": recipient,
            "RecipientAddress": self._branch_ref(city_recipient, branch_recipient),
            "ContactRecipient": existing[0]["Ref"] if existing else None,
            "RecipientsPhone": phone_digits,
        }
        if packaging:
            body["OptionsSeat"] = [self._packed_seat(packaging, weight)]
        return body, new_contact

    def _packed_seat(self, packaging, weight):
        """One seat in Nova Poshta's packaging, sized as the packaging itself.

        Packing needs the seat's size, and Nova Poshta uses the packaging's
        own size anyway, so nobody has to measure.
        """
        name = PACKAGING[packaging]
        found = [row for row in self.client.rows("Common", "getPackList", {})
                 if row.get("Description") == name]
        if not found:
            raise ValueError("Nova Poshta no longer offers %s" % name)
        # getPackList gives millimetres, a seat wants centimetres; envelopes are flat
        length, width, height = (max(float(found[0].get(key) or 0) / 10, 1)
                                 for key in ("Length", "Width", "Height"))
        return {
            "weight": str(weight),
            "volumetricLength": "%g" % length,
            "volumetricWidth": "%g" % width,
            "volumetricHeight": "%g" % height,
            "volumetricVolume": "%.4f" % (length * width * height / 1_000_000),
            "packRef": found[0]["Ref"],
        }

    def _branch_ref(self, city_ref, number):
        # The address Refs in the parcel lists are another kind; save refuses them
        found = self.client.rows("Address", "getWarehouses",
                                 {"CityRef": city_ref, "WarehouseId": number})
        if not found:
            raise ValueError("no branch or parcel locker %s in that city" % number)
        return found[0]["Ref"]

    def send(self, body, new_contact=None):
        """Create the waybill from waybill()'s result. It costs money once handed over.

        Saves the recipient contact first when waybill() found none.
        Returns the save row: Ref, IntDocNumber, CostOnSite, EstimatedDeliveryDate.
        """
        body = dict(body)
        if new_contact:
            body["ContactRecipient"] = self.client.rows(
                "ContactPerson", "save", new_contact)[0]["Ref"]
        return self.rows("save", body)[0]

    def cancel(self, number, days=30):
        """Delete a waybill this account created and has not handed over yet."""
        today = date.today()
        rows = self.rows("getDocumentList", {
            "DateTimeFrom": (today - timedelta(days=days)).strftime(DATE_FORMAT),
            "DateTimeTo": today.strftime(DATE_FORMAT), "Page": 1, "Limit": 500})
        found = [row for row in rows if row.get("IntDocNumber") == str(number)]
        if not found:
            raise ValueError("waybill %s is not among this account's last %d days"
                             % (number, days))
        return self.rows("delete", {"DocumentRefs": found[0]["Ref"]})

    def incoming(self, **kwargs):
        """Parcels addressed to the account phone."""
        kwargs.setdefault("direction", "in")
        return self.parcels(**kwargs)

    def outgoing(self, **kwargs):
        """Parcels sent from the account phone."""
        kwargs.setdefault("direction", "out")
        return self.parcels(**kwargs)


class LoyaltyUser(_Namespace):
    """The account owner's own lists. Found in the Nova Poshta app.

    Both methods want the account phone; the client uses its own.
    """

    model = "LoyaltyUser"

    def _phone(self):
        if not self.client.phone:
            raise ValueError("set NOVAPOSHTA_PHONE: LoyaltyUser methods need it")
        return self.client.phone

    def unclosed_documents(self, page=1, limit=1000):
        """Every parcel not closed yet, sent or received, in one short list.

        Each row is {"Barcode": number, "DataType": "Sender" or "Recipient"}.
        """
        return self.rows("getUnclosedDocumentsByPhone",
                         {"Phone": self._phone(), "Page": page, "Limit": limit})

    def messages(self, page=1, limit=20, language="UA"):
        """The push notifications the app shows: delivery notices, surveys."""
        return self.rows("getMessagesByPhone",
                         {"Phone": self._phone(), "Page": page, "Limit": limit,
                          "Language": language})


class AddressGeneral(_Namespace):
    """The settlement-namespace geography: areas and regions (raions).

    This namespace is NOT interchangeable with Address. Address.getAreas and
    AddressGeneral.getSettlementAreas describe the same 25 oblasts with two
    completely disjoint sets of Refs. getSettlementCountryRegion accepts only
    the settlement-namespace Ref, and a city-namespace Ref returns
    success: true with zero rows and no error. That silent empty answer is why
    the region directory looks absent until you use the right Ref.
    """

    model = "AddressGeneral"

    def settlement_areas(self, refresh=False):
        """The 25 oblasts in the settlement namespace.

        These Refs match settlements.Area exactly. Address.getAreas Refs do
        not. АРК is present here.
        """
        return self.client.cached_directory(
            "settlement-areas", self.model, "getSettlementAreas",
            refresh=refresh, paged=False
        )

    def settlement_area_refs(self, refresh=False):
        """The set of valid Area Refs for get_regions."""
        return {row.get("Ref") for row in self.settlement_areas(refresh=refresh)}

    def regions(self, area_ref=None, refresh=False, on_area=None):
        """Regions (raions) for one area, or for all 25 when area_ref is None.

        Each row carries RegionType, which separates a район from a
        міська рада. settlements.RegionsDescription mixes the two, so Kharkiv
        oblast shows both Лозівський and Лозівська in that one field.

        AreasCenter holds the settlement Ref of the region centre, so a region
        can inherit that settlement's coordinates.
        """
        if area_ref is not None:
            self._require_settlement_area_ref(area_ref)
            rows = self.rows("getSettlementCountryRegion",
                             {"AreaRef": area_ref}, quiet=True)
            for row in rows:
                row.setdefault("AreaRef", area_ref)
            return rows

        # The region directory IS raw API output, so it caches like the
        # other directories. Only derived views skip the cache.
        cached = None if refresh else self.client.cache.load("regions")
        if cached is not None:
            return cached

        collected = []
        for area in self.settlement_areas(refresh=refresh):
            rows = self.rows("getSettlementCountryRegion",
                             {"AreaRef": area["Ref"]}, quiet=True)
            for row in rows:
                row["AreaRef"] = area["Ref"]
                row["AreaDescription"] = area.get("Description")
            collected.extend(rows)
            if on_area:
                on_area(area.get("Description"), len(rows), len(collected))
            time.sleep(self.client.page_delay)
        self.client.cache.store("regions", collected)
        return collected

    def region_map(self, refresh=False):
        """Return a dict of region Ref to region row.

        Join it against settlements.Region. Every one of the 556 Refs that
        settlements use appears here.
        """
        return {row["Ref"]: row
                for row in self.regions(refresh=refresh) if row.get("Ref")}

    def find_regions(self, name, oblast=None, region_type=None):
        """Find regions by name. A raion name repeats across oblasts."""
        needle = str(name).casefold()
        matches = []
        for row in self.regions():
            if needle not in str(row.get("Description", "")).casefold():
                continue
            if oblast and row.get("AreaDescription") != oblast:
                continue
            if region_type and row.get("RegionType") != region_type:
                continue
            matches.append(row)
        return matches

    def _require_settlement_area_ref(self, area_ref):
        """Reject a city-namespace Ref instead of returning an empty list."""
        if area_ref in self.settlement_area_refs():
            return
        raise ValueError(
            "%r is not a settlement-namespace Area Ref. "
            "getSettlementCountryRegion accepts only Refs from "
            "AddressGeneral.getSettlementAreas. A Ref from Address.getAreas "
            "returns success with zero rows and no error." % (area_ref,)
        )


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


def _to_float(value):
    """Parse a coordinate string. Return None when absent or zero."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number != 0.0 else None


def _first_value(row, fields):
    for field in fields:
        if row.get(field):
            return str(row[field])
    return ""
