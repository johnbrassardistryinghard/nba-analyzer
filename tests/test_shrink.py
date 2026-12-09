"""Empirical-Bayes shrinkage: hand-computed formula checks plus simulation tests
that the k estimators recover a known k."""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl
import pytest

from nba.config import Shrinkage, ShrinkSettings
from nba.model.player import score_players
from nba.model.shrink import (
    apply_shrinkage,
    exposure,
    moments_k,
    prior_means,
    shrink_values,
    split_half_k,
)

S = ShrinkSettings(prior_min_minutes=0, split_half_min_minutes=100, moments_min_minutes=50, k_min=1, k_max=1e6)


def test_shrink_formula_by_hand():
    # w = m/(m+k): 100/(100+100) = .5 → 10*.5 + 0*.5 = 5 ; 300/(300+100) = .75 → 7.5
    out = shrink_values(np.array([10.0, 10.0, np.nan]), np.array([100.0, 300.0, 50.0]), np.zeros(3), 100)
    assert out[:2] == pytest.approx([5.0, 7.5]) and np.isnan(out[2])


def test_prior_is_minutes_weighted_group_mean():
    x = np.array([1.0, 3.0] * 10 + [10.0] * 10)
    m = np.array([100.0, 300.0] * 10 + [200.0] * 10)
    g = np.array(["G"] * 20 + ["C"] * 10, dtype=object)
    pri = prior_means(x, m, g, 0)
    assert pri[0] == pytest.approx((1 * 100 + 3 * 300) / 400)  # 2.5
    assert pri[-1] == pytest.approx(10.0)


def test_apply_per_game_shrinks_rate_then_rescales():
    # 10 G players: 20 pts in 20 mpg over 400 min (rate 1.0/min) ... and one 20-min cameo at 2.0/min
    n = 10
    df = pl.DataFrame({
        "pos_group": ["G"] * (n + 1),
        "mpg": [20.0] * n + [10.0],
        "total_min": [400.0] * n + [20.0],
        "pts_pg": [20.0] * n + [20.0],
    })
    cfg = Shrinkage(settings=S, metrics={"pts_pg": {"type": "per_game", "method": "fixed", "k": 20.0}})
    out = apply_shrinkage(df, cfg)
    # cameo: prior = weighted mean rate = (10*400*1 + 20*2)/(4020) ; w = 20/40 = .5
    prior = (n * 400 * 1.0 + 20 * 2.0) / (n * 400 + 20)
    assert out["pts_pg"][-1] == pytest.approx((0.5 * 2.0 + 0.5 * prior) * 10.0)
    assert out["pts_pg"][0] == pytest.approx((400 / 420 * 1.0 + 20 / 420 * prior) * 20.0)
    assert df["pts_pg"][-1] == 20.0  # input untouched


def test_on_off_exposure():
    df = pl.DataFrame({"total_min": [1000.0, 200.0], "team_games": [24, 24]})  # T = 1152
    assert exposure(df, "on_off") == pytest.approx([1000 * 152 / 1152, 200 * 952 / 1152])
    assert exposure(df, "minutes") == pytest.approx([1000.0, 200.0])


def _simulate(true_k: float, n_players: int = 600, games: int = 30, mpg: float = 30.0, seed: int = 7):
    """Poisson events at rate λ/min with λ ~ Gamma(a, scale=1/k): Var(rate over m min) = λ/m,
    so noise σ² = E[λ] = a/k and true variance τ² = a/k² ⇒ k = σ²/τ²."""
    rng = np.random.default_rng(seed)
    lam = rng.gamma(shape=20.0, scale=1.0 / true_k, size=n_players)
    rows = []
    for pid, lm in enumerate(lam):
        for gi in range(games):
            rows.append((pid, dt.date(2026, 10, 20) + dt.timedelta(days=gi), str(gi), mpg, rng.poisson(lm * mpg)))
    return pl.DataFrame(rows, schema=["player_id", "game_date", "game_id", "min", "pts"], orient="row")


def test_split_half_recovers_k():
    logs = _simulate(true_k=100.0)
    est = split_half_k(logs, "pts_pg", S)
    assert est.k == pytest.approx(100.0, rel=0.25)


def test_moments_recovers_k():
    rng = np.random.default_rng(3)
    n, k_true, tau = 4000, 300.0, 2.0
    minutes = rng.uniform(100, 2000, n)
    truth = rng.normal(0, tau, n)
    sigma2 = k_true * tau**2  # σ²/τ² = k
    x = truth + rng.normal(0, np.sqrt(sigma2 / minutes))
    est = moments_k(x, minutes, np.full(n, "G", dtype=object), "bpm", S)
    assert est.k == pytest.approx(k_true, rel=0.25)


def test_moments_caps_k_without_signal():
    rng = np.random.default_rng(5)
    minutes = rng.uniform(100, 2000, 2000)
    x = rng.normal(0, np.sqrt(100 / minutes))  # pure noise
    est = moments_k(x, minutes, np.full(2000, "G", dtype=object), "on_off", S.model_copy(update={"k_max": 5000}))
    assert est.k >= 1000


def test_empirical_bayes_in_player_model(six_players, tiny_weights, tiny_season):
    """F (30 min) leads every raw stat; with k=200 his BPM shrinks to near the C-group prior,
    so he no longer outranks A on impact. Qualified A–E barely move (≥400 min, same k)."""
    w = tiny_weights.model_copy(deep=True)
    w.reliability.small_sample_method = "empirical_bayes"
    cfg = Shrinkage(settings=ShrinkSettings(prior_min_minutes=100), metrics={
        m: {"type": "rate", "method": "fixed", "k": 200.0} for m in ("bpm", "dbpm", "tov_pct")})
    out = score_players(six_players, w, tiny_season, shrink_cfg=cfg)
    imp = dict(zip(out["player_key"], out["impact_score"], strict=True))
    assert imp["F"] < imp["A"]
    raw = score_players(six_players, tiny_weights, tiny_season)
    assert dict(zip(raw["player_key"], raw["impact_score"], strict=True))["F"] == pytest.approx(100)
    assert out["bpm"].to_list() == six_players["bpm"].to_list()  # output keeps observed stats
