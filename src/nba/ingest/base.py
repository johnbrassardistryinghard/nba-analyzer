"""Source adapter contract.

Deviation from the roadmap's `fetch(run_date) -> list[Path]`: adapters return
the parsed tables (raw files are still written to data/raw/<source>/<date>/ by
the Fetcher cache), which keeps the join step pure.
"""

from __future__ import annotations

import datetime as dt
import time
from dataclasses import dataclass
from typing import Protocol

import polars as pl


@dataclass
class HealthResult:
    source: str
    ok: bool
    latency_s: float
    message: str = ""


class Source(Protocol):
    name: str
    cloud_safe: bool

    def fetch(self, run_date: dt.date, date_to: dt.date | None = None) -> dict[str, pl.DataFrame]:
        """Return named tables. `date_to` limits stats to games on/before that date (backfill)."""
        ...

    def health(self) -> HealthResult:
        """One cheap request, used by `nba doctor`."""
        ...


def timed_health(name: str, fn) -> HealthResult:
    t = time.perf_counter()
    try:
        msg = fn() or "ok"
        return HealthResult(name, True, time.perf_counter() - t, str(msg))
    except Exception as exc:
        return HealthResult(name, False, time.perf_counter() - t, f"{type(exc).__name__}: {exc}"[:300])
