"""Freshness check: if there were games yesterday but the newest game in the
data is older than that, fail loudly instead of publishing stale rankings."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import polars as pl


@dataclass
class Freshness:
    ok: bool
    message: str
    warning: str = ""


def check_freshness(schedule: pl.DataFrame | None, run_date: dt.date,
                    data_max_date: dt.date | None) -> Freshness:
    yesterday = run_date - dt.timedelta(days=1)
    if schedule is None or schedule.height == 0:
        return Freshness(False, "no schedule available to verify freshness")
    y = schedule.filter(pl.col("game_date") == yesterday)
    if y.height == 0:
        return Freshness(True, f"no games scheduled {yesterday}")
    finals = y.filter(pl.col("status") == 3).height
    if finals == 0:
        return Freshness(False, f"{y.height} games scheduled {yesterday} but none are final in the feed")
    warn = f"{y.height - finals} of {y.height} games on {yesterday} not final (postponed?)" if finals < y.height else ""
    if data_max_date is not None and data_max_date < yesterday:
        return Freshness(False, f"stats are stale: newest game {data_max_date}, expected {yesterday}", warn)
    return Freshness(True, f"{finals} games from {yesterday} present", warn)
