"""Hand-computed 6-player fixture.

Reference pool = qualified A–E. Percentile = 100*(#below + 0.5*#equal)/5.
  pts  [5,10,20,25,30]: A90 B50 C30 D70 E10 F100
  tov- [-16,-14,-12,-10,-8]: A70 B50 C90 D30 E10 F100
  offense = .5*pts + .5*tov: A80 B50 C60 D50 E10 F100
  impact (bpm): A90 B50 C30 D70 E10 F100
  defense (dbpm, within position): G: A75 B25 | F: C75 D25 | C: E50, F None (30 min < 100)
  workload (mpg): A90 B50 C30 D70 E10 F0
  best = .4 off + .2 def + .3 imp + .1 work:
     A 83, B 45, C 51, D 53, E 18, F (no def → /0.8) = 87.5
"""

from __future__ import annotations

import pytest

from nba.model.player import score_players


def _by(df, col):
    return dict(zip(df["player_key"], df[col], strict=True))


def test_component_scores(six_players, tiny_weights, tiny_season):
    out = score_players(six_players, tiny_weights, tiny_season)
    off, imp, de, wl = (_by(out, c) for c in ("offense_score", "impact_score", "defense_score", "workload_score"))
    assert off == pytest.approx({"A": 80, "B": 50, "C": 60, "D": 50, "E": 10, "F": 100})
    assert imp == pytest.approx({"A": 90, "B": 50, "C": 30, "D": 70, "E": 10, "F": 100})
    assert {k: v for k, v in de.items() if k != "F"} == pytest.approx({"A": 75, "B": 25, "C": 75, "D": 25, "E": 50})
    assert de["F"] is None
    assert wl == pytest.approx({"A": 90, "B": 50, "C": 30, "D": 70, "E": 10, "F": 0})


def test_best_player_two_way_ranks_tiers(six_players, tiny_weights, tiny_season):
    out = score_players(six_players, tiny_weights, tiny_season)
    best = _by(out, "best_player")
    assert best == pytest.approx({"A": 83, "B": 45, "C": 51, "D": 53, "E": 18, "F": 87.5})
    assert _by(out, "two_way_score")["A"] == pytest.approx(0.75 * 75 + 0.25 * 80)
    assert _by(out, "rank") == {"A": 1, "D": 2, "C": 3, "B": 4, "E": 5, "F": None}
    assert _by(out, "pos_rank") == {"A": 1, "B": 2, "D": 1, "C": 2, "E": 1, "F": None}
    assert _by(out, "qualified") == {"A": True, "B": True, "C": True, "D": True, "E": True, "F": False}
    tiers = _by(out, "tier")
    assert tiers["A"] == "MVP" and tiers["D"] == "Star" and tiers["C"] == "Star" and tiers["B"] == "Other"
    assert "Limited sample" in _by(out, "status")["F"]


def test_excel_baseline_pulls_small_sample_down(six_players, tiny_weights, tiny_season):
    w = tiny_weights.model_copy(deep=True)
    w.reliability.small_sample_method = "excel_baseline"
    out = score_players(six_players, w, tiny_season)
    # F: credit = min(1, 30/400, 3/10) = 0.075 → 40 + 60*0.075 = 44.5 for offense and impact
    assert _by(out, "offense_score")["F"] == pytest.approx(44.5)
    assert _by(out, "impact_score")["F"] == pytest.approx(44.5)
    # best = (.4*44.5 + .3*44.5 + .1*0) / .8
    assert _by(out, "best_player")["F"] == pytest.approx(0.7 * 44.5 / 0.8)
    assert _by(out, "best_player")["A"] == pytest.approx(83)  # full-credit players unchanged
