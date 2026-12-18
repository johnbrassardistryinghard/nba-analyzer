"""Moneyball player formula (model/player_formula.py): hand-computed fixtures."""

from __future__ import annotations

import numpy as np
import polars as pl
import pytest

from nba.model import player_formula as pf

# A: TSA = 100 + 0.44 x 50 = 122; B: TSA = 80. Both 360 minutes (k = 36 / 360 = 0.1).
TOT = pl.DataFrame({"player_id": [1, 2], "min": [360.0, 360.0], "fga": [100.0, 80.0], "fta": [50.0, 0.0],
                    "pts": [150.0, 80.0], "ast": [40.0, 20.0], "tov": [20.0, 10.0], "orb": [10.0, 20.0],
                    "fg3a": [30.0, 10.0]})


def test_league_ts_and_per36() -> None:
    assert pf.league_ts(TOT.head(1)) == pytest.approx(150 / 244)
    a = pf.per36(TOT.head(1), 0.5).row(0, named=True)
    assert a["scoring"] == pytest.approx((150 - 2 * 0.5 * 122) * 0.1)  # 2.8 points above 50% TS
    assert (a["volume"], a["ast36"], a["tov36"], a["orb36"], a["fg3a36"]) == pytest.approx((12.2, 4, 2, 1, 3))


def test_ridge_recovers_exact_weights() -> None:
    rng = np.random.default_rng(1)
    X = rng.normal(size=(50, 2))
    y = 1 + 2 * X[:, 0] - 3 * X[:, 1]
    b, a, _ = pf.ridge(X, y, np.ones(50), 0.0)
    assert b == pytest.approx([2, -3]) and a == pytest.approx(1)
    b5, _, _ = pf.ridge(X, y, np.ones(50), 5.0)
    assert abs(b5[0]) < 2 and abs(b5[1]) < 3  # the penalty shrinks toward zero


def test_apply_formula_contributions() -> None:
    w = {"scoring": 1.0, "volume": 1.0, "ast36": 1.0, "tov36": -1.0, "orb36": 1.0, "fg3a36": 1.0}
    tm = {"scoring": 0.0, "volume": 10.0, "ast36": 3.0, "tov36": 2.0, "orb36": 1.5, "fg3a36": 2.0}
    t, lg = pf.apply_formula(TOT, {"weights": w, "train_means": tm, "base": 0.5})
    # league: TS 230 / (2 x 202); per 36 over 720 minutes: TSA 10.1, AST 3, TOV 1.5, ORB 1.5, 3PA 2
    assert lg["lg_ts"] == pytest.approx(230 / 404)
    assert (lg["volume"], lg["ast36"], lg["tov36"], lg["orb36"], lg["fg3a36"]) == pytest.approx((10.1, 3, 1.5, 1.5, 2))
    # base moves with the league: 0.5 + 1 x (10.1 - 10) - 1 x (1.5 - 2) = 1.1
    assert lg["base"] == pytest.approx(1.1)
    a = t.row(0, named=True)
    scoring = (150 - 2 * 230 / 404 * 122) * 0.1
    assert a["pf_scoring"] == pytest.approx(scoring)
    assert (a["pf_volume"], a["pf_ast36"], a["pf_tov36"], a["pf_orb36"], a["pf_fg3a36"]) == pytest.approx(
        (2.1, 1.0, -0.5, -0.5, 1.0))
    assert a["pf_off"] == pytest.approx(1.1 + scoring + 2.1 + 1 - 0.5 - 0.5 + 1)


def _box(pid: int, team: str, mins: float, **s) -> dict:
    return {"player_id": pid, "team": team, "dnp": False, "min": mins, "fga": s.get("fga", 10.0),
            "fta": s.get("fta", 0.0), "pts": s.get("pts", 10.0), "ast": s.get("ast", 2.0), "tov": s.get("tov", 1.0),
            "oreb": s.get("oreb", 1.0), "fg3a": s.get("fg3a", 3.0)}


def test_add_formula_value_wins_and_worth() -> None:
    box = pl.DataFrame([_box(1, "AAA", 360.0, pts=14.0, ast=4.0), _box(2, "AAA", 180.0)])
    players = pl.DataFrame({"player_id": [1, 2], "team": ["AAA", "AAA"], "team_games": [10, 10],
                            "rapm_d": [1.0, None], "salary": [5e6, 2e6]})
    w = {k: 0.5 for k in pf.FEATURES}
    f = {"weights": w, "train_means": {k: 0.0 for k in pf.FEATURES}, "base": 0.0}
    p, info = pf.add_formula_value(players, box, f, wins_per_point=2.5, top_n=1)
    a, b = p.row(0, named=True), p.row(1, named=True)
    assert a["pf_def"] == 1.0 and b["pf_def"] == 0.0  # missing RAPM D counts as average
    assert a["pf_rating"] == pytest.approx(a["pf_off"] + 1.0)
    assert info["replacement"] == pytest.approx(b["pf_rating"])  # B is outside the team's top 1 by minutes
    assert a["pf_wins_pace"] == pytest.approx(2.5 * (a["pf_rating"] - b["pf_rating"]) * 360 / (48 * 10))
    q = pf.price_players(p, 1e6, 10e6).row(0, named=True)
    assert q["pf_worth"] == pytest.approx(1e6 + a["pf_wins_pace"] * 10e6)
    assert q["pf_surplus"] == pytest.approx(q["pf_worth"] - 5e6)


