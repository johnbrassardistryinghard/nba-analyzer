"""M1 game ratings: hand-computed fixtures for game results, the ridge, recency, the rebuilt published method and
the sim's Phi win probability (Python and the JS port)."""

import datetime as dt

import numpy as np
import polars as pl
import pytest

from nba.config import GameRatings, TeamOutlook
from nba.model.games import phi
from nba.model.ratings import current_method, final_ratings, fit_ratings, game_results, recency_weights
from nba.model.sim import _p_home, simulate, team_ratings

D = dt.date
CFG = GameRatings(enabled=True, half_life_days=None, lambda_games=1e-9, carryover=0.0)
OUT = TeamOutlook(recent_form_weight=0.15, games=82, win_pct_per_srs_point=0.033, regress_games=20,
                  home_court_points=2.0, game_margin_sd=12.5, sims=3000, seed=3)


def _row(gid, day, team, opp, home, pts, opp_pts, fga=90):
    # possessions = fga + 0.44 * 25 - 10 + 15 = fga + 16
    return {"game_id": gid, "game_date": day, "team": team, "opp": opp, "home": home, "pts": pts,
            "opp_pts": opp_pts, "fga": fga, "fta": 25, "oreb": 10, "tov": 15}


def test_game_results_possessions_and_rest():
    rows = pl.DataFrame([
        _row("1", D(2026, 10, 20), "A", "B", True, 110, 100, fga=90),   # A 106 poss, B 96 -> 101
        _row("1", D(2026, 10, 20), "B", "A", False, 100, 110, fga=80),
        _row("2", D(2026, 10, 21), "B", "A", True, 95, 99),             # both on the second night
        _row("2", D(2026, 10, 21), "A", "B", False, 99, 95),
        _row("3", D(2026, 10, 23), "A", "C", True, 120, 101),           # A 2 days' rest, C first game
        _row("3", D(2026, 10, 23), "C", "A", False, 101, 120),
    ])
    g = game_results(rows)
    assert g["game_id"].to_list() == ["1", "2", "3"]
    first = g.row(0, named=True)
    assert (first["home"], first["away"], first["margin"]) == ("A", "B", 10)
    assert first["poss"] == pytest.approx(101.0)
    assert first["y100"] == pytest.approx(1000 / 101)
    assert (first["b2b_home"], first["b2b_away"]) == (False, False)        # no previous game
    second = g.row(1, named=True)
    assert (second["home"], second["margin"], second["b2b_home"], second["b2b_away"]) == ("B", -4, True, True)
    third = g.row(2, named=True)
    assert (third["rest_home"], third["rest_away"], third["b2b_home"], third["b2b_away"]) == (2, None, False, False)


def _games(rows):
    """rows: (day, home, away, y100) -> the game_results columns fit_ratings reads (poss 100: margin = y100)."""
    return pl.DataFrame([{"game_id": str(i), "game_date": d, "home": h, "away": a, "y100": float(y),
                          "margin": round(y), "poss": 100.0, "b2b_home": False, "b2b_away": False}
                         for i, (d, h, a, y) in enumerate(rows)])


def test_ridge_recovers_a_balanced_round_robin():
    # true ratings A +4, B 0, C -4; home edge 2; everyone hosts everyone once: y = r_h - r_a + 2
    r = {"A": 4.0, "B": 0.0, "C": -4.0}
    rows = [(D(2026, 11, 1), h, a, r[h] - r[a] + 2.0) for h in r for a in r if h != a]
    fit = fit_ratings(_games(rows), D(2026, 11, 2), CFG, teams=list(r), home=2.0, b2b=0.0)
    for t, v in r.items():
        assert fit.ratings[t] == pytest.approx(v, abs=1e-6)
    assert fit.games == {"A": 4, "B": 4, "C": 4}
    assert fit.pace == pytest.approx(100.0)


def test_ridge_shrinkage_by_hand_and_prior():
    # one game, A beat B by 10 per 100, lambda 1, no home edge:
    #   (1 + 1) a - b = 10 ; -a + (1 + 1) b = -10  ->  a = 10/3, b = -10/3
    g = _games([(D(2026, 11, 1), "A", "B", 10.0)])
    fit = fit_ratings(g, D(2026, 11, 2), CFG, teams=["A", "B"], home=0.0, b2b=0.0, lam=1.0)
    assert fit.ratings["A"] == pytest.approx(10 / 3)
    assert fit.ratings["B"] == pytest.approx(-10 / 3)
    # a huge lambda returns the prior; games on or after as_of are ignored
    prior = {"A": -1.0, "B": 2.0}
    big = fit_ratings(g, D(2026, 11, 2), CFG, teams=["A", "B"], home=0.0, b2b=0.0, lam=1e9, prior=prior)
    assert big.ratings == pytest.approx(prior, abs=1e-6)
    none = fit_ratings(g, D(2026, 11, 1), CFG, teams=["A", "B"], home=0.0, b2b=0.0, prior=prior)
    assert none.ratings == prior and none.games == {"A": 0, "B": 0}


