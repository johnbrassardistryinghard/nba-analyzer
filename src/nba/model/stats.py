"""Small statistics helpers shared by the models (one copy each)."""

from __future__ import annotations

import numpy as np
import polars as pl


def logloss(p: np.ndarray, y: np.ndarray) -> float:
    """Mean log loss of probabilities p for outcomes y (0/1 or bool); p clipped to [1e-6, 1 - 1e-6]."""
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    y = np.asarray(y, dtype=float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def brier(p: np.ndarray, y: np.ndarray) -> float:
    """Mean squared error of probabilities p for outcomes y (0/1 or bool)."""
    return float(np.mean((np.asarray(p, dtype=float) - np.asarray(y, dtype=float)) ** 2))


def wcorr(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    """Weighted Pearson correlation; NaN when either side is constant (no correlation to speak of)."""
    mx, my = np.average(x, weights=w), np.average(y, weights=w)
    vx, vy = np.average((x - mx) ** 2, weights=w), np.average((y - my) ** 2, weights=w)
    if not (vx > 0 and vy > 0):
        return float("nan")
    return float(np.average((x - mx) * (y - my), weights=w) / np.sqrt(vx * vy))


def bench_level(df: pl.DataFrame, value: str, minutes: str, top_n: int) -> float:
    """Minutes-weighted mean of `value` over players outside each team's top `top_n` by `minutes` (players with a
    value and minutes > 0); 0.0 when there are none. The replacement level of the trade machine and factor wins."""
    q = df.filter(pl.col(value).is_not_null() & (pl.col(minutes) > 0)).with_columns(
        pl.col(minutes).rank("ordinal", descending=True).over("team").alias("_rk"))
    bench = q.filter(pl.col("_rk") > top_n)
    if bench.is_empty():
        return 0.0
    return float((bench[value] * bench[minutes]).sum() / bench[minutes].sum())
