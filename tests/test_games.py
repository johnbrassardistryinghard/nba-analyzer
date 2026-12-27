"""Games page: hand-computed game line, absences, back-to-backs, injury matching, track record, ESPN parsing,
props (negative binomial, player form, context) and the JS core (node) mirroring all of it."""

import datetime as dt
import json
import math
import shutil
import subprocess
from pathlib import Path

import polars as pl
import pytest

from nba.config import Games, Trade
from nba.ingest.espn import implied_home, parse_injuries, parse_scoreboard
from nba.model.games import absence_adjust, back_to_back, game_line, match_injuries, phi, track_record
from nba.model.props import context, nb_pmf, nb_quantile, p_over, parse_matchup, player_form

CFG = Games(margin_sd=12.5, b2b_points=1.5, def_regress_games=20, out_statuses=["Out", "Doubtful"],
            minutes_halflife=1, rate_halflife=1e9, rate_k_min=0, min_games=1,
            dispersion={"pts": 2.0, "reb": 1.5, "ast": 1.5, "fg3m": 1.3, "pra": 2.5}, interval=0.8)
TRADE = Trade(impact_col="impact_ensemble", replacement_impact=-1.0, net_per_impact=2.0, salary_match_pct=1.25,
              salary_match_cushion=0.25, browser_sims=1000)
H = {"rating": 4.0, "k": 0.5, "ortg": 116.0, "drtg": 110.0, "pace": 102.0}
A = {"rating": -2.0, "k": 0.5, "ortg": 112.0, "drtg": 114.0, "pace": 98.0}
LG = {"ortg": 114.0, "pace": 100.0}


def test_game_line_hand_computed():
    # pace = 100 + .5*2 + .5*(-2) = 100; off_h = 114 + .5*2 + .5*0 = 115; off_a = 114 - 1 + .5*(110-114) = 111
    # margin = (4 + 2) * 100/100 + 2 (home court) + 1.5 (away on 2nd night) = 9.5; total = 226
    g = game_line(H, A, LG, CFG, 2.0, b2b_a=True)
    assert g["margin"] == pytest.approx(9.5)
    assert g["total"] == pytest.approx(226.0)
    assert g["pts_home"] == pytest.approx(117.75) and g["pts_away"] == pytest.approx(108.25)
    assert g["p_home"] == pytest.approx(0.776373, abs=1e-6)          # Phi(0.76)
    assert g["spread"] == pytest.approx(-9.5)
    n = game_line(H, A, LG, CFG, 2.0, neutral=True)                    # margin 6 -> Phi(0.48)
    assert n["p_home"] == pytest.approx(0.684386, abs=1e-6)
    # an absence worth 6 points per 100 on the home side makes it a pick'em on a neutral floor
    assert game_line(H, A, LG, CFG, 2.0, neutral=True, adj_h=-6.0)["p_home"] == pytest.approx(0.5)
    assert phi(0.0) == 0.5


def test_absence_and_back_to_back():
    # x = 3, 24 mpg: value = 2 * (3 + 1) * 24/48 = 4; played 10 of 20 team games -> cost 2
    p = pl.DataFrame({"player_key": ["a", "b"], "team": ["X", "Y"], "impact_ensemble": [3.0, None],
                      "mpg": [24.0, 30.0], "gp": [10, 5]})
    adj, cost = absence_adjust(p, ["a", "b"], {"X": 20.0, "Y": 20.0}, TRADE)
    assert cost["a"] == pytest.approx(2.0) and adj["X"] == pytest.approx(-2.0)
    assert cost["b"] == pytest.approx(0.0)                             # no impact -> replacement level -> 0
    d = dt.date(2026, 12, 10)
    sched = pl.DataFrame({"game_date": [d - dt.timedelta(days=1), d - dt.timedelta(days=2)],
                          "home": ["X", "Z"], "away": ["Y", "W"]})
    assert back_to_back(sched, d) == {"X", "Y"}


def test_match_injuries_by_name_and_team():
    players = pl.DataFrame({"player_key": ["1", "2", "3"], "name": ["Luka Dončić", "Jalen Williams", "Jalen Williams"],
                            "team": ["LAL", "OKC", "PHX"]})
    inj = pl.DataFrame({"team": ["LAL", "OKC", "ATL"], "name": ["Luka Doncic", "Jalen Williams", "Nobody Here"],
                        "status": ["Out", "Day-To-Day", "Out"], "updated": [None] * 3})
    m = {r["name"]: r["player_key"] for r in match_injuries(players, inj).iter_rows(named=True)}
    assert m == {"Luka Doncic": "1", "Jalen Williams": "2", "Nobody Here": None}


