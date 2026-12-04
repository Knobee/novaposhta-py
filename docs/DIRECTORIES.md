# Nova Poshta directories: what is in them

A field reference for the five bulk directories this client caches. Written for
applications that want the data itself (geocoding, address validation,
location matching) and not only parcel tracking.

All counts and completeness figures were measured against the live endpoint on
**2026-08-20**. Nothing here is from memory.

Everything is keyed on `Ref` UUIDs, not names. Names collide constantly.

---

## Quick reference

| Directory | Method | Rows | Fields | Coordinates | Cache file |
|---|---|---:|---:|:---:|---|
| Settlements | `Address.getSettlements` | 26,774 | 34 | **yes** | `settlements.json` |
| Regions (raions) | `AddressGeneral.getSettlementCountryRegion` | 630 | 4 | via centre | not cached by default |
| Settlement areas | `AddressGeneral.getSettlementAreas` | 25 | 4 | no | not cached by default |
| Cities | `Address.getCities` | 11,134 | 20 | no | `cities.json` |
| Streets | `Address.getStreet` | per city | 4 | no | `streets-<name>-<hash>.json` |
| Warehouses | `Address.getWarehouses` | per city | 55 | **yes** | `warehouses-<hash>.json` |
| Areas | `Address.getAreas` | 25 | 4 | no | not cached by default |
| Message codes | `Common.getMessageCodeText` | 4,037 | 4 | no | `messagecodes.json` |

**Use `settlements`, not `cities`, for anything analytical.** See the comparison
below.

---

## How to load them

```python
from novaposhta import NovaPoshtaClient

client = NovaPoshtaClient()

settlements = client.address.settlements()        # cached 24 h
cities      = client.address.cities()             # cached 24 h
streets     = client.address.streets(city_ref, find_by_string="")
warehouses  = client.address.warehouses(city_ref) # cached per city
areas       = client.address.areas()
codes       = client.common.message_codes()       # cached 24 h
```

From the shell:

```bash
np call Address getSettlements '{}' --all
np cities Харків
np warehouses Львів
np call Address getStreet '{"CityRef":"<ref>","FindByString":"","Limit":"1000"}' --all
```

Or read the cache directly, with no dependency on this package:

```python
import glob, json, os
cache = os.path.expanduser("~/.cache/novaposhta")
settlements = json.load(open(os.path.join(cache, "settlements.json")))
streets = json.load(open(glob.glob(cache + "/streets-kharkiv-*.json")[0]))
```

Cache files whose query takes parameters carry a 10-character hash of those
parameters in the filename. Glob for them rather than build the name.

---

## `Address.getSettlements`: 26,774 rows, 34 fields

The richest directory, and the right default. Every row is one populated place.

### Identity

| Field | Example | Notes |
|---|---|---|
| `Ref` | `0e451e40-4b3a-11e4-…` | settlement Ref. **Not** a city Ref |
| `Description` | `Абазівка` | Ukrainian, bare name, no qualifier |
| `DescriptionRu` | `Абазовка` | Russian |
| `DescriptionTranslit` | `Abazivka` | Latin, Ukrainian-derived |

### Administrative hierarchy

| Field | Example | Notes |
|---|---|---|
| `Area` / `AreaDescription` | `Полтавська` | oblast. 24 distinct |
| `AreaDescriptionRu` | `Полтавская область` | note the suffix, unlike the Ukrainian |
| `AreaDescriptionTranslit` | `Poltavska` | |
| `Region` / `RegionsDescription` | `Полтавський` | raion. 539 distinct |
| `RegionsDescriptionRu` | `Полтавский р-н` | note the suffix |
| `RegionsDescriptionTranslit` | `Poltavskyi` | |
| `SettlementType` / `SettlementTypeDescription` | `село` | four values, see below |

### Geography and codes

| Field | Example | Notes |
|---|---|---|
| `Latitude` / `Longitude` | `49.605372000000000` | strings, not floats |
| `Index1` / `Index2` | `38715` | postal code range |
| `IndexCOATSU1` | `5324080101` | **legacy KOATUU**, not KATOTTG |

### Service flags