def test_stat_wins_sum_to_wins_pace() -> None:
    box = pl.DataFrame([_box(1, "AAA", 360.0, pts=14.0, ast=4.0), _box(2, "AAA", 180.0)])
    players = pl.DataFrame({"player_id": [1, 2], "team": ["AAA", "AAA"], "team_games": [10, 10],
                            "rapm_d": [1.0, -0.5]})
    f = {"weights": {k: 0.5 for k in pf.FEATURES}, "train_means": {k: 0.0 for k in pf.FEATURES}, "base": 0.2}
    p, info = pf.add_formula_value(players, box, f, wins_per_point=2.5, top_n=1)
    p = pf.stat_wins(p, 2.5, info["replacement"])
    a = p.row(0, named=True)
    parts = sum(a[f"w_{k}"] for k in [*pf.FEATURES, "defense", "minutes"])
    assert parts == pytest.approx(a["pf_wins_pace"])
    assert a["w_defense"] == pytest.approx(2.5 * 1.0 * 360 / 480)  # wins per point x rating x on-court share


def test_team_wins_check() -> None:
    # league-average rating (minutes-weighted) = (2 x 480 + 0 x 480 + -2 x 480 + 0 x 480) / 1920 = 0
    p = pl.DataFrame({"team": ["A", "A", "B", "B"], "pf_rating": [2.0, 0.0, -2.0, 0.0],
                      "min": [480.0] * 4, "team_games": [10] * 4})
    teams = pl.DataFrame({"team": ["A", "B"], "win_pct": [0.6, 0.4]})
    t, _ = pf.team_wins_check(p, teams, wins_per_point=2.5, wins_intercept=41.0)
    a = t.filter(pl.col("team") == "A").row(0, named=True)
    assert a["pred_net"] == pytest.approx(2.0 * 480 / 480)  # share 1 (a full game) x rating 2
    assert a["pred_wins"] == pytest.approx(41 + 2.5 * 2) and a["actual_wins"] == pytest.approx(0.6 * 82)


def test_replace_star_cheapest_combos() -> None:
    p = pl.DataFrame({"player_id": [1, 2, 3, 4, 5, 6], "name": list("SABCDE"),
                      "team": ["X", "Y", "Y", "Z", "Z", "X"],
                      "pf_wins_pace": [10.0, 6.0, 5.0, 4.0, 11.0, 9.0],
                      "salary": [40e6, 8e6, 3e6, 2e6, 45e6, 1e6]})
    out = pf.replace_star(p, 1, n=3)
    # E alone is too expensive; teammate F (team X) is left out; pairs reaching 10 wins: A+B $11M, A+C $10M
    assert [o["names"] for o in out] == [["A", "C"], ["A", "B"]]
    assert out[0]["wins"] == pytest.approx(10.0) and out[0]["salary"] == pytest.approx(10e6)


def test_player_drivers() -> None:
    zero = {f"w_{c}": [0.0, 0.0] for c in pf.FEATURES}
    p = pl.DataFrame({**zero, "w_defense": [0.0, 0.0]}).with_columns(
        w_ast36=pl.Series([1.5, 0.2]), w_tov36=pl.Series([-0.4, 0.0]), w_defense=pl.Series([-1.0, 0.1]))
    d = pf.player_drivers(p)
    a, b = d.row(0, named=True), d.row(1, named=True)
    assert (a["best_piece"], a["best_w"]) == ("ast36", 1.5) and (a["worst_piece"], a["worst_w"]) == ("defense", -1.0)
    assert b["best_piece"] == "ast36" and b["worst_piece"] is None and b["worst_w"] is None


def test_replace_star_position_match() -> None:
    # Star S is a center (C, 10 wins, $40M). A (G) alone would do it cheapest; position rules decide who may.
    p = pl.DataFrame({"player_id": [1, 2, 3, 4, 5], "name": list("SABCD"),
                      "team": ["X", "Y", "Y", "Z", "Z"], "position": ["C", "G", "F-C", "C", "F"],
                      "pos_group": ["C", "G", "F", "C", "F"],
                      "pf_wins_pace": [10.0, 11.0, 6.0, 5.0, 4.0],
                      "salary": [40e6, 5e6, 8e6, 6e6, 1e6]})
    # no rule: guard A alone ($5M) is cheapest, then F+C... pairs under $40M with >= 10 wins
    assert pf.replace_star(p, 1, n=1)[0]["names"] == ["A"]
    # overlap: F-C (B) and C (C) fit, A (G) and D (F) don't; B+C = 11 wins for $14M
    out = pf.replace_star(p, 1, n=3, match="overlap")
    assert [o["names"] for o in out] == [["B", "C"]] and out[0]["pos"] == ["F-C", "C"]
    # group: only C (5 wins) is in group C, short of 10 wins alone and with no partner
    assert pf.replace_star(p, 1, n=3, match="group") == []
    # a star with no listed position gets no rule
    q = p.with_columns(pl.when(pl.col("player_id") == 1).then(None).otherwise(pl.col("position")).alias("position"))
    assert pf.replace_star(q, 1, n=1, match="overlap")[0]["names"] == ["A"]
