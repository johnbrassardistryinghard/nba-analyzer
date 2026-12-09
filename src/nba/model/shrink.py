"""Empirical-Bayes shrinkage toward a position-group prior.

    shrunk_i = w_i * x_i + (1 - w_i) * prior_g,    w_i = minutes_i / (minutes_i + k)

k is the "minutes of evidence the prior is worth". It is estimated per metric:

* split_half: split each player's games odd/even, correlate the two half-season
  rates across players (r = reliability at ~M/2 minutes). Since
  reliability(m) = m / (m + k), k = (M/2) * (1 - r) / r.
* moments: for metrics that only exist as season totals (BPM, PER, on/off ...),
  Var(x_i - prior) = tau^2 + sigma^2 / m_i; fit by weighted least squares and
  set k = sigma^2 / tau^2 (noise variance per minute over true-talent variance).
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass

import numpy as np
import polars as pl
import yaml

from nba.config import Shrinkage, ShrinkMetric, ShrinkSettings, shrinkage_path

log = logging.getLogger(__name__)

# metric -> (numerator, denominator) summed over a half-season of game logs.
# Per-minute proxies stand in for possession-based rates (stl_pct ≈ steals/min, etc.).
SPLIT_HALF_FORMULAS: dict[str, tuple[str, str]] = {
    "pts_pg": ("pts", "min"), "ast_pg": ("ast", "min"), "stl_pg": ("stl", "min"), "blk_pg": ("blk", "min"),
    "stl_pct": ("stl", "min"), "blk_pct": ("blk", "min"), "drb_pct": ("dreb", "min"),
    "usg_pct": ("plays", "min"), "tov_pct": ("tov", "plays"), "ts_pct": ("pts", "tsa2"),
}


@dataclass
class KEstimate:
    metric: str
    method: str
    k: float | None
    reliability_half: float | None = None
    n: int = 0
    note: str = ""


# ---------------------------------------------------------------- helpers
def _arr(df: pl.DataFrame, col: str) -> np.ndarray:
    if col not in df.columns:
        return np.full(df.height, np.nan)
    return df[col].cast(pl.Float64, strict=False).fill_nan(None).to_numpy().astype(float)


def rate_values(df: pl.DataFrame, metric: str, typ: str) -> np.ndarray:
    """Value on the scale that gets shrunk: per-minute for per_game stats."""
    x = _arr(df, metric)
    if typ == "per_game":
        with np.errstate(invalid="ignore", divide="ignore"):
            x = x / _arr(df, "mpg")
        x[~np.isfinite(x)] = np.nan
    return x


def exposure(df: pl.DataFrame, kind: str) -> np.ndarray:
    """Effective minutes of evidence behind a player's value."""
    m = np.nan_to_num(_arr(df, "total_min"), nan=0.0)
    if kind == "minutes":
        return m
    team_min = np.nan_to_num(_arr(df, "team_games"), nan=0.0) * 48.0
    with np.errstate(invalid="ignore", divide="ignore"):
        eff = np.where(team_min > m, m * (team_min - m) / team_min, 0.0)
    return np.nan_to_num(eff, nan=0.0)


def _groups(df: pl.DataFrame) -> np.ndarray:
    if "pos_group" not in df.columns:
        return np.full(df.height, "?", dtype=object)
    return df["pos_group"].fill_null("?").to_numpy().astype(object)


def prior_means(x: np.ndarray, minutes: np.ndarray, groups: np.ndarray, min_minutes: float) -> np.ndarray:
    """Minutes-weighted mean of each player's position group (players with ≥ min_minutes).
    Falls back to the league-wide weighted mean for small/unknown groups."""
    ok = np.isfinite(x) & (minutes >= min_minutes)
    overall = np.average(x[ok], weights=minutes[ok]) if ok.any() else np.nanmean(x)
    out = np.full(x.shape, overall, dtype=float)
    for g in np.unique(groups):
        sel = ok & (groups == g)
        if g != "?" and sel.sum() >= 10:
            out[groups == g] = np.average(x[sel], weights=minutes[sel])
    return out