| Field | Meaning |
|---|---|
| `Warehouse` | `1` when the place has at least one branch. 10,862 of 26,774 |
| `AddressDeliveryAllowed` | boolean, courier delivery to an address |
| `Delivery1` … `Delivery7` | delivery on weekday 1–7, `1` or `0` |
| `RadiusHomeDelivery`, `RadiusExpressPickUp`, `RadiusDrop` | metres |
| `SpecialCashCheck` | integer flag |

### Completeness

| Field | Filled |
|---|---|
| `Latitude` / `Longitude` | 26,774 / 26,774 (100.0%) |
| `DescriptionTranslit` | 26,774 / 26,774 (100.0%) |
| `IndexCOATSU1` | 26,766 / 26,774 (99.97%) |
| `Index1` | 26,768 / 26,774 (99.98%) |
| `RegionsDescription` | 26,751 / 26,774 (99.9%) |

### Settlement types

| `SettlementTypeDescription` | Count | Share |
|---|---:|---:|
| село | 24,757 | 92.5% |
| селище | 991 | 3.7% |
| селище міського типу | 621 | 2.3% |
| **місто** | **405** | **1.5%** |

Type Refs are stable:

```
563ced10-f210-11e3-8c4a-0050568002cf  місто
563ced11-f210-11e3-8c4a-0050568002cf  селище міського типу
563ced12-f210-11e3-8c4a-0050568002cf  селище
563ced13-f210-11e3-8c4a-0050568002cf  село
```

### Name uniqueness: read this before you match on names

Measured across all 26,766 rows on 2026-12-04. Collisions counts the keys that
more than one row shares:

| Key | Distinct | Collisions |
|---|---:|---:|
| name | 16,436 | **3,074** |
| name + oblast | 22,833 | **2,354** |
| name + oblast + raion | 26,696 | 70 |
| **name + oblast + raion + type** | 26,755 | **11** |
| `IndexCOATSU1` alone | 26,739 | 19 |

`Олександрівка` appears 91 times across 20 oblasts, and `Михайлівка` 96 times.
Odesa oblast alone holds 10 settlements called `Новоселівка`. **Never match on
name alone.**

---

## `Address.getCities`: 11,134 rows, 20 fields

Despite the method name, a "city" here means **any place Nova Poshta delivers
to**. 91.8% of the rows are villages and only 3.6% are cities.

Use this directory only when you need a **city Ref**, which
`Address.getWarehouses` and `Address.getStreet` both require.

| Field | Example | Notes |
|---|---|---|
| `Ref` | `fc5f1e3c-928e-11e9-…` | **city Ref**, a different namespace |
| `Description` | `Абазівка (Полтавський р-н, Полтавська обл)` | see the warning below |
| `DescriptionRu` | `Абазовка (Полтавский р-н, Полтавская обл)` | 99.4% filled |
| `Area` / `AreaDescription` | `Полтавська` | 24 distinct |
| `SettlementType…` | `село` | same four values |
| `CityID` | `2667` | small integer, legacy id |
| `IsBranch` | `0` | `1` on only 150 rows. **Not** "has a warehouse" |
| `PreventEntryNewStreetsUser` | `0` | |
| `Delivery1` … `Delivery7` | | as above |

### The Description field is a qualified label, not a name

33.7% of `Description` values carry a parenthetical qualifier, and the format is
inconsistent:

```
Абрикосівка (Хмельницька обл.)
Абазівка (Полтавський р-н, Полтавська обл)          <- no period after обл
Авдіївка (Сосницький р-н., Чернігівська обл.)       <- stray period in р-н.
```

Do not parse that string. Use the structured `AreaDescription` field.

Strip the qualifier and 1,210 bare names collide.

### `getCities` versus `getSettlements`

| | `getCities` | `getSettlements` |
|---|:---:|:---:|
| Rows | 11,134 | 26,774 |
| Raion | no | **yes** |
| Coordinates | no | **yes** |
| Latin name | no | **yes** |
| KOATUU code | no | **yes** |
| Postal index | no | **yes** |
| Bare name in `Description` | **no** | yes |
| Ref accepted by `getWarehouses` | **yes** | no |

### The Ref namespaces do not join

Verified directly:

| Source | Overlap with `getAreas` Refs |
|---|---|
| `getCities.Area` | 24 of 25 |
| `getSettlements.Area` | **0 of 25** |

