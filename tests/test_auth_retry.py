"""Offline unit tests: a tool resets a stale cached Garmin client once and retries.

No network. Run with:  python -m pytest tests
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from garmin_connect_mcp import app, auth  # noqa: E402


class GarminConnectAuthenticationError(Exception):
    """Same class name garminconnect raises; matched by name."""


class GarminConnectConnectionError(Exception):
    pass


@pytest.fixture(autouse=True)
def _no_registration(monkeypatch):
    # Wrap only; do not add test functions to the real server's tool list.
    monkeypatch.setattr(app, "_register_tool", lambda *a, **k: (lambda fn: fn))


def _tool(fn):
    return app.mcp.tool()(fn)


def test_retries_once_after_auth_error(monkeypatch):
    monkeypatch.setattr(auth, "_client", object())
    calls = []

    def flaky():
        calls.append(auth._client)
        if len(calls) == 1:
            raise GarminConnectAuthenticationError("token refresh rejected")
        return {"ok": True}

    wrapped = _tool(flaky)
    assert wrapped() == {"ok": True}
    assert len(calls) == 2
    assert auth._client is None  # reset, so the retry builds a fresh client


def test_401_connection_error_counts_as_auth_failure(monkeypatch):
    monkeypatch.setattr(auth, "_client", object())
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise GarminConnectConnectionError("API Error 401")
        return {"ok": True}

    assert _tool(flaky)() == {"ok": True}


def test_other_errors_are_not_retried(monkeypatch):
    monkeypatch.setattr(auth, "_client", object())
    calls = []

    def broken():
        calls.append(1)
        raise ValueError("boom")

    with pytest.raises(ValueError):
        _tool(broken)()
    assert len(calls) == 1


def test_no_retry_without_cached_client(monkeypatch):
    monkeypatch.setattr(auth, "_client", None)
    calls = []

    def failing():
        calls.append(1)
        raise GarminConnectAuthenticationError("wrong password")

    with pytest.raises(GarminConnectAuthenticationError):
        _tool(failing)()
    assert len(calls) == 1
