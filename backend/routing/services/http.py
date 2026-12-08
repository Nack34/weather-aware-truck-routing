"""Shared HTTP session + error type for third-party providers."""

from __future__ import annotations

import logging
import threading

import requests
from django.conf import settings
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger(__name__)
_local = threading.local()


class ProviderError(Exception):
    """A third-party API failed or returned something unusable."""

    def __init__(self, provider: str, message: str, status: int = 502):
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.message = message
        self.status = status


def cfg(key: str):
    return settings.TRUCK_ROUTING[key]


def session() -> requests.Session:
    """One pooled session per thread (requests.Session isn't thread-safe)."""
    s = getattr(_local, "session", None)
    if s is None:
        s = requests.Session()
        retry = Retry(
            total=2,
            backoff_factor=0.4,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET", "POST"}),
            respect_retry_after_header=True,
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=8, pool_maxsize=16)
        s.mount("https://", adapter)
        s.mount("http://", adapter)
        s.headers["User-Agent"] = cfg("USER_AGENT")
        _local.session = s
    return s


def get_json(provider: str, url: str, **kwargs) -> dict | list:
    return _request(provider, "GET", url, **kwargs)


def post_json(provider: str, url: str, **kwargs) -> dict | list:
    return _request(provider, "POST", url, **kwargs)


def _request(provider: str, method: str, url: str, **kwargs):
    kwargs.setdefault("timeout", cfg("HTTP_TIMEOUT_S"))
    try:
        resp = session().request(method, url, **kwargs)
    except requests.RequestException as exc:
        log.warning("%s request failed: %s", provider, exc)
        raise ProviderError(provider, "service unreachable, please retry") from exc
    if resp.status_code >= 400:
        detail = resp.text[:300]
        log.warning("%s HTTP %s: %s", provider, resp.status_code, detail)
        raise ProviderError(provider, f"HTTP {resp.status_code}: {detail}", status=502)
    try:
        return resp.json()
    except ValueError as exc:
        raise ProviderError(provider, "invalid JSON response") from exc
