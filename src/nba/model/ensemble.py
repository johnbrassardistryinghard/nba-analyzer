"""Impact ensemble: stop counting BPM three times (BPM, VORP and PER all overlap).

impact_ensemble     weighted mean of member z-scores (z vs qualified players), re-expressed in
                    BPM units (× SD of BPM among qualified) so it reads as points per 100.
                    Members/weights from weights.yaml `ensemble`; a member missing for the whole day
                    reads its `fallback` column if it has one (mRAPM -> RAPM), else is re-weighted.
impact_disagreement SD of a player's member z-scores (needs ≥ 2 members) — where models disagree.
impact_members      how many members the player had.
ensemble_vorp       VORP-style volume: (impact_ensemble + 2.0) × share of team minutes × team games/82.
                    This is VORP's only role now: an importance factor, not an independent vote.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from nba.config import Weights
from nba.model.scale import fseries

REPLACEMENT = -2.0  # BPM replacement level (Basketball-Reference VORP definition)


def _z(x: np.ndarray, ref: np.ndarray) -> np.ndarray:
    r = x[ref & np.isfinite(x)]
    if r.size < 10 or np.std(r) == 0:
        return np.full(x.shape, np.nan)
    return (x - r.mean()) / r.std()


def _has_values(p: pl.DataFrame, col: str) -> bool:
    return col in p.columns and p[col].cast(pl.Float64, strict=False).fill_nan(None).null_count() < p.height


def member_column(p: pl.DataFrame, metric: str, fallback: str | None) -> str | None:
    """The column an ensemble member reads: itself, else its `fallback` when it is missing for the whole day."""
    if _has_values(p, metric):
        return metric
    if fallback and _has_values(p, fallback):
        return fallback
    return None


def add_ensemble(p: pl.DataFrame, w: Weights, ref: np.ndarray) -> pl.DataFrame:
    zs, ws = [], []
    for m in w.ensemble:
        col, weight = member_column(p, m.metric, m.fallback), m.weight
        if col is None:
            continue
        x = p[col].cast(pl.Float64, strict=False).fill_nan(None).to_numpy().astype(float)
        z = _z(x, ref)
        if np.isfinite(z).any():
            zs.append(z)
            ws.append(weight)
    if not zs:
        return p
    Z = np.vstack(zs)                                   # members × players
    W = np.array(ws)[:, None] * np.isfinite(Z)
    with np.errstate(invalid="ignore", divide="ignore"):
        z_ens = np.nansum(np.nan_to_num(Z) * W, axis=0) / W.sum(axis=0)
        n_mem = np.isfinite(Z).sum(axis=0)
        disagreement = np.where(n_mem >= 2, np.nanstd(Z, axis=0), np.nan)
    z_ens[W.sum(axis=0) == 0] = np.nan
    bpm = p["bpm"].cast(pl.Float64, strict=False).to_numpy().astype(float) if "bpm" in p.columns else None
    scale = np.nanstd(bpm[ref]) if bpm is not None and np.isfinite(bpm[ref]).sum() > 10 else 3.0
    ens = z_ens * scale
    tm = p["total_min"].cast(pl.Float64).fill_null(0).to_numpy()
    tg = p["team_games"].cast(pl.Float64).fill_null(0).to_numpy() if "team_games" in p.columns else np.zeros(p.height)
    with np.errstate(invalid="ignore", divide="ignore"):
        share = np.where(tg > 0, tm / (tg * 48 * 5), 0.0)
    vorp = (ens - REPLACEMENT) * share * tg / 82 * 5
    return p.with_columns(fseries("impact_ensemble", ens), fseries("impact_disagreement", disagreement),
                          pl.Series("impact_members", n_mem.astype(np.int64)), fseries("ensemble_vorp", vorp))
