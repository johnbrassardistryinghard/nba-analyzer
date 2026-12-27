"""Shared fetch layer: per-source token-bucket rate limits, retries with
exponential backoff + jitter, and a disk cache keyed on
(source, endpoint, params, date).

Every network call in the project goes through `Fetcher.cached`, which is what
makes "a second run the same day makes zero network calls" true.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import polars as pl
import requests

from nba import paths
from nba.config import SourceCfg, load_sources

log = logging.getLogger(__name__)


class CacheMiss(RuntimeError):
    """Raised in offline mode when a request is not cached."""


class IncompletePage(RuntimeError):
    """The server answered 200 but the payload failed the caller's `valid` check (Dec 27: BBRef served its
    advanced and per-game pages without the stats table). Retried like a timeout; never cached."""


class TokenBucket:
    """Classic token bucket: `rate` tokens/second, capacity `burst`."""

    def __init__(self, requests_per_minute: float, burst: int = 1,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.rate = requests_per_minute / 60.0
        self.capacity = max(1, burst)
        self.tokens = float(self.capacity)
        self._clock = clock
        self._sleep = sleep
        self._last = clock()
        self._lock = threading.Lock()

    def acquire(self) -> float:
        """Block until a token is available; return seconds waited."""
        with self._lock:
            now = self._clock()
            self.tokens = min(self.capacity, self.tokens + (now - self._last) * self.rate)
            self._last = now
            waited = 0.0
            if self.tokens < 1:
                waited = (1 - self.tokens) / self.rate
                self._sleep(waited)
                self.tokens = 1.0
                self._last = self._clock()
            self.tokens -= 1
            return waited


def cache_key(source: str, endpoint: str, params: dict[str, Any], date: dt.date) -> str:
    blob = json.dumps({"s": source, "e": endpoint, "p": params, "d": date.isoformat()},
                      sort_keys=True, default=str)
    return hashlib.sha1(blob.encode()).hexdigest()[:16]


@dataclass
class FetchStats:
    network_calls: int = 0
    cache_hits: int = 0
    errors: list[str] = field(default_factory=list)


RETRYABLE_4XX = (408, 429)   # request timeout, rate limited: worth another try


def retryable(exc: Exception) -> bool:
    """False for client errors (403 blocked, 404 missing...): retrying only wastes the run's time.
    Timeouts, connection errors, 5xx, 408 and 429 are retried."""
    status = getattr(getattr(exc, "response", None), "status_code", None)
    return not (isinstance(status, int) and 400 <= status < 500 and status not in RETRYABLE_4XX)


class Fetcher:
    """One per source. `kind` decides the on-disk format: 'parquet' (fn returns a
    polars DataFrame), 'json' (any JSON-able object) or 'text'."""

    def __init__(self, source: str, cfg: SourceCfg | None = None, *, offline: bool = False,
                 cache_root: Path | None = None, sleep: Callable[[float], None] = time.sleep) -> None:
        self.source = source
        self.cfg = cfg or load_sources().sources[source]
        self.offline = offline
        self.cache_root = cache_root or paths.raw_dir()
        self.bucket = TokenBucket(self.cfg.requests_per_minute, self.cfg.burst, sleep=sleep)
        self._sleep = sleep
        self.stats = FetchStats()

    # ---------- cache ----------
    def _path(self, endpoint: str, params: dict[str, Any], date: dt.date, kind: str) -> Path:
        ext = {"parquet": "parquet", "json": "json", "text": "txt"}[kind]
        key = cache_key(self.source, endpoint, params, date)
        return self.cache_root / self.source / date.isoformat() / f"{endpoint}__{key}.{ext}"

    def _fresh(self, path: Path) -> bool:
        if not path.exists():
            return False
        if self.cfg.ttl_hours <= 0:
            return True
        age_h = (time.time() - path.stat().st_mtime) / 3600
        return age_h <= self.cfg.ttl_hours or self.offline

    @staticmethod
    def _read(path: Path, kind: str) -> Any:
        if kind == "parquet":
            return pl.read_parquet(path)
        if kind == "json":
            return json.loads(path.read_text(encoding="utf-8"))
        return path.read_text(encoding="utf-8")

    @staticmethod
    def _write(path: Path, kind: str, obj: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        if kind == "parquet":
            obj.write_parquet(tmp)
        elif kind == "json":
            tmp.write_text(json.dumps(obj), encoding="utf-8")
        else:
            tmp.write_text(obj, encoding="utf-8")
        tmp.replace(path)

    # ---------- main entry ----------
    def cached(self, endpoint: str, params: dict[str, Any], date: dt.date,
               fn: Callable[[], Any], kind: str = "parquet", immutable: bool = False,
               valid: Callable[[Any], bool] | None = None) -> Any:
        """immutable=True: once cached, never expires (e.g. play-by-play of a final game).
        valid: a fetched payload that fails it raises IncompletePage (retried, never written); a cached copy
        that fails it is fetched again."""
        path = self._path(endpoint, params, date, kind)
        if (immutable and path.exists()) or self._fresh(path):
            obj = self._read(path, kind)
            if valid is None or valid(obj):
                self.stats.cache_hits += 1
                log.debug("cache hit %s/%s", self.source, endpoint)
                return obj
            log.warning("%s/%s: cached copy is incomplete; fetching again", self.source, endpoint)
        if self.offline:
            raise CacheMiss(f"{self.source}/{endpoint} {params} not cached for {date}")

        def checked() -> Any:
            o = fn()
            if valid is not None and not valid(o):
                raise IncompletePage(f"{self.source}/{endpoint}: payload failed its completeness check")
            return o

        obj = self._with_retries(endpoint, checked)
        self._write(path, kind, obj)
        return obj

    def _with_retries(self, endpoint: str, fn: Callable[[], Any]) -> Any:
        attempts = self.cfg.max_retries + 1
        for i in range(attempts):
            self.bucket.acquire()
            self.stats.network_calls += 1
            try:
                return fn()
            except Exception as exc:
                if i == attempts - 1 or not retryable(exc):
                    self.stats.errors.append(f"{endpoint}: {exc}")
                    raise
                wait = min(60.0, 2.0 * 2**i) + random.uniform(0, 1.5)
                log.warning("%s/%s failed (%s); retry %d in %.1fs", self.source, endpoint,
                            type(exc).__name__, i + 1, wait)
                self._sleep(wait)
        raise AssertionError("unreachable")

    # ---------- plain HTTP helper ----------
    def get(self, url: str, *, params: dict[str, Any] | None = None,
            headers: dict[str, str] | None = None) -> requests.Response:
        h = {"User-Agent": load_sources().user_agent}
        h.update(headers or {})
        r = requests.get(url, params=params, headers=h, timeout=self.cfg.timeout_s)
        r.raise_for_status()
        if r.encoding is None or r.encoding.lower() in ("iso-8859-1", "latin-1"):
            r.encoding = "utf-8"  # BBRef/CDN omit or mislabel the charset
        return r
