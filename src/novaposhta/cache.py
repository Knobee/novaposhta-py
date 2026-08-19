"""On-disk cache for the large, slow-moving directories.

Nova Poshta rate-limits repeated full-directory pulls. The city, settlement,
warehouse, and message-code directories hold tens of thousands of rows and
change slowly, so the client stores them locally and reuses them for a day.
"""

import hashlib
import json
import os
import time

DEFAULT_CACHE_DIR = "~/.cache/novaposhta"
DEFAULT_TTL_SECONDS = 24 * 60 * 60


class DirectoryCache:
    """A flat directory of JSON files, one per cached directory."""

    def __init__(self, path=DEFAULT_CACHE_DIR, ttl=DEFAULT_TTL_SECONDS):
        self.path = os.path.expanduser(path)
        self.ttl = ttl

    def file_for(self, name, key_parts=None):
        """Build a cache file path.

        The API key never enters the name. Only the query shape does.
        """
        suffix = ""
        if key_parts:
            blob = json.dumps(key_parts, sort_keys=True, ensure_ascii=False)
            suffix = "-" + hashlib.sha1(blob.encode("utf-8")).hexdigest()[:10]
        return os.path.join(self.path, "%s%s.json" % (name, suffix))

    def age(self, name, key_parts=None):
        """Return the cache age in seconds, or None when absent."""
        try:
            return time.time() - os.path.getmtime(self.file_for(name, key_parts))
        except OSError:
            return None

    def load(self, name, key_parts=None):
        """Return cached rows, or None when missing or stale."""
        age = self.age(name, key_parts)
        if age is None or age > self.ttl:
            return None
        try:
            with open(self.file_for(name, key_parts), "r", encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, json.JSONDecodeError):
            return None

    def store(self, name, rows, key_parts=None):
        """Write rows atomically, so a crash never leaves a partial file."""
        os.makedirs(self.path, exist_ok=True)
        target = self.file_for(name, key_parts)
        temporary = target + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(rows, handle, ensure_ascii=False)
        os.replace(temporary, target)
        return target

    def entries(self):
        """List the cache files with size, age, and freshness."""
        if not os.path.isdir(self.path):
            return []
        listing = []
        for name in sorted(os.listdir(self.path)):
            if not name.endswith(".json"):
                continue
            full = os.path.join(self.path, name)
            age = time.time() - os.path.getmtime(full)
            listing.append({
                "name": name,
                "bytes": os.path.getsize(full),
                "age_seconds": age,
                "fresh": age <= self.ttl,
            })
        return listing

    def clear(self):
        """Delete every cache file. Return how many went away."""
        if not os.path.isdir(self.path):
            return 0
        removed = 0
        for name in os.listdir(self.path):
            if name.endswith(".json"):
                os.remove(os.path.join(self.path, name))
                removed += 1
        return removed
