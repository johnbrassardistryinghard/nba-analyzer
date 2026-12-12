"""DARKO (darko.app, by Kostya Medvedovsky) — automatic daily pull of the current-season leaderboard.

darko.app is a SvelteKit site; its leaderboard page data is served at /__data.json in SvelteKit's
"devalue" format (a flat array where containers hold indices into the array). The players table is
columnar: {"keys": [col names], "values": [[cell indices per column], ...]} — the same data behind
the site's "Download CSV" button.

One request per day (cached by the Fetcher, ttl from sources.yaml). A manually dropped CSV in
data/raw/darko/ that is less than `manual_override_days` old wins over the automatic pull.
If the format changes, the fetch fails, the run continues without DARKO (not required) and
Model Check warns.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import polars as pl

from nba import paths
from nba.ingest.base import HealthResult, timed_health
from nba.ingest.csv_metrics import newest_file
from nba.ingest.http import Fetcher

DATA_URL = "https://www.darko.app/__data.json"
COLUMNS = {"nba_id": "player_id", "player_name": "name", "dpm": "darko_dpm", "o_dpm": "darko_odpm",
           "d_dpm": "darko_ddpm"}
MANUAL_OVERRIDE_DAYS = 2
# devalue reserves small negative indices for special values
_SPECIAL: dict[int, Any] = {-1: None, -2: None, -3: float("nan"), -4: float("inf"), -5: float("-inf"), -6: 0.0}


def hydrate(arr: list[Any], i: int) -> Any:
    """Rebuild the value at index i of a devalue-flattened array (no cycles in this payload)."""
    if i in _SPECIAL:
        return _SPECIAL[i]
    v = arr[i]
    if isinstance(v, list):
        if v and isinstance(v[0], str):          # typed value, e.g. ["Date", "2026-12-07T..."]
            return v[1] if len(v) > 1 else None
        return [hydrate(arr, x) for x in v]
    if isinstance(v, dict):
        return {k: hydrate(arr, x) for k, x in v.items()}
    return v


def parse_payload(payload: dict[str, Any]) -> tuple[pl.DataFrame, str | None]:
    """__data.json → (player_id, name, darko_dpm, darko_odpm, darko_ddpm), ratings-through date."""
    nodes = [n for n in payload.get("nodes", []) if isinstance(n, dict) and n.get("type") == "data"]
    for node in nodes:
        root = hydrate(node["data"], 0)
        players = root.get("players") if isinstance(root, dict) else None
        if not (isinstance(players, dict) and "keys" in players and "values" in players):
            continue
        df = pl.DataFrame(dict(zip(players["keys"], players["values"], strict=True)), strict=False)
        missing = [c for c in ("nba_id", "dpm") if c not in df.columns]
        if missing:
            raise ValueError(f"DARKO payload missing columns {missing}")
        df = df.select([pl.col(c).alias(t) for c, t in COLUMNS.items() if c in df.columns]).with_columns(
            pl.col("player_id").cast(pl.Int64, strict=False),
            *[pl.col(c).cast(pl.Float64, strict=False) for c in ("darko_dpm", "darko_odpm", "darko_ddpm")
              if c in df.columns])
        through = root.get("ratingsThrough")
        return df.filter(pl.col("player_id").is_not_null()), str(through) if through else None
    raise ValueError("DARKO payload has no players table")


class DarkoSource:
    name = "darko"
    cloud_safe = True

    def __init__(self, f: Fetcher) -> None:
        self.f = f
        self.through: str | None = None

    def _manual_csv_is_fresh(self, run_date: dt.date) -> bool:
        f = newest_file(paths.raw_dir() / "darko")
        if f is None:
            return False
        age = run_date - dt.date.fromtimestamp(f.stat().st_mtime)
        return age.days < MANUAL_OVERRIDE_DAYS

    def fetch(self, run_date: dt.date, date_to: dt.date | None = None) -> dict[str, pl.DataFrame]:
        if date_to is not None or self._manual_csv_is_fresh(run_date):
            return {}                      # backfill (no history) / a fresh manual CSV wins
        def call() -> dict:   # validate before caching: a server error page must be retried, never cached
            j = self.f.get(DATA_URL).json()
            parse_payload(j)
            return j
        payload = self.f.cached("leaderboard", {"url": DATA_URL}, run_date, call, kind="json")
        df, self.through = parse_payload(payload)
        return {"metric_darko": df}

    def health(self) -> HealthResult:
        return timed_health(self.name, lambda: f"{parse_payload(self.f.get(DATA_URL).json())[0].height} players")
