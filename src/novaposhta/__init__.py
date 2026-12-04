"""A Nova Poshta API client for Python. Standard library only.

    from novaposhta import NovaPoshtaClient

    client = NovaPoshtaClient()            # key from the environment or .env
    for parcel in client.internet_document.incoming():
        print(parcel["Number"], parcel["TrackingStatusName"])

There is also a derived layer over the cached directories, which needs no
network at all once the cache is warm:

    for km, place in client.geo.nearest(49.9935, 36.2304, limit=3):
        print(km, place["name"], place["raion"], place["raion_type"])

The API has one endpoint and one request shape. Three details bite newcomers.
A failed call still returns HTTP 200, so check success and never the status
code. A successful call can still carry warnings, because the API coerces bad
input instead of rejecting it. Type strictness differs between methods, so the
client sends every methodProperties value as a string.
"""

from .cache import DirectoryCache
from .client import NovaPoshtaClient, extract_records, stringify
from .geo import GeoIndex, haversine_km
from .matching import SettlementMatcher, fold, fold_any, to_latin
from .credentials import (
    redact,
    resolve_api_key,
    resolve_cache_dir,
    resolve_cache_ttl_hours,
    resolve_phone,
)
from .errors import ApiError, ConfigError, NetworkError, NovaPoshtaError
from .models import (
    KHARKIV_CITY_REF,
    KYIV_CITY_REF,
    KYIV_SETTLEMENT_REF,
    LVIV_CITY_REF,
    ODESA_CITY_REF,
    CREATED_STATE_ID,
    IN_TRANSIT_STATUS_CODES,
    PACKAGING,
    RECEIVED_STATUS_CODES,
    WAITING_STATUS_CODES,
    describe,
    is_ref,
    status_group,
)
from .texts import event_text, status_text

__version__ = "1.1.0"

__all__ = [
    "NovaPoshtaClient",
    "DirectoryCache",
    "GeoIndex",
    "SettlementMatcher",
    "fold",
    "fold_any",
    "to_latin",
    "haversine_km",
    "NovaPoshtaError",
    "ApiError",
    "ConfigError",
    "NetworkError",
    "extract_records",
    "stringify",
    "describe",
    "is_ref",
    "redact",
    "resolve_api_key",
    "resolve_phone",
    "resolve_cache_dir",
    "resolve_cache_ttl_hours",
    "KYIV_CITY_REF",
    "KHARKIV_CITY_REF",
    "LVIV_CITY_REF",
    "ODESA_CITY_REF",
    "KYIV_SETTLEMENT_REF",
    "IN_TRANSIT_STATUS_CODES",
    "WAITING_STATUS_CODES",
    "RECEIVED_STATUS_CODES",
    "CREATED_STATE_ID",
    "PACKAGING",
    "status_group",
    "status_text",
    "event_text",
    "__version__",
]
