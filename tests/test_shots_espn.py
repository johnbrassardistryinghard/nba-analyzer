"""Shot zones from ESPN coordinates (cloud shot quality): zone geometry, per-game parsing with the box-score
check, the committed store, and the team offense / defense aggregation. Expected numbers are hand-computed."""

import datetime as dt

import polars as pl
import pytest

from nba.config import EspnShotZones
from nba.ingest.shots_espn import add_to_shot_store, load_shots, parse_shots, shot_games, shot_zone
from nba.model.shots import ZONE_COUNTS, fill_zones, has_zones, zone_tables

D = dt.date(2026, 12, 1)
GEO = EspnShotZones()   # ra 4 ft, lane 8 ft either side and 13 ft deep, corner y <= 8 and x <= 3 / >= 47, back 41
KEYS = ["minutes", "points", "fieldGoalsMade-fieldGoalsAttempted"]


def test_shot_zone_boundaries():
    assert shot_zone(25, 0, 2, GEO) == "ra"          # at the rim
    assert shot_zone(28, 2, 2, GEO) == "ra"          # hypot(3, 2) = 3.6 <= 4
    assert shot_zone(28, 3, 2, GEO) == "paint"       # hypot(3, 3) = 4.24 > 4, inside the lane
    assert shot_zone(33, 13, 2, GEO) == "paint"      # lane corner (|x-25| = 8, y = 13)
    assert shot_zone(34, 5, 2, GEO) == "mid"         # outside the lane
    assert shot_zone(25, 14, 2, GEO) == "mid"        # past the free-throw line
    assert shot_zone(1, 0, 3, GEO) == "c3"
    assert shot_zone(48, 8, 3, GEO) == "c3"
    assert shot_zone(48, 9, 3, GEO) == "atb3"        # above the break
    assert shot_zone(10, 5, 3, GEO) == "atb3"        # 3 attempt away from the sideline
    assert shot_zone(25, 42, 3, GEO) == "back"       # heave
    assert shot_zone(None, None, 2, GEO) is None


def _shot(team, pid, x, y, pa, made):
    return {"type": "Jump Shot", "text": "", "period": 1, "clock": "5:00", "team": team, "home": 0, "away": 0,
            "shooting": True, "scoring": made, "ids": [pid], "x": x, "y": y, "pa": pa}


def _summary(box_11=3):
    def ath(i, fga):
        return {"id": i, "name": f"Player {i}", "starter": True, "dnp": False, "stats": ["30", "0", f"0-{fga}"]}
    return {
        "competitors": [{"id": "1", "homeAway": "home", "abbr": "ATL", "score": "0"},
                        {"id": "2", "homeAway": "away", "abbr": "BOS", "score": "0"}],
        "completed": True,
        "players": [{"team_id": "1", "abbr": "ATL", "keys": KEYS, "athletes": [ath("11", box_11), ath("12", 1)]},
                    {"team_id": "2", "abbr": "BOS", "keys": KEYS, "athletes": [ath("21", 2)]}],
        "teams": [],
        "plays": [
            _shot("1", "11", 25, 1, 2, True),     # 11: rim make
            _shot("1", "11", 1, 2, 3, False),     # 11: corner 3 miss
            _shot("1", "11", 25, 60, 3, False),   # 11: backcourt heave (box counts it: 3 FGA)
            _shot("1", "12", 20, 20, 2, True),    # 12 (unmatched): mid-range make
            _shot("2", "21", 25, 25, 3, True),    # 21: above-the-break 3 make
            _shot("2", "21", 30, 10, 2, False),   # 21: paint miss
            {"type": "Free Throw - 1 of 2", "text": "", "period": 1, "clock": "4:00", "team": "2", "home": 0,
             "away": 0, "shooting": True, "scoring": True, "ids": ["21"], "x": None, "y": None, "pa": 1},
        ],
    }


def test_parse_shots_hand_computed():
    s = parse_shots(_summary(), "g1", D, {"11": 101, "12": -12, "21": 201}, GEO)
    r = {row["espn_id"]: row for row in s.iter_rows(named=True)}
    assert set(r) == {"11", "12", "21"}                 # the free throw is not a field-goal attempt
    a = r["11"]
    assert (a["team"], a["opp"], a["player_id"]) == ("ATL", "BOS", 101)
    assert (a["ra_fgm"], a["ra_fga"], a["c3_fgm"], a["c3_fga"], a["back_fga"]) == (1, 1, 0, 1, 1)
    assert r["12"]["player_id"] is None and (r["12"]["mid_fgm"], r["12"]["mid_fga"]) == (1, 1)
    b = r["21"]
    assert (b["team"], b["atb3_fgm"], b["atb3_fga"], b["paint_fgm"], b["paint_fga"]) == ("BOS", 1, 1, 0, 1)


