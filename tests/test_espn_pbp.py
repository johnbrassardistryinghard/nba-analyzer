"""ESPN play-by-play stints (cloud RAPM), the committed stints store, and the team-turnover fix in the
stats.nba.com builder. Every expected number below is computed by hand in the comments."""

import datetime as dt

import polars as pl
import pytest

from nba.ingest.espn_pbp import athletes, build_stints_espn, clock_tenths, id_map, parse_event_ids
from nba.ingest.stints import add_to_store, build_stints, load_stints, store_games
from nba.model.rapm import oos_mse

D = dt.date(2026, 12, 1)
HOME = ["11", "12", "13", "14", "15", "16"]   # 11-15 start, 16 comes in for 15 at 6:00 of Q1
AWAY = ["21", "22", "23", "24", "25", "26"]   # 21-25 start, 26 replaces 25 at the half-time-like break (no sub play)


def _play(per, clock, team, typ, ids=(), home=None, away=None, shooting=False, scoring=False, text=""):
    return {"type": typ, "text": text, "period": per, "clock": clock, "team": team, "home": home, "away": away,
            "shooting": shooting, "scoring": scoring, "ids": list(ids)}


def _summary(final=(3, 5)):
    ath = lambda ids, starters: [{"id": i, "name": f"Player {i}", "starter": i in starters, "dnp": False}  # noqa: E731
                                 for i in ids]
    return {
        "competitors": [{"id": "1", "homeAway": "home", "abbr": "ATL", "score": str(final[0])},
                        {"id": "2", "homeAway": "away", "abbr": "BOS", "score": str(final[1])}],
        "completed": True,
        "players": [{"team_id": "1", "abbr": "ATL", "athletes": ath(HOME, HOME[:5])},
                    {"team_id": "2", "abbr": "BOS", "athletes": ath(AWAY, AWAY[:5])}],
        "teams": [],
        "plays": [
            _play(1, "11:40", "1", "Jump Shot", ["11"], 2, 0, shooting=True, scoring=True),
            _play(1, "11:20", "2", "Jump Shot", ["21"], 2, 0, shooting=True),          # live miss
            _play(1, "11:18", "2", "Offensive Rebound", ["22"], 2, 0),                 # OREB (player)
            _play(1, "11:10", "2", "Jump Shot", ["22"], 2, 3, shooting=True, scoring=True),
            _play(1, "6:00", "1", "Substitution", ["16", "15"], 2, 3),                 # 16 in for 15
            _play(1, "6:00", "1", "Free Throw - 1 of 2", ["11"], 2, 3, shooting=True),  # miss, not live
            _play(1, "6:00", "1", "Offensive Rebound", [], 2, 3),                       # team rebound: never OREB
            _play(1, "6:00", "1", "Free Throw - 2 of 2", ["11"], 3, 3, shooting=True, scoring=True),
            _play(1, "3:00", "2", "Bad Pass\nTurnover", ["23"], 3, 3),
            _play(1, "0.0", None, "End Period", [], 3, 3),
            _play(2, "11:30", "2", "Layup Shot", ["26"], 3, 5, shooting=True, scoring=True),  # 26 started Q2
            _play(2, "11:00", "2", "Heave Jump Shot", ["21"], 3, 5, shooting=True),          # heave: not FGA
            _play(2, "10:00", "1", "Shot Clock Turnover", [], 3, 5),
            _play(2, "0.0", None, "End Period", [], 3, 5),
        ],
    }


def _ids():
    return {i: int(i) for i in HOME + AWAY}


def test_clock_tenths():
    assert clock_tenths(1, "12:00") == 0
    assert clock_tenths(1, "6:00") == 3600            # 6 minutes in
    assert clock_tenths(2, "11:30") == 7200 + 300
    assert clock_tenths(4, "45.3") == 21600 + 7200 - 453
    assert clock_tenths(5, "0.0") == 28800 + 3000     # end of first overtime


def test_build_stints_espn_hand_computed():
    st = build_stints_espn("g", D, _summary(), _ids())
    assert st.height == 3 and st["valid"].all() and (st["source"] == "espn").all()
    s1, s2, s3 = (st.row(i, named=True) for i in range(3))
    # stint 1 (0 -> 6:00 of Q1): home 11-15, away 21-25; 2-3
    assert s1["home_ids"] == [11, 12, 13, 14, 15] and s1["away_ids"] == [21, 22, 23, 24, 25]
    assert (s1["start"], s1["end"]) == (0, 3600) and (s1["home_pts"], s1["away_pts"]) == (2, 3)
    # home: 1 FGA = 1 ; away: 2 FGA - 1 OREB = 1
    assert (s1["home_poss"], s1["away_poss"]) == (1, 1) and s1["poss"] == 1
    # stint 2 (6:00 -> end of Q1): 16 for 15; FT 1-of-2 miss + team rebound is NOT an OREB
    assert s2["home_ids"] == [11, 12, 13, 14, 16] and (s2["home_pts"], s2["away_pts"]) == (1, 0)
    # home: 0.44 * 2 FTA = 0.88 ; away: 1 TOV
    assert s2["home_poss"] == pytest.approx(0.88) and s2["away_poss"] == 1
    # stint 3 (Q2): 26 inferred as a starter (scores before any sub), 21-24 filled from Q1's closing five
    assert s3["away_ids"] == [21, 22, 23, 24, 26] and s3["home_ids"] == [11, 12, 13, 14, 16]
    assert (s3["start"], s3["end"]) == (7200, 14400) and (s3["home_pts"], s3["away_pts"]) == (0, 2)
    # home: shot-clock team turnover = 1 ; away: 1 FGA (the heave doesn't count)
    assert (s3["home_poss"], s3["away_poss"]) == (1, 1)
    assert st["home_pts"].sum() == 3 and st["away_pts"].sum() == 5


