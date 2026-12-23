"""Standings (S18): records from box rows, NBA tiebreakers, games back, magic numbers, schedule strength, search."""

import datetime as dt
import json
import shutil
import subprocess
from pathlib import Path

import polars as pl
import pytest

from nba.model.standings import (
    Tiebreaker,
    head_to_head,
    magic_numbers,
    next_games,
    rank_conference,
    records,
    remaining_sos,
)

D = dt.date


def _box(games):
    """games: (day, home, away, home_pts, away_pts) -> box-store team rows (two per game)."""
    rows = []
    for i, (d, h, a, hp, ap) in enumerate(games):
        rows.append({"game_id": str(i), "game_date": d, "team": h, "opp": a, "home": True, "pts": hp,
                     "opp_pts": ap, "win": hp > ap})
        rows.append({"game_id": str(i), "game_date": d, "team": a, "opp": h, "home": False, "pts": ap,
                     "opp_pts": hp, "win": ap > hp})
    return pl.DataFrame(rows)


TEAMS = pl.DataFrame({"team": ["A", "B", "C", "D", "E"], "conference": ["East"] * 4 + ["West"],
                      "division": ["Atlantic", "Atlantic", "Atlantic", "Central", "Pacific"]})
GAMES = [(D(2026, 10, 20), "A", "B", 110, 100), (D(2026, 10, 21), "B", "A", 105, 100),
         (D(2026, 10, 22), "C", "A", 100, 90), (D(2026, 10, 23), "D", "E", 120, 100),
         (D(2026, 10, 24), "E", "C", 99, 101), (D(2026, 10, 25), "B", "D", 100, 95)]


def test_records_by_hand():
    rec = {r["team"]: r for r in records(_box(GAMES), TEAMS).iter_rows(named=True)}
    a = rec["A"]   # W vs B at home (+10), L at B (-5), L at C (-10)
    assert (a["w"], a["l"], a["home_w"], a["home_l"], a["away_w"], a["away_l"]) == (1, 2, 1, 0, 0, 2)
    assert (a["conf_w"], a["conf_l"], a["div_w"], a["div_l"], a["l10_w"], a["l10_l"]) == (1, 2, 1, 2, 1, 2)
    assert a["streak"] == "L2" and a["diff_pg"] == pytest.approx(-5 / 3)
    b = rec["B"]   # L at A, W vs A, W vs D (conference, other division)
    assert (b["w"], b["l"], b["conf_w"], b["conf_l"], b["div_w"], b["div_l"], b["streak"]) == (2, 1, 2, 1, 1, 1, "W2")
    c = rec["C"]   # beat A (division) and E (other conference)
    assert (c["conf_w"], c["conf_l"], c["div_w"], c["div_l"], c["diff_pg"]) == (1, 0, 1, 0, 6.0)
    assert head_to_head(_box(GAMES)) == {("A", "B"): 1, ("B", "A"): 1, ("C", "A"): 1, ("D", "E"): 1, ("C", "E"): 1,
                                         ("B", "D"): 1}


def _rec(rows):
    """rows: (team, division, w, l, conf_w, conf_l, div_w, div_l, diff_pg) -> a records() frame (East)."""
    return pl.DataFrame([{"team": t, "conference": "East", "division": dv, "w": w, "l": lo, "conf_w": cw,
                          "conf_l": cl, "div_w": dw, "div_l": dl, "diff_pg": df}
                         for t, dv, w, lo, cw, cl, dw, dl, df in rows])


def test_two_team_tie_head_to_head():
    rec = _rec([("P", "X", 10, 5, 5, 5, 2, 2, 1.0), ("Q", "Y", 10, 5, 8, 2, 3, 1, 4.0)])
    tb = Tiebreaker(rec, {("P", "Q"): 2, ("Q", "P"): 1})
    assert tb.rank(["P", "Q"]) == ["P", "Q"]                         # P won the season series 2-1
    assert tb.notes[-1]["rule"] == "head-to-head" and tb.notes[-1]["detail"] == "P 2-1, Q 1-2"


