"""ESPN box scores (parse + committed store) and the game-log / team-stats functions built on them.
Every expected number is worked out by hand in the comments."""

import datetime as dt

import polars as pl
import pytest

from nba.ingest.boxscores import add_to_box_store, box_games, load_box, parse_box, stat_line
from nba.model.gamelog import player_averages, team_box_stats, team_game_log

D = dt.date(2026, 12, 1)
KEYS = ["minutes", "points", "fieldGoalsMade-fieldGoalsAttempted",
        "threePointFieldGoalsMade-threePointFieldGoalsAttempted", "freeThrowsMade-freeThrowsAttempted",
        "rebounds", "assists", "turnovers", "steals", "blocks", "offensiveRebounds", "defensiveRebounds",
        "fouls", "plusMinus"]


def _ath(i, stats, starter=True, dnp=False, reason=None):
    return {"id": i, "name": f"Player {i}", "starter": starter, "dnp": dnp, "reason": reason, "stats": stats}


def _summary(home_score="30", away_score="20"):
    return {
        "competitors": [{"id": "1", "homeAway": "home", "abbr": "GS", "score": home_score, "q": ["8", "7", "9", "6"]},
                        {"id": "2", "homeAway": "away", "abbr": "NY", "score": away_score, "q": ["5", "5", "5", "5"]}],
        "completed": True,
        "players": [
            {"team_id": "1", "abbr": "GS", "keys": KEYS, "athletes": [
                _ath("11", ["34", "18", "7-12", "2-5", "2-2", "6", "4", "3", "1", "0", "1", "5", "2", "+12"]),
                _ath("12", ["20", "12", "5-9", "0-1", "2-4", "3", "1", "1", "0", "2", "2", "1", "4", "-3"], False),
                _ath("13", [], False, True, "COACH'S DECISION")]},
            {"team_id": "2", "abbr": "NY", "keys": KEYS, "athletes": [
                _ath("21", ["36", "20", "8-20", "3-9", "1-1", "9", "2", "4", "2", "1", "3", "6", "3", "-10"])]}],
        "teams": [], "plays": [],
    }


def test_stat_line_splits_made_attempted():
    s = stat_line(KEYS, ["34", "18", "7-12", "2-5", "2-2", "6", "4", "3", "1", "0", "1", "5", "2", "+12"])
    assert s["min"] == 34.0 and s["pts"] == 18 and (s["fgm"], s["fga"]) == (7, 12)
    assert (s["fg3m"], s["fg3a"], s["ftm"], s["fta"]) == (2, 5, 2, 2) and s["pm"] == 12 and s["pf"] == 2
    assert stat_line(KEYS, ["--", "0"])["min"] is None


def test_parse_box_hand_computed():
    p, t = parse_box(_summary(), "g1", D, {"11": 101, "12": -12, "21": 201})   # 12 unmatched (negative)
    assert p.height == 4
    r11 = p.filter(pl.col("espn_id") == "11").row(0, named=True)
    assert r11["team"] == "GSW" and r11["opp"] == "NYK" and r11["home"] and r11["player_id"] == 101
    assert p.filter(pl.col("espn_id") == "12")["player_id"][0] is None
    dnp = p.filter(pl.col("espn_id") == "13").row(0, named=True)
    assert dnp["dnp"] and dnp["pts"] is None and dnp["reason"] == "COACH'S DECISION"
    gsw = t.filter(pl.col("team") == "GSW").row(0, named=True)
    # 18 + 12 = 30 points, 7+5 = 12 of 12+9 = 21 FG, 6+3 = 9 rebounds; the DNP adds nothing
    assert (gsw["pts"], gsw["fgm"], gsw["fga"], gsw["reb"], gsw["opp_pts"]) == (30, 12, 21, 9, 20)
    assert gsw["win"] and gsw["q"] == [8, 7, 9, 6]
    assert not t.filter(pl.col("team") == "NYK")["win"][0]


def test_parse_box_rejects_points_mismatch():
    with pytest.raises(ValueError, match="add up"):
        parse_box(_summary(home_score="31"), "g1", D, {})


def test_store_replace_and_through(tmp_path, monkeypatch):
    monkeypatch.setenv("NBA_ROOT", str(tmp_path))
    p, t = parse_box(_summary(), "g1", D, {})
    add_to_box_store(p, t)
    add_to_box_store(p, t)                                     # same game again: replaced, not duplicated
    p2, t2 = parse_box(_summary(), "g2", D + dt.timedelta(days=1), {})
    add_to_box_store(p2, t2)
    assert box_games() == {"g1", "g2"}
    P, T = load_box()
    assert P.height == 8 and T.height == 4
    assert load_box(D)[1]["game_id"].unique().to_list() == ["g1"]
    assert (tmp_path / "data" / "boxscores" / "players" / f"{D.isoformat()}.parquet").exists()


def _teams_box():
    # A beats B 100-90 at home (D), B beats A 95-99? no: A loses at B 95-105 (D+1), A beats C 110-100 at home (D+2)
    rows = [("g1", 0, "A", "B", True, 100, 90, 40, 80, 10, 30, 10, 10),
            ("g1", 0, "B", "A", False, 90, 100, 35, 85, 8, 32, 12, 16),
            ("g2", 1, "A", "B", False, 95, 105, 36, 90, 9, 27, 14, 20),
            ("g2", 1, "B", "A", True, 105, 95, 42, 84, 12, 30, 9, 10),
            ("g3", 2, "A", "C", True, 110, 100, 44, 86, 12, 33, 10, 12),
            ("g3", 2, "C", "A", False, 100, 110, 38, 80, 10, 25, 14, 20)]
    cols = ["game_id", "day", "team", "opp", "home", "pts", "opp_pts", "fgm", "fga", "fg3m", "fg3a", "ftm", "fta"]
    df = pl.DataFrame(rows, schema=cols, orient="row")
    zero = [c for c in ("oreb", "dreb", "reb", "ast", "stl", "blk", "tov", "pf")]
    return df.with_columns((pl.lit(D) + pl.duration(days=pl.col("day"))).alias("game_date"),
                           (pl.col("pts") > pl.col("opp_pts")).alias("win"),
                           *[pl.lit(1).alias(c) for c in zero]).drop("day")


