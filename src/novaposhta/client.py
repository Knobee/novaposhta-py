"""Transport for the Nova Poshta v2.0 JSON API.

The API has one endpoint and one request shape. There is no REST routing and
no auth header. The key rides in the request body.
"""

import json
import sys
import time
import urllib.error
import urllib.request

from .cache import DEFAULT_CACHE_DIR, DEFAULT_TTL_SECONDS, DirectoryCache
from .credentials import (
    redact,
    resolve_api_key,
    resolve_cache_dir,
    resolve_cache_ttl_hours,
    resolve_phone,
)
from .errors import ApiError, ConfigError, NetworkError

API_URL = "https://api.novaposhta.ua/v2.0/json/"
USER_AGENT = "novaposhta-py/1.0 (+stdlib urllib)"

REQUEST_TIMEOUT = 45
PAGE_LIMIT = 1000
PAGE_DELAY_SECONDS = 0.3
RETRY_ATTEMPTS = 2
RETRY_BACKOFF_SECONDS = 2.0
RETRY_STATUS_CODES = (429, 500, 502, 503, 504)
# Nova Poshta's own rate limit wants a longer pause than a transport failure.
RATE_LIMIT_BACKOFF_SECONDS = 10.0

# The two shapes that nest their rows one level below data.
# searchSettlements and searchSettlementStreets use Addresses.
# getIncomingDocumentsByPhone uses result.
NESTED_ROW_FIELDS = ("Addresses", "result")


def stringify(value):
    """Coerce every scalar in methodProperties to a string.

    Type strictness differs between methods. Address.getCities rejects an
    integer Page with "Page is invalid format". Address.getSettlements accepts
    one. Strings satisfy both, so the client sends strings everywhere.
    """
    if isinstance(value, dict):
        return {key: stringify(item) for key, item in value.items()}
    if isinstance(value, list):
        return [stringify(item) for item in value]
    if isinstance(value, bool):
        return "1" if value else "0"
    if value is None:
        return ""
    return str(value)


def extract_records(envelope):
    """Return (rows, total_count) for any of the three response shapes.

    Most methods return a flat data list, with the pagination total in
    info.totalCount rather than in data. Two families nest their rows one
    level deeper. This handles all of them.
    """
    data = envelope.get("data") or []
    info = envelope.get("info")
    # Most methods send info as an object; getDocumentsEWMovement sends a list
    total = info.get("totalCount") if isinstance(info, dict) else None
    if len(data) == 1 and isinstance(data[0], dict):
        for field in NESTED_ROW_FIELDS:
            rows = data[0].get(field)
            if isinstance(rows, list):
                if total is None:
                    total = data[0].get("TotalCount", len(rows))
                return rows, total
    if total is None:
        total = len(data)
    return data, total


