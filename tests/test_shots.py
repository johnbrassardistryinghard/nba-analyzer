"""Shot quality on a hand-computed fixture: two players, only rim and above-the-break 3 attempts."""

import math

import polars as pl
import pytest

from nba.ingest.nba_stats import ZONES as API_ZONES
from nba.model.shots import ZONES, shot_quality, split_half, zone_rates


def frame(rows):
    """rows: (id, ra_fgm, ra_fga, atb3_fgm, atb3_fga); other zones zero."""
    out = []
    for pid, rm, ra, tm, ta in rows:
        r = {"player_id": pid}
        for z in ZONES:
            r[f"{z}_fgm"], r[f"{z}_fga"] = 0.0, 0.0
        r.update(ra_fgm=rm, ra_fga=ra, atb3_fgm=tm, atb3_fga=ta)
        out.append(r)
    return pl.DataFrame(out)


# A: 60/100 at the rim, 0/0 threes.  B: 0/0 at the rim, 40/100 threes.
# League: rim 60/100 = 0.60, atb3 40/100 = 0.40, other zones 0.
# League xefg = (100*0.6*2 + 100*0.4*3) / (2*200) = (120 + 120) / 400 = 0.60
# A: xefg = 100*0.6*2 / 200 = 0.60, efg = 120/200 = 0.60, making 0, selection 0
# Now give A 70 makes: league rim = 70/100 = 0.70 -> league xefg = (140 + 120)/400 = 0.65
#   A: xefg = 0.70, efg = 0.70 -> selection +0.05, making 0
#   B: xefg = 0.40*3/2 = 0.60, efg = 0.60 -> selection -0.05
def test_rates_and_selection():
    df = frame([(1, 70, 100, 0, 0), (2, 0, 0, 40, 100)])
    rates = zone_rates(df)
    assert rates["ra"] == pytest.approx(0.70) and rates["atb3"] == pytest.approx(0.40)
    assert rates["_xefg"] == pytest.approx(0.65)
    out = shot_quality(df, rates, k=0.0)
    a, b = out.row(0, named=True), out.row(1, named=True)
    assert a["xefg"] == pytest.approx(0.70) and b["xefg"] == pytest.approx(0.60)
    assert a["shot_selection"] == pytest.approx(0.05) and b["shot_selection"] == pytest.approx(-0.05)
    assert a["shot_making_raw"] == pytest.approx(0.0) and b["shot_making_raw"] == pytest.approx(0.0)
    assert a["ra_freq"] == 1.0 and b["atb3_freq"] == 1.0 and a["zone_fga"] == 100


# Player C against fixed league rates (rim 0.60, atb3 0.40): 30/50 rim, 25/50 threes.
# xefg = (50*0.6*2 + 50*0.4*3) / 200 = (60 + 60)/200 = 0.60
# efg  = (30*2 + 25*3) / 200 = 135/200 = 0.675 -> making_raw = +0.075
# k = 300: shrunk = 0.075 * 100 / 400 = 0.01875
def test_making_and_shrinkage():
    rates = {z: 0.0 for z in ZONES} | {"ra": 0.6, "atb3": 0.4, "_xefg": 0.6}
    out = shot_quality(frame([(3, 30, 50, 25, 50)]), rates, k=300.0).row(0, named=True)
    assert out["xefg"] == pytest.approx(0.60)
    assert out["efg_zones"] == pytest.approx(0.675)
    assert out["shot_making_raw"] == pytest.approx(0.075)
    assert out["shot_making"] == pytest.approx(0.01875)
    assert out["shot_selection"] == pytest.approx(0.0)


def test_no_attempts_and_missing_columns():
    rates = {z: 0.5 for z in ZONES} | {"_xefg": 0.5}
    out = shot_quality(frame([(4, 0, 0, 0, 0)]), rates, k=0.0).row(0, named=True)
    assert out["xefg"] is None and out["shot_making"] is None
    bare = pl.DataFrame({"player_id": [1]})
    assert shot_quality(bare, rates, k=0.0).columns == ["player_id"]


def test_opp_prefix():
    df = frame([(1, 70, 100, 0, 0), (2, 0, 0, 40, 100)])
    opp = df.rename({c: f"opp_{c}" for c in df.columns if c != "player_id"})
    out = shot_quality(opp, zone_rates(df), k=0.0, prefix="opp_")
    assert out["opp_shot_selection"].to_list() == pytest.approx([0.05, -0.05])


def test_api_zone_keys_match_model():
    assert sorted(API_ZONES.values()) == sorted(ZONES)


def test_split_half_perfectly_stable_making():
    # same diet and makes in both halves; making differs across players -> r(making) = 1, k = 0
    first = frame([(1, 60, 100, 30, 100), (2, 70, 100, 40, 100), (3, 65, 100, 35, 100)])
    res = split_half(first, first, min_fga=50)
    assert res["n"] == 3
    assert res["r"]["shot_making_raw"] == pytest.approx(1.0)
    assert res["k"] == pytest.approx(0.0, abs=1e-6) or math.isinf(res["k"])
    rv, rmse = res["pred"]["first-half eFG"]
    assert rv == pytest.approx(1.0) and rmse == pytest.approx(0.0)
