"""Game logs and per-game team stats from the box-score store (ingest/boxscores.py).

team_game_log   one row per team per game: result, running record, margin, the opponent's box line (opp_*)
team_box_stats  one row per team: per-game averages for both ends, shooting percentages (fractions),
                home / away / last-N records and the current streak
player_averages one dict of per-game averages over a player's games played (DNPs excluded)
"""

from __future__ import annotations

import polars as pl

from nba.ingest.boxscores import COUNTS


def team_game_log(teams_box: pl.DataFrame) -> pl.DataFrame:
    if teams_box.height == 0:
        return teams_box
    opp = teams_box.select("game_id", pl.col("team").alias("opp"),
                           *[pl.col(c).alias(f"opp_{c}") for c in COUNTS if c != "pts"])
    return (teams_box.join(opp, on=["game_id", "opp"], how="left")
            .sort("team", "game_date", "game_id")
            .with_columns((pl.col("pts") - pl.col("opp_pts")).alias("margin"),
                          pl.col("win").cast(pl.Int64).cum_sum().over("team").alias("w_after"),
                          (~pl.col("win")).cast(pl.Int64).cum_sum().over("team").alias("l_after")))


def _pct(made: str, att: str, pre: str = "") -> pl.Expr:
    a = pl.col(pre + att).sum()
    return pl.when(a > 0).then(pl.col(pre + made).sum() / a).otherwise(None)


def _streak(wins) -> str:
    wins = list(wins)
    if not wins:
        return ""
    n = 1
    while n < len(wins) and wins[-1 - n] == wins[-1]:
        n += 1
    return f"{'W' if wins[-1] else 'L'}{n}"


def team_box_stats(log: pl.DataFrame, last_n: int = 10) -> pl.DataFrame:
    """Per-team averages from team_game_log. Shooting % = total made / total attempted (not a mean of games)."""
    if log.height == 0:
        return pl.DataFrame()
    per_game = [pl.col(c).mean().alias(c) for c in COUNTS] + \
        [pl.col(f"opp_{c}").mean().alias(f"opp_{c}") for c in COUNTS]
    shoot = [_pct("fgm", "fga").alias("fg_pct"), _pct("fg3m", "fg3a").alias("fg3_pct"),
             _pct("ftm", "fta").alias("ft_pct"), _pct("fgm", "fga", "opp_").alias("opp_fg_pct"),
             _pct("fg3m", "fg3a", "opp_").alias("opp_fg3_pct"), _pct("ftm", "fta", "opp_").alias("opp_ft_pct")]
    rec = [pl.len().alias("gp"), pl.col("win").sum().alias("w"), (~pl.col("win")).sum().alias("l"),
           (pl.col("win") & pl.col("home")).sum().alias("home_w"),
           (~pl.col("win") & pl.col("home")).sum().alias("home_l"),
           (pl.col("win") & ~pl.col("home")).sum().alias("away_w"),
           (~pl.col("win") & ~pl.col("home")).sum().alias("away_l"),
           pl.col("margin").mean().alias("margin"),
           pl.col("win").tail(last_n).sum().alias("last_w"), (~pl.col("win")).tail(last_n).sum().alias("last_l"),
           pl.col("win").alias("_wins")]
    out = log.sort("team", "game_date", "game_id").group_by("team", maintain_order=True).agg(rec + per_game + shoot)
    return out.with_columns(pl.col("_wins").map_elements(_streak, return_dtype=pl.Utf8).alias("streak")) \
        .drop("_wins").with_columns(pl.col(c).cast(pl.Int64) for c in ("w", "l", "home_w", "home_l", "away_w",
                                                                        "away_l", "last_w", "last_l"))


def player_averages(rows: pl.DataFrame) -> dict | None:
    """Per-game averages over games played (DNPs excluded); shooting % from totals. None if no games played."""
    g = rows.filter(~pl.col("dnp")) if rows.height else rows
    if g.height == 0:
        return None
    s = g.select([pl.len().alias("gp"), pl.col("min").mean().alias("min")]
                 + [pl.col(c).mean().alias(c) for c in [*COUNTS, "pm"]]
                 + [_pct("fgm", "fga").alias("fg_pct"), _pct("fg3m", "fg3a").alias("fg3_pct"),
                    _pct("ftm", "fta").alias("ft_pct")])
    return s.row(0, named=True)
