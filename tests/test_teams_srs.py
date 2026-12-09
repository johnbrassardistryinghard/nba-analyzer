import datetime as dt

import polars as pl
import pytest

from nba.ingest.freshness import check_freshness
from nba.model.srs import solve_srs, team_results
from nba.model.team import score_teams

D = dt.date(2026, 11, 1)


def _sched():
    # A beats B by 10, B beats C by 10, A beats C by 20  →  SRS A=+10, B=0, C=-10
    return pl.DataFrame({
        "game_id": ["1", "2", "3", "4"], "game_date": [D, D, D, D + dt.timedelta(days=1)],
        "status": [3, 3, 3, 1], "home": ["A", "B", "A", "C"], "away": ["B", "C", "C", "A"],
        "home_pts": [110, 100, 120, 0], "away_pts": [100, 90, 100, 0],
    })


def test_srs_exact():
    assert solve_srs(_sched()) == pytest.approx({"A": 10.0, "B": 0.0, "C": -10.0})


def test_team_results():
    r = {row["team"]: row for row in team_results(_sched()).iter_rows(named=True)}
    assert (r["A"]["w"], r["A"]["l"], r["A"]["mov"], r["A"]["sos"]) == (2, 0, 15.0, pytest.approx(-5.0))
    assert r["C"]["win_pct"] == 0.0
    assert sum(v["w"] for v in r.values()) == sum(v["l"] for v in r.values())


def test_team_scores(tiny_weights):
    t = pl.DataFrame({"team": ["A", "B", "C"], "ortg": [120.0, 110.0, 100.0], "drtg": [100.0, 110.0, 105.0],
                      "win_pct": [0.8, 0.5, 0.2], "net_rtg": [20.0, 0.0, -5.0]})
    out = score_teams(t, tiny_weights)
    assert out["offense_rank"].to_list() == [1, 2, 3]
    assert out["defense_rank"].to_list() == [1, 3, 2]  # lower DRtg is better
    assert out["power_score"].to_list() == pytest.approx([500 / 6, 50.0, 100 / 6])


def test_freshness():
    s = _sched()
    assert check_freshness(s, D + dt.timedelta(days=1), D).ok
    stale = check_freshness(s, D + dt.timedelta(days=1), D - dt.timedelta(days=1))
    assert not stale.ok and "stale" in stale.message
    assert not check_freshness(s, D + dt.timedelta(days=2), D + dt.timedelta(days=1)).ok  # game 4 not final
    assert check_freshness(s, D + dt.timedelta(days=5), None).ok  # no games yesterday