class NovaPoshtaClient:
    """A client for one Nova Poshta account.

    Read-only calls are safe to make freely. Mutating calls go through the
    same call method, so the caller decides when to send them.
    """

    def __init__(self, api_key=None, phone=None, env_paths=None,
                 cache_dir=None, cache_ttl=None,
                 timeout=REQUEST_TIMEOUT, page_limit=PAGE_LIMIT,
                 page_delay=PAGE_DELAY_SECONDS, retries=RETRY_ATTEMPTS,
                 warning_handler=None, url=API_URL, opener=None):
        self.api_key = api_key if api_key is not None else resolve_api_key(env_paths)
        self.phone = phone if phone is not None else resolve_phone(env_paths)
        self.url = url
        self.timeout = timeout
        self.page_limit = page_limit
        self.page_delay = page_delay
        self.retries = retries
        # An explicit argument wins. Otherwise read the environment or a
        # .env file, and fall back to the package default.
        if cache_dir is None:
            cache_dir = resolve_cache_dir(env_paths, DEFAULT_CACHE_DIR)
        if cache_ttl is None:
            hours = resolve_cache_ttl_hours(env_paths)
            cache_ttl = (hours * 3600) if hours else DEFAULT_TTL_SECONDS
        self.cache = DirectoryCache(cache_dir, cache_ttl)
        # Derived views are built in memory from the cached directories, not
        # stored. A stored derivative would need its own staleness rule
        # against two inputs, and it rebuilds in under a second.
        self._derived = {}
        self.warning_handler = (
            warning_handler if warning_handler is not None else _default_warning_handler
        )
        self._opener = opener or urllib.request.urlopen
        self._namespaces = {}

    # -- credentials ----------------------------------------------------

    def require_key(self):
        """Raise when no key is configured. Never print the key itself."""
        if not self.api_key:
            raise ConfigError(
                "No API key. Set NOVAPOSHTA_API_KEY or NP_API_KEY in the "
                "environment, or put it in a .env file."
            )
        return self.api_key

    # -- transport ------------------------------------------------------

    def build_body(self, model, method, properties=None):
        """Build the request body. Every request has this exact shape."""
        return {
            "apiKey": self.api_key,
            "modelName": model,
            "calledMethod": method,
            "methodProperties": stringify(properties or {}),
        }

    def preview(self, model, method, properties=None):
        """Return the request body as text, with the key masked.

        Use this before a mutating call, so a human can review what goes out.
        """
        body = self.build_body(model, method, properties)
        return redact(json.dumps(body, ensure_ascii=False, indent=2))

    def call(self, model, method, properties=None, quiet=False):
        """Send one request and return the envelope.

        Raise ApiError when success is false. Nova Poshta answers HTTP 200
        even for a failure, so the status code proves nothing.
        """
        payload = json.dumps(
            self.build_body(model, method, properties), ensure_ascii=False
        ).encode("utf-8")
        request = urllib.request.Request(
            self.url,
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
            method="POST",
        )
        for attempt in range(self.retries + 1):
            raw = self._send_with_retry(request)
            try:
                envelope = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise NetworkError("response is not JSON: %s" % error)
            if envelope.get("success"):
                break
            error = ApiError(
                model, method, envelope.get("errors"), envelope.get("errorCodes")
            )
            # The rate limit arrives as success: false over HTTP 200, not as 429
            if not error.is_rate_limited or attempt == self.retries:
                raise error
            self._backoff(attempt, "rate limited", RATE_LIMIT_BACKOFF_SECONDS)

        warnings = envelope.get("warnings") or []
        if warnings and not quiet and self.warning_handler:
            for warning in warnings:
                self.warning_handler(model, method, warning)
        return envelope

    def _send_with_retry(self, request):
        raw = None
        for attempt in range(self.retries + 1):
            try:
                with self._opener(request, timeout=self.timeout) as response:
                    return response.read()
            except urllib.error.HTTPError as error:
                raw = error.read()
                if raw:
                    return raw
                if error.code in RETRY_STATUS_CODES and attempt < self.retries:
                    self._backoff(attempt, "HTTP %s" % error.code)
                    continue
                raise NetworkError("HTTP %s from %s" % (error.code, self.url))
            except (urllib.error.URLError, TimeoutError) as error:
                if attempt < self.retries:
                    self._backoff(attempt, "network failure")
                    continue
                reason = getattr(error, "reason", error)
                raise NetworkError("network failure: %s" % reason)
        if raw is None:
            raise NetworkError("no response from %s" % self.url)
        return raw

    def _backoff(self, attempt, reason, base_seconds=RETRY_BACKOFF_SECONDS):
        pause = base_seconds * (2 ** attempt)
        if self.warning_handler:
            self.warning_handler("transport", "retry",
                                 "%s, retry in %.1f s" % (reason, pause))
        time.sleep(pause)

    # -- convenience over call -------------------------------------------

    def records(self, model, method, properties=None, quiet=False):
        """Call a method and return (rows, total_count)."""
        return extract_records(self.call(model, method, properties, quiet=quiet))

    def rows(self, model, method, properties=None, quiet=False):
        """Call a method and return only the rows."""
        return self.records(model, method, properties, quiet=quiet)[0]

    def paged(self, model, method, properties=None, limit=None,
              max_records=None, on_page=None):
        """Walk every page of a directory method and return all rows.

        A polite delay sits between pages, because a full directory pull is
        many requests and Nova Poshta rate-limits bursts.
        """
        limit = limit or self.page_limit
        collected = []
        page = 1
        while True:
            merged = dict(properties or {})
            merged["Page"] = str(page)
            merged["Limit"] = str(limit)
            rows, total = self.records(model, method, merged, quiet=True)
            collected.extend(rows)
            if on_page:
                on_page(page, len(rows), len(collected), total)
            if max_records is not None and len(collected) >= max_records:
                return collected[:max_records]
            if len(rows) < limit:
                return collected
            if isinstance(total, int) and len(collected) >= total:
                return collected
            page += 1
            time.sleep(self.page_delay)

    def cached_directory(self, name, model, method, properties=None,
                         refresh=False, on_page=None, paged=True):
        """Return a full directory, from disk when the cache is fresh.

        Set paged=False for a method that returns everything in one response
        and rejects or ignores Page and Limit.
        """
        key_parts = properties or None
        if not refresh:
            rows = self.cache.load(name, key_parts)
            if rows is not None:
                return rows
        if paged:
            rows = self.paged(model, method, properties, on_page=on_page)
        else:
            rows = self.rows(model, method, properties, quiet=True)
        self.cache.store(name, rows, key_parts)
        return rows

    # -- namespaces -------------------------------------------------------

    def _namespace(self, factory):
        key = factory.__name__
        if key not in self._namespaces:
            self._namespaces[key] = factory(self)
        return self._namespaces[key]

    @property
    def common(self):
        from .models import Common
        return self._namespace(Common)

    @property
    def address(self):
        from .models import Address
        return self._namespace(Address)

    @property
    def tracking(self):
        from .models import TrackingDocument
        return self._namespace(TrackingDocument)

    @property
    def internet_document(self):
        from .models import InternetDocument
        return self._namespace(InternetDocument)

    @property
    def loyalty_user(self):
        from .models import LoyaltyUser
        return self._namespace(LoyaltyUser)

    @property
    def address_general(self):
        from .models import AddressGeneral
        return self._namespace(AddressGeneral)

    @property
    def geo(self):
        from .geo import GeoIndex
        if "GeoIndex" not in self._namespaces:
            self._namespaces["GeoIndex"] = GeoIndex(self)
        return self._namespaces["GeoIndex"]

    @property
    def counterparty(self):
        from .models import Counterparty
        return self._namespace(Counterparty)

    @property
    def additional_service(self):
        from .models import AdditionalService
        return self._namespace(AdditionalService)


def _default_warning_handler(model, method, warning):
    """Send warnings to stderr, so a piped stdout stays clean.

    The API silently coerces bad input rather than rejecting it. Sending
    CargoType Cargo with a 1 kg parcel returns success plus the warning
    "CargoType is changed to Parcel". A caller who ignores warnings can quote
    a price for a shipment class they never asked for.
    """
    print("WARNING %s.%s: %s" % (model, method, warning), file=sys.stderr)