def test_two_team_tie_falls_to_conference_record():
    # leaders L1 (X) and L2 (Y) are ahead; P and Q split 1-1, different divisions -> conference record: Q 7-3 > P 6-4
    rec = _rec([("L1", "X", 20, 0, 10, 0, 4, 0, 9.0), ("L2", "Y", 19, 1, 10, 1, 4, 0, 8.0),
                ("P", "X", 10, 5, 6, 4, 2, 2, 5.0), ("Q", "Y", 10, 5, 7, 3, 1, 3, 1.0)])
    tb = Tiebreaker(rec, {("P", "Q"): 1, ("Q", "P"): 1})
    assert tb.leaders == {"L1", "L2"}
    assert tb.rank(["L1", "L2", "P", "Q"]) == ["L1", "L2", "Q", "P"]
    assert tb.notes[-1]["rule"] == "conference record"


def test_three_team_tie_division_leader_then_restart():
    # R leads division Z (alone in it); S and T trail L2 in Y. Three-way tie at 12-8:
    # step 1 division leader puts R first; S and T restart with two-team rules: S won the series 2-0
    rec = _rec([("L2", "Y", 19, 1, 10, 1, 4, 0, 8.0), ("R", "Z", 12, 8, 5, 5, 0, 0, 0.0),
                ("S", "Y", 12, 8, 6, 4, 2, 2, 0.0), ("T", "Y", 12, 8, 7, 3, 3, 1, 0.0)])
    h2h = {("S", "T"): 2, ("T", "R"): 3, ("R", "S"): 1}
    tb = Tiebreaker(rec, h2h)
    assert tb.rank(["L2", "R", "S", "T"]) == ["L2", "R", "S", "T"]
    assert [n["rule"] for n in tb.notes] == ["division leader", "head-to-head"]
    assert tb.team_note["R"].startswith("tie with S, T: division leader")


def test_unbreakable_tie_is_alphabetical():
    rec = _rec([("N", "X", 5, 5, 3, 3, 1, 1, 0.0), ("M", "Y", 5, 5, 3, 3, 1, 1, 0.0)])
    tb = Tiebreaker(rec, {})
    assert tb.rank(["N", "M"]) == ["M", "N"] and tb.notes[-1]["rule"] == "drawing of lots"


def test_games_back_and_magic_numbers():
    # 10-game season, top-2 and top-4 lines. W-L: A 8-0, B 6-2, C 5-3, D 4-4, E 3-5, F 2-6, G 1-7, H 0-8
    wl = [("A", 8, 0), ("B", 6, 2), ("C", 5, 3), ("D", 4, 4), ("E", 3, 5), ("F", 2, 6), ("G", 1, 7), ("H", 0, 8)]
    conf = pl.DataFrame({"team": [t for t, _, _ in wl], "w": [w for _, w, _ in wl], "l": [lo for _, _, lo in wl]})
    m = {r["team"]: r for r in magic_numbers(conf, games=10, spots=(2, 4)).iter_rows(named=True)}
    # A: 2nd-most possible wins among the others = C (10 - 3 = 7): 11 - 8 - 3 = 0 -> clinched; top 4: E (5): -2
    assert (m["A"]["clinch_2"], m["A"]["clinch_4"], m["A"]["badge"]) == (0, -2, "x")
    assert m["B"]["clinch_2"] == 11 - 6 - 3                         # C still has 7 possible wins
    # H: 4th-most wins among the others = D (4): 11 - 4 - 8 = -1 -> eliminated; E: 11 - 4 - 5 = 2
    assert (m["H"]["elim_4"], m["H"]["badge"]) == (-1, "e")
    assert (m["E"]["elim_4"], m["E"]["badge"]) == (2, "")
    rec = _rec([(t, "X" if i % 2 else "Y", w, lo, w, lo, 0, 0, float(w - lo)) for i, (t, w, lo) in enumerate(wl)])
    st, _ = rank_conference(rec, {}, "East", games=10)
    gb = dict(zip(st["team"], st["gb"], strict=True))
    assert (gb["A"], gb["B"], gb["H"]) == (0.0, 2.0, 8.0)          # ((8 - 6) + (2 - 0)) / 2 = 2
    assert st["seed"].to_list() == list(range(1, 9)) and st["team"][0] == "A"


