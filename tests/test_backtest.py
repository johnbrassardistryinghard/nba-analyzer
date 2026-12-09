import numpy as np
import polars as pl
import pytest

from nba.validate.backtest import SeasonData, blend, team_target


def test_blend_reweights_missing_component():
    p = pl.DataFrame({"offense_score": [80.0, 60.0], "defense_score": [40.0, None],
                      "impact_score": [70.0, 50.0], "workload_score": [50.0, 50.0]})
    w = np.array([.35, .20, .35, .10])
    out = blend(p, w)
    assert out[0] == pytest.approx(.35 * 80 + .2 * 40 + .35 * 70 + .1 * 50)
    assert out[1] == pytest.approx((.35 * 60 + .35 * 50 + .1 * 50) / .8)


def test_team_target_minutes_weighted_with_unknowns():
    cur = SeasonData(2020, pl.DataFrame({"player_id": [1, 2]}), pl.DataFrame())
    nxt = SeasonData(2021, pl.DataFrame({"player_id": [1, 2, 3], "team": ["A", "A", "B"],
                                         "total_min": [300.0, 100.0, 400.0]}),
                     pl.DataFrame({"team": ["A", "B"], "net_rtg": [5.0, -5.0]}))
    pred, act = team_target(cur, nxt, np.array([80.0, 40.0]))
    d = dict(zip(act, pred, strict=True))
    assert d[5.0] == pytest.approx((80 * 300 + 40 * 100) / 400)   # 70
    assert d[-5.0] == pytest.approx(40.0)                          # unknown player → 40