`getCities` and `getSettlements` use **completely separate** Ref sets for the
same oblasts, and there is no shared key between a settlement Ref and a city
Ref. Bridge the two by name plus oblast, or keep both directories.

Kyiv is the clearest example:

```
city Ref       8d5a980d-391c-11dd-90d9-001a92567626
settlement Ref e718a680-4b33-11e4-ab6d-005056801329
```

`Address.getWarehouses` wants the city Ref. `Address.searchSettlementStreets`
wants the settlement Ref.

---

## `Address.getStreet`: per city, 4 fields

Enumerates every street in one city. It needs a **city Ref**.

**An empty `FindByString` returns the whole list.** That is not documented
anywhere, and it is the only way to enumerate rather than search.

```bash
np call Address getStreet '{"CityRef":"db5c88e0-391c-11dd-90d9-001a92567626","FindByString":"","Limit":"1000"}' --all
```

| Field | Example | Notes |
|---|---|---|
| `Ref` | `1b1edc1e-e3ba-11e2-…` | unique. Zero duplicates in either city |
| `Description` | `1-го Травня` | the name **only**, with no type prefix |
| `StreetsType` | `майдан` | Ukrainian abbreviation |
| `StreetsTypeRef` | `Maidan` | stable English enum, not a UUID |

### Measured sizes

| City | Rows | Duplicate `Description` | Duplicate `Ref` |
|---|---:|---:|---:|
| Kharkiv | 2,812 | 212 | 0 |
| Kyiv | 2,825 | 102 | 0 |

A name repeats when the same name exists as both a `вул.` and a `пров.`, or
inside two different attached villages. **Key on `Ref`, not on `Description`.**

### `StreetsTypeRef` values observed

| Ref | Ukrainian | Kharkiv | Kyiv |
|---|---|---:|---:|
| `Street` | вул. | 1,466 | 2,092 |
| `Lane` | пров. | 850 | 517 |
| `Entrance` | в'їзд | 237 | 0 |
| `Passage` | проїзд | 93 | 10 |
| `Square` | площа | 17 | 53 |
| `Prospectus` | просп. | 23 | 39 |
| `Boulevard` | бульвар | 10 | 22 |
| `Quay` | набережна | 16 | 3 |
| `Highway` | шосе | 8 | 17 |
| `Lifting` | узвіз | 11 | 16 |
| `Line` | лінія | 0 | 18 |
| `Maidan` | майдан | 4 | 1 |
| `Road` | дорога | 1 | 4 |
| `Deadlock` | тупик | 2 | 4 |
| `Avenue` | алея | 0 | 3 |
| `Quarter` | квартал | 2 | 0 |
| `Cut` | проріз | 1 | 0 |
| `Microdistrict` | мікрорайон | 1 | 1 |

### The street list is not only streets

Four `StreetsTypeRef` values name **attached settlements**, not streets:

| Ref | Ukrainian | Kharkiv | Kyiv |
|---|---|---:|---:|
| `Village` | с. | 58 | 25 |
| `Settlement` | с-ще. | 10 | 0 |
| `SettlementOfCityType` | смт. | 1 | 0 |
| `City` | м. | 1 | 0 |

These are separate places that sit under the city Ref for delivery purposes.
**Filter them out if you want streets**, and treat them as settlements if you
are matching place names.

### What this directory does not have

No coordinates, no house numbers, no district, and no postal code. A street
Ref proves a name belongs to a city. It does not locate it inside the city.

---

## `Address.getWarehouses`: per city, 55 fields

Every branch and parcel locker in one city. It needs a **city Ref**.

The full directory is 53,781 rows across Ukraine. Fetch it per city.

### The fields most consumers want

| Field | Example |
|---|---|
| `Ref` | `1ec09d2e-e1c2-11e3-…` |
| `Number` | `1` |
| `Description` | `Відділення №1: вул. Городоцька, 359` |
| `DescriptionRu` | `Отделение №1: ул. Городоцкая, 359` |
| `ShortAddress` | `Львів, Городоцька, 359` |
| `Latitude` / `Longitude` | `49.8187541875`, `23.9214104104` |
| `PostalCodeUA` | postal code |
| `Phone` | `380800500609` |
| `Schedule` | opening hours per weekday |
| `CategoryOfWarehouse` | `Branch`, `Postomat`, … |
| `TypeOfWarehouse` | Ref into `Address.getWarehouseTypes` |
| `WarehouseStatus` | `Working`, and `WarehouseStatusDate` |

