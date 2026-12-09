import datetime as dt

import numpy as np
import polars as pl
import pytest

from nba.config import TeamOutlook
from nba.model.sim import simulate, team_ratings

CFG = TeamOutlook(recent_form_weight=0.0, games=82, win_pct_per_srs_point=0.033, regress_games=20,
                  home_court_points=2.0, game_margin_sd=12.5, sims=4000, seed=1)


def _league(strong: str = "E0"):
    teams = []
    for c in ("E", "W"):
        for i in range(15):
            code = f"{c}{i}"
            teams.append({"team": code, "conference": "East" if c == "E" else "West", "games": 20, "w": 10,
                          "l": 10, "net_rtg": 12.0 if code == strong else 0.0, "last10_mov": 0.0})
    teams = pl.DataFrame(teams)
    codes = teams["team"].to_list()
    rng = np.random.default_rng(0)
    rows = []
    for g in range(30 * 62 // 2):  # 62 remaining games per team on average
        h, a = rng.choice(30, 2, replace=False)
        rows.append({"game_id": str(g), "game_date": dt.date(2027, 1, 1), "status": 1,
                     "home": codes[h], "away": codes[a], "home_pts": 0, "away_pts": 0})
    return teams, pl.DataFrame(rows)


def test_regression_to_mean():
    teams, _ = _league()
    r, sd = team_ratings(teams, CFG)
    assert r[0] == pytest.approx(12.0 * 20 / 40)   # g/(g+20) shrink
    assert sd[0] == pytest.approx(12.5 / np.sqrt(40))


def test_totals_and_odds():
    teams, sched = _league()
    res = simulate(teams, sched, CFG)
    t = res.teams
    assert t["proj_w"].sum() + t["proj_l"].sum() == pytest.approx(2 * (30 * 20 / 2 + sched.height) / 1 * 1)
    assert t["proj_w"].sum() == pytest.approx(30 * 10 + sched.height)  # every game has one winner
    assert t["title_pct"].sum() == pytest.approx(100.0)
    assert t["finals_pct"].sum() == pytest.approx(200.0)
    e_playoff = t.filter(pl.col("conference") == "East")["playoff_pct"].sum()
    assert e_playoff == pytest.approx(800.0)                         # 8 playoff teams per conference
    best = t.sort("title_pct", descending=True).row(0, named=True)
    assert best["team"] == "E0" and best["title_pct"] > 100 / 30
    seeds = res.seeds.group_by("team").agg(pl.col("pct").sum())
    assert seeds["pct"].to_numpy() == pytest.approx(100.0)
    assert res.seconds < 10
