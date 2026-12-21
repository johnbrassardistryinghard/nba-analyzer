"""Report card (model/report_card.py) and the RSS feed (site/preview_pages.py) on hand-computed toys."""

import datetime as dt
import xml.etree.ElementTree as ET

import polars as pl
import pytest

from nba.model import report_card as rc
from nba.model.props import p_over
from nba.site.preview_pages import fav_line, feed_items, feed_xml, market_note

D1, D2 = dt.date(2026, 12, 10), dt.date(2026, 12, 11)


def _box_teams(games):
    """games: [(game_id, date, home, away, home_pts, away_pts)] -> both sides' box rows."""
    rows = []
    for gid, d, h, a, hp, ap in games:
        rows.append({"game_id": gid, "game_date": d, "team": h, "opp": a, "home": True, "pts": hp, "opp_pts": ap})
        rows.append({"game_id": gid, "game_date": d, "team": a, "opp": h, "home": False, "pts": ap, "opp_pts": hp})
    return pl.DataFrame(rows)


def _stored():
    return pl.DataFrame([
        # G1: home by 5 vs market 3 -> model side home; final +10 covers 3 -> W
        {"game_id": "g1", "game_date": D1, "snapshot_date": D1, "home": "AAA", "away": "BBB", "p_home": 0.7,
         "spread": -5.0, "total": 220.0, "mkt_spread": -3.0, "mkt_total": 218.0, "mkt_p_home": 0.6},
        # G2: away by 2 vs market away by 2.3 -> within 0.5, no side; home wins by 2 -> pick missed
        {"game_id": "g2", "game_date": D1, "snapshot_date": D1, "home": "CCC", "away": "DDD", "p_home": 0.4,
         "spread": 2.0, "total": 200.0, "mkt_spread": 2.3, "mkt_total": 199.0, "mkt_p_home": 0.45},
        # G3: home by 1 vs market away by 3 -> side home; final -3 lands on the market line -> push
        {"game_id": "g3", "game_date": D2, "snapshot_date": D2, "home": "EEE", "away": "FFF", "p_home": 0.55,
         "spread": -1.0, "total": 210.0, "mkt_spread": 3.0, "mkt_total": None, "mkt_p_home": None},
        # a later snapshot re-listing g3 is not the own-day prediction and must be ignored
        {"game_id": "g3", "game_date": D2, "snapshot_date": D2 + dt.timedelta(days=1), "home": "EEE", "away": "FFF",
         "p_home": 0.99, "spread": -20.0, "total": 1.0, "mkt_spread": None, "mkt_total": None, "mkt_p_home": None},
    ])


BOX_T = _box_teams([("g1", D1, "AAA", "BBB", 110, 100), ("g2", D1, "CCC", "DDD", 101, 99),
                    ("g3", D2, "EEE", "FFF", 100, 103)])


def test_ats_result():
    assert rc.ats_result(10, -5.0, -3.0) == ("home", "W")
    assert rc.ats_result(2, 2.0, 2.3) == (None, None)        # |edge| 0.3 < 0.5
    assert rc.ats_result(-3, -1.0, 3.0) == ("home", "P")
    assert rc.ats_result(-8, 4.0, -2.0) == ("away", "W")     # model away by 4, market home by 2; away wins
    assert rc.ats_result(5, 0.0, None) == (None, None)


def test_grade_and_summarize_picks():
    rows = rc.grade_picks(_stored(), BOX_T)
    assert rows.height == 3
    r = {x["game_id"]: x for x in rows.iter_rows(named=True)}
    assert r["g1"]["pick_ok"] and not r["g2"]["pick_ok"] and not r["g3"]["pick_ok"]
    assert [r[g]["margin_err"] for g in ("g1", "g2", "g3")] == [5.0, 4.0, 4.0]
    assert [r[g]["total_err"] for g in ("g1", "g2", "g3")] == [10.0, 0.0, 7.0]
    assert r["g2"]["mkt_err"] == pytest.approx(4.3)
    assert [r[g]["ats"] for g in ("g1", "g2", "g3")] == ["W", None, "P"]
    S = rc.summarize_picks(rows)
    assert S["n"] == 3 and S["accuracy"] == pytest.approx(1 / 3)
    assert S["brier"] == pytest.approx((0.09 + 0.36 + 0.3025) / 3)
    assert S["margin_mae"] == pytest.approx(13 / 3) and S["total_mae"] == pytest.approx(17 / 3)
    assert S["total_bias"] == pytest.approx(-17 / 3)
    M = S["market"]
    assert M["margin_mae_mkt"] == pytest.approx((7 + 4.3 + 0) / 3)
    assert (M["closer"], M["mkt_closer"]) == (2, 1)
    assert M["ats"] == {"w": 1, "l": 0, "p": 1, "skipped": 1}
    assert M["n_ml"] == 2 and M["brier"] == pytest.approx(0.225) and M["brier_mkt"] == pytest.approx(0.23125)
    cal = {c["bin"]: c for c in S["calibration"]}
    assert cal["50%–60%"]["n"] == 1 and cal["50%–60%"]["won"] == 0.0     # g3: home 55%, lost
    assert cal["60%–70%"]["won"] == 0.0                                  # g2: away 60%, home won
    assert cal["70%–80%"]["won"] == 1.0                                  # g1
    assert [d["date"] for d in S["by_day"]] == [D2, D1] and S["by_day"][1]["right"] == 1


def _prop(pid, gid, mu, lo, hi, avg, minutes=30.0):
    row = {"player_id": pid, "player_key": str(pid), "name": f"P{pid}", "team": "AAA", "game_id": gid,
           "min": minutes, "snapshot_date": D1}
    for s in ("pts", "reb", "ast", "fg3m", "pra"):
        row.update({s: mu, f"{s}_lo": lo, f"{s}_hi": hi, f"avg_{s}": avg})
    return row


