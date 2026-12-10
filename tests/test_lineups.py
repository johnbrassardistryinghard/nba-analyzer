"""Lineups: hand-computed one-game fixture.

Home H: s1 (0-600 s) unit U1 = 1-2-3-4-5 wins 20-10 on 20 possessions; s2 (600-2600 s) U2 = 1-2-3-4-6 loses
30-40 on 40; s3 (2600-2880 s, i.e. the last 4:40 of the 4th, tied 50-50 when it starts) U1 wins 8-4 on 6.
A trailing invalid stint (4 players) is ignored. Away A uses 11-12-13-14-15 throughout.
"""

from __future__ import annotations

import datetime as dt

import polars as pl
import pytest

from nba.config import Lineups
from nba.model.lineups import backtest_split, lineup_table, team_sides, unit_ratings

CFG = Lineups(min_minutes={5: 30, 3: 60, 2: 100}, keep_per_team={5: 15, 3: 10, 2: 10}, clutch_seconds=300,
              clutch_margin=5, paper_min_minutes=20)
U1, U2, AW = [1, 2, 3, 4, 5], [1, 2, 3, 4, 6], [11, 12, 13, 14, 15]
RAPM = {1: 1.0, 2: 1.0, 3: 1.0, 4: 1.0, 5: 2.0, 6: -1.0}  # away players unknown -> 0
SCHED = pl.DataFrame({"game_id": ["G1"], "home": ["H"], "away": ["A"]})


def _stints() -> pl.DataFrame:
    return pl.DataFrame({
        "game_id": ["G1"] * 4, "game_date": [dt.date(2026, 11, 1)] * 4,
        "start": [0.0, 6000.0, 26000.0, 28800.0], "end": [6000.0, 26000.0, 28800.0, 28900.0],
        "seconds": [600.0, 2000.0, 280.0, 10.0],
        "home_ids": [U1, U2, U1, [1, 2, 3, 4]], "away_ids": [AW, AW, AW, AW],
        "home_pts": [20.0, 30.0, 8.0, 0.0], "away_pts": [10.0, 40.0, 4.0, 0.0],
        "poss": [20.0, 40.0, 6.0, 0.0], "valid": [True, True, True, False],
    }, schema_overrides={"home_ids": pl.List(pl.Int64), "away_ids": pl.List(pl.Int64)})


def test_team_sides_clutch_flag():
    s = team_sides(_stints(), SCHED, CFG).filter(pl.col("team") == "H").sort("seconds")
    assert s.height == 3                                    # invalid stint dropped
    assert s["clutch"].to_list() == [True, False, False]    # s3 (280 s): last 5 min, tied; s1/s2 earlier


def test_five_man_ratings_and_expected():
    u = unit_ratings(team_sides(_stints(), SCHED, CFG), 5, RAPM)
    u1 = u.filter(pl.col("key") == "1-2-3-4-5").row(0, named=True)
    assert u1["minutes"] == pytest.approx(880 / 60) and u1["poss"] == 26
    assert u1["ortg"] == pytest.approx(100 * 28 / 26) and u1["drtg"] == pytest.approx(100 * 14 / 26)
    assert u1["net"] == pytest.approx(100 * 14 / 26) and u1["exp_net"] == pytest.approx(6.0)
    assert u1["clutch_minutes"] == pytest.approx(280 / 60) and u1["clutch_net"] == pytest.approx(100 * 4 / 6)
    u2 = u.filter(pl.col("key") == "1-2-3-4-6").row(0, named=True)
    assert u2["net"] == pytest.approx(-25.0) and u2["exp_net"] == pytest.approx(3.0) and u2["clutch_net"] is None
    aw = u.filter(pl.col("team") == "A").row(0, named=True)
    assert aw["minutes"] == pytest.approx(48.0) and aw["net"] == pytest.approx(-400 / 66)


def test_pairs_use_the_five_actually_on_court():
    u = unit_ratings(team_sides(_stints(), SCHED, CFG), 2, RAPM).filter(pl.col("team") == "H")
    assert u.height == 14                                   # 10 + 10 pairs, 6 shared (within 1-2-3-4)
    p = u.filter(pl.col("key") == "1-2").row(0, named=True)
    assert p["minutes"] == pytest.approx(48.0) and p["net"] == pytest.approx(400 / 66)
    assert p["exp_net"] == pytest.approx((6 * 20 + 3 * 40 + 6 * 6) / 66)


def test_closing_used_vs_paper():
    t = lineup_table(_stints(), SCHED, RAPM, CFG).filter(pl.col("size") == 5)
    h = {r["key"]: r for r in t.filter(pl.col("team") == "H").iter_rows(named=True)}
    assert h["1-2-3-4-5"]["closing_used"] and not h["1-2-3-4-5"]["closing_paper"]  # 14.7 min < 20 on paper
    assert h["1-2-3-4-6"]["closing_paper"] and h["1-2-3-4-6"]["rated"]             # 33.3 min >= 30
    assert not h["1-2-3-4-5"]["rated"]


def test_split_backtest_splits_at_median_date():
    from nba.model.lineups import split_backtest
    g2 = _stints().with_columns(pl.lit("G2").alias("game_id"), pl.lit(dt.date(2026, 11, 5)).alias("game_date"))
    sched = pl.DataFrame({"game_id": ["G1", "G2"], "home": ["H", "H"], "away": ["A", "A"]})
    res = split_backtest(pl.concat([_stints(), g2]), sched, 2000.0, CFG, min_minutes={5: 10.0})
    assert res["split"] == dt.date(2026, 11, 1) and (res["games_first"], res["games_second"]) == (1, 1)
    assert res[5] == {"n": 3}                   # U1, U2 and the away unit: too few (< 5) to score


def test_lineup_report_text():
    from nba.model.lineups import lineup_report
    res = {"split": dt.date(2026, 11, 20), "games_first": 170, "games_second": 172, "min_minutes": {5: 15, 2: 40},
           5: {"n": 40, "r_raw": 0.10, "r_rapm": 0.30, "r_blend": 0.25, "rmse_raw": 30.0, "rmse_rapm": 15.0,
               "rmse_blend": 18.0},
           2: {"n": 3}}
    md = lineup_report(res, "2026-12-09")
    assert "| Players' earlier RAPM (sum) | 0.30 | 15.0 |" in md
    assert "Best predictor here: **Players' earlier RAPM (sum)**" in md
    assert "Two-man pairs (≥ 40 min in each half, n = 3)" in md and "Too few units qualify yet." in md


def test_backtest_split_perfect_and_inverted():
    keys = [f"k{i}" for i in range(5)]
    first = pl.DataFrame({"team": ["T"] * 5, "key": keys, "net": [1.0, 2, 3, 4, 5], "exp_net": [5.0, 4, 3, 2, 1],
                          "minutes": [20.0] * 5})
    second = pl.DataFrame({"team": ["T"] * 5, "key": keys, "net": [1.0, 2, 3, 4, 5], "poss": [10.0] * 5,
                           "minutes": [20.0] * 5})
    r = backtest_split(first, second, 15)
    assert r["n"] == 5 and r["r_raw"] == pytest.approx(1.0) and r["r_rapm"] == pytest.approx(-1.0)
    assert r["rmse_raw"] == pytest.approx(0.0) and r["rmse_rapm"] == pytest.approx(8 ** 0.5)
    assert backtest_split(first, second, 25) == {"n": 0}