### Location fields

`CityRef`, `CityDescription`, `CityDescriptionRu`, `SettlementRef`,
`SettlementDescription`, `SettlementAreaDescription`,
`SettlementRegionsDescription`, `SettlementTypeDescription`, `RegionCity`,
`DistrictCode`, `WarehouseIndex`, `Location`.

Note that a warehouse row carries **both** a `CityRef` and a `SettlementRef`.
This is the one place the two namespaces appear side by side, so warehouses are
a usable bridge between them.

### Capacity and capability flags

`TotalMaxWeightAllowed`, `PlaceMaxWeightAllowed`, `MaxDeclaredCost`,
`SendingLimitationsOnDimensions`, `ReceivingLimitationsOnDimensions`,
`Reception`, `Delivery`, `InternationalShipping`, `PostFinance`,
`POSTerminal`, `PaymentAccess`, `CanGetMoneyTransfer`, `BicycleParking`,
`HasFittingRoom`, `HasMirror`, `GeneratorEnabled`, `OnlyReceivingParcel`,
`DenyToSelect`, `PostMachineType`, `SelfServiceWorkplacesCount`.

`GeneratorEnabled` matters in Ukraine. It marks a branch that keeps working
through a power cut.

---

## The region (raion) hierarchy: 630 rows

There **is** an official raion directory. It sits in the `AddressGeneral`
namespace, and it needs a **settlement**-namespace Area Ref.

```python
areas   = client.rows("AddressGeneral", "getSettlementAreas", {})          # 25
regions = client.rows("AddressGeneral", "getSettlementCountryRegion",
                      {"AreaRef": areas[0]["Ref"]})
```

Passing a `getAreas` Ref here returns `success: true` with **zero rows**, and no
error. That is the wrong namespace, and it is silent. Use
`getSettlementAreas`.

### `AddressGeneral.getSettlementAreas`: 25 rows

| Field | Example |
|---|---|
| `Ref` | `dcaad3d6-4b33-11e4-…`, settlement namespace |
| `Description` | `АРК` |
| `RegionType` | `область` |
| `AreasCenter` | settlement Ref of the oblast capital |

These Refs match `settlements.Area` exactly. `getAreas` Refs do not.

### `AddressGeneral.getSettlementCountryRegion`: 630 rows across the 25 areas

| Field | Example |
|---|---|
| `Ref` | `e4ae8c26-4b33-11e4-…` |
| `Description` | `Балаклійський` |
| `RegionType` | `район`, `міська рада`, `Міська територіальна гром` |
| `AreasCenter` | settlement Ref of the region centre |

| `RegionType` | Count |
|---|---:|
| район | 513 |
| міська рада | 116 |
| Міська територіальна гром | 1 |

**`RegionType` solves the level mixing.** `settlements.RegionsDescription` puts
raions and city councils in one field, so Kharkiv oblast shows both
`Лозівський` and `Лозівська`. This directory labels them: 27 район and 3
міська рада for that oblast.

**Every `settlements.Region` Ref appears here.** All 556 of them, with zero
orphans. The directory holds 630, so 74 regions have no settlements. Those are
Crimea and occupied areas.

**Crimea is present here.** 23 regions under `АРК`, although no Crimean
settlement exists in `getSettlements`.

**`AreasCenter` gives a region a point.** 563 of the 630 values resolve to a
settlement Ref, and that settlement carries coordinates.

```
Балаклійський   район   centre = Балаклія
Барський        район   centre = Бар  (49.07494, 27.68313)
```

---

## `Address.getAreas`: 25 rows, 4 fields

| Field | Example |
|---|---|
| `Ref` | `71508128-9b87-11de-822f-000c2965ae0e` |
| `Description` | `АРК` |
| `DescriptionRu` | `АРК` |
| `AreasCenter` | city Ref of the oblast capital |

25 oblasts including `АРК` for Crimea. **Both settlement directories cover only
24.** Neither holds a single Crimean row.

`AreasCenter` points into the **city** namespace.

---

## `Common.getMessageCodeText`: 4,037 rows, 4 fields

The dictionary that turns any `errorCode` or `warningCode` into readable text.
Fetch it once and decode locally.