def test_track_record_vs_market():
    stored = pl.DataFrame({"game_id": ["g1", "g2"], "game_date": [dt.date(2026, 12, 10)] * 2, "p_home": [0.7, 0.4],
                           "spread": [-5.0, 2.0], "total": [220.0, 230.0], "mkt_spread": [-3.0, 4.0],
                           "mkt_total": [225.0, 228.0], "mkt_p_home": [0.6, 0.35]})
    sched = pl.DataFrame({"game_id": ["g1", "g2", "g3"], "status": [3, 3, 1], "home_pts": [110, 100, 0],
                          "away_pts": [104, 105, 0]})
    r = track_record(stored, sched)
    # g1: home won by 6 (model err |6-5| = 1, market 3); g2: home lost by 5 (model |-5+2| = 3, market 1)
    assert r["n"] == 2 and r["accuracy"] == 1.0
    assert r["brier"] == pytest.approx((0.3 ** 2 + 0.4 ** 2) / 2)
    assert r["market"]["spread_closer"] == 1 and r["market"]["spread_mkt_closer"] == 1
    # totals: g1 214 (model 6 off, market 11), g2 205 (model 25, market 23)
    assert (r["market"]["total_closer"], r["market"]["total_mkt_closer"]) == (1, 1)


def test_espn_parsers():
    inj = {"injuries": [{"injuries": [{"status": "Out", "date": "2026-12-07T16:08Z", "shortComment": "never kept",
                                       "athlete": {"displayName": "A B", "team": {"abbreviation": "GS"}}}]}]}
    df = parse_injuries(inj)
    assert df.rows() == [("GSW", "A B", "Out", "2026-12-07T16:08Z", None)] and "shortComment" not in df.columns
    sb = {"events": [{"date": "2026-12-11T00:00Z", "competitions": [{
        "competitors": [{"homeAway": "home", "team": {"abbreviation": "CHA"}},
                        {"homeAway": "away", "team": {"abbreviation": "NY"}}],
        "odds": [{"provider": {"name": "DraftKings"}, "overUnder": 207.5, "spread": 4.5,
                  "homeTeamOdds": {"favorite": False}, "awayTeamOdds": {"favorite": True},
                  "moneyline": {"home": {"close": {"odds": "+151"}}, "away": {"close": {"odds": "-180"}}}}]}]}]}
    r = parse_scoreboard(sb).row(0, named=True)
    assert (r["home"], r["away"], r["mkt_spread"], r["mkt_total"]) == ("CHA", "NYK", 4.5, 207.5)
    # +151 -> 100/251 = .3984; -180 -> 180/280 = .6429; de-vigged home = .3984 / 1.0413
    assert implied_home(r["ml_home"], r["ml_away"]) == pytest.approx(0.39841 / (0.39841 + 0.642857), abs=1e-4)


# ---------------------------------------------------------------- props

def test_negative_binomial():
    # mean 2, variance 4 (disp 2): p = .5, r = 2 -> P0 = .25, P1 = .25, P2 = .1875
    assert nb_pmf(2.0, 2.0, 2) == pytest.approx([0.25, 0.25, 0.1875])
    assert p_over(1.5, 2.0, 2.0) == pytest.approx(0.5)
    assert p_over(0.5, 1.0, 1.0) == pytest.approx(1 - math.exp(-1))      # Poisson when disp <= 1
    assert nb_quantile(0.5, 2.0, 2.0) == 1 and nb_quantile(0.25, 2.0, 2.0) == 0
    assert sum(nb_pmf(25.0, 3.5, 200)) == pytest.approx(1.0, abs=1e-9)


def test_player_form_and_context():
    d = dt.date(2026, 12, 10)
    logs = pl.DataFrame({
        "player_id": [1, 1, 1, 2], "team_abbreviation": ["X"] * 4,
        "game_date": [d - dt.timedelta(days=k) for k in (1, 3, 5)] + [d - dt.timedelta(days=1)],
        "min": [30, 20, 10, 40], "pts": [20, 10, 0, 40], "reb": [5, 5, 5, 10], "ast": [1, 1, 1, 0],
        "fg3m": [2, 0, 0, 4]})
    f, lg = player_form(logs, d, CFG)
    a = f.filter(pl.col("player_id") == 1).row(0, named=True)
    # minutes half-life 1 game: weights 1, .5, .25 -> (30 + 10 + 2.5) / 1.75
    assert a["min_hat"] == pytest.approx(42.5 / 1.75)
    assert a["rate_pts"] == pytest.approx(30 / 60, rel=1e-6) and a["gp"] == 3 and a["avg_pts"] == pytest.approx(10)
    assert lg["pts"] == pytest.approx(70 / 100)
    # 60 minutes of league rate: (30 + 60 * .7) / (60 + 60) = .6
    f2, _ = player_form(logs, d, CFG.model_copy(update={"rate_k_min": 60}))
    assert f2.filter(pl.col("player_id") == 1)["rate_pts"][0] == pytest.approx(0.6, rel=1e-6)
    pace_f, def_f = context({"k": 0.5, "pace": 104.0}, {"k": 0.5, "drtg": 118.0}, {"pace": 100.0, "ortg": 114.0}, 101.0)
    assert pace_f == pytest.approx(101 / 102) and def_f == pytest.approx(116 / 114)
    assert parse_matchup("OKC @ SAS") == ("OKC", "SAS", False)
    assert parse_matchup("DET vs. BOS") == ("DET", "BOS", True)


