"""Shared HTTP session + error type for third-party providers."""

from __future__ import annotations

import logging
import threading
import time

import requests
from django.conf import settings
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

log = logging.getLogger(__name__)
_local = threading.local()


class ProviderError(Exception):
    """A third-party API failed or returned something unusable."""

    def __init__(
        self,
        provider: str,
        message: str,
        status: int = 502,
        rate_limited: bool = False,
        http_status: int | None = None,
        body: dict | None = None,
    ):
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.message = message
        self.status = status  # status our API answers with
        self.rate_limited = rate_limited
        self.http_status = http_status  # status the provider answered with
        self.body = body or {}  # provider's JSON error body, when it sent one


def cfg(key: str):
    return settings.TRUCK_ROUTING[key]


def session() -> requests.Session:
    """One pooled session per thread (requests.Session isn't thread-safe)."""
    s = getattr(_local, "session", None)
    if s is None:
        s = requests.Session()
        # One quick retry only, and never sleep on Retry-After: a rate-limited
        # provider must fail fast with a clear message instead of hanging the request.
        retry = Retry(
            total=1,
            backoff_factor=0.3,
            status_forcelist=(500, 502, 503, 504),  # 429 is handled by the caller
            allowed_methods=frozenset({"GET", "POST"}),
            respect_retry_after_header=False,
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
    # (connect, read) timeouts; DNS + connect must be quick, reads may take longer.
    kwargs.setdefault("timeout", (cfg("HTTP_CONNECT_TIMEOUT_S"), cfg("HTTP_TIMEOUT_S")))
    started = time.perf_counter()
    try:
        resp = session().request(method, url, **kwargs)
    except requests.RequestException as exc:
        log.warning("%s request failed after %.1fs: %s", provider, time.perf_counter() - started, exc)
        raise ProviderError(provider, "service unreachable or too slow, please retry") from exc
    log.info("%s %s %s in %.2fs", provider, method, resp.status_code, time.perf_counter() - started)
    if resp.status_code >= 400:
        detail = resp.text[:300]
        log.warning("%s HTTP %s: %s", provider, resp.status_code, detail)
        if resp.status_code == 429:
            raise ProviderError(provider, "rate limit reached, please try again later", status=503, rate_limited=True)
        try:
            body = resp.json()
        except ValueError:
            body = None
        raise ProviderError(
            provider,
            f"HTTP {resp.status_code}: {detail}",
            status=502,
            http_status=resp.status_code,
            body=body if isinstance(body, dict) else None,
        )
    try:
        return resp.json()
    except ValueError as exc:
        raise ProviderError(provider, "invalid JSON response") from exc
