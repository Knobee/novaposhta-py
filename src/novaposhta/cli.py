"""Command line interface. Installed as `np`."""

import argparse
import json
import re
import sys

from . import probe as probe_module
from .cache import DEFAULT_TTL_SECONDS
from .client import NovaPoshtaClient
from .credentials import DEFAULT_ENV_PATHS
from .errors import ApiError, ConfigError, NetworkError
from .models import PACKAGING, describe
from .texts import status_text

TTN_LENGTH = 14
PHONE_PATTERN = re.compile(r"^\+?\d{10,12}$")

EPILOG = """
Commands:
  incoming     List parcels addressed to the account phone
  outgoing     List parcels sent from the account phone
  parcels      List parcels in both directions
  track        Track one or more TTN numbers
  timeline     Show the trip of one parcel, stop by stop
  send         Create a waybill, branch or parcel locker to branch or locker
  cancel       Delete a waybill you created and have not handed over
  cities       Search the cached city directory by substring
  warehouses   List the warehouses of a city
  price        Quote a shipment price
  probe        Walk every read-only method and report OK/FAIL
  call         Call any model/method directly (escape hatch)
  mutate       Call a mutating method, gated by --yes-create
  codes        Decode error or warning codes to text
  cache        Show or clear the local directory cache

Credentials:
  Key    NOVAPOSHTA_API_KEY or NP_API_KEY, in the environment or in a
         .env file. Never passed on the command line.
  Phone  NOVAPOSHTA_PHONE or NP_PHONE. Optional. It unlocks full
         tracking detail on parcels that are not yours.
  Files  %s

Examples:
  np incoming                     parcels on their way to you
  np incoming --waiting           only those ready for pickup
  np outgoing --days 30           what you sent in the last 30 days
  np parcels --json               both directions, raw JSON
  np track 20450000000000
  np track 20450000000000 380971234567
  np timeline 20450000000000 --english
  np send --from Харків 17 --to Київ 222 --name "Шевченко Тарас"
          --phone 380XXXXXXXXX --weight 0.5 --cost 200 --description Books
  np cancel 20450000000000
  np cities Харків
  np warehouses Львів --limit 10
  np price <fromRef> <toRef> 1 500
  np probe
  np probe --anon                 compare against an empty key
  np call Address getCities '{"Page":"1","Limit":"5"}'

Notes:
  Every call returns HTTP 200. This client checks the success field
  instead. It prints all warnings to stderr, because the API silently
  coerces bad input. Directories cache to ~/.cache/novaposhta for 24
  hours. Mutating calls need --yes-create and print the request body
  first, with the key masked.
""" % ", ".join(DEFAULT_ENV_PATHS)


