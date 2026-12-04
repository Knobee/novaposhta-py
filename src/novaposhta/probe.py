"""Walk every read-only method and report what the key can reach.

Account-scoped methods fail with "User is undefined" on an empty key and pass
with a real one. That difference is the point of the probe.
"""

from datetime import date, timedelta

from .errors import ApiError, NetworkError
from .models import (
    DATE_FORMAT,
    KYIV_CITY_REF,
    KYIV_SETTLEMENT_REF,
    LVIV_CITY_REF,
)

COMMON_DICTIONARIES = (
    "getCargoTypes", "getCargoDescriptionList", "getBackwardDeliveryCargoTypes",
    "getDocumentStatuses", "getOwnershipFormsList", "getPalletsList",
    "getPackList", "getPaymentForms", "getServiceTypes", "getTiresWheelsList",
    "getTraysList", "getTypesOfCounterparties", "getTypesOfPayers",
    "getTypesOfPayersForRedelivery",
)


def _try_first_ref(client, model, method, properties):
    """Return the Ref of the first row, or None when the call fails."""
    try:
        rows = client.rows(model, method, properties, quiet=True)
    except (ApiError, NetworkError):
        return None
    return rows[0].get("Ref") if rows else None


def build_plan(client):
    """Build the probe list.

    Some methods need a Ref that only the account owns. Look those up first,
    and mark the dependent probes SKIP when none exists.
    """
    today = date.today()
    date_from = (today - timedelta(days=30)).strftime(DATE_FORMAT)
    date_to = today.strftime(DATE_FORMAT)

    area_ref = _try_first_ref(client, "Address", "getAreas", {})
    # getSettlementCountryRegion needs a SETTLEMENT-namespace Area Ref. A Ref
    # from Address.getAreas returns success with zero rows and no error, so the
    # probe used to pass while proving nothing.
    settlement_area_ref = _try_first_ref(
        client, "AddressGeneral", "getSettlementAreas", {})
    counterparty_ref = _try_first_ref(
        client, "Counterparty", "getCounterparties",
        {"CounterpartyProperty": "Sender", "Page": "1"})
    document_ref = _try_first_ref(
        client, "InternetDocument", "getDocumentList",
        {"DateTimeFrom": date_from, "DateTimeTo": date_to,
         "Page": "1", "Limit": "5"})
    scan_sheet_ref = _try_first_ref(client, "ScanSheet", "getScanSheetList", {})

    plan = []

    def add(model, method, properties=None, skip=None):
        plan.append({"model": model, "method": method,
                     "properties": properties or {}, "skip": skip})

    for method in COMMON_DICTIONARIES:
        add("Common", method)
    add("Common", "getTimeIntervals", {"RecipientCityRef": KYIV_CITY_REF})
    add("Common", "getMessageCodeText", {"Page": "1", "Limit": "5"})

    add("Address", "getAreas")
    add("Address", "getCities", {"Page": "1", "Limit": "5"})
    add("Address", "getSettlements", {"Page": "1", "Limit": "5"})
    add("Address", "searchSettlements", {"CityName": "Київ", "Limit": "5"})
    add("Address", "searchSettlementStreets",
        {"StreetName": "Хрещатик", "SettlementRef": KYIV_SETTLEMENT_REF,
         "Limit": "5"})
    add("Address", "getWarehouses",
        {"CityRef": KYIV_CITY_REF, "Page": "1", "Limit": "5"})
    add("Address", "getWarehouseTypes")
    add("Address", "getStreet",
        {"CityRef": KYIV_CITY_REF, "FindByString": "Хрещатик", "Limit": "5"})
    add("Address", "findNearestWarehouse", {"SearchStringArray": ["Київ"]})

    add("AddressGeneral", "getSettlementAreas", {"Page": "1", "Limit": "5"})
    add("AddressGeneral", "getSettlementCountryRegion",
        {"AreaRef": settlement_area_ref} if settlement_area_ref else {},
        skip=None if settlement_area_ref else "no settlement AreaRef available")
    add("AddressGeneral", "searchSettlements", {"CityName": "Київ", "Limit": "5"})

    add("TrackingDocument", "getStatusDocuments",
        {"Documents": [{"DocumentNumber": "20450000000000"}]})

    add("Counterparty", "getCounterparties",
        {"CounterpartyProperty": "Sender", "Page": "1"})
    add("Counterparty", "getCounterpartyAddresses",
        {"Ref": counterparty_ref, "CounterpartyProperty": "Sender"}
        if counterparty_ref else {},
        skip=None if counterparty_ref else "no counterparty Ref available")
    add("Counterparty", "getCounterpartyContactPersons",
        {"Ref": counterparty_ref, "Page": "1"} if counterparty_ref else {},
        skip=None if counterparty_ref else "no counterparty Ref available")
    add("Counterparty", "getCounterpartyOptions",
        {"Ref": counterparty_ref} if counterparty_ref else {},
        skip=None if counterparty_ref else "no counterparty Ref available")
    add("Counterparty", "getCounterpartyByEDRPOU",
        {"EDRPOU": "00000000", "CityRef": KYIV_CITY_REF})

    add("InternetDocument", "getDocumentPrice",
        {"CitySender": KYIV_CITY_REF, "CityRecipient": LVIV_CITY_REF,
         "Weight": "1", "ServiceType": "WarehouseWarehouse", "Cost": "500",
         "CargoType": "Parcel", "SeatsAmount": "1"})
    add("InternetDocument", "getDocumentDeliveryDate",
        {"DateTime": date_to, "ServiceType": "WarehouseWarehouse",
         "CitySender": KYIV_CITY_REF, "CityRecipient": LVIV_CITY_REF})
    add("InternetDocument", "getDocumentList",
        {"DateTimeFrom": date_from, "DateTimeTo": date_to,
         "Page": "1", "Limit": "5"})
    add("InternetDocument", "getDocument",
        {"Ref": document_ref} if document_ref else {},
        skip=None if document_ref else "no document Ref in the last 30 days")
    for method in ("getIncomingDocumentsByPhone", "getOutgoingDocumentsByPhone"):
        add("InternetDocument", method,
            {"DateFrom": (today - timedelta(days=180)).strftime(DATE_FORMAT) + " 00:00:00",
             "DateTo": (today + timedelta(days=1)).strftime(DATE_FORMAT) + " 00:00:00",
             "Limit": "10", "Page": "1"})
    add("InternetDocument", "getDocumentsEWMovement",
        {"Number": "20450000000000", "NewFormat": "1"})
    phone = client.phone
    no_phone = None if phone else "no account phone set"
    add("LoyaltyUser", "getUnclosedDocumentsByPhone",
        {"Phone": phone, "Page": "1", "Limit": "5"}, skip=no_phone)
    add("LoyaltyUser", "getMessagesByPhone",
        {"Phone": phone, "Page": "1", "Limit": "1", "Language": "UA"},
        skip=no_phone)

    add("ScanSheet", "getScanSheetList")
    add("ScanSheet", "getScanSheet",
        {"Ref": scan_sheet_ref} if scan_sheet_ref else {},
        skip=None if scan_sheet_ref else "no scan sheet Ref available")

    add("AdditionalService", "getReturnReasons")
    add("AdditionalService", "getReturnReasonSubtypes", {"ReasonRef": ""},
        skip="needs a ReasonRef from getReturnReasons")
    add("AdditionalService", "getReturnOrdersList", {"Page": "1", "Limit": "5"})
    add("AdditionalService", "getChangeEWOrdersList", {"Page": "1", "Limit": "5"})
    add("AdditionalService", "getRedirectionOrdersList", {"Page": "1", "Limit": "5"})
    add("AdditionalService", "checkPossibilityCreateReturn", {"Number": ""},
        skip="needs a real TTN number")
    add("AdditionalService", "checkPossibilityChangeEW", {"IntDocNumber": ""},
        skip="needs a real TTN number")
    add("AdditionalService", "checkPossibilityForRedirecting", {"Number": ""},
        skip="needs a real TTN number")
    return plan


def run(client, force=False, on_result=None):
    """Run the probe. Return a list of result dicts."""
    from .client import extract_records

    results = []
    for step in build_plan(client):
        label = "%s.%s" % (step["model"], step["method"])
        if step["skip"] and not force:
            outcome = {"status": "SKIP", "method": label, "detail": step["skip"]}
        else:
            try:
                envelope = client.call(step["model"], step["method"],
                                       step["properties"], quiet=True)
            except ApiError as error:
                outcome = {
                    "status": "FAIL", "method": label,
                    "detail": "; ".join(str(item) for item in error.errors),
                    "auth_failure": error.is_auth_failure,
                }
            except NetworkError as error:
                outcome = {"status": "ERR", "method": label, "detail": str(error)}
            else:
                rows, total = extract_records(envelope)
                warnings = envelope.get("warnings") or []
                detail = "%d row(s), total=%s" % (len(rows), total)
                if warnings:
                    detail += " | warnings: %s" % "; ".join(
                        str(item) for item in warnings)
                outcome = {"status": "OK", "method": label, "detail": detail,
                           "rows": len(rows), "total": total}
        results.append(outcome)
        if on_result:
            on_result(outcome)
    return results
