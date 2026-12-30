"""model/surplus.py: hand-computed fixtures."""

import polars as pl
import pytest

from nba.model.surplus import (
    bpm_deltas,
    contract_type,
    fit_aging,
    fit_rating_map,
    fit_shrink,
    map_rating,
    robustness,
    scale_curve,
    season_wins,
    value,
)

BASE = {"w_cur": 2.0, "w_prev": 1.0, "k": 100.0, "r0": 0.0, "curve": {"coef": [1.0, 0.0, 0.0], "center": 27.0,
                                                                     "range": [20.0, 36.0]},
        "wins_per_point": 2.5, "replacement": -0.6, "min_salary": 1.0, "usd_per_win": 10.0}


def test_fit_shrink_closed_form():
    # k = 100, m_prev = 100 -> s = 0.5; y = r_cur - 0.5 r_prev = [1, -1], x = 0.5 -> r0 = 0; errors +1, -1 -> mse 1
    pairs = pl.DataFrame({"r_cur": [2.0, 0.0], "m_cur": [1.0, 1.0], "r_prev": [2.0, 2.0], "m_prev": [100.0, 100.0]})
    out = fit_shrink(pairs, [100.0])
    assert out["k"] == 100.0 and out["r0"] == pytest.approx(0.0) and out["mse"] == pytest.approx(1.0)


def test_bpm_deltas_pairs_back_to_back_seasons():
    s = pl.DataFrame({"bbref_id": ["a", "a", "a", "b", "b"], "season": [2020, 2021, 2023, 2020, 2021],
                      "age": [25.0, 26.0, 28.0, 30.0, 31.0], "mp": [1000.0, 500.0, 900.0, 100.0, 2000.0],
                      "bpm": [1.0, 2.0, 0.0, 3.0, 1.0]})
    d = bpm_deltas(s, 250)  # a 2020->2021 only (2023 has no 2022; b's 2020 is under 250 minutes)
    assert d.height == 1
    r = d.row(0, named=True)
    assert r["age"] == 26 and r["delta"] == pytest.approx(1.0)
    assert r["weight"] == pytest.approx(2 / (1 / 1000 + 1 / 500))  # 666.67


def test_fit_aging_recovers_quadratic():
    # g = 0.5 - 0.1 (a - 27) - 0.02 (a - 27)^2: a = 25 -> 0.62, 27 -> 0.5, 29 -> 0.22; age 40 is clipped to 36
    d = pl.DataFrame({"age": [25.0, 27.0, 29.0], "delta": [0.62, 0.5, 0.22], "weight": [1.0, 1.0, 1.0]})
    c = fit_aging(d, (20.0, 36.0))
    assert c["coef"] == pytest.approx([0.5, -0.1, -0.02], abs=1e-4) and c["n"] == 3


def player(**kw):
    row = {"player_id": 1, "r_now": 2.0, "min": 100.0, "team_games": 10.0, "salary": 5.0, "age": 26.0,
           "r_last": 4.0, "min_prev": 200.0}
    return row | kw


def test_value_blends_shrinks_ages_and_prices():
    # this season 2 over 100 min (x2 = 200), last season 4 over 200 min, k = 100 at r0 0:
    # talent = (200*2 + 200*4 + 0) / 500 = 2.4, shrink 100/500 = 0.2; age 26 -> g(27) = 1 -> value 3.4
    # wins = 2.5 x (3.4 + 0.6) x 100 / (48 x 10) = 2.0833; worth = 1 + 20.833; surplus = worth - 5
    r = value(pl.DataFrame([player()]), BASE).row(0, named=True)
    assert r["sv_talent"] == pytest.approx(2.4) and r["sv_shrink"] == pytest.approx(0.2)
    assert r["sv_age_adj"] == pytest.approx(1.0) and r["sv_value"] == pytest.approx(3.4)
    assert r["sv_wins"] == pytest.approx(2.083333, abs=1e-5)
    assert r["sv_worth"] == pytest.approx(21.83333, abs=1e-4) and r["sv_surplus"] == pytest.approx(16.83333, abs=1e-4)


def test_value_rookie_without_last_season_and_no_curve():
    # no last season: talent = 200*2 / (200 + 100) = 1.3333; no curve -> no age adjustment
    r = value(pl.DataFrame([player(r_last=None, min_prev=None)]),
              BASE | {"curve": None}).row(0, named=True)
    assert r["sv_talent"] == pytest.approx(4 / 3) and r["sv_age_adj"] == 0.0


def test_season_wins_last_season():
    # rating 4 over 2460 min: 2.5 x 4.6 x 2460 / (48 x 82) = 7.1875
    r = season_wins(pl.DataFrame([player(min_prev=2460.0)]), 2.5, -0.6).row(0, named=True)
    assert r["sv_wins_prev"] == pytest.approx(7.1875)


def test_contract_type():
    p = pl.DataFrame({"draft_number": [5, 45, None, 10, 3], "draft_year": [2025, 2025, None, 2015, 2020],
                      "salary": [9e6, 1.5e6, 30e6, 2e6, None]})
    out = contract_type(p, 2027, 4, 3.9e6)["sv_deal"].to_list()
    assert out == ["rookie", "minimum", "veteran", "minimum", None]


def test_robustness_hero_and_kept():
    p = pl.DataFrame([player(player_id=1), player(player_id=2, r_now=1.0, r_last=1.0),
                      player(player_id=3, r_now=0.0, r_last=0.0)])
    hero, rows = robustness(p, BASE, pl.lit(True), top=2)
    assert hero == 1 and rows[0]["label"] == "Our model" and rows[0]["hero_rank"] == 1 and rows[0]["kept"] == 2
    assert len(rows) == 10 and all(r["hero_rank"] == 1 for r in rows)


def test_robustness_switches_to_the_formula_ratings():
    # `box` ranks on other columns: player 2 leads there, so our #1 (player 1) falls to second
    p = pl.DataFrame([player(player_id=1), player(player_id=2, r_now=0.0, r_last=0.0)]).with_columns(
        f_now=pl.Series([0.0, 5.0]), f_last=pl.Series([0.0, 5.0]))
    _, rows = robustness(p, BASE | {"box": {"now": "f_now", "last": "f_last"}}, pl.lit(True))
    assert len(rows) == 11 and rows[-1]["label"].startswith("Box-score formula") and rows[-1]["hero_rank"] == 2


def test_rating_map_rebuilds_the_blend():
    # impact = 0.5 + 0.4 BPM + 0.3 RAPM exactly; the 50-minute player is left out; a missing RAPM counts as 0
    p = pl.DataFrame({"bpm": [0.0, 5.0, 0.0, -5.0, 9.0], "rapm": [0.0, 0.0, 2.0, 1.0, 9.0],
                      "impact_ensemble": [0.5, 2.5, 1.1, -1.2, 99.0], "total_min": [500.0, 900.0, 400.0, 700.0, 50.0]})
    coef = fit_rating_map(p, 250)
    assert coef == pytest.approx([0.5, 0.4, 0.3])
    out = pl.DataFrame({"bpm": [10.0, 10.0], "rapm": [1.0, None]}).select(map_rating(coef).alias("r"))["r"].to_list()
    assert out == pytest.approx([4.8, 4.5])


def test_scale_curve():
    assert scale_curve({"coef": [1.0, -0.5, 0.1], "center": 27}, 0.5) == {"coef": [0.5, -0.25, 0.05], "center": 27}
    assert scale_curve(None, 0.5) is None
