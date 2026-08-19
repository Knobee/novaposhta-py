"""A Nova Poshta API client for Python. Standard library only.

    from novaposhta import NovaPoshtaClient

    client = NovaPoshtaClient()            # key from the environment or .env
    for parcel in client.internet_document.incoming():
        print(parcel["Number"], parcel["TrackingStatusName"])

The API has one endpoint and one request shape. Three details bite newcomers.
A failed call still returns HTTP 200, so check success and never the status
code. A successful call can still carry warnings, because the API coerces bad
input instead of rejecting it. Type strictness differs between methods, so the
client sends every methodProperties value as a string.
"""

from .cache import DirectoryCache
from .client import NovaPoshtaClient, extract_records, stringify
from .credentials import redact, resolve_api_key, resolve_phone
from .errors import ApiError, ConfigError, NetworkError, NovaPoshtaError
from .models import (
    KHARKIV_CITY_REF,
    KYIV_CITY_REF,
    KYIV_SETTLEMENT_REF,
    LVIV_CITY_REF,
    ODESA_CITY_REF,
    WAITING_STATUS_CODES,
    describe,
    is_ref,
)

__version__ = "1.0.0"

__all__ = [
    "NovaPoshtaClient",
    "DirectoryCache",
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
    "KYIV_CITY_REF",
    "KHARKIV_CITY_REF",
    "LVIV_CITY_REF",
    "ODESA_CITY_REF",
    "KYIV_SETTLEMENT_REF",
    "WAITING_STATUS_CODES",
    "__version__",
]
