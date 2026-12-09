"""Team model (= the Excel "Team Model" tab): Offense, Defense, Power scores
(percentiles among the 30 teams) and their ranks."""

from __future__ import annotations

import numpy as np
import polars as pl

from nba.config import Weights
from nba.model.scale import composite, fseries


def _rank(values: np.ndarray) -> np.ndarray:
    out = np.full(values.shape, np.nan)
    idx = np.where(~np.isnan(values))[0]
    order = idx[np.argsort(-values[idx], kind="stable")]
    out[order] = np.arange(1, order.size + 1)
    return out


def score_teams(t: pl.DataFrame, w: Weights) -> pl.DataFrame:
    ref = np.ones(t.height, dtype=bool)
    cov = w.reliability.min_metric_coverage
    off = composite(t, w.block("team_offense"), ref, min_coverage=cov)
    de = composite(t, w.block("team_defense"), ref, min_coverage=cov)
    pw = composite(t, w.block("team_power"), ref, min_coverage=cov)
    return t.with_columns(
        fseries("offense_score", off), fseries("defense_score", de), fseries("power_score", pw),
        fseries("offense_rank", _rank(off)).cast(pl.Int64),
        fseries("defense_rank", _rank(de)).cast(pl.Int64),
        fseries("power_rank", _rank(pw)).cast(pl.Int64),
    )