def test_score_correction_and_final_check():
    sm = _summary()
    # a 2 taken off after review: 2 -> 4 -> 2 nets to the right total
    sm["plays"].insert(1, _play(1, "11:35", "1", "Jump Shot", ["12"], 4, 0, shooting=True, scoring=True))
    sm["plays"].insert(2, _play(1, "11:30", "1", "Instant Replay", [], 2, 0))
    assert build_stints_espn("g", D, sm, _ids())["home_pts"].sum() == 3
    with pytest.raises(ValueError, match="final"):
        build_stints_espn("g", D, _summary(final=(4, 5)), _ids())
    # ESPN's running score one off the final: accepted within the configured tolerance
    assert build_stints_espn("g", D, _summary(final=(4, 5)), _ids(), score_tol=3)["home_pts"].sum() == 3
    with pytest.raises(ValueError, match="final"):
        build_stints_espn("g", D, _summary(final=(7, 5)), _ids(), score_tol=3)


def test_id_map_overrides_and_unmatched():
    sm = _summary()
    sm["players"][0]["athletes"][0]["name"] = "Ronald Holland II"
    sm["players"][0]["athletes"][1]["name"] = "Trae Young"
    ref = pl.DataFrame({"player_id": [1641842, 1629027], "name": ["Ron Holland", "Trae Young"],
                        "team": ["ATL", "ATL"]})
    ov = pl.DataFrame({"source": ["espn"], "external_name": ["Ronald Holland II"], "player_id": [1641842]})
    m = id_map(athletes(sm), ref, ov)
    assert m["11"] == 1641842 and m["12"] == 1629027
    assert m["13"] == -13    # unmatched: negative ESPN id keeps the fit right, never joins the players table


def test_parse_event_ids_maps_team_codes():
    sb = {"events": [{"id": "401", "competitions": [{"competitors": [
        {"homeAway": "home", "team": {"abbreviation": "GS"}}, {"homeAway": "away", "team": {"abbreviation": "NY"}}]}]}]}
    assert parse_event_ids(sb) == {("GSW", "NYK"): "401"}


def test_store_keeps_best_source(tmp_path, monkeypatch):
    monkeypatch.setenv("NBA_ROOT", str(tmp_path))
    espn = build_stints_espn("g1", D, _summary(), _ids())
    add_to_store(espn)
    assert store_games() == {"g1"} and store_games("nba") == set()
    nba = espn.with_columns(pl.lit("nba").alias("source"), pl.col("home_pts") * 0)
    add_to_store(nba)                       # stats.nba.com replaces ESPN for the same game
    add_to_store(espn)                      # ...and ESPN never replaces stats.nba.com
    st = load_stints()
    assert set(st["source"].to_list()) == {"nba"} and st["home_pts"].sum() == 0 and st.height == 3
    assert load_stints(D - dt.timedelta(days=1)).height == 0
    assert (tmp_path / "data" / "stints" / f"{D.isoformat()}.parquet").exists()
    # a stats.nba.com version with 5 v 5 unknown for the whole game ranks below a usable ESPN one
    broken = espn.with_columns(pl.lit("nba").alias("source"), pl.col("game_id").str.replace("g1", "g2"),
                               pl.lit(False).alias("valid"))
    add_to_store(broken)
    assert store_games(usable=True) == {"g1"}
    add_to_store(espn.with_columns(pl.col("game_id").str.replace("g1", "g2")))
    st = load_stints()
    assert st.filter(pl.col("game_id") == "g2")["source"].unique().to_list() == ["espn"]


def test_nba_builder_counts_team_turnovers():
    """stats.nba.com logs team turnovers with teamId 0 and personId = the team's id."""
    rot = pl.DataFrame([{"team_id": t, "person_id": t * 10 + p, "in_time_real": 0.0, "out_time_real": 28800.0}
                        for t in (1, 2) for p in range(5)])
    ev = lambda team, loc, action, pid, sh="", sa="": {  # noqa: E731
        "period": 1, "clock": "PT10M00.00S", "teamId": team, "location": loc, "actionType": action,
        "subType": "", "personId": pid, "scoreHome": sh, "scoreAway": sa}
    pbp = pl.DataFrame([ev(1, "h", "Made Shot", 10, "2", "0"), ev(0, "", "Turnover", 2), ev(0, "", "Turnover", 1)])
    s = build_stints("g", D, rot, pbp).row(0, named=True)
    # home: 1 FGA + 1 team TOV = 2 ; away: 1 team TOV = 1
    assert (s["home_poss"], s["away_poss"]) == (2, 1)


def test_oos_mse_beats_intercept_when_players_matter():
    """Player 1 adds 20 points per 100 on offense: RAPM trained on early games predicts later ones better
    than the league average."""
    rows = []
    for g in range(40):
        star = g % 2 == 0
        home = [1, 2, 3, 4, 5] if star else [6, 2, 3, 4, 5]
        rows.append({"game_id": f"g{g}", "game_date": D + dt.timedelta(days=g), "start": 0.0, "end": 100.0,
                     "seconds": 10.0, "home_ids": home, "away_ids": [7, 8, 9, 10, 11],
                     "home_pts": 120.0 if star else 100.0, "away_pts": 100.0, "home_poss": 100.0,
                     "away_poss": 100.0, "poss": 100.0, "valid": True})
    st = pl.DataFrame(rows, schema_overrides={"home_ids": pl.List(pl.Int64), "away_ids": pl.List(pl.Int64)})
    split = D + dt.timedelta(days=20)
    r = oos_mse(st.filter(pl.col("game_date") < split), st.filter(pl.col("game_date") >= split), lam=1.0)
    assert r["rapm"] < r["intercept"]
