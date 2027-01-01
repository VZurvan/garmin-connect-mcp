"""Shared FastMCP instance, logging and .env loading."""
from __future__ import annotations

import logging
import os
import sys


# Light startup imports only: mcp + dotenv (~10 MB).
# Heavy libraries (garminconnect, curl_cffi) are imported lazily
# inside _get_client(), so when Claude Desktop spawns the server but the
# user is not actively asking for Garmin data, the process stays small.
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv()

# Defensive: if the .env file was saved with a UTF-8 BOM (PowerShell 5.1's
# Set-Content -Encoding utf8 does this), python-dotenv reads the first key
# as "\ufeffGARMIN_EMAIL" instead of "GARMIN_EMAIL", making it invisible to
# os.environ.get("GARMIN_EMAIL"). Alias any BOM-prefixed keys to their
# clean counterparts so the rest of the code can stay BOM-agnostic.
for _key in list(os.environ.keys()):
    if _key.startswith("\ufeff"):
        os.environ.setdefault(_key.lstrip("\ufeff"), os.environ[_key])

logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("garmin-mcp")

mcp = FastMCP("garmin")


# ---------------------------------------------------------------------------
# Stale login self-healing
# ---------------------------------------------------------------------------
# The Garmin client is cached for the life of the server (auth._client). When
# Garmin revokes its tokens while the server runs (for example because another
# program refreshed the shared token store in ~/.garminconnect), every call
# fails with "API Error 401" until a restart, and the auto fallback to the
# personal API key never happens. Every tool therefore resets the cached client
# once on such an error and retries: the retry re-reads the token store, or
# falls back to the personal API key in auto mode.

import functools  # noqa: E402

_AUTH_FAILURE_NAMES = {"GarminConnectAuthenticationError"}


def _is_auth_failure(e: BaseException) -> bool:
    name = type(e).__name__
    if name in _AUTH_FAILURE_NAMES:
        return True
    return name == "GarminConnectConnectionError" and "401" in str(e)


_register_tool = mcp.tool


def _tool_with_auth_retry(*dargs, **dkwargs):
    register = _register_tool(*dargs, **dkwargs)

    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except Exception as e:
                from . import auth  # lazy: auth imports this module

                if not _is_auth_failure(e) or auth._client is None:
                    raise
                log.warning(
                    "Garmin rejected the cached login (%s); resetting the "
                    "client and retrying once",
                    type(e).__name__,
                )
                auth._client = None
                return fn(*args, **kwargs)

        return register(wrapper)

    return decorator


mcp.tool = _tool_with_auth_retry