def test_team_game_log_and_stats_hand_computed():
    log = team_game_log(_teams_box())
    a = log.filter(pl.col("team") == "A").sort("game_date")
    assert a["margin"].to_list() == [10, -10, 10]
    assert a["w_after"].to_list() == [1, 1, 2] and a["l_after"].to_list() == [0, 1, 1]
    assert a["opp_fga"].to_list() == [85, 84, 80]                    # opponent's box line joined on
    s = team_box_stats(log, last_n=2).filter(pl.col("team") == "A").row(0, named=True)
    assert (s["gp"], s["w"], s["l"]) == (3, 2, 1)
    assert (s["home_w"], s["home_l"], s["away_w"], s["away_l"]) == (2, 0, 0, 1)
    assert (s["last_w"], s["last_l"], s["streak"]) == (1, 1, "W1")
    assert s["pts"] == pytest.approx(305 / 3) and s["opp_pts"] == pytest.approx(295 / 3)
    assert s["fg_pct"] == pytest.approx(120 / 256)                  # (40+36+44) / (80+90+86), not a mean of games
    assert s["fg3_pct"] == pytest.approx(31 / 90) and s["ft_pct"] == pytest.approx(34 / 42)
    assert s["opp_fg_pct"] == pytest.approx((35 + 42 + 38) / (85 + 84 + 80))
    assert team_box_stats(log).filter(pl.col("team") == "B")["streak"][0] == "W1"


def test_player_averages_skip_dnp():
    p, _ = parse_box(_summary(), "g1", D, {})
    gsw = p.filter(pl.col("team") == "GSW")
    a = player_averages(gsw.filter(pl.col("espn_id").is_in(["11", "13"])))   # one game played, one DNP
    assert a["gp"] == 1 and a["pts"] == 18 and a["fg_pct"] == pytest.approx(7 / 12)
    b = player_averages(gsw.filter(pl.col("espn_id") != "13"))
    assert b["gp"] == 2 and b["pts"] == pytest.approx(15) and b["fg_pct"] == pytest.approx(12 / 21)
    assert player_averages(gsw.filter(pl.col("espn_id") == "13")) is None


# ---------------------------------------------------------------- S13: box store as a game log; coverage check

def test_gamelog_layout_for_props():
    from nba.ingest.boxscores import gamelog
    p, _ = parse_box(_summary(), "g1", D, {"11": 101, "12": 102, "13": 103, "21": -21})
    g = gamelog(p)
    # 13 is DNP, 21 has no NBA id -> only 11 and 12; GSW at home: "GSW vs. NYK"
    assert g["player_id"].to_list() == [101, 102]
    r = g.row(0, named=True)
    assert (r["min"], r["pts"], r["reb"], r["ast"], r["fg3m"]) == (34.0, 18, 6, 4, 2)
    assert (r["team_abbreviation"], r["matchup"]) == ("GSW", "GSW vs. NYK")


def test_player_form_reads_box_gamelog():
    from nba.config import load_season
    from nba.ingest.boxscores import gamelog
    from nba.model.props import player_form
    p, _ = parse_box(_summary(), "g1", D, {"11": 101, "12": 102, "13": 103, "21": 121})
    form, lg = player_form(gamelog(p), D + dt.timedelta(days=1), load_season().games)
    r = form.filter(pl.col("player_id") == 121).row(0, named=True)
    # one game: 36 min, 20 pts, 3 threes, away at GSW
    assert (r["gp"], r["team"], r["min_hat"], r["avg_pts"], r["avg_fg3m"]) == (1, "NYK", 36.0, 20.0, 3.0)
    # league per-minute rate over the three players who played: (18 + 12 + 20) / (34 + 20 + 36) = 50 / 90
    assert lg["pts"] == pytest.approx(50 / 90)


def test_box_check_fail_warn_pass():
    from nba.validate.checks import box_check
    ref = pl.DataFrame({"game_id": ["a", "b", "c"], "game_date": [D, D + dt.timedelta(days=3), D],
                        "home": ["GSW", "BOS", "LAL"], "away": ["NYK", "MIA", "DEN"]})
    teams = pl.DataFrame({"game_date": [D, D], "team": ["GSW", "NYK"], "opp": ["NYK", "GSW"], "home": [True, False]})
    through = D + dt.timedelta(days=3)
    # LAL-DEN on D is 3 days old (> 2 days grace) -> error; BOS-MIA on `through` alone would only warn
    r = box_check(ref, teams, through, 2)
    assert not r.ok and r.severity == "error" and r.detail.startswith("2 of 3 missing")
    with_lal = pl.concat([teams, pl.DataFrame({"game_date": [D], "team": ["LAL"], "opp": ["DEN"], "home": [True]})])
    r = box_check(ref, with_lal, through, 2)
    assert not r.ok and r.severity == "warn" and "MIA@BOS" in r.detail
    full = pl.concat([with_lal, pl.DataFrame({"game_date": [through], "team": ["BOS"], "opp": ["MIA"],
                                              "home": [True]})])
    assert box_check(ref, full, through, 2).ok
    assert box_check(ref, full, D, 2).detail == f"2 games through {D}"     # only games on/before `through` count