def shrink_values(x: np.ndarray, minutes: np.ndarray, prior: np.ndarray, k: float) -> np.ndarray:
    m = np.nan_to_num(minutes, nan=0.0)
    w = m / (m + k)
    return np.where(np.isfinite(x), w * x + (1 - w) * prior, np.nan)


# ---------------------------------------------------------------- apply
def apply_shrinkage(p: pl.DataFrame, cfg: Shrinkage) -> pl.DataFrame:
    """Return a copy of `p` with every configured metric replaced by its shrunk value."""
    minutes = _arr(p, "total_min")  # prior weights stay on raw minutes
    groups = _groups(p)
    mpg = _arr(p, "mpg")
    new_cols = []
    for metric, mc in cfg.metrics.items():
        if metric not in p.columns or mc.k is None:
            if mc.k is None and metric in p.columns:
                log.warning("shrinkage: no k for %s (run `nba shrink estimate`); left unshrunk", metric)
            continue
        x = rate_values(p, metric, mc.type)
        if not np.isfinite(x).any():
            continue
        prior = prior_means(x, minutes, groups, cfg.settings.prior_min_minutes)
        s = shrink_values(x, exposure(p, mc.exposure), prior, mc.k)
        if mc.type == "per_game":
            s = s * mpg
        new_cols.append(pl.Series(metric, s).fill_nan(None))
    return p.with_columns(new_cols) if new_cols else p


# ---------------------------------------------------------------- estimate k
def prepare_logs(logs: pl.DataFrame) -> pl.DataFrame:
    logs = logs.rename({c: c.lower() for c in logs.columns})
    return logs.with_columns(
        pl.col("min").cast(pl.Float64),
        (pl.col("fga") + 0.44 * pl.col("fta") + pl.col("tov")).cast(pl.Float64).alias("plays"),
        (2 * (pl.col("fga") + 0.44 * pl.col("fta"))).cast(pl.Float64).alias("tsa2"),
    ).filter(pl.col("min") > 0)


def split_halves(logs: pl.DataFrame, num: str, den: str, min_half_minutes: float) -> pl.DataFrame:
    """Per player: rate in odd games (a) and even games (b), plus total minutes."""
    g = logs.sort(["player_id", "game_date", "game_id"]).with_columns(
        (pl.int_range(pl.len()).over("player_id") % 2).alias("half"))
    agg = g.group_by(["player_id", "half"]).agg(pl.col(num).sum().alias("num"), pl.col(den).sum().alias("den"),
                                                pl.col("min").sum().alias("mins"))
    a = agg.filter(pl.col("half") == 0).select("player_id", (pl.col("num") / pl.col("den")).alias("a"),
                                               pl.col("mins").alias("ma"), pl.col("den").alias("da"))
    b = agg.filter(pl.col("half") == 1).select("player_id", (pl.col("num") / pl.col("den")).alias("b"),
                                               pl.col("mins").alias("mb"), pl.col("den").alias("db"))
    return a.join(b, on="player_id").filter(
        (pl.col("ma") >= min_half_minutes) & (pl.col("mb") >= min_half_minutes)
        & (pl.col("da") > 0) & (pl.col("db") > 0))


def split_half_k(logs: pl.DataFrame, metric: str, s: ShrinkSettings) -> KEstimate:
    num, den = SPLIT_HALF_FORMULAS[metric]
    h = split_halves(logs, num, den, s.split_half_min_minutes)
    if h.height < 30:
        return KEstimate(metric, "split_half", None, None, h.height, "fewer than 30 players with two full halves")
    r = float(np.corrcoef(h["a"].to_numpy(), h["b"].to_numpy())[0, 1])
    half_minutes = float(((h["ma"] + h["mb"]) / 2).mean())
    if not np.isfinite(r) or r <= 0:
        return KEstimate(metric, "split_half", s.k_max, r, h.height, "no split-half signal; k capped")
    k = half_minutes * (1 - r) / r
    return KEstimate(metric, "split_half", float(np.clip(k, s.k_min, s.k_max)), r, h.height,
                     f"half≈{half_minutes:.0f} min")


