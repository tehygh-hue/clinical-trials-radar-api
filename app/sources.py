"""Official ClinicalTrials.gov API v2 client — fetch + TTL cache.

One public, free, keyless source (U.S. National Library of Medicine, public domain):

  * ClinicalTrials.gov API v2   GET https://clinicaltrials.gov/api/v2/studies
                                Study-registry search with structured Essie filters
                                (`filter.advanced=AREA[...]`), field selection, cursor paging
                                (`pageToken`) and `countTotal`.

No API key, no login, no scraping. Nothing is stored; responses are cached in-process for
a short TTL to keep repeated calls and page walks fast.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any

import httpx

USER_AGENT = "clinical-trials-compliance-radar-api/1.0 (+https://api.market)"
CT_STUDIES_URL = "https://clinicaltrials.gov/api/v2/studies"

_MISSING = object()


class SourceError(Exception):
    """The ClinicalTrials.gov API failed or returned an unusable response."""


class UpstreamInputError(ValueError):
    """The ClinicalTrials.gov API explicitly rejected a query parameter (HTTP 400)."""


class TTLCache:
    """Tiny thread-safe in-process cache with per-entry expiry."""

    def __init__(self) -> None:
        self._data: dict[Any, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: Any) -> Any:
        with self._lock:
            item = self._data.get(key)
            if item is None:
                return _MISSING
            expires_at, value = item
            if expires_at <= time.monotonic():
                self._data.pop(key, None)
                return _MISSING
            return value

    def set(self, key: Any, value: Any, ttl: float) -> None:
        if ttl <= 0:
            return
        with self._lock:
            self._data[key] = (time.monotonic() + ttl, value)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


_CACHE = TTLCache()


def clear_cache() -> None:
    _CACHE.clear()


def _short_error(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        if isinstance(body, dict):
            for key in ("message", "error", "detail"):
                if body.get(key):
                    return str(body[key])[:300]
            return str(body)[:300]
        return str(body)[:300]
    except ValueError:
        return (resp.text or "").strip()[:300]


class SourceClient:
    """httpx-backed client for the ClinicalTrials.gov studies API (v2)."""

    def __init__(self, http: httpx.Client, cache: TTLCache | None = None) -> None:
        self.http = http
        self.cache = cache if cache is not None else _CACHE
        self._lock = threading.Lock()
        self.requests = 0  # upstream HTTP calls actually sent
        self.cache_hits = 0
        self.errors = 0
        self.retries = 0

    def studies(self, params: list[tuple[str, str]]) -> dict[str, Any]:
        """GET /api/v2/studies with caching and retry/backoff on 429/5xx.

        Returns the raw JSON object: ``studies`` (list of study records), ``nextPageToken``
        (cursor for the next page, when present) and ``totalCount`` (when ``countTotal=true``).
        """
        key = ("studies", tuple(sorted(params)))
        cached = self.cache.get(key)
        if cached is not _MISSING:
            with self._lock:
                self.cache_hits += 1
            return cached

        attempts = 3
        last_error = ""
        for attempt in range(1, attempts + 1):
            try:
                resp = self.http.get(CT_STUDIES_URL, params=params)
            except httpx.HTTPError as exc:
                with self._lock:
                    self.errors += 1
                last_error = f"{exc.__class__.__name__}: {exc}"
                if attempt < attempts:
                    with self._lock:
                        self.retries += 1
                    time.sleep(0.2 * attempt)
                    continue
                raise SourceError(f"ClinicalTrials.gov API request failed: {last_error}") from exc

            with self._lock:
                self.requests += 1
            status = resp.status_code

            if status == 200:
                try:
                    data = resp.json()
                except ValueError as exc:
                    with self._lock:
                        self.errors += 1
                    raise SourceError("ClinicalTrials.gov API returned invalid JSON.") from exc
                if not isinstance(data, dict) or not isinstance(data.get("studies"), list):
                    with self._lock:
                        self.errors += 1
                    raise SourceError("ClinicalTrials.gov API returned an unexpected response shape.")
                self.cache.set(key, data, _env_float("CACHE_TTL_SECONDS", 300.0))
                return data

            if status == 400:
                # The API tells us exactly which filter/field it rejected (plain text).
                with self._lock:
                    self.errors += 1
                raise UpstreamInputError(f"ClinicalTrials.gov API rejected the query: {_short_error(resp)}")

            if status == 429 or status >= 500:
                with self._lock:
                    self.errors += 1
                last_error = f"HTTP {status}: {_short_error(resp)}"
                if attempt < attempts:
                    with self._lock:
                        self.retries += 1
                    retry_after = resp.headers.get("Retry-After")
                    wait = 0.3 * attempt
                    if retry_after:
                        try:
                            wait = min(2.0, float(retry_after))
                        except ValueError:
                            pass
                    time.sleep(max(0.1, wait))
                    continue
                raise SourceError(f"ClinicalTrials.gov API is unavailable (HTTP {status}): {_short_error(resp)}")

            with self._lock:
                self.errors += 1
            raise SourceError(f"ClinicalTrials.gov API returned HTTP {status}: {_short_error(resp)}")

        raise SourceError(f"ClinicalTrials.gov API request failed: {last_error}")
