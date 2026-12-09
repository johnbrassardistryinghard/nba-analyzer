import numpy as np
import polars as pl
import pytest

from nba.config import Metric
from nba.model.scale import composite, percentile_vs, reliability_adjust


def test_percentile_basic_and_ties():
    ref = np.array([1.0, 2.0, 2.0, 3.0])
    got = percentile_vs(np.array([0.0, 1.0, 2.0, 3.0, 9.0, np.nan]), ref)
    assert got[:5] == pytest.approx([0.0, 12.5, 50.0, 87.5, 100.0])
    assert np.isnan(got[5])


def test_percentile_ignores_nan_in_ref():
    assert percentile_vs(np.array([2.0]), np.array([1.0, np.nan, 3.0]))[0] == pytest.approx(50.0)


def test_composite_reweights_missing_metric():
    df = pl.DataFrame({"a": [1.0, 2.0, 3.0], "b": [None, None, None]}, schema={"a": pl.Float64, "b": pl.Float64})
    ms = [Metric(metric="a", weight=0.6, direction=1), Metric(metric="b", weight=0.4, direction=1)]
    out = composite(df, ms, np.ones(3, bool), min_coverage=0.5)
    assert out == pytest.approx([100 / 6, 50.0, 500 / 6])  # 'a' alone, coverage 0.6 ≥ 0.5
    assert np.isnan(composite(df, ms, np.ones(3, bool), min_coverage=0.7)).all()


def test_direction_flips():
    df = pl.DataFrame({"x": [1.0, 2.0]})
    out = composite(df, [Metric(metric="x", weight=1, direction=-1)], np.ones(2, bool))
    assert out == pytest.approx([75.0, 25.0])


def test_reliability_adjust():
    s = reliability_adjust(np.array([90.0, 90.0]), np.array([800.0, 200.0]), np.array([20.0, 20.0]),
                           full_credit_minutes=400, min_games=12, baseline=40)
    assert s == pytest.approx([90.0, 65.0])


def test_fallback_used_only_when_metric_entirely_missing():
    from nba.config import Fallback
    fb = {"bpm": Fallback(metric="bpm", use="drtg", direction=-1)}
    ms = [Metric(metric="bpm", weight=1, direction=1)]
    missing = pl.DataFrame({"bpm": [None, None], "drtg": [100.0, 110.0]},
                           schema={"bpm": pl.Float64, "drtg": pl.Float64})
    assert composite(missing, ms, np.ones(2, bool), fallbacks=fb) == pytest.approx([75.0, 25.0])
    present = pl.DataFrame({"bpm": [1.0, None], "drtg": [100.0, 110.0]})
    out = composite(present, ms, np.ones(2, bool), fallbacks=fb)
    assert out[0] == pytest.approx(50.0) and np.isnan(out[1])  # primary present → no fallback
