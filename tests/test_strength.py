"""Player-based team strength (model/strength.py): hand-computed fixtures."""

import datetime as dt

import numpy as np
import polars as pl
import pytest

from nba.config import TeamStrength
from nba.model.strength import (
    absence_change,
    blend_walk_forward,
    live_strength,
    project_minutes,
    rosters,
    strength_absences,
    team_strength,
)

D = dt.date(2026, 11, 1)
CFG = TeamStrength(recent_games=2, roster_days=5, default_min=8.0, unknown_impact=-1.5, w_players=0.5)


def _box(rows):
    return pl.DataFrame(rows, schema={"game_id": pl.Utf8, "game_date": pl.Date, "team": pl.Utf8,
                                      "player_id": pl.Int64, "min": pl.Float64, "dnp": pl.Boolean,
                                      "reason": pl.Utf8}, orient="row")


BOX = _box([
    # player 1 (AAA): 30, 20, 10 -> last two = 15
    ("g1", D, "AAA", 1, 30.0, False, None),
    ("g2", D + dt.timedelta(days=2), "AAA", 1, 20.0, False, None),
    ("g3", D + dt.timedelta(days=4), "AAA", 1, 10.0, False, None),
    # player 2 (AAA): 24, coach's decision (0), injured (skipped) -> last two available = 24, 0 -> 12
    ("g1", D, "AAA", 2, 24.0, False, None),
    ("g2", D + dt.timedelta(days=2), "AAA", 2, None, True, "COACH'S DECISION"),
    ("g3", D + dt.timedelta(days=4), "AAA", 2, None, True, "RIGHT ANKLE SPRAIN"),
    # player 3: AAA then BBB (traded), last seen day 2
    ("g1", D, "AAA", 3, 12.0, False, None),
    ("g2", D + dt.timedelta(days=2), "BBB", 3, 18.0, False, None),
    # no NBA id: ignored
    ("g1", D, "AAA", None, 40.0, False, None),
])


def test_project_minutes_last_n_available_games():
    p = project_minutes(BOX, D + dt.timedelta(days=5), CFG).sort("player_id")
    got = {r["player_id"]: (r["team"], r["proj_min"], r["last_date"]) for r in p.iter_rows(named=True)}
    assert got[1] == ("AAA", 15.0, D + dt.timedelta(days=4))
    assert got[2] == ("AAA", 12.0, D + dt.timedelta(days=2))     # the injured game does not count
    assert got[3] == ("BBB", 15.0, D + dt.timedelta(days=2))     # latest team
    assert len(got) == 3
    # only games before as_of count
    early = project_minutes(BOX, D + dt.timedelta(days=2), CFG)
    assert dict(zip(early["player_id"].to_list(), early["proj_min"].to_list(), strict=True)) == {1: 30.0, 2: 24.0,
                                                                                               3: 12.0}


def test_rosters_window():
    p = project_minutes(BOX, D + dt.timedelta(days=5), CFG)
    r = rosters(p, D + dt.timedelta(days=8), CFG)      # window: last_date >= day 3
    assert r == {"AAA": [1]}
    r = rosters(p, D + dt.timedelta(days=5), CFG)      # window: last_date >= day 0
    assert sorted(r["AAA"]) == [1, 2] and r["BBB"] == [3]


def test_team_strength_by_hand():
    # x = 4, 0, -2 at 30, 10, 20 minutes: 5 * (120 + 0 - 40) / 60 = 6.6667
    assert team_strength([4.0, 0.0, -2.0], [30.0, 10.0, 20.0], CFG) == pytest.approx(20 / 3)
    # unknown impact -> -1.5, unknown minutes -> 8: 5 * (4*30 + -1.5*10 + 2*8) / 48 = 5 * 121 / 48
    assert team_strength([4.0, None, 2.0], [30.0, 10.0, None], CFG) == pytest.approx(5 * 121 / 48)
    assert team_strength([float("nan")], [0.0], CFG) == 0.0


def test_absence_change_redistributes_minutes():
    roster = [{"k": "a", "x": 4.0, "pm": 30.0}, {"k": "b", "x": 0.0, "pm": 10.0}, {"k": "c", "x": -2.0, "pm": 20.0}]
    # without a: 5 * (0 - 40) / 30 = -6.6667; full 6.6667; change -13.333 x w 0.5 = -6.6667
    assert absence_change(roster, {"a"}, CFG, 0.5) == pytest.approx(-20 / 3)
    # without c: 5 * 120 / 40 = 15; change (15 - 6.6667) x 0.5 = 4.1667 (losing a bad player helps)
    assert absence_change(roster, {"c"}, CFG, 0.5) == pytest.approx(25 / 6)
    assert absence_change(roster, set(), CFG, 0.5) == 0.0
    frame = pl.DataFrame({"player_key": ["a", "b", "c", "z"], "team": ["AAA", "AAA", "AAA", "BBB"],
                          "x": [4.0, 0.0, -2.0, 1.0], "pm": [30.0, 10.0, 20.0, 30.0]})
    adj, cost = strength_absences(frame, ["a", "c"], CFG)
    # without a and c: only b (x 0) -> 0; change (0 - 6.6667) x 0.5
    assert adj == {"AAA": pytest.approx(-10 / 3)}
    assert cost == {"a": pytest.approx(20 / 3), "c": pytest.approx(-25 / 6)}


def test_blend_walk_forward_by_hand():
    X = np.array([[1.0, 0.0], [0.0, 2.0], [1.0, 1.0]])
    y = np.array([2.0, 2.0, 0.0])
    dates = [1, 1, 2]
    pred, final = blend_walk_forward(X, y, dates, (0.5, 0.5), k=1.0)
    # day 1 rows use the prior
    assert pred[:2] == pytest.approx([0.5, 1.0])
    # day 2: train on rows 0-1. s = mean(X^2) = (1 + 0 + 0 + 4) / 4 = 1.25
    # X'X = diag(1, 4); X'y = (2, 4); b = ((2 + 0.625) / 2.25, (4 + 0.625) / 5.25)
    b = np.array([2.625 / 2.25, 4.625 / 5.25])
    assert pred[2] == pytest.approx(b.sum())
    # final: all rows. s = (1 + 0 + 0 + 4 + 1 + 1) / 6 = 7/6; X'X = [[2,1],[1,5]]; X'y = (2, 4)
    s = 7 / 6
    want = np.linalg.solve(np.array([[2 + s, 1], [1, 5 + s]]), np.array([2 + 0.5 * s, 4 + 0.5 * s]))
    assert final == pytest.approx(want)


def test_live_strength_centres_on_league_mean():
    players = pl.DataFrame({"player_id": [1, 2, 3], "player_key": ["p1", "p2", "p3"], "name": ["A", "B", "C"],
                            "mrapm": [2.0, None, -1.0], "rapm": [9.0, 1.0, 9.0]})
    rating, frame = live_strength(players, BOX, D + dt.timedelta(days=4), ["AAA", "BBB"], CFG)
    # as of day 5: AAA = players 1 (x 2, 15 min) and 2 (x falls back to rapm 1, 12 min): 5 * (30 + 12) / 27
    # BBB = player 3 (x -1, 15 min): -5. Mean = (7.7778 - 5) / 2
    aaa, bbb = 5 * 42 / 27, -5.0
    mean = (aaa + bbb) / 2
    assert rating == {"AAA": pytest.approx(aaa - mean), "BBB": pytest.approx(bbb - mean)}
    assert frame.filter(pl.col("team") == "AAA")["player_key"].to_list() == ["p1", "p2"]   # by minutes