| Field | Example |
|---|---|
| `MessageCode` | `20000100004` |
| `MessageText` | `User with email exists` |
| `MessageDescriptionRU` | Ukrainian text, despite the field name |
| `MessageDescriptionUA` | Ukrainian text |

`MessageText` is English. Both description fields hold Ukrainian, so the `RU`
suffix is wrong.

```bash
np codes 20000900767
# 20000900767: CityRef is not specified
```

---

## Caching and rate limits

Nova Poshta rate-limits bursts and answers `To many requests`. I hit it during
this survey.

This client caches to `~/.cache/novaposhta/` for 24 hours, pages at
`Limit=1000` with a 0.3 second pause, and retries twice with exponential
backoff on HTTP 429 and 5xx only. There is no retry loop that could hammer the
endpoint.

Cold costs, measured:

| Command | Requests | Time |
|---|---:|---:|
| `np cities` | 12 | ~10 s |
| `getSettlements --all` | 27 | ~27 s |
| Kharkiv streets | 3 | ~3 s |
| Lviv warehouses | 3 | ~3 s |

Later calls answer from disk in under 0.2 s. The API key never enters a cache
filename.

---

## Known limits of the data

**No Crimea.** `getAreas` lists 25 oblasts. Both settlement directories cover 24.

**Raions are pre-2020.** Kharkiv oblast lists 30 raions here. The 2020 reform
cut it to 7. Do not join `RegionsDescription` against a modern source without a
crosswalk.

**`RegionsDescription` mixes two levels.** Kharkiv oblast shows both
`Лозівський`, a raion, and `Лозівська`, a city council. That is the old KOATUU
level-2 layout, where cities of oblast significance sit beside raions. Join on
`Region` against `AddressGeneral.getSettlementCountryRegion` to get the
`RegionType` that tells the two apart.

**`IndexCOATSU1` is legacy KOATUU, not KATOTTG.** All 26,774 codes are 9 or 10
digits and none begin with `UA`. Ukraine replaced KOATUU with KATOTTG in 2021.

**Occupied and frontline places are missing.** Nova Poshta drops a settlement
when it stops delivery there. Донецьк, Луганськ, Липці, and Тишки are all
absent from `getSettlements`, although Маріуполь and Мелітополь are present.
Do not read absence as "this place does not exist".

**Some `DescriptionTranslit` values are simply wrong.** Three settlements in
Kharkiv oblast (Бражники, Горбані and Заїки) ship `DescriptionTranslit`
as `"Kharkiv"` instead of their own transliteration. A Latin lookup of
"Kharkiv" therefore returns four places. Do not trust that field alone.
Transliterate `Description` yourself and prefer that match.

**Some names are renamed and some are not.** `Красноград` appears as
`Берестин`, its 2024 name, while the raion is still `Красноградський`. The
vintage is mixed.

---

## A worked example: match a place name to a point

```python
import json, os, re, collections

cache = os.path.expanduser("~/.cache/novaposhta")
rows = json.load(open(os.path.join(cache, "settlements.json")))

# Index by Ukrainian, Russian, and Latin name. Names collide, so keep lists.
by_name = collections.defaultdict(list)
for row in rows:
    for field in ("Description", "DescriptionRu"):
        key = re.sub(r"\s*\(.*$", "", row.get(field) or "").strip().lower()
        if key:
            by_name[key].append(row)

RANK = {"місто": 0, "селище міського типу": 1, "селище": 2, "село": 3}

def find(name, oblast=None):
    """Return the best match. Constrain by oblast whenever you can."""
    candidates = by_name.get(name.strip().lower(), [])
    if oblast:
        narrowed = [r for r in candidates if r["AreaDescription"] == oblast]
        candidates = narrowed or candidates
    if not candidates:
        return None
    # A місто outranks a село when a name collides.
    return sorted(candidates,
                  key=lambda r: RANK.get(r["SettlementTypeDescription"], 9))[0]

hit = find("Золочів", oblast="Харківська")
print(hit["Description"], hit["RegionsDescription"],
      hit["Latitude"], hit["Longitude"])
# Золочів Золочівський 50.282899000000000 35.969658000000000
```

Without the oblast constraint, `Золочів` returns the Lviv oblast town, 53 km
from the Kharkiv one.