def test_remaining_sos_and_next_games():
    sched = pl.DataFrame({"game_id": ["1", "2", "3"], "game_date": [D(2026, 12, 18), D(2026, 12, 19), D(2026, 12, 20)],
                          "home": ["A", "A", "B"], "away": ["B", "C", "C"]})
    s = {r["team"]: r for r in remaining_sos(sched, {"A": 2.0, "B": -1.0, "C": 4.0}).iter_rows(named=True)}
    # A meets B, C: (-1 + 4) / 2 = 1.5; B meets A, C: 3.0; C meets A, B: 0.5 -> B hardest
    assert (s["A"]["opp_rtg"], s["B"]["opp_rtg"], s["C"]["opp_rtg"]) == (1.5, 3.0, 0.5)
    assert (s["B"]["sos_rank"], s["A"]["sos_rank"], s["C"]["sos_rank"]) == (1, 2, 3)
    assert (s["A"]["games_left"], s["A"]["home_left"], s["C"]["home_left"]) == (2, 2, 0)
    assert next_games(sched, "C", 5) == [{"date": D(2026, 12, 19), "opp": "A", "home": False},
                                         {"date": D(2026, 12, 20), "opp": "B", "home": False}]


def test_search_index():
    from nba.site.payloads import search_js
    data = {"teams": pl.DataFrame({"team": ["BOS"], "name": ["Boston Celtics"]}),
            "players": pl.DataFrame({"player_key": ["1628369", "1629029"], "player_id": [1628369, 1629029],
                                     "name": ["Jayson Tatum", "Luka Dončić"], "team": ["BOS", "LAL"],
                                     "tier": ["All-NBA", None], "best_player": [90.0, 95.0]})}
    js = search_js(data)
    assert js.startswith("window.SEARCH=") and js.endswith(";")
    items = json.loads(js[len("window.SEARCH="):-1])["items"]
    assert items[0] == {"k": "t", "n": "Boston Celtics", "a": "BOS", "u": "teams/BOS.html"}
    assert [i["n"] for i in items if i["k"] == "p"] == ["Luka Dončić", "Jayson Tatum"]   # best player first
    assert "s" not in items[1] and items[2]["s"] == "All-NBA"                            # empty fields dropped
    assert {"k": "g", "n": "Standings", "u": "standings.html"} in items


NODE = shutil.which("node")
CORE = Path(__file__).resolve().parents[1] / "src" / "nba" / "site" / "static" / "search_core.js"


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_search_ranking_in_node():
    items = [{"k": "t", "n": "Boston Celtics", "a": "BOS", "u": "teams/BOS.html"},
             {"k": "p", "n": "Luka Dončić", "a": "LAL", "u": "players/1.html"},
             {"k": "p", "n": "Jayson Tatum", "a": "BOS", "u": "players/2.html"},
             {"k": "p", "n": "Jaylen Brown", "a": "BOS", "u": "players/3.html"},
             {"k": "g", "n": "Standings", "u": "standings.html"}]
    queries = ["doncic", "DONČIĆ", "bos", "ja", "brown", "stand", "tatum bos", "  ", "zzz"]
    js = (f"const S=require({json.dumps(str(CORE))});const I={json.dumps(items)};"
          f"process.stdout.write(JSON.stringify({json.dumps(queries)}.map(q=>S.rank(I,q,8).map(i=>i.n))));")
    res = subprocess.run([NODE, "-e", js], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert res.returncode == 0, res.stderr
    got = dict(zip(queries, json.loads(res.stdout), strict=True))
    assert got["doncic"] == ["Luka Dončić"] and got["DONČIĆ"] == ["Luka Dončić"]
    assert got["bos"] == ["Boston Celtics", "Jayson Tatum", "Jaylen Brown"]     # exact abbreviation: the team first
    assert got["ja"] == ["Jayson Tatum", "Jaylen Brown"]                         # name prefix, index order
    assert got["brown"] == ["Jaylen Brown"] and got["stand"] == ["Standings"]
    assert got["tatum bos"] == ["Jayson Tatum"]
    assert got["  "] == [] and got["zzz"] == []