def test_back_to_back_offset_and_recency():
    # B on a back-to-back lost by 10 + 1.5: the b2b offset removes 1.5 -> same as a plain 10-point game
    g = _games([(D(2026, 11, 1), "A", "B", 11.5)]).with_columns(pl.lit(True).alias("b2b_away"))
    fit = fit_ratings(g, D(2026, 11, 2), CFG, teams=["A", "B"], home=0.0, b2b=1.5, lam=1.0)
    assert fit.ratings["A"] == pytest.approx(10 / 3)
    assert recency_weights(np.array([0.0, 30.0, 60.0]), 30.0) == pytest.approx([1.0, 0.5, 0.25])
    assert recency_weights(np.array([0.0, 99.0]), None) == pytest.approx([1.0, 1.0])


def test_final_ratings_are_centred():
    r = {"A": 7.0, "B": 3.0, "C": 2.0}            # mean 4 -> centred +3, -1, -2
    rows = [(D(2026, 11, 1), h, a, r[h] - r[a]) for h in r for a in r if h != a]
    f = final_ratings(_games(rows), CFG, home=0.0, b2b=0.0)
    assert f == pytest.approx({"A": 3.0, "B": -1.0, "C": -2.0}, abs=1e-6)


def test_current_method_rebuilds_the_published_rating():
    # A: +10 in 100 poss, +20 in 120 poss -> net 100 * 30 / 220 = 13.636..; last-10 margin 15; g = 2
    # rating = 0.85 * 13.636 * 2/22 + 0.15 * 15 * 2/22 = 1.25826..
    g = pl.DataFrame({"game_date": [D(2026, 11, 1), D(2026, 11, 3)], "home": ["A", "A"], "away": ["B", "B"],
                      "margin": [10, 20], "poss": [100.0, 120.0]})
    fit = current_method(g, D(2026, 11, 4), OUT, ["A", "B", "C"])
    assert fit.ratings["A"] == pytest.approx(0.85 * (3000 / 220) * 2 / 22 + 0.15 * 15 * 2 / 22)
    assert fit.ratings["B"] == pytest.approx(-fit.ratings["A"])
    assert fit.ratings["C"] == 0.0 and fit.games["C"] == 0
    assert fit.pace == pytest.approx(110.0)


def test_sim_phi_matches_the_games_page():
    # rating gap 1 + home 2 = 3 points; Phi(3 / 12) = 0.5987
    p = _p_home(np.array([3.0]), np.array([2.0]), OUT, sd=12.0)
    assert p[0] == pytest.approx(phi(3 / 12))
    assert p[0] == pytest.approx(0.59871, abs=1e-5)
    lin = _p_home(np.array([3.0]), np.array([2.0]), OUT)
    assert lin[0] == pytest.approx(0.5 + 0.033 * 3)


def test_team_ratings_use_game_rtg_when_present():
    t = pl.DataFrame({"team": ["A", "B"], "games": [20, 20], "net_rtg": [10.0, -10.0], "last10_mov": [10.0, -10.0],
                      "game_rtg": [4.5, -3.0]})
    r, sd = team_ratings(t, OUT)
    assert r.tolist() == [4.5, -3.0]
    assert sd[0] == pytest.approx(12.5 / np.sqrt(40))
    r0, _ = team_ratings(t.with_columns(pl.lit(None, pl.Float64).alias("game_rtg")), OUT)
    assert r0[0] == pytest.approx(0.85 * 10 * 20 / 40 + 0.15 * 10 * 10 / 30)   # all null -> net-rating formula (4.75)


def test_sim_with_game_sd_runs_and_favours_the_better_team():
    teams = pl.DataFrame([{"team": f"{c}{i}", "conference": "East" if c == "E" else "West", "games": 20, "w": 10,
                           "l": 10, "net_rtg": 0.0, "last10_mov": 0.0, "game_rtg": 8.0 if i == 0 else 0.0}
                          for c in "EW" for i in range(15)])
    codes = teams["team"].to_list()
    sched = pl.DataFrame([{"home": codes[i], "away": codes[(i + k) % 30], "status": 1}
                          for i in range(30) for k in range(1, 5) for _ in range(5)])
    res = simulate(teams, sched, OUT, game_sd=12.0).teams
    w = dict(zip(res["team"], res["proj_w"], strict=True))
    assert w["E0"] > w["E5"] + 5 and w["W0"] > w["W5"] + 5
    assert res["playoff_pct"].sum() == pytest.approx(1600.0, abs=0.01)