def test_parse_shots_heave_not_in_box_is_fine_but_missing_shot_fails():
    # ESPN logs a buzzer heave the box score leaves out: box 2 = zoned 2, slack 1 -> ok
    assert parse_shots(_summary(box_11=2), "g1", D, {}, GEO).height == 3
    # box score has attempts the play-by-play lacks: 5 - 2 zoned = 3, minus 1 heave of slack = 2 off -> accepted
    # with the default tolerance (2) ...
    assert parse_shots(_summary(box_11=5), "g1", D, {}, GEO).height == 3
    # ... and skipped when the game is further off (6 - 2 - 1 = 3 > 2) or the tolerance is 0 (4 - 2 - 1 = 1 > 0)
    with pytest.raises(ValueError, match="do not match the box score by 3"):
        parse_shots(_summary(box_11=6), "g1", D, {}, GEO)
    with pytest.raises(ValueError, match="do not match the box score by 1"):
        parse_shots(_summary(box_11=4), "g1", D, {}, EspnShotZones(max_box_diff_fga=0))


def test_parse_shots_rejects_pre_v3_cache():
    sm = _summary()
    for p in sm["plays"]:
        p.pop("x"), p.pop("y")
    with pytest.raises(ValueError, match="pre-v3"):
        parse_shots(sm, "g1", D, {}, GEO)


def test_store_and_zone_tables(tmp_path, monkeypatch):
    monkeypatch.setenv("NBA_ROOT", str(tmp_path))
    s = parse_shots(_summary(), "g1", D, {"11": 101, "12": -12, "21": 201}, GEO)
    add_to_shot_store(s)
    add_to_shot_store(s)                                 # same game again replaces, never duplicates
    assert shot_games() == {"g1"} and load_shots().height == 3
    assert load_shots(D - dt.timedelta(days=1)).height == 0
    t = zone_tables(load_shots())
    assert t["players"].height == 2                      # the unmatched player is left out of players ...
    atl = t["teams"].filter(pl.col("team") == "ATL").row(0, named=True)
    assert (atl["ra_fga"], atl["c3_fga"], atl["mid_fgm"], atl["mid_fga"]) == (1, 1, 1, 1)   # ... but counts for ATL
    # ATL's defense = BOS's shots: 1 atb3 (made) + 1 paint (missed)
    d = t["teams_opp"].filter(pl.col("team") == "ATL").row(0, named=True)
    assert (d["opp_atb3_fgm"], d["opp_atb3_fga"], d["opp_paint_fga"], d["opp_ra_fga"]) == (1, 1, 1, 0)


def test_fill_zones_only_when_missing():
    s = parse_shots(_summary(), "g1", D, {"11": 101, "12": -12, "21": 201}, GEO)
    players = pl.DataFrame({"player_id": [101, 201, 999]}, schema={"player_id": pl.Int64})
    teams = pl.DataFrame({"team": ["ATL", "BOS"]})
    p, t = fill_zones(players, teams, s)
    assert has_zones(p) and has_zones(t) and has_zones(t, "opp_")
    assert p.filter(pl.col("player_id") == 999)["ra_fga"][0] == 0     # no shots -> 0 attempts
    assert t.filter(pl.col("team") == "BOS")["opp_ra_fga"][0] == 1     # BOS allowed ATL's rim attempt
    # stats.nba.com zones present (local runs): left untouched
    nba = players.with_columns([pl.lit(7.0).alias(c) for c in ZONE_COUNTS])
    p2, _ = fill_zones(nba, teams, s)
    assert p2["ra_fga"].to_list() == [7.0, 7.0, 7.0]


def test_carry_list_drops_shot_columns_only_with_fresh_zones():
    from nba.clean.carry import without_fresh_shots
    cfg = {"players": ["position", "xefg", "shot_selection", "ra_freq"], "teams": ["orb_pct", "xefg", "opp_xefg"]}
    bare_p, bare_t = pl.DataFrame({"player_id": [1]}), pl.DataFrame({"team": ["ATL"]})
    assert without_fresh_shots(cfg, bare_p, bare_t) == cfg                    # no zones: carry everything
    zp = bare_p.with_columns([pl.lit(1.0).alias(c) for c in ZONE_COUNTS])
    zt = bare_t.with_columns([pl.lit(1.0).alias(c) for c in ZONE_COUNTS]
                             + [pl.lit(1.0).alias(f"opp_{c}") for c in ZONE_COUNTS])
    out = without_fresh_shots(cfg, zp, zt)
    assert out == {"players": ["position"], "teams": ["orb_pct"]}