# ---------------------------------------------------------------- JS core (node)
NODE = shutil.which("node")
CORE = Path(__file__).resolve().parents[1] / "src" / "nba" / "site" / "static" / "games_core.js"


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_js_core_matches_python():
    cases = [{"o": {}, "py": {}}, {"o": {"b2bA": True}, "py": {"b2b_a": True}},
             {"o": {"neutral": True, "adjH": -3.2, "b2bH": True},
              "py": {"neutral": True, "adj_h": -3.2, "b2b_h": True}}]
    mus = [(0.4, 1.3, 0.5), (2.3, 1.36, 2.5), (24.4, 3.56, 23.5), (7.0, 1.53, 7.0), (33.0, 3.58, 30.5)]
    C = {"sd": CFG.margin_sd, "hca": 2.0, "b2b": CFG.b2b_points, "repl": -1.0, "slope": 2.0}
    js = (f"const X=require({json.dumps(str(CORE))});let d='';process.stdin.on('data',c=>d+=c);"
          "process.stdin.on('end',()=>{const I=JSON.parse(d);process.stdout.write(JSON.stringify({"
          "lines:I.cases.map(c=>X.gameLine(I.H,I.A,I.LG,I.C,c.o)),"
          "nb:I.mus.map(([m,s,l])=>[X.pOver(l,m,s),X.quantile(0.1,m,s),X.quantile(0.9,m,s)]),"
          "cost:X.cost({x:3,mpg:24,gp:10},20,I.C)}));});")
    inp = {"H": H, "A": A, "LG": LG, "C": C, "cases": cases, "mus": mus}
    res = subprocess.run([NODE, "-e", js], input=json.dumps(inp), capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    out = json.loads(res.stdout)
    for c, j in zip(cases, out["lines"], strict=True):
        py = game_line(H, A, LG, CFG, 2.0, **c["py"])
        assert j["margin"] == pytest.approx(py["margin"]) and j["total"] == pytest.approx(py["total"])
        assert j["p"] == pytest.approx(py["p_home"], abs=1e-6)
    for (m, s, line), (po, q1, q9) in zip(mus, out["nb"], strict=True):
        assert po == pytest.approx(p_over(line, m, s), abs=1e-9)
        assert (q1, q9) == (nb_quantile(0.1, m, s), nb_quantile(0.9, m, s))
    assert out["cost"] == pytest.approx(2.0)



@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_js_strength_adjust_matches_python():
    from nba.config import TeamStrength
    from nba.model.strength import absence_change
    ts = TeamStrength(unknown_impact=-1.5, default_min=8.0, w_players=0.43)
    roster = [{"k": "a", "x": 4.2, "mpg": 33.0}, {"k": "b", "x": None, "mpg": 21.5}, {"k": "c", "x": -2.0, "mpg": None},
              {"k": "d", "x": 0.7, "mpg": 0.0}, {"k": "e", "x": 1.1, "mpg": 14.0}]
    outs = [[], ["a"], ["a", "c"], ["b", "d"], ["a", "b", "c", "d", "e"]]
    C = {"w": ts.w_players, "unk": ts.unknown_impact, "dmin": ts.default_min}
    js = (f"const X=require({json.dumps(str(CORE))});let d='';process.stdin.on('data',c=>d+=c);"
          "process.stdin.on('end',()=>{const I=JSON.parse(d);process.stdout.write(JSON.stringify("
          "I.outs.map(o=>X.strengthAdj(I.R,new Set(o),I.C))));});")
    res = subprocess.run([NODE, "-e", js], input=json.dumps({"R": roster, "outs": outs, "C": C}),
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr
    py_rows = [{"k": r["k"], "x": r["x"], "pm": r["mpg"]} for r in roster]
    for o, j in zip(outs, json.loads(res.stdout), strict=True):
        assert j == pytest.approx(absence_change(py_rows, set(o), ts, ts.w_players), abs=1e-12)
