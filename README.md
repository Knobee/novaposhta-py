# novaposhta-py

A Nova Poshta (Нова Пошта) API client for Python. **Standard library only**: no
`requests`, no `pip install` of anything, no virtualenv required. It works on a
box with no access to PyPI.

Ships as both a library and a `np` command line tool.

## Install

```bash
git clone git@github.com:Knobee/novaposhta-py.git
cd novaposhta-py
pip install -e .
```

On Debian and Ubuntu, PEP 668 blocks a `pip install` into the system Python.
Pick one of these instead.

**A launcher on `PATH`, with no install at all.** This is the lightest option
and it changes nothing system-wide.

```bash
mkdir -p ~/.local/bin
cat > ~/.local/bin/np <<'SH'
#!/bin/sh
NP_HOME="${NP_HOME:-$HOME/novaposhta-py}"
PYTHONPATH="$NP_HOME/src${PYTHONPATH:+:$PYTHONPATH}" exec python3 -m novaposhta.cli "$@"
SH
chmod +x ~/.local/bin/np
```

**A virtualenv**, if you want a real `pip install`:

```bash
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/np incoming
```

**No install, one command:**

```bash
PYTHONPATH=src python3 -m novaposhta.cli incoming
```

There are no dependencies to install either way. The package needs only the
standard library.

## Credentials

The key never goes on the command line and never gets written to a file by this
tool.

| Purpose | Environment variable | Fallback |
|---|---|---|
| API key (required) | `NOVAPOSHTA_API_KEY` or `NP_API_KEY` | a `.env` file |
| Account phone (optional) | `NOVAPOSHTA_PHONE` or `NP_PHONE` | a `.env` file |
| Cache directory (optional) | `NOVAPOSHTA_CACHE_DIR` or `NP_CACHE_DIR` | `~/.cache/novaposhta` |
| Cache lifetime in hours (optional) | `NOVAPOSHTA_CACHE_TTL_HOURS` or `NP_CACHE_TTL_HOURS` | 24 |

Copy `example.env` to `.env` and fill it in. `.env` is git-ignored. Find the key
in the Nova Poshta business cabinet under **Налаштування → Безпека → API**.

The phone unlocks full tracking detail on parcels that are not yours.

## Command line

```bash
np incoming                   # parcels on their way to you
np incoming --waiting         # only those ready for pickup
np outgoing --days 30         # what you sent in the last 30 days
np parcels --json             # both directions, raw JSON
np parcels --english          # statuses in English

np track 20450000000000
np track 20450000000000 380971234567     # phone unlocks full detail
np timeline 20450000000000 --english     # the trip, stop by stop

np send --from Харків 17 --to Київ 222 --name "Шевченко Тарас" \
        --phone 380XXXXXXXXX --weight 0.5 --cost 200 --description Books
                              # dry run; add --yes-create to make the waybill
np send ... --packaging box_1  # Nova Poshta packs it at the branch, for a fee
np cancel 20450000000000      # delete a waybill not handed over yet

np cities Харків
np warehouses Львів --limit 10
np price <fromRef> <toRef> 1 500

np probe                      # what is my key authorised for?
np probe --anon               # compare against an empty key
np call Address getCities '{"Page":"1","Limit":"5"}'
np cache
```

`np --help` lists every command.

## Library

```python
from novaposhta import NovaPoshtaClient

client = NovaPoshtaClient()        # key from the environment or a .env file

for parcel in client.internet_document.incoming():
    print(parcel["Number"], parcel["TrackingStatusName"])

ref, name, alternatives = client.address.city_ref("Львів")
for warehouse in client.address.warehouses(ref)[:5]:
    print(warehouse["Description"])

quote = client.internet_document.price(
    city_sender=KYIV_CITY_REF, city_recipient=LVIV_CITY_REF,
    weight=1, cost=500)
print(quote[0]["Cost"])
```

Namespaces: `client.common`, `client.address`, `client.tracking`,
`client.internet_document`, `client.loyalty_user`, `client.counterparty`,
`client.additional_service`.

For anything not wrapped, use the escape hatch:

```python
client.call("Address", "getCities", {"Page": "1"})   # full envelope
client.rows("Address", "getCities", {"Page": "1"})   # just the rows
client.paged("Address", "getCities")                 # every page
```

## Derived layer: regions, joined records, and local geo

Beyond the raw API, the client builds three things from the cached directories.
None of them need the network once the cache is warm.

### The raion directory

```python
client.address_general.settlement_areas()          # 25 oblasts, includes АРК
client.address_general.regions()                   # 630 raions and councils
client.address_general.find_regions("Лозів", oblast="Харківська")
```

Each region carries `RegionType`, which separates a `район` from a
`міська рада`. That matters, because `settlements.RegionsDescription` mixes
both in one field: Kharkiv oblast shows `Лозівський` and `Лозівська` side by
side.

`getSettlementCountryRegion` accepts only a **settlement**-namespace Area Ref.
A Ref from `Address.getAreas` returns `success: true` with zero rows and no
error. The client refuses that Ref with a message naming the right method,
rather than hand back a silent empty list.

### One joined record per settlement

```python
for place in client.address.joined_settlements():
    print(place["name"], place["raion"], place["raion_type"], place["latitude"])
```

```python
{"ref", "name", "name_ru", "name_latin", "type",
 "oblast", "oblast_ref", "raion", "raion_ref", "raion_type",
 "latitude", "longitude", "koatuu", "postal_index",
 "has_warehouse", "address_delivery"}
```

Coordinates are floats. Flags are booleans. The view is built in memory and
never written to disk, because a stored derivative would need its own
staleness rule against two inputs. It rebuilds from cache in under a second
and memoizes on the client.

### Matching a written name to a settlement

A feed rarely spells a place the way Nova Poshta does.

```python
client.address.match_settlements("Pechenegs")          # -> [Печеніги]
client.address.match_settlement("Volchansk")           # -> Вовчанськ
client.address.match_settlements("Balakliya", oblast="Харківська")
```

| Written | Problem | Tier |
|---|---|---|
| `Volchansk` | Russian-derived Latin, directory ships `Vovchansk` | exact |
| `Balakliya` | a different romanization of `Balakliia` | exact |
| `Pechenegs` | English plural of a mistranslated town | plural |
| `Pechenih` | truncated stem of `Pechenihy` | unique prefix |

**Every rule is deterministic. There is no edit-distance matching.** An
earlier experiment at a 0.86 similarity cutoff produced `poltava → Полтавка`,
`sumy → Сумці`, and `chernihiv → Черняхів`. Roughly half its rescues were
wrong, and wrong about oblast capitals. `match_settlements` returns an empty
list rather than guess.

The prefix tier answers only when exactly one place matches. `Pechen` hits
Печеніги, Печеніжин, and Печенія, so it returns nothing. Measured across the
directory, a 5-character prefix is ambiguous for 66% of keys and even 8
characters for 23%.

Results are ranked: a named `oblast` first, then settlement type, then how the
match was found. Type ranking matters: without it `Poltava` answers with a
village in Luhansk oblast ahead of the oblast capital.

Pass `oblast` whenever you know it. Олександрівка appears **91 times**, in 20 oblasts.

Grammatical case is **not** handled. `Дергачей` and `Печенігів` are genitive
plurals, and recovering a nominative needs language rules rather than string
rules.

### Local geo

Nova Poshta gives every settlement a coordinate but has **no reverse
geocode**: `findNearestWarehouse` takes text, not a point. So point-to-place
lookup runs locally, over a coarse grid.

```python
client.geo.nearest(49.9935, 36.2304, limit=3)      # (km, record) pairs
client.geo.within(49.9935, 36.2304, km=25)
client.geo.nearest_with_warehouse(49.20, 35.10)
client.geo.distance((50.45, 30.52), (49.99, 36.23))
client.geo.in_oblast(49.9935, 36.2304)             # 'Харківська'
client.geo.in_raion(50.10, 36.60)                  # ('Вовчанський', 'район')
```

Measured on the real directory: 26,773 points indexed in 0.31 s, then about
**0.10 ms per lookup**. A test asserts the grid returns exactly what a
brute-force scan returns.