def moments_k(x: np.ndarray, minutes: np.ndarray, groups: np.ndarray, metric: str, s: ShrinkSettings,
              expo: np.ndarray | None = None) -> KEstimate:
    expo = minutes if expo is None else expo
    ok = np.isfinite(x) & (minutes >= s.moments_min_minutes) & (expo > 0)
    if ok.sum() < 30:
        return KEstimate(metric, "moments", None, None, int(ok.sum()), "fewer than 30 players")
    xm, mm, gm = x[ok], expo[ok], groups[ok]
    mu = prior_means(xm, minutes[ok], gm, s.moments_min_minutes)
    d2 = (xm - mu) ** 2
    X = np.column_stack([np.ones_like(mm), 1.0 / mm])
    w = np.ones_like(mm)
    coef = np.zeros(2)
    for _ in range(3):  # feasible GLS: Var(d^2) ∝ (tau^2 + sigma^2/m)^2
        sw = np.sqrt(w)
        coef, *_ = np.linalg.lstsq(X * sw[:, None], d2 * sw, rcond=None)
        fitted = np.clip(X @ coef, 1e-12, None)
        w = 1.0 / fitted ** 2
    tau2, sigma2 = float(coef[0]), float(coef[1])
    median_m = float(np.median(mm))
    rel = median_m / (median_m + sigma2 / tau2) if tau2 > 0 and sigma2 > 0 else None
    if tau2 <= 0:
        return KEstimate(metric, "moments", s.k_max, rel, int(ok.sum()), "no true-talent variance detected; k capped")
    if sigma2 <= 0:
        return KEstimate(metric, "moments", s.k_min, rel, int(ok.sum()), "no sampling noise detected; k floored")
    return KEstimate(metric, "moments", float(np.clip(sigma2 / tau2, s.k_min, s.k_max)), rel, int(ok.sum()),
                     f"reliability at median {median_m:.0f} min")


def estimate_all(players: pl.DataFrame, logs: pl.DataFrame | None, cfg: Shrinkage) -> list[KEstimate]:
    """`players` must be prepare_players() output (has total_min, mpg, pos_group, derived rates)."""
    minutes, groups = _arr(players, "total_min"), _groups(players)
    plogs = prepare_logs(logs) if logs is not None and logs.height else None
    out: list[KEstimate] = []
    for metric, mc in cfg.metrics.items():
        if mc.method == "fixed":
            out.append(KEstimate(metric, "fixed", mc.k, mc.reliability_half, mc.n or 0, "pinned"))
        elif mc.method == "split_half" and plogs is not None and metric in SPLIT_HALF_FORMULAS:
            out.append(split_half_k(plogs, metric, cfg.settings))
        else:
            est = moments_k(rate_values(players, metric, mc.type), minutes, groups, metric, cfg.settings,
                            exposure(players, mc.exposure))
            if mc.method == "split_half":
                est.note = "split-half unavailable → moments; " + est.note
            out.append(est)
    return out


def updated_config(cfg: Shrinkage, ests: list[KEstimate], on: dt.date) -> Shrinkage:
    new = cfg.model_copy(deep=True)
    for e in ests:
        mc = new.metrics[e.metric]
        if mc.method == "fixed" or e.k is None:
            continue
        new.metrics[e.metric] = ShrinkMetric(
            type=mc.type, method=mc.method, exposure=mc.exposure, k=round(e.k, 1),
            reliability_half=None if e.reliability_half is None else round(e.reliability_half, 3),
            n=e.n, estimated_on=on, note=e.note)
    return new


def write_config(cfg: Shrinkage) -> None:
    """Rewrite config/shrinkage.yaml, keeping the leading comment block."""
    path = shrinkage_path()
    header = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            header.append(line)
        else:
            break
    body = {"settings": cfg.settings.model_dump(),
            "metrics": {k: {f: (v.isoformat() if isinstance(v, dt.date) else v)
                            for f, v in m.model_dump(exclude_none=True).items()
                            if v != "" and not (f == "exposure" and v == "minutes")}
                        for k, m in cfg.metrics.items()}}
    text = yaml.safe_dump(body, sort_keys=False, default_flow_style=None, width=200, allow_unicode=True)
    path.write_text("\n".join(header).rstrip() + "\n\n" + text, encoding="utf-8")
