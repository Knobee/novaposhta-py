"""Credential lookup. The key never appears in a log line or a file path."""

import os
import re

API_KEY_NAMES = ("NOVAPOSHTA_API_KEY", "NP_API_KEY")
PHONE_NAMES = ("NOVAPOSHTA_PHONE", "NP_PHONE")
CACHE_DIR_NAMES = ("NOVAPOSHTA_CACHE_DIR", "NP_CACHE_DIR")
CACHE_TTL_NAMES = ("NOVAPOSHTA_CACHE_TTL_HOURS", "NP_CACHE_TTL_HOURS")

DEFAULT_ENV_PATHS = (
    "~/.novaposhta.env",
    "~/novaposhta/.env",
    "./.env",
)

_ASSIGNMENT = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
_API_KEY_IN_JSON = re.compile(r'("apiKey"\s*:\s*")[^"]*(")')


def read_env_file(path):
    """Parse a .env file into a dict. Return an empty dict when unreadable."""
    variables = {}
    try:
        with open(os.path.expanduser(path), "r", encoding="utf-8") as handle:
            lines = handle.readlines()
    except OSError:
        return variables
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = _ASSIGNMENT.match(line)
        if not match:
            continue
        value = match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        variables[match.group(1)] = value
    return variables


def _lookup(names, env_paths):
    for name in names:
        value = os.environ.get(name, "").strip()
        if value:
            return value
    for path in env_paths or DEFAULT_ENV_PATHS:
        variables = read_env_file(path)
        for name in names:
            value = variables.get(name, "").strip()
            if value:
                return value
    return ""


def resolve_api_key(env_paths=None):
    """Return the API key from the environment or a .env file."""
    return _lookup(API_KEY_NAMES, env_paths)


def resolve_phone(env_paths=None):
    """Return the account phone. It is optional."""
    return _lookup(PHONE_NAMES, env_paths)


def resolve_cache_dir(env_paths=None, default=None):
    """Return where the directory cache lives.

    The directories are large — about 15 MB — so a deployment may want them
    on a different volume, or shared between processes.
    """
    value = _lookup(CACHE_DIR_NAMES, env_paths)
    return os.path.expanduser(value) if value else default


def resolve_cache_ttl_hours(env_paths=None, default=None):
    """Return the cache lifetime in hours, or the default when unset."""
    value = _lookup(CACHE_TTL_NAMES, env_paths)
    if not value:
        return default
    try:
        hours = float(value)
    except ValueError:
        return default
    return hours if hours > 0 else default


def redact(text):
    """Mask an apiKey value inside a JSON string, for safe display."""
    return _API_KEY_IN_JSON.sub(r"\1***REDACTED***\2", text)