`in_oblast` and `in_raion` read the nearest settlement. They are labels, not
boundary tests. Near an oblast border they can name the neighbour.

**Cold cost.** The geo index needs both the settlement and the region
directories, so a first call fetches about 52 requests and takes roughly 40
seconds. Both then cache for 24 hours.

## Directory field reference

**[docs/DIRECTORIES.md](docs/DIRECTORIES.md)** documents every field in the five
bulk directories: settlements, cities, streets, warehouses, and message codes.
Row counts, completeness figures, enum values, name-collision statistics, and
the Ref namespaces that do not join. Written for applications that want the
data itself, not only parcel tracking.

The short version: use `getSettlements`, not `getCities`. It carries raion,
coordinates, Latin names, postal codes, and KOATUU codes. `getCities` carries
none of those, and its only advantage is the city Ref that `getWarehouses` and
`getStreet` require.

## What bites people about this API

These are the reasons the client is shaped the way it is. Every one was
confirmed against the live endpoint.

**Failures return HTTP 200.** A bad call comes back `200 OK` with
`"success": false` and a populated `errors[]`. The client checks `success` and
raises `ApiError`. It never trusts the status code.

**Auth failure is a string, not a 401.** A missing or invalid key surfaces as
`"User is undefined"` inside `errors[]`. `ApiError.is_auth_failure` detects it.

**Success can still carry warnings, because the API coerces bad input.** Send
`"CargoType": "Cargo"` with a 1 kg parcel and you get success plus
`"CargoType is changed to Parcel"`. You just priced a shipment class you did not
ask for. The client prints every warning to stderr, so a piped stdout stays
clean.

**Type strictness differs between methods.** `Address.getCities` rejects an
integer `Page` with `"Page is invalid format"`. `Address.getSettlements` accepts
one. The client sends every `methodProperties` value as a string.

**Pagination totals live in `info.totalCount`,** not in `data`. `data` only
holds the current page.

**There are three response shapes.** Most methods return a flat `data[]`.
`searchSettlements` and `searchSettlementStreets` nest as `data[0].Addresses[]`
with `data[0].TotalCount`. The phone-scoped parcel lists nest as
`data[0].result[]`. `extract_records()` handles all three.

**"No date" is the year 1.** An empty date comes back as
`0001-01-01 00:00:00`, not as null or an empty string.

**Two date parameter styles.** `getDocumentList` takes `DateTimeFrom` and
`DateTimeTo` as `dd.mm.yyyy`. The phone-scoped parcel lists take `DateFrom` and
`DateTo` as `dd.mm.yyyy HH:MM:SS`.

**`info` is usually an object, not always.** `getDocumentsEWMovement` sends it
as a list. `extract_records()` copes with both.

**Everything is keyed on `Ref` UUIDs, not names.** The usual flow is
`search_settlements` → city Ref → `warehouses` → warehouse Ref → `price` →
`save`. A settlement Ref lives in a different namespace from a city Ref.

## Listing your parcels

This is the part the official method table does not make obvious.

`InternetDocument.getDocumentList` is scoped to **the key**. It lists what your
account *created*, so it never shows a parcel someone else sent you.

The parcels tied to **the phone on the account** come from two methods, one per
direction:

- `InternetDocument.getIncomingDocumentsByPhone`: parcels addressed to you. This
  is the only way to enumerate them.
- `InternetDocument.getOutgoingDocumentsByPhone`: parcels you sent, including
  ones handed over at a branch without the API. It is missing from most method
  lists and client libraries.

Neither list holds the other direction. You pass no phone parameter, because
Nova Poshta reads it from the account behind the key. Incoming rows carry
`TypeOfDocument: Incoming`; outgoing rows carry no `TypeOfDocument` at all, so
the client sets it to `Outgoing`.

```python
client.internet_document.incoming()               # addressed to you
client.internet_document.outgoing()               # sent by you
client.internet_document.parcels()                # both
client.internet_document.incoming(waiting=True)   # at the branch, ready
client.internet_document.archive()                # archived ones
```

