import numpy as np
import polars as pl
import pytest

from nba.config import load_weights
from nba.model.ensemble import add_ensemble


def _df(rapm):
    bpm = np.arange(12, dtype=float) - 3.0
    return pl.DataFrame({"bpm": bpm, "rapm": rapm, "total_min": [1000.0] * 12, "team_games": [25] * 12})


def test_perfect_agreement():
    bpm = np.arange(12, dtype=float) - 3.0
    out = add_ensemble(_df(bpm * 0.5 + 1), load_weights(), np.ones(12, bool))   # same ranking, other scale
    assert out["impact_ensemble"].to_numpy() == pytest.approx(bpm - bpm.mean())
    assert out["impact_disagreement"].to_numpy() == pytest.approx(0.0, abs=1e-9)
    assert out["impact_members"].to_list() == [2] * 12


def test_missing_member_reweights_and_disagreement():
    bpm = np.arange(12, dtype=float) - 3.0
    rapm = [None, *list(-bpm[1:])]                        # opposite ranking, one missing
    out = add_ensemble(_df(rapm), load_weights(), np.ones(12, bool))
    assert out["impact_members"][0] == 1 and out["impact_disagreement"][0] is None  # one member: no spread
    assert out["impact_disagreement"][11] > 1.0   # top by BPM, bottom by RAPM: strong disagreement
    assert out["impact_disagreement"][11] > out["impact_disagreement"][6]  # mid-table: both z ≈ 0
    # VORP-style volume: (ens + 2) * minutes share * games/82 * 5
    e = out["impact_ensemble"][11]
    assert out["ensemble_vorp"][11] == pytest.approx((e + 2) * 1000 / (25 * 240) * 25 / 82 * 5)


def test_mrapm_member_falls_back_to_rapm_only_when_missing_all_day():
    from nba.model.ensemble import member_column
    df = pl.DataFrame({"mrapm": [None, 1.0], "rapm": [2.0, 3.0], "empty": [None, None]},
                      schema={"mrapm": pl.Float64, "rapm": pl.Float64, "empty": pl.Float64})
    assert member_column(df, "mrapm", "rapm") == "mrapm"        # one player missing: no fallback
    assert member_column(df, "empty", "rapm") == "rapm"         # whole day missing: fallback
    assert member_column(df, "nope", "rapm") == "rapm"          # column absent: fallback
    assert member_column(df, "empty", None) is None             # no fallback configured: re-weighted away
    assert member_column(df, "empty", "nope") is None


def test_mrapm_preferred_over_rapm():
    bpm = np.arange(12, dtype=float) - 3.0
    df = _df(-bpm).with_columns(pl.Series("mrapm", bpm * 2.0))   # rapm disagrees, mrapm agrees with BPM
    out = add_ensemble(df, load_weights(), np.ones(12, bool))
    assert out["impact_disagreement"].to_numpy() == pytest.approx(0.0, abs=1e-9)  # rapm ignored
