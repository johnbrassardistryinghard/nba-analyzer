"""Team results from game-level data: W-L, MOV, last-10 margin, SRS, SOS.

SRS (Basketball-Reference definition, no home-court term): solve
    margin_g = r_home - r_away   for all games, with sum(r) = 0
by least squares. SOS = SRS - MOV.
"""

from __future__ import annotations

import numpy as np
import polars as pl


def finals(schedule: pl.DataFrame) -> pl.DataFrame:
    return schedule.filter(pl.col("status") == 3)


def team_game_rows(schedule: pl.DataFrame) -> pl.DataFrame:
    """One row per team per final game, with margin from that team's view."""
    f = finals(schedule)
    home = f.select("game_id", "game_date", pl.col("home").alias("team"), pl.col("away").alias("opp"),
                    (pl.col("home_pts") - pl.col("away_pts")).alias("margin"))
    away = f.select("game_id", "game_date", pl.col("away").alias("team"), pl.col("home").alias("opp"),
                    (pl.col("away_pts") - pl.col("home_pts")).alias("margin"))
    return pl.concat([home, away]).sort(["team", "game_date"])


def solve_srs(schedule: pl.DataFrame) -> dict[str, float]:
    f = finals(schedule)
    teams = sorted(set(f["home"].to_list()) | set(f["away"].to_list()))
    if not teams:
        return {}
    idx = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    a = np.zeros((f.height + 1, n))
    b = np.zeros(f.height + 1)
    for k, (h, aw, hp, ap) in enumerate(f.select("home", "away", "home_pts", "away_pts").iter_rows()):
        a[k, idx[h]] = 1.0
        a[k, idx[aw]] = -1.0
        b[k] = hp - ap
    a[-1, :] = 1.0  # sum-to-zero constraint
    r, *_ = np.linalg.lstsq(a, b, rcond=None)
    return {t: float(r[idx[t]]) for t in teams}


def team_results(schedule: pl.DataFrame, last_n: int = 10) -> pl.DataFrame:
    rows = team_game_rows(schedule)
    if rows.height == 0:
        return pl.DataFrame(schema={"team": pl.Utf8})
    agg = rows.group_by("team").agg(
        pl.len().alias("games"),
        (pl.col("margin") > 0).sum().alias("w"),
        (pl.col("margin") < 0).sum().alias("l"),
        pl.col("margin").mean().alias("mov"),
        pl.col("margin").tail(last_n).mean().alias("last10_mov"),
        pl.col("game_date").max().alias("last_game"),
    ).with_columns((pl.col("w") / pl.col("games")).alias("win_pct"))
    srs = solve_srs(schedule)
    agg = agg.with_columns(pl.col("team").replace_strict(srs, default=None, return_dtype=pl.Float64).alias("srs"))
    return agg.with_columns((pl.col("srs") - pl.col("mov")).alias("sos")).sort("team")