A waybill you created but have not handed over yet is only in
`getDocumentList`, with `StateId` `"1"` (`CREATED_STATE_ID`). It joins the
outgoing list once Nova Poshta has the parcel.

`client.loyalty_user.unclosed_documents()` answers "what is still open?" in one
short call: every parcel not closed yet, as `{"Barcode", "DataType"}` with
`DataType` either `Sender` or `Recipient`. It needs the account phone set.

Credit: the `getIncomingDocumentsByPhone` approach comes from
[krasnoukhov/homeassistant-nova-poshta](https://github.com/krasnoukhov/homeassistant-nova-poshta),
which uses the same method to drive per-warehouse Home Assistant sensors.

## Status codes

`TrackingStatusCode` (from the parcel lists and `getStatusDocuments`) falls into
three groups. `status_group(code)` returns the group name.

| Group | Codes | Meaning |
|---|---|---|
| `in_transit` | 1, 4, 5, 6, 12, 41, 101, 104, 111, 112 | from waybill created to on the way to the recipient |
| `waiting` | 7, 8 | at the branch (7) or parcel locker (8), ready for pickup |
| `received` | 9, 10, 11, 106 | collected |

2, 3, 102, 103 and 105 (deleted, not found, refused, storage stopped) belong to
no group. `Common.getDocumentStatuses` uses a **different numbering**, so do not
decode these codes with it.

## Following a parcel's trip

`InternetDocument.getDocumentsEWMovement`, with `{"Number": ..., "NewFormat":
"1"}`, returns the trip the Nova Post app shows: the stops passed, the current
one and the planned ones.

```python
client.internet_document.movement(number)   # {"passed": [...], "now": [...], "future": [...]}
client.internet_document.timeline(number, english=True)   # flat, oldest first
```

```text
$ np timeline 20450000000000 --english
  2026-12-03 13:53:52 Accepted at parcel locker 12345
  2026-12-03 16:34:36 Left the parcel locker
  2026-12-03 17:57:36 Arrived at the depot
> 2026-12-04 06:48:22 Arrived at the depot
~ 2026-12-04 12:00:00 Will arrive at the sorting centre
~ 2026-12-05 12:00:00 Will arrive at the branch
```

What it does not tell you:

- **Where the stops are.** Each stop has only `Event`, `EventDescription` and a
  time. Depot fields exist and are always empty, so "arrived at the depot" never
  says which depot. Only the first and last stops name a branch or parcel
  locker, inside the Ukrainian text.
- **Real UTC.** The times end in `Z` but are Kyiv local time. `timeline()` drops
  the `Z`.

## English

The API speaks Ukrainian only. `status_text(code, fallback)` and
`event_text(event, fallback)` give English for statuses and timeline events,
following the Nova Post app's own wording ("branch", "parcel locker"). Anything
without a translation falls back to Nova Poshta's text. For settlement names,
`Address.getSettlements` rows carry `DescriptionTranslit`, Nova Poshta's own
Latin spelling.

## Calls found in the Nova Poshta app

These are not in the official method list. They were found in the Nova Poshta
Android app and tried against the live endpoint with an ordinary API key on
2026-12-04.

| Call | Wrapped as | Result |
|---|---|---|
| `LoyaltyUser.getUnclosedDocumentsByPhone` | `loyalty_user.unclosed_documents()` | every open parcel, sent or received |
| `LoyaltyUser.getMessagesByPhone` | `loyalty_user.messages()` | the push notifications the app shows |
| `InternetDocument.getArchiveDocumentsByPhone` | `internet_document.archive()` | archived parcels |
| `TrackingDocument.getVehicleMovement` | `tracking.vehicle_movement()` | empty for branch and locker parcels; probably courier delivery only |
| `TrackingDocument.getCargoLocation` | `tracking.cargo_location()` | empty for branch and locker parcels; probably courier delivery only |
| `Address.getWarehouseLoad` | `address.warehouse_load()` | empty for the one branch tried |

The newer "Nova Post" app uses a different, private service that needs the
account owner's sign-in. This client does not touch it.

## Caching and rate limits

Nova Poshta rate-limits repeated full-directory pulls, and the directories are
large. Sizes as of 2026-08-19:

| Directory | Rows |
|---|---|
| `Address.getSettlements` | 26,774 |
| `Address.getCities` | 11,134 |
| `Address.getWarehouses` | 53,781 |
| `Common.getMessageCodeText` | 4,037 |
| `Address.getAreas` | 25 |

The client caches these for 24 hours, to `~/.cache/novaposhta/` or wherever
`NP_CACHE_DIR` points. They are plain JSON files, not a database, and they
total about 15 MB. An explicit `cache_dir=` argument beats the environment. A cold
`np cities` costs 12 requests and about 10 seconds. Every later call answers from
disk in under 0.2 seconds. The API key never enters a cache filename.

Requests page at `Limit=1000` with a 0.3 second pause between pages. Failures
retry twice with exponential backoff, and only on HTTP 429, 500, 502, 503, and
504. There is no retry loop that could hammer the endpoint.

Nova Poshta's own rate limit does **not** arrive as HTTP 429. It comes back as
HTTP 200 with `success: false` and the error `"To many requests"` (their
spelling). A cold `np cities` followed straight away by `np warehouses` can trip
it. The client recognises it (`ApiError.is_rate_limited`) and retries twice,
after 10 and then 20 seconds, before giving up.

`Common.getMessageCodeText` is the dictionary that turns any `errorCode` or
`warningCode` into readable text. The client fetches it once and decodes locally:

```bash
np codes 20000900767
# 20000900767: CityRef is not specified
```

## Mutating calls

Every mutating method goes through `np mutate`, which prints the request body
for review and refuses to send without `--yes-create`. The key is masked in the
printout.

```bash
np mutate InternetDocument save '{...}'               # dry run, exit 2
np mutate InternetDocument save '{...}' --yes-create  # actually sends
```

`InternetDocument.save` creates a real ТТН on your account, the same as one
made in the app. Nothing is charged at creation: you pay when the parcel is
handed over at a branch or parcel locker. Until then, `InternetDocument.delete`
removes it.

### Sending a parcel

`np send` and the library's `waybill()`, `send()` and `cancel()` do the whole
flow below for a parcel between branches or parcel locker numbers:

```python
body, new_contact = client.internet_document.waybill(
    from_city_ref, "17", to_city_ref, "222", "Шевченко Тарас", "380XXXXXXXXX",
    weight="0.5", cost="200", description="Books")   # read-only lookups
created = client.internet_document.send(body, new_contact)   # creates it
client.internet_document.cancel(created["IntDocNumber"])     # deletes it
```

`waybill()` reuses a saved recipient contact with the same phone; otherwise
`send()` saves one first. `cancel()` does not remove that contact.

`packaging=` (or `--packaging`) has Nova Poshta pack the parcel at the branch,
in one of the envelopes or boxes in `PACKAGING`: `envelope_small`,
`envelope_medium`, `box_0_5_flat`, `box_0_5`, `box_1`, `box_2`, `box_5`,
`box_10`, and the parcel locker boxes `locker_box_small`, `locker_box_medium`
and `locker_box_large`. The parcel becomes one seat (`OptionsSeat`) with the
packaging's `packRef`, sized as the packaging itself; Nova Poshta refuses a
packed seat without a size. Tested on a waybill on 2026-12-04: a flat 0.5 kg
box with filler added 15 UAH. Bigger boxes add more, partly because they weigh
more for pricing.

### The same, step by step: a tested example

Tested on 2026-12-04 with a private person's account: a waybill between two
Kharkiv branches, created, listed with `StateId` 1, deleted, and the contact
removed again. It needs four things from your account and two branch Refs.

```python
import datetime
from novaposhta import NovaPoshtaClient, KHARKIV_CITY_REF

client = NovaPoshtaClient()
phone = client.phone                     # your own, 380XXXXXXXXX

# Your sender profile and its contact person (a private account has one each)
sender = client.rows("Counterparty", "getCounterparties",
                     {"CounterpartyProperty": "Sender", "Page": "1"})[0]["Ref"]
sender_contact = client.rows("Counterparty", "getCounterpartyContactPersons",
                             {"Ref": sender, "Page": "1"})[0]["Ref"]

# The recipient must be a saved contact under your Recipient profile.
# A name and phone given inline are refused with "ContactRecipient not selected".
recipient = client.rows("Counterparty", "getCounterparties",
                        {"CounterpartyProperty": "Recipient", "Page": "1"})[0]["Ref"]
contact = client.rows("ContactPerson", "save", {
    "CounterpartyRef": recipient, "FirstName": "Тарас", "LastName": "Шевченко",
    "Phone": "380XXXXXXXXX"})[0]["Ref"]

# Branch Refs come from the branch directory. The SenderAddress and
# RecipientAddress Refs in your parcel lists are a different kind and are
# refused with "SenderAddress does not exists".
def branch(city_ref, number):
    return client.rows("Address", "getWarehouses",
                       {"CityRef": city_ref, "WarehouseId": number})[0]["Ref"]

waybill = client.rows("InternetDocument", "save", {
    "PayerType": "Sender", "PaymentMethod": "Cash",
    "DateTime": datetime.date.today().strftime("%d.%m.%Y"),
    "CargoType": "Parcel", "Weight": "0.5", "SeatsAmount": "1",
    "ServiceType": "WarehouseWarehouse", "Description": "Books", "Cost": "200",
    "CitySender": KHARKIV_CITY_REF, "Sender": sender,
    "SenderAddress": branch(KHARKIV_CITY_REF, "17"),
    "ContactSender": sender_contact, "SendersPhone": phone,
    "CityRecipient": KHARKIV_CITY_REF, "Recipient": recipient,
    "RecipientAddress": branch(KHARKIV_CITY_REF, "77"),
    "ContactRecipient": contact, "RecipientsPhone": "380XXXXXXXXX",
})[0]
print(waybill["IntDocNumber"], waybill["CostOnSite"], waybill["EstimatedDeliveryDate"])

# Changed your mind before handing it over?
client.rows("InternetDocument", "delete", {"DocumentRefs": waybill["Ref"]})
client.rows("ContactPerson", "delete", {"Ref": contact})
```

After `delete`, the waybill leaves `getDocumentList` at once. The public
tracking lookup can still show it as "created, not handed over" for a while.

**Not tested:** courier pickup, address delivery, cash on delivery and the other
`InternetDocument.save` options. Their parameters come from other client
libraries; check them against the official docs before you rely on them.

## Corrections to the commonly-copied method list

Confirmed against the live endpoint on 2026-08-19:

- `Common.getTypesOfAlternativePayers` **does not exist**. The endpoint routes it
  to `CommonGeneral_getTypesOfAlternativePayers` and reports it as not found.
- `Address.findNearestWarehouse` wants `SearchStringArray`, **not** `CityRef`.
  Several client libraries document this wrongly.
- `Counterparty.getCounterpartyByEDRPOU` is **not** account-scoped. It answers
  with an empty key.
- `InternetDocument.getDocumentList` caps any date window at three months.
- `InternetDocument.getDocumentsEW` exists but rejects an API key with
  `"Token incorrect"`. It wants a business-cabinet token.
- `Limit` is not capped at 150 or 200. It accepts at least 1000.

## Probe

`np probe` walks every read-only method and reports OK, FAIL, or SKIP per
method. It shows what your key can actually reach.

`np probe --anon` runs the same walk with an empty key. Compare the two. The
methods that fail with `"User is undefined"` on an empty key and pass with yours
are exactly your account-scoped ones: `Counterparty.*`,
`InternetDocument.getDocumentList`, the two phone-scoped parcel lists,
`getDocumentsEWMovement`, `ScanSheet.*`, and the `AdditionalService` order
lists. The `LoyaltyUser` probes need `NOVAPOSHTA_PHONE` and are skipped without
it.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

83 tests, all offline. Nothing in the suite touches the network.

## Licence

MIT, see [LICENSE](LICENSE).

Not affiliated with Nova Poshta. The service names belong to their owners.
