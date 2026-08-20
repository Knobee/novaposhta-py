# novaposhta-py

A Nova Poshta (Нова Пошта) API client for Python. **Standard library only** — no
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

np track 20450000000002
np track 20450000000002 380971234567     # phone unlocks full detail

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
`client.internet_document`, `client.counterparty`,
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
both in one field — Kharkiv oblast shows `Лозівський` and `Лозівська` side by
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
match was found. Type ranking matters — without it `Poltava` answers with a
village in Luhansk oblast ahead of the oblast capital.

Pass `oblast` whenever you know it. Олександрівка appears **40 times**.

Grammatical case is **not** handled. `Дергачей` and `Печенігів` are genitive
plurals, and recovering a nominative needs language rules rather than string
rules.

### Local geo

Nova Poshta gives every settlement a coordinate but has **no reverse
geocode** — `findNearestWarehouse` takes text, not a point. So point-to-place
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
with `data[0].TotalCount`. `getIncomingDocumentsByPhone` nests as
`data[0].result[]`. `extract_records()` handles all three.

**Everything is keyed on `Ref` UUIDs, not names.** The usual flow is
`search_settlements` → city Ref → `warehouses` → warehouse Ref → `price` →
`save`. A settlement Ref lives in a different namespace from a city Ref.

## Listing parcels addressed to you

This is the part the official method table does not make obvious.

`InternetDocument.getDocumentList` is scoped to **the key**. It lists what your
account *created*, so it never shows a parcel someone else sent you.

`InternetDocument.getIncomingDocumentsByPhone` is scoped to **the phone on the
account**. It is the only way to enumerate parcels addressed to you. You pass no
phone parameter — Nova Poshta reads it from the account behind the key. Rows
carry `TypeOfDocument`, either `Incoming` or `Outgoing`.

```python
client.internet_document.incoming()               # addressed to you
client.internet_document.outgoing()               # sent by you
client.internet_document.parcels()                # both
client.internet_document.incoming(waiting=True)   # at the warehouse, ready
```

`waiting=True` keeps `TrackingStatusCode` 7 and 8, which mean the parcel sits at
the warehouse and waits for pickup.

The two lists are **not** supersets of each other. A waybill created through the
API can appear in `getDocumentList` and not in the phone-scoped list.

Credit: the `getIncomingDocumentsByPhone` approach comes from
[krasnoukhov/homeassistant-nova-poshta](https://github.com/krasnoukhov/homeassistant-nova-poshta),
which uses the same method to drive per-warehouse Home Assistant sensors.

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

`InternetDocument.save` creates a real ТТН. It is billable and awkward to
reverse.

**The mutating methods are unverified.** Their parameter requirements come from
other client libraries, not from live testing. Check them against the official
docs before you rely on them.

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
`InternetDocument.getDocumentList`, `ScanSheet.*`, and the `AdditionalService`
order lists.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

30 tests, all offline. Nothing in the suite touches the network.

## Licence

MIT.
