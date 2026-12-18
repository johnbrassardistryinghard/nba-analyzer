"""Stale-site alarm: did today's refresh actually happen?

GitHub has fired the refresh crons hours late or not at all (2026-12-11/14/16), and a run that never
starts cannot open its own failure issue. .github/workflows/watchdog.yml runs this after the morning
window and opens an issue when it exits 1. It only reads; it never writes data.
"""

from __future__ import annotations

import datetime as dt
import subprocess

import polars as pl

from nba import paths


def stale_reasons(today: dt.date, game_dates: set[dt.date], snapshot_exists: bool,
                  pages_age_hours: float | None, max_pages_age_hours: float) -> list[str]:
    """Why the site looks stale today (empty = fine).

    A snapshot is expected when yesterday had games (finals to report) or today has games (picks to
    freeze); off nights (Christmas Eve, the All-Star break) expect nothing.
    """
    expected = today in game_dates or (today - dt.timedelta(days=1)) in game_dates
    out = []
    if expected and not snapshot_exists:
        out.append(f"no snapshot for {today} on main yet")
    if expected and pages_age_hours is not None and pages_age_hours > max_pages_age_hours:
        out.append(f"the site (gh-pages) was last published {pages_age_hours:.0f} h ago")
    return out


def pages_age_hours(ref: str = "origin/gh-pages", now: dt.datetime | None = None) -> float | None:
    """Hours since the main site was last published (branch previews don't touch index.html)."""
    try:
        ts = subprocess.run(["git", "log", "-1", "--format=%ct", ref, "--", "index.html"], cwd=paths.root(),
                            capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    if not ts:
        return None
    now = now or dt.datetime.now(dt.UTC)
    return (now - dt.datetime.fromtimestamp(int(ts), dt.UTC)).total_seconds() / 3600


def check_today(today: dt.date, max_pages_age_hours: float) -> list[str]:
    from nba.ingest.nba_live import load_ref
    ref = load_ref()
    games = set(ref["game_date"].cast(pl.Date).to_list()) if ref is not None else set()
    snap = (paths.snapshots_dir() / today.isoformat() / "players.parquet").exists()
    return stale_reasons(today, games, snap, pages_age_hours(), max_pages_age_hours)