def test_prop_rows_and_summary():
    props = pl.DataFrame([_prop(1, "g1", 10.0, 5, 15, 9.4), _prop(2, "g1", 8.0, 3, 13, 8.0, 12.0),
                          _prop(3, "g1", 6.0, 2, 10, 6.0, 8.0), _prop(4, "g1", 20.0, 12, 28, 21.0),
                          _prop(5, "gX", 9.0, 4, 14, 9.0)])                # gX is not final: not graded
    box_p = pl.DataFrame([
        {"player_id": 1, "game_id": "g1", "dnp": False, "min": 31.0, "pts": 12, "reb": 12, "ast": 12, "fg3m": 12},
        {"player_id": 2, "game_id": "g1", "dnp": True, "min": None, "pts": None, "reb": None, "ast": None,
         "fg3m": None},
        {"player_id": 4, "game_id": "g1", "dnp": False, "min": 35.0, "pts": 30, "reb": 30, "ast": 30, "fg3m": 30},
    ])                                                                       # player 3: inactive, no box row
    rows = rc.prop_rows(props, box_p, BOX_T)
    assert rows.height == 4 and rows.filter(pl.col("played")).height == 2
    S = rc.summarize_props(rows, {"pts": 1.4})
    assert (S["n_props"], S["n"], S["n_dnp"], S["n_dnp_box"]) == (4, 2, 2, 1)
    assert S["min_dnp"] == pytest.approx(10.0) and S["min_played"] == pytest.approx(30.0)
    p = S["stats"]["pts"]
    assert p["n"] == 2 and p["mae"] == pytest.approx(6.0) and p["bias"] == pytest.approx(6.0)
    assert p["coverage"] == 0.5 and p["mae_avg"] == pytest.approx((2.6 + 9.0) / 2)
    p1, p4 = p_over(9.5, 10.0, 1.4), p_over(21.5, 20.0, 1.4)              # both went over their line
    assert p["over_rate"] == 1.0
    assert p["brier"] == pytest.approx(((p1 - 1) ** 2 + (p4 - 1) ** 2) / 2)
    pra = rows.filter(pl.col("player_id") == 1)["act_pra"][0]
    assert pra == 36


def test_form_and_series_do_not_leak():
    box = _box_teams([("a", dt.date(2026, 12, 1), "AAA", "BBB", 100, 90),
                      ("b", dt.date(2026, 12, 3), "CCC", "AAA", 95, 99),
                      ("c", dt.date(2026, 12, 5), "BBB", "AAA", 110, 100),
                      ("d", dt.date(2026, 12, 9), "AAA", "BBB", 120, 100)])
    f = rc.team_form(box, "AAA", dt.date(2026, 12, 5), 10)            # the Dec 5 game itself is not "before"
    assert [g["opp"] for g in f["games"]] == ["CCC", "BBB"] and (f["w"], f["l"]) == (2, 0)
    assert f["margin"] == pytest.approx((4 + 10) / 2) and not f["games"][0]["home"]
    s = rc.season_series(box, "BBB", "AAA", dt.date(2026, 12, 5))
    assert [x["game_id"] for x in s] == ["a", "c"]                       # Dec 9 meeting is later: excluded
    assert [x["win"] for x in s] == [False, True] and s[0]["home_team"] == "AAA"
    assert rc.team_form(box, "AAA", dt.date(2026, 12, 9), 1)["games"][0]["opp"] == "BBB"


def test_lines_and_market_note():
    assert fav_line("BOS", "NYK", 6.5) == "BOS −6.5" and fav_line("BOS", "NYK", -2.0) == "NYK −2.0"
    assert fav_line("BOS", "NYK", 0.0) == "Pick'em"
    g = {"home": "BOS", "away": "NYK", "spread": -6.5, "mkt_spread": -4.5}
    assert market_note(g).startswith("The model likes BOS by 2.0 points more")
    assert "agree" in market_note({**g, "mkt_spread": -6.2})
    assert market_note({**g, "mkt_spread": None}) == ""


def test_feed():
    posts = [(dt.date(2026, 12, 7), "Week in review: Nov 30 – Dec 6"), (dt.date(2026, 12, 14), "Week & more")]
    prev = [{"id": "g1", "date": dt.date(2026, 12, 18), "title": "A at B", "final": True, "summary": "S <1>",
             "url": "games/g1.html"},
            {"id": "g2", "date": dt.date(2026, 12, 20), "title": "C at D", "final": False, "summary": "S2",
             "url": "games/g2.html"},
            {"id": "g0", "date": dt.date(2026, 12, 10), "title": "old", "final": True, "summary": "", "url": "x"}]
    items = feed_items(posts, prev, dt.date(2026, 12, 20), preview_days=3)
    assert [i["guid"] for i in items] == ["game-g2-preview", "game-g1-final", "post-2026-12-14", "post-2026-12-07"]
    xml = feed_xml(items, "https://example.test/site", "T & co", dt.datetime(2026, 12, 20, 12, tzinfo=dt.UTC), 3)
    root = ET.fromstring(xml.split("\n", 1)[1])
    ch = root.find("channel")
    assert ch.find("title").text == "T & co"
    links = [i.find("link").text for i in ch.findall("item")]
    assert links == ["https://example.test/site/games/g2.html", "https://example.test/site/games/g1.html",
                     "https://example.test/site/posts/2026-12-14.html"]                    # capped at 3
    assert ch.findall("item")[1].find("description").text == "S <1>"                    # escaped, round-trips
    assert ch.findall("item")[2].find("title").text == "Week & more"
