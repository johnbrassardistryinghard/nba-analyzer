"""Most Valuable to Team (= the Excel "Most Valuable" tab).

team_load = mean of the player's share of his team's minutes, points and assists.
most_valuable = weights.yaml block `most_valuable` (VORP, WS, on/off, team_load, team win %,
availability), percentiles vs qualified players.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from nba.config import Weights
from nba.model.scale import composite, fseries


def add_value(p: pl.DataFrame, teams: pl.DataFrame, w: Weights) -> pl.DataFrame:
    pts = (pl.col("pts_pg") * pl.col("gp")) if "pts_pg" in p.columns else pl.lit(None)
    ast = (pl.col("ast_pg") * pl.col("gp")) if "ast_pg" in p.columns else pl.lit(None)
    p = p.with_columns(pts.alias("_pts"), ast.alias("_ast"))
    tot = p.group_by("team").agg(pl.col("total_min").sum().alias("_tm"), pl.col("_pts").sum().alias("_tp"),
                                 pl.col("_ast").sum().alias("_ta"))
    win = teams.select("team", pl.col("win_pct").alias("team_win_pct")) if "win_pct" in teams.columns \
        else pl.DataFrame(schema={"team": pl.Utf8, "team_win_pct": pl.Float64})
    p = p.drop("team_win_pct", strict=False).join(tot, on="team", how="left").join(win, on="team", how="left")
    p = p.with_columns(pl.mean_horizontal(
        pl.col("total_min") / pl.col("_tm"), pl.col("_pts") / pl.col("_tp"), pl.col("_ast") / pl.col("_ta"))
        .alias("team_load")).drop("_pts", "_ast", "_tm", "_tp", "_ta")
    q = p["qualified"].to_numpy()
    mv = composite(p, w.block("most_valuable"), q, min_coverage=w.reliability.min_metric_coverage,
                   fallbacks=w.fallback_map())
    rank = np.full(p.height, np.nan)
    idx = np.where(q & ~np.isnan(mv))[0]
    rank[idx[np.argsort(-mv[idx], kind="stable")]] = np.arange(1, idx.size + 1)
    return p.with_columns(fseries("most_valuable", mv), fseries("mv_rank", rank).cast(pl.Int64))
