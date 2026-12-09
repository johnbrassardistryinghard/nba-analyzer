import numpy as np
import polars as pl
import pytest

from nba.config import load_season, load_weights
from nba.model.awards import award_races, dpoy_score
from nba.model.roles import ARCHETYPES, name_clusters
from nba.model.value import add_value


def _players():
    return pl.DataFrame({
        "player_id": [1, 2, 3], "name": ["A", "B", "C"], "team": ["T", "T", "T"],
        "gp": [20, 20, 10], "mpg": [30.0, 20.0, 10.0], "total_min": [600.0, 400.0, 100.0],
        "pts_pg": [20.0, 10.0, 10.0], "ast_pg": [5.0, 5.0, 0.0], "qualified": [True, True, False],
        "vorp": [1.0, .5, 0.0], "ws": [2.0, 1.0, 0.1], "on_off": [3.0, 1.0, -1.0], "availability": [1.0, 1.0, .5],
    })


def test_team_load_by_hand():
    teams = pl.DataFrame({"team": ["T"], "win_pct": [0.6]})
    out = add_value(_players(), teams, load_weights())
    # A: minutes 600/1100, points 400/700, assists 100/200
    assert out["team_load"][0] == pytest.approx(np.mean([600 / 1100, 400 / 700, 100 / 200]))
    assert out["mv_rank"].to_list() == [1, 2, None]


def test_mvp_games_rule():
    p = pl.DataFrame({
        "player_id": [1, 2], "name": ["Healthy", "Hurt"], "team": ["T", "T"], "gp": [20, 10], "mpg": [30.0, 30.0],
        "team_games": [24, 24], "total_min": [600.0, 300.0], "best_player": [80.0, 99.0],
        "most_valuable": [80.0, 99.0], "defense_score": [50.0, 50.0], "qualified": [True, True],
        "is_rookie": [False, False], "pts_pg": [1.0, 1.0], "reb_pg": [1.0, 1.0], "ast_pg": [1.0, 1.0],
        "availability": [1.0, .4]})
    teams = pl.DataFrame({"team": ["T"], "w": [15], "l": [9]})
    a = award_races(p, teams, load_weights(), load_season())
    mvp = a.filter(pl.col("award") == "MVP Deserves")
    assert mvp["name"].to_list() == ["Healthy"]           # 10 of 24 games < 75%: ineligible
    assert mvp["record"][0] == "15-9"


def test_dpoy_credits_raw_impact_over_position_adjustment():
    # Same position-adjusted defense score; the big has far more raw defensive impact and volume.
    n = 6
    p = pl.DataFrame({
        "player_id": list(range(n)), "name": ["Big", "Guard", "x1", "x2", "x3", "Bench"],
        "defense_score": [70.0, 70.0, 50.0, 40.0, 30.0, 99.0], "dbpm": [4.0, 1.0, 0.0, -1.0, -2.0, 5.0],
        "rapm_d": [3.0, 0.5, 0.0, -0.5, -1.0, 4.0], "dws": [4.0, 1.5, 1.0, 0.5, 0.2, 0.5],
        "blk_pct": [8.0, 1.0, 2.0, 1.0, 0.5, 9.0], "total_min": [2400.0, 2300.0, 1500, 1200, 900, 300]})
    s = dpoy_score(p, load_weights())
    assert s[0] > s[1]
    assert np.isnan(s[5])                                  # under 400 minutes: ineligible


def test_cluster_naming_matches_templates():
    cols = ["blk_pct", "height_in", "fg3a_rate", "stl_pct", "deflections_36"]
    big = np.array([2.0, 2.0, -1.5, 0.0, 0.0])
    wing = np.array([0.0, 0.0, 1.5, 1.0, 1.0])
    names = name_clusters(np.vstack([big, wing]), cols)
    assert names[0] == "Rim-Protecting Big" and names[1] in ("3&D Wing", "Defensive Stopper")
    assert set(names) <= set(ARCHETYPES) | {n for n in names if "(" in n}