def force_utf8_output():
    """Set UTF-8 on stdout and stderr. Do not depend on the locale.

    Most descriptions come back in Ukrainian Cyrillic, and the output has to
    survive a pipe.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def print_json(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def page_progress(page, rows, collected, total):
    print("  page %d: %d rows (%d/%s)" % (page, rows, collected, total),
          file=sys.stderr)


def make_client(args):
    client = NovaPoshtaClient(api_key="" if getattr(args, "anon", False) else None)
    if not getattr(args, "anon", False):
        client.require_key()
    return client


# ---------------------------------------------------------------- commands


def command_probe(args):
    client = make_client(args)
    if args.anon:
        print("Probe with an EMPTY key. Account methods must fail.\n")

    def show(outcome):
        print("%-4s %-46s %s"
              % (outcome["status"], outcome["method"], outcome["detail"]))

    results = probe_module.run(client, force=args.force, on_result=show)
    counts = {}
    for outcome in results:
        counts[outcome["status"]] = counts.get(outcome["status"], 0) + 1
    print("\nSummary: " + ", ".join("%s=%d" % (key, counts[key])
                                    for key in sorted(counts)))
    if args.json:
        print_json(results)
    return 0


def command_call(args):
    client = make_client(args)
    properties = _parse_properties(args.properties)
    if args.all:
        print_json(client.paged(args.model, args.method, properties,
                                on_page=page_progress))
        return 0
    envelope = client.call(args.model, args.method, properties)
    if args.data_only:
        from .client import extract_records
        print_json(extract_records(envelope)[0])
    else:
        print_json(envelope)
    return 0


def command_mutate(args):
    """Any mutating or billable method, gated behind --yes-create.

    InternetDocument.save creates a real waybill, charged once the parcel is
    handed over, so the request body goes to the screen for review first.
    """
    client = make_client(args)
    properties = _parse_properties(args.properties)
    print("Request body for review:")
    print(client.preview(args.model, args.method, properties))
    if not args.yes_create:
        print("\nDry run. This call creates or changes real data and may cost "
              "money.\nAdd --yes-create to send it.", file=sys.stderr)
        return 2
    print_json(client.call(args.model, args.method, properties))
    return 0


def command_send(args):
    """Create a waybill. A dry run unless --yes-create, like mutate."""
    client = make_client(args)
    ends = []
    for city_text, branch in (args.from_place, args.to_place):
        city_ref, city_name, _ = client.address.city_ref(city_text)
        if not city_ref:
            raise ConfigError("no city called %s" % city_text)
        ends.append((city_ref, city_name, branch))
    body, new_contact = client.internet_document.waybill(
        ends[0][0], ends[0][2], ends[1][0], ends[1][2],
        args.name, args.phone, args.weight, args.cost, args.description,
        payer=args.payer, packaging=args.packaging)
    print("From  %s, branch or locker %s" % (ends[0][1], ends[0][2]))
    print("To    %s, branch or locker %s: %s" % (ends[1][1], ends[1][2], args.name))
    print("      %s kg, declared %s UAH, %s pays, \"%s\""
          % (args.weight, args.cost, args.payer, args.description))
    if args.packaging:
        print("      packed by Nova Poshta at the branch: %s" % PACKAGING[args.packaging])
    if new_contact:
        print("      the recipient becomes a new saved contact")
    if not args.yes_create:
        print("\nDry run. Add --yes-create to create the waybill. Nothing is "
              "charged until the parcel is handed over.", file=sys.stderr)
        return 2
    created = client.internet_document.send(body, new_contact)
    print("\nWaybill %s, %s UAH, due %s"
          % (created.get("IntDocNumber"), created.get("CostOnSite"),
             created.get("EstimatedDeliveryDate")))
    return 0


def command_cancel(args):
    client = make_client(args)
    client.internet_document.cancel(args.ttn)
    print("Waybill %s deleted." % args.ttn)
    return 0


def command_track(args):
    """Track waybills.

    A TTN is 14 digits and a phone is 10 to 12. Argparse cannot split two
    greedy positional lists, so a trailing phone gets separated here.
    """
    client = make_client(args)
    numbers = list(args.ttn)
    phone = args.phone
    if phone is None and len(numbers) > 1:
        last = numbers[-1]
        if PHONE_PATTERN.match(last) and len(last.lstrip("+")) != TTN_LENGTH:
            phone = numbers.pop()
    rows = client.tracking.status(numbers, phone=phone)
    if args.json:
        print_json(rows)
        return 0
    for row in rows:
        print("%s  %s" % (row.get("Number", "?"), row.get("Status", "")))
        origin = row.get("CitySender") or row.get("WarehouseSender") or ""
        target = row.get("CityRecipient") or row.get("WarehouseRecipient") or ""
        if origin or target:
            print("   %s -> %s" % (origin, target))
        for field in ("ScheduledDeliveryDate", "ActualDeliveryDate",
                      "DocumentCost", "DocumentWeight"):
            if row.get(field):
                print("   %s: %s" % (field, row[field]))
    return 0


def command_parcels(args):
    client = make_client(args)
    rows = client.internet_document.parcels(
        days=args.days, limit=args.limit,
        direction=args.direction, waiting=args.waiting)
    if args.json:
        print_json(rows)
        return 0
    if not rows:
        print("No parcels match.")
        return 0
    for row in rows:
        address = row.get("SettlmentAddressData") or {}
        origin = "%s wh#%s" % (
            row.get("CitySenderDescription")
            or address.get("SenderSettlementDescription") or "?",
            address.get("SenderWarehouseNumber") or "?")
        target = "%s wh#%s" % (
            row.get("CityRecipientDescription")
            or address.get("RecipientSettlementDescription") or "?",
            address.get("RecipientWarehouseNumber") or "?")
        status = row.get("TrackingStatusName") or ""
        if args.english:
            status = status_text(str(row.get("TrackingStatusCode")), status)
        print("%-9s %-15s %-24s %s -> %s"
              % (row.get("TypeOfDocument", "?"), row.get("Number", "?"),
                 status[:24], origin, target))
        print("          %s -> %s"
              % (row.get("SenderName") or "?",
                 row.get("RecipientName") or row.get("RecipientFullName") or "?"))
        if row.get("CargoDescription"):
            print("          %s | %s kg | %s UAH, payer %s"
                  % (row["CargoDescription"], row.get("FactualWeight") or "?",
                     row.get("DocumentCost") or "?", row.get("PayerType") or "?"))
        for linked in row.get("LinkedEWs") or []:
            print("          linked %s (%s)"
                  % (linked.get("Number"), linked.get("OwnerDocumentType")))
        due = row.get("ScheduledDeliveryDate") or ""
        if due and not due.startswith("0001"):
            print("          due: %s" % due)
    return 0


def command_timeline(args):
    client = make_client(args)
    entries = client.internet_document.timeline(args.ttn, english=args.english)
    if args.json:
        print_json(entries)
        return 0
    if not entries:
        print("No timeline for %s." % args.ttn)
        return 0
    marks = {"passed": " ", "now": ">", "future": "~"}
    for entry in entries:
        print("%s %-19s %s" % (marks.get(entry["state"], "?"),
                               (entry["time"] or "").replace("T", " "),
                               entry["description"] or entry["event"] or ""))
    print("\nTimes are Kyiv local. > is where it is now, ~ is planned.")
    return 0


def command_cities(args):
    client = make_client(args)
    all_cities = client.address.cities(refresh=args.refresh, on_page=page_progress)
    matches = client.address.find_cities(args.substring)
    shown = matches[:args.limit]
    if args.json:
        print_json(shown)
        return 0
    for row in shown:
        print("%s  %s (%s)" % (row.get("Ref"), describe(row),
                               row.get("AreaDescription", "")))
    print("%d match(es), %d shown, directory holds %d cities"
          % (len(matches), len(shown), len(all_cities)), file=sys.stderr)
    return 0


def command_warehouses(args):
    client = make_client(args)
    ref, name, alternatives = client.address.city_ref(args.city)
    if ref is None:
        print("No city matches %r. Try: np cities %s" % (args.city, args.city),
              file=sys.stderr)
        return 1
    if alternatives:
        print("Ambiguous city %r, use %s. Other matches:" % (args.city, name),
              file=sys.stderr)
        for row in alternatives[:5]:
            print("  %s  %s" % (row.get("Ref"), describe(row)), file=sys.stderr)
    rows = client.address.warehouses(ref, refresh=args.refresh,
                                     on_page=page_progress)
    shown = rows[:args.limit]
    if args.json:
        print_json(shown)
        return 0
    for row in shown:
        print("%s  %s" % (row.get("Ref"), describe(row)))
    print("%s: %d warehouse(s), %d shown" % (name, len(rows), len(shown)),
          file=sys.stderr)
    return 0


def command_price(args):
    client = make_client(args)
    rows = client.internet_document.price(
        args.from_ref, args.to_ref, args.weight, args.cost,
        service_type=args.service_type, cargo_type=args.cargo_type,
        seats_amount=args.seats)
    if args.json:
        print_json(rows)
        return 0
    for row in rows:
        print("Cost: %s UAH" % row.get("Cost"))
        for field in ("CostRedelivery", "AssessedCost", "CostPack",
                      "TZoneInfo", "CostDeliverySaturday"):
            if row.get(field):
                print("  %s: %s" % (field, row[field]))
    return 0


def command_codes(args):
    client = make_client(args)
    for line in client.common.decode(args.code):
        print(line)
    return 0


def command_cache(args):
    client = NovaPoshtaClient(api_key="")
    if args.clear:
        print("Removed %d cache file(s) from %s"
              % (client.cache.clear(), client.cache.path))
        return 0
    entries = client.cache.entries()
    if not entries:
        print("No cache at %s" % client.cache.path)
        return 0
    print("Cache directory: %s (TTL %d h)"
          % (client.cache.path, DEFAULT_TTL_SECONDS // 3600))
    for entry in entries:
        print("  %-40s %8.1f KB  %5.1f h  %s"
              % (entry["name"], entry["bytes"] / 1024.0,
                 entry["age_seconds"] / 3600.0,
                 "fresh" if entry["fresh"] else "stale"))
    return 0


def _parse_properties(text):
    if not text:
        return {}
    try:
        properties = json.loads(text)
    except json.JSONDecodeError as error:
        raise SystemExit("methodProperties is not valid JSON: %s" % error)
    if not isinstance(properties, dict):
        raise SystemExit("methodProperties must be a JSON object")
    return properties


# --------------------------------------------------------------------- CLI


def build_parser():
    parser = argparse.ArgumentParser(
        prog="np",
        description="Nova Poshta API client. Standard library only.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=EPILOG,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    for name, default_direction, summary in (
        ("incoming", "in", "list parcels addressed to the account phone"),
        ("outgoing", "out", "list parcels sent from the account phone"),
        ("parcels", "all", "list parcels in both directions"),
    ):
        sub = subparsers.add_parser(name, help=summary)
        sub.add_argument("--days", type=int, default=180,
                         help="how far back to look, default 180")
        sub.add_argument("--limit", type=int, default=100)
        sub.add_argument("--direction", choices=("in", "out", "all"),
                         default=default_direction,
                         help="default %s" % default_direction)
        sub.add_argument("--waiting", action="store_true",
                         help="only parcels that wait at the warehouse")
        sub.add_argument("--english", action="store_true",
                         help="statuses in English")
        sub.add_argument("--json", action="store_true")
        sub.set_defaults(handler=command_parcels)

    track = subparsers.add_parser("track", help="track TTN numbers")
    track.add_argument("ttn", nargs="+", help="up to 100 TTN numbers")
    track.add_argument("--phone", default=None,
                       help="phone from the waybill; a trailing 10-12 digit "
                            "positional value also works")
    track.add_argument("--json", action="store_true")
    track.set_defaults(handler=command_track)

    timeline = subparsers.add_parser("timeline",
                                     help="show the trip of one parcel")
    timeline.add_argument("ttn")
    timeline.add_argument("--english", action="store_true",
                          help="describe the stops in English")
    timeline.add_argument("--json", action="store_true")
    timeline.set_defaults(handler=command_timeline)

    send = subparsers.add_parser("send", help="create a waybill")
    send.add_argument("--from", dest="from_place", nargs=2, required=True,
                      metavar=("CITY", "BRANCH"),
                      help="your city and branch or parcel locker number")
    send.add_argument("--to", dest="to_place", nargs=2, required=True,
                      metavar=("CITY", "BRANCH"))
    send.add_argument("--name", required=True,
                      help='recipient, surname first: "Шевченко Тарас"')
    send.add_argument("--phone", required=True, help="recipient phone, 380XXXXXXXXX")
    send.add_argument("--weight", required=True, help="kg")
    send.add_argument("--cost", required=True, help="declared value, UAH")
    send.add_argument("--description", required=True)
    send.add_argument("--payer", choices=("Sender", "Recipient"), default="Sender")
    send.add_argument("--packaging", choices=sorted(PACKAGING),
                      help="have Nova Poshta pack it at the branch, for a fee")
    send.add_argument("--yes-create", action="store_true",
                      help="really create the waybill")
    send.set_defaults(handler=command_send)

    cancel = subparsers.add_parser("cancel",
                                   help="delete a waybill not handed over yet")
    cancel.add_argument("ttn")
    cancel.set_defaults(handler=command_cancel)

    cities = subparsers.add_parser("cities", help="search cities by substring")
    cities.add_argument("substring")
    cities.add_argument("--limit", type=int, default=25)
    cities.add_argument("--refresh", action="store_true",
                        help="ignore the cache and re-pull the directory")
    cities.add_argument("--json", action="store_true")
    cities.set_defaults(handler=command_cities)

    warehouses = subparsers.add_parser("warehouses",
                                       help="list the warehouses of a city")
    warehouses.add_argument("city", help="city name or city Ref")
    warehouses.add_argument("--limit", type=int, default=50)
    warehouses.add_argument("--refresh", action="store_true")
    warehouses.add_argument("--json", action="store_true")
    warehouses.set_defaults(handler=command_warehouses)

    price = subparsers.add_parser("price", help="quote a shipment price")
    price.add_argument("from_ref", metavar="fromRef")
    price.add_argument("to_ref", metavar="toRef")
    price.add_argument("weight", metavar="kg")
    price.add_argument("cost", metavar="uah")
    price.add_argument("--service-type", default="WarehouseWarehouse")
    price.add_argument("--cargo-type", default="Parcel")
    price.add_argument("--seats", default="1")
    price.add_argument("--json", action="store_true")
    price.set_defaults(handler=command_price)

    probe = subparsers.add_parser("probe", help="test every read-only method")
    probe.add_argument("--anon", action="store_true",
                       help="probe with an empty key, to compare authorisation")
    probe.add_argument("--force", action="store_true",
                       help="also run the probes marked SKIP")
    probe.add_argument("--json", action="store_true", help="also print JSON")
    probe.set_defaults(handler=command_probe)

    call = subparsers.add_parser("call", help="call any model and method")
    call.add_argument("model")
    call.add_argument("method")
    call.add_argument("properties", nargs="?",
                      help="methodProperties as a JSON object")
    call.add_argument("--data-only", action="store_true",
                      help="print data rows only, not the envelope")
    call.add_argument("--all", action="store_true",
                      help="walk every page and print all rows")
    call.set_defaults(handler=command_call)

    mutate = subparsers.add_parser("mutate",
                                   help="call a mutating or billable method")
    mutate.add_argument("model")
    mutate.add_argument("method")
    mutate.add_argument("properties", nargs="?",
                        help="methodProperties as a JSON object")
    mutate.add_argument("--yes-create", action="store_true",
                        help="really send the request")
    mutate.set_defaults(handler=command_mutate)

    codes = subparsers.add_parser("codes", help="decode message codes")
    codes.add_argument("code", nargs="+")
    codes.set_defaults(handler=command_codes)

    cache = subparsers.add_parser("cache", help="show or clear the cache")
    cache.add_argument("--clear", action="store_true")
    cache.set_defaults(handler=command_cache)

    return parser


def main(argv=None):
    force_utf8_output()
    args = build_parser().parse_args(argv)
    try:
        return args.handler(args)
    except ConfigError as error:
        print("ERROR %s" % error, file=sys.stderr)
        return 1
    except ApiError as error:
        print("FAIL %s" % error, file=sys.stderr)
        try:
            client = NovaPoshtaClient()
            for line in client.common.decode(error.error_codes):
                print("     code %s" % line, file=sys.stderr)
        except Exception:
            pass
        if error.is_auth_failure:
            print("     hint: 'User is undefined' means the key was missing "
                  "or invalid.", file=sys.stderr)
        return 1
    except NetworkError as error:
        print("ERROR %s" % error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
