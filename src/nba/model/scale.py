"""Percentile scaling and weighted composites.

percentile(x | ref) = 100 * (#ref < x + 0.5 * #ref == x) / n_ref
Direction -1 flips the metric before ranking. Composites are weighted means of
the available (non-null) metric percentiles, re-normalized over the weight
that is present; if less than `min_coverage` of the block weight is present the
composite is null.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from nba.config import Fallback, Metric


def fseries(name: str, values: np.ndarray) -> pl.Series:
    """Float Series with NaN converted to null (polars treats NaN as a value)."""
    return pl.Series(name, np.asarray(values, dtype=float)).fill_nan(None)


def percentile_vs(values: np.ndarray, ref: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=float)
    ref = np.asarray(ref, dtype=float)
    ref = np.sort(ref[~np.isnan(ref)])
    out = np.full(values.shape, np.nan)
    if ref.size == 0:
        return out
    ok = ~np.isnan(values)
    lo = np.searchsorted(ref, values[ok], side="left")
    hi = np.searchsorted(ref, values[ok], side="right")
    out[ok] = 100.0 * (lo + 0.5 * (hi - lo)) / ref.size
    return out


def _col(df: pl.DataFrame, name: str) -> np.ndarray:
    if name not in df.columns:
        return np.full(df.height, np.nan)
    return df[name].cast(pl.Float64, strict=False).fill_nan(None).to_numpy().astype(float)


def scale_metric(df: pl.DataFrame, metric: str, direction: int, ref_mask: np.ndarray,
                 group: np.ndarray | None = None) -> np.ndarray:
    """Percentile of every row vs the reference rows (optionally within the same group)."""
    x = _col(df, metric) * direction
    if group is None:
        return percentile_vs(x, x[ref_mask])
    out = np.full(df.height, np.nan)
    for g in np.unique(group[~pd_isnull(group)]):
        in_g = group == g
        out[in_g] = percentile_vs(x[in_g], x[in_g & ref_mask])
    return out


def pd_isnull(a: np.ndarray) -> np.ndarray:
    return np.array([v is None or (isinstance(v, float) and np.isnan(v)) for v in a], dtype=bool)


def composite(df: pl.DataFrame, metrics: list[Metric], ref_mask: np.ndarray, *,
              group: np.ndarray | None = None, min_coverage: float = 0.0,
              already_scaled: bool = False, fallbacks: dict[str, Fallback] | None = None,
              parts: dict[str, np.ndarray] | None = None) -> np.ndarray:
    """Weighted composite. If `already_scaled`, metric columns are 0-100 scores
    blended directly (used for Best Player etc.); otherwise each is percentiled first.
    `parts`, when given, receives each metric's 0-100 input (direction applied) — the Weights Studio
    re-blends exactly these in the browser."""
    num = np.zeros(df.height)
    wsum = np.zeros(df.height)
    total = sum(abs(m.weight) for m in metrics)
    for m in metrics:
        if already_scaled:
            p = _col(df, m.metric)
            if m.direction == -1:
                p = 100 - p
        else:
            name, direction = m.metric, m.direction
            fb = (fallbacks or {}).get(m.metric)
            if fb is not None and np.isnan(_col(df, m.metric)).all() and not np.isnan(_col(df, fb.use)).all():
                name, direction = fb.use, fb.direction
            p = scale_metric(df, name, direction, ref_mask, group)
        if parts is not None:
            parts[m.metric] = p
        ok = ~np.isnan(p)
        num[ok] += abs(m.weight) * p[ok]
        wsum[ok] += abs(m.weight)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = num / wsum
    out[(wsum / total) < max(min_coverage, 1e-12)] = np.nan
    return out


def reliability_adjust(score: np.ndarray, total_min: np.ndarray, games: np.ndarray, *,
                       full_credit_minutes: float, min_games: float, baseline: float) -> np.ndarray:
    """Excel method: pull a score toward `baseline` by the missing share of sample credit."""
    with np.errstate(invalid="ignore"):
        credit = np.minimum(1.0, np.minimum(np.nan_to_num(total_min) / full_credit_minutes,
                                            np.nan_to_num(games) / min_games))
    return baseline + (score - baseline) * credit
