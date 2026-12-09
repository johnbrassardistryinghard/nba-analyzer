from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl
import pytest

from nba.ingest.stints import build_stints, clock_to_elapsed
from nba.model.rapm import build_design, cv_lambda, fit_rapm

D = dt.date(2026, 11, 1)


def _sim_stints(n_players=60, n_stints=6000, noise=12.0, seed=1):
    """Random 5v5 stints; true O (pts/100 added) and D (pts/100 allowed) per player.
    y_home = 110 + 1.5 (home) + sum O(home) + sum D(away) + noise/sqrt(poss/100)."""
    rng = np.random.default_rng(seed)
    o_true = rng.normal(0, 2.0, n_players)
    d_true = rng.normal(0, 1.5, n_players)
    rows = []
    for i in range(n_stints):
        ten = rng.choice(n_players, 10, replace=False)
        h, a = ten[:5], ten[5:]
        poss = float(rng.integers(8, 30))
        sd = noise / np.sqrt(poss / 100)
        yh = 110 + 1.5 + o_true[h].sum() + d_true[a].sum() + rng.normal(0, sd)
        ya = 110 + o_true[a].sum() + d_true[h].sum() + rng.normal(0, sd)
        rows.append({"game_id": f"g{i // 30}", "game_date": D, "home_ids": [int(x) for x in h],
                     "away_ids": [int(x) for x in a], "home_pts": yh * poss / 100, "away_pts": ya * poss / 100,
                     "poss": poss, "valid": True})
    df = pl.DataFrame(rows, schema_overrides={"home_ids": pl.List(pl.Int64), "away_ids": pl.List(pl.Int64)})
    return df, o_true, d_true


def test_design_shape_and_rows():
    s, _, _ = _sim_stints(n_players=12, n_stints=3)
    d = build_design(s)
    assert d.X.shape == (6, 2 * 12 + 2)
    row0 = d.X[0].toarray().ravel()
    assert row0[:12].sum() == 5 and row0[12:24].sum() == 5 and row0[24] == 1 and row0[25] == 1
    assert d.X[1].toarray().ravel()[24] == 0  # away-offense row has no home flag
    assert d.w[0] == d.w[1] == s["poss"][0]


def test_recovers_true_effects():
    s, o_true, d_true = _sim_stints()
    fit = fit_rapm(s, lam=50.0)
    t = fit.table.sort("player_id")
    assert np.corrcoef(t["rapm_o"].to_numpy(), o_true)[0, 1] > 0.9
    # D effects have a smaller true spread (SD 1.5 vs 2.0) under the same noise, so lower recovery is expected;
    # rapm_d is sign-flipped (positive = good defense).
    assert np.corrcoef(t["rapm_d"].to_numpy(), -d_true)[0, 1] > 0.75
    assert fit.home_adv == pytest.approx(1.5, abs=1.0)
    # standard errors (relative to the average player) are calibrated: z-scores have SD ≈ 1
    truth = (o_true - d_true) - (o_true - d_true).mean()
    z = (t["rapm"].to_numpy() - truth) / t["rapm_se"].to_numpy()
    assert 0.75 < np.std(z) < 1.35


def test_huge_lambda_returns_prior():
    s, _, _ = _sim_stints(n_stints=500)
    prior = pl.DataFrame({"player_id": list(range(60)), "obpm": [2.0] * 60, "dbpm": [-1.0] * 60})
    t = fit_rapm(s, lam=1e9, prior=prior, prefix="xrapm").table
    assert t["xrapm_o"].to_numpy() == pytest.approx(2.0, abs=1e-3)
    assert t["xrapm_d"].to_numpy() == pytest.approx(-1.0, abs=1e-3)
    assert fit_rapm(s, lam=1e9).table["rapm"].abs().max() < 1e-3  # pure RAPM → 0


def test_cv_prefers_moderate_lambda():
    s, _, _ = _sim_stints(n_stints=3000)
    scores = cv_lambda(s, [1.0, 50.0, 1e7], folds=4)
    assert scores[50.0] < scores[1e7]  # some fitting beats predicting the mean


def test_clock_to_elapsed():
    assert clock_to_elapsed(1, "PT12M00.00S") == 0
    assert clock_to_elapsed(1, "PT00M00.00S") == 7200
    assert clock_to_elapsed(4, "PT00M00.00S") == 28800
    assert clock_to_elapsed(5, "PT02M30.00S") == 28800 + 3000 - 1500


def _mini_game():
    """Home H1–H5 all game, away A1–A5 then A6 replaces A5 at 6:00 of Q1 (t=3600)."""
    rot = []
    for p in range(1, 6):
        rot.append({"team_id": 1, "person_id": p, "in_time_real": 0.0, "out_time_real": 28800.0})
    for p in range(11, 15):
        rot.append({"team_id": 2, "person_id": p, "in_time_real": 0.0, "out_time_real": 28800.0})
    rot.append({"team_id": 2, "person_id": 15, "in_time_real": 0.0, "out_time_real": 3600.0})
    rot.append({"team_id": 2, "person_id": 16, "in_time_real": 3600.0, "out_time_real": 28800.0})

    def ev(clock, team, loc, action, sub, sh, sa, period=1):
        return {"period": period, "clock": clock, "teamId": team, "location": loc, "actionType": action,
                "subType": sub, "personId": 1, "scoreHome": sh, "scoreAway": sa}
    pbp = [
        ev("PT11M00.00S", 1, "h", "Made Shot", "Jump Shot", "2", "0"),
        ev("PT10M00.00S", 2, "v", "Missed Shot", "Jump Shot", "", ""),
        ev("PT09M59.00S", 2, "v", "Rebound", "", "", ""),          # offensive rebound (away)
        ev("PT09M50.00S", 2, "v", "Made Shot", "Layup", "2", "2"),
        ev("PT06M00.00S", 1, "h", "Turnover", "Bad Pass", "", ""),  # at the sub instant → first stint
        ev("PT05M00.00S", 2, "v", "Free Throw", "Free Throw 1 of 2", "2", "3"),
        ev("PT05M00.00S", 2, "v", "Free Throw", "Free Throw 2 of 2", "2", "4"),
        ev("PT00M00.00S", 1, "h", "Made Shot", "Jump Shot", "5", "4", period=4),
    ]
    return pl.DataFrame(rot), pl.DataFrame(pbp)


def test_build_stints_mini_game():
    rot, pbp = _mini_game()
    st = build_stints("g", D, rot, pbp)
    assert st.height == 2 and st["valid"].all()
    s1, s2 = st.row(0, named=True), st.row(1, named=True)
    assert s1["away_ids"] == [11, 12, 13, 14, 15] and s2["away_ids"] == [11, 12, 13, 14, 16]
    assert (s1["home_pts"], s1["away_pts"]) == (2, 2) and (s2["home_pts"], s2["away_pts"]) == (3, 2)
    # stint 1: home FGA 1 + TOV 1 = 2 ; away FGA 2 - OREB 1 = 1
    assert (s1["home_poss"], s1["away_poss"]) == (2, 1)
    # stint 2: home FGA 1 ; away 0.44*2 FTA
    assert s2["home_poss"] == 1 and s2["away_poss"] == pytest.approx(0.88)
    assert st["seconds"].sum() == 2880
