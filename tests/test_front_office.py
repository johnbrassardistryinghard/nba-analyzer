"""Whole-contract value, market price, value to his team, cap sheets and the contracts page: hand-computed fixtures."""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl
import pytest

from nba.clean.join import player_contracts
from nba.ingest import bbref
from nba.model import contract_value as cv
from nba.model import market, projection
from nba.model.front_office import anchor, contracts_table
from nba.model.team_value import without

FLAT = np.eye(5)
Z0 = np.zeros((4, 5))   # no spread: every draw is the projection itself


def deal(**kw) -> dict:
    a = {"pace": 2.0, "war": np.array([1.0, -1.0, 0.0, 0.0, 0.0]), "sd": np.zeros(5),
         "salary": [10.0, 11.0, 12.1, None, None, None], "option": [None] * 6, "growth": 1.1 ** np.arange(6),
         "left": 0.5, "min_salary": 1.0, "usd_per_war": 4.0, "z": Z0, "corr": FLAT} | kw
    return cv.value_contract(**a)


# ---- contract value ------------------------------------------------------------------------------------------------

def test_cap_growth_uses_listed_caps_then_the_rate():
    assert cv.cap_growth({2027: 100.0, 2028: 120.0}, 2027, 4, 0.1) == pytest.approx([1, 1.2, 1.32, 1.452])


def test_contract_adds_up_in_todays_dollars():
    # this season 1 + 2 x 4 = 9 against 10, half of it left: -0.5. Next: 1 + 4 = 5 against 11 / 1.1 = 10: -5.
    # Then a player below the bench is worth the minimum: 1 against 12.1 / 1.21 = 10: -9. Total -14.5, no spread.
    v = deal()
    assert [s["surplus"] for s in v["seasons"]] == pytest.approx([-1.0, -5.0, -9.0])
    assert (v["total"], v["lo"], v["hi"]) == pytest.approx((-14.5, -14.5, -14.5))


@pytest.mark.parametrize(("option", "war", "total", "keep"), [
    ("player", 5.0, -0.5, 0.0),    # worth 21, paid 10: he leaves, so the team loses the bargain
    ("player", 1.0, -5.5, 1.0),    # worth 5, paid 10: he stays
    ("team", 5.0, 10.5, 1.0),      # worth 21, paid 10: the team keeps him
    ("team", 1.0, -0.5, 0.0)])     # worth 5, paid 10: the team lets him go
def test_options_go_to_whoever_holds_them(option, war, total, keep):
    v = deal(war=np.array([war, 0, 0, 0, 0]), salary=[10.0, 11.0, None, None, None, None],
             option=[None, option, None, None, None, None])
    assert v["total"] == pytest.approx(total) and v["seasons"][1]["keep"] == keep


def test_option_is_decided_on_what_is_known_before_the_season():
    # Season 2 misses by +2 or -2; half of that carries over (corr 0.5), so season 3 looks like 3 + 1 or 3 - 1 against
    # a salary of 3. He leaves after the good year and stays after the bad one, whatever season 3 then brings.
    corr = np.array([[1.0, 0.5], [0.5, 1.0]])
    z = np.array([[2.0, 0.0], [-2.0, 1.5]])
    assert cv.expected_next(z, corr, 1) == pytest.approx([1.0, -1.0])
    v = deal(pace=0.0, war=np.array([0.0, 3.0]), sd=np.array([1.0, 1.0]), salary=[0.0, 0.0, 3.0],
             option=[None, None, "player"], growth=np.ones(3), left=0.0, min_salary=0.0, usd_per_war=1.0, z=z,
             corr=corr)
    # good year: 2 and he is gone. Bad year: 0, then 3 + 1.5 - 3 = 1.5
    assert v["total"] == pytest.approx((2.0 + 1.5) / 2) and v["seasons"][2]["keep"] == 0.5


def test_draws_follow_the_correlation():
    corr = np.array([[1.0, 0.6], [0.6, 1.0]])
    z = cv.draws(20000, corr, seed=1)
    assert np.corrcoef(z.T)[0, 1] == pytest.approx(0.6, abs=0.02) and z.std(0) == pytest.approx([1, 1], abs=0.02)


def test_cap_sheet():
    c = pl.DataFrame({"team": ["A", "A", "A"], "y1": [60.0, 30.0, 5.0], "y2": [66.0, 33.0, None],
                      "o1": ["team", None, None], "o2": [None, "player", None]},
                     schema_overrides={"o1": pl.Utf8, "o2": pl.Utf8})
    lines = {2027: {"cap": 100.0, "tax": 120.0, "apron1": 130.0, "apron2": 140.0},
             2028: {"cap": 110.0, "tax": 133.0, "apron1": None, "apron2": None}}
    a, b = cv.cap_sheet(c, lines, 2027, 0.05, years=2).to_dicts()
    assert (a["committed"], a["firm"], a["players"], a["est"]) == (95.0, 95.0, 3, "")   # this year's option is settled
    assert (b["committed"], b["firm"], b["players"]) == (99.0, 66.0, 2)
    # published cap and tax; aprons grow with the cap (110 / 100)
    assert (b["tax"], b["apron1"], b["apron2"], b["est"]) == (133.0, pytest.approx(143.0), pytest.approx(154.0),
                                                              "apron1,apron2")


# ---- projection ----------------------------------------------------------------------------------------------------

def test_war_and_talent():
    # 2.7 x (3 + 2) x 1968 / 3936 = 6.75
    assert projection.war(np.array([3.0]), np.array([1968.0]), 2.7) == pytest.approx([6.75])
    # weights 4:2:1, minutes 1000 / 500 / 0, ratings 2 / -1 / 9, k = 250 at -4:
    # (4000 x 2 - 1000 + 4 x 250 x -4) / (4000 + 1000 + 1000) = 3000 / 6000
    t = projection.talent(np.array([[1000.0, 500.0, 0.0]]), np.array([[2.0, -1.0, 9.0]]), [4, 2, 1], 250, -4)
    assert t == pytest.approx([0.5])


def _season(pid: str, season: int, mp: float, bpm: float) -> dict:
    return {"bbref_id": pid, "season": season, "age": 25.0, "mp": mp, "bpm": bpm}


def test_origins_count_a_player_who_is_gone_as_zero_wins():
    rows = projection.season_rows(pl.DataFrame([_season("a", 2020, 1968, 0.0), _season("a", 2021, 984, 2.0),
                                                _season("b", 2020, 1968, -1.0), _season("c", 2022, 100, 0.0)]), 2.7)
    o = projection.origins(rows, 2)
    a20, b20 = (o.filter((pl.col("bbref_id") == p) & (pl.col("season") == 2020)).row(0, named=True) for p in "ab")
    assert a20["wf_1"] == pytest.approx(2.7 * 4 * 984 / 3936) and a20["wf_2"] == 0.0   # played on, then gone
    assert (b20["mf_1"], b20["wf_1"]) == (0.0, 0.0)
    a21 = o.filter((pl.col("bbref_id") == "a") & (pl.col("season") == 2021)).row(0, named=True)
    assert (a21["m1"], a21["r1"], a21["m2"]) == (1968.0, 0.0, 0.0) and a21["wf_2"] is None   # 2023 not played yet


FIT = {"weights": [1.0, 0.0, 0.0], "k": 0.0, "r0": 0.0, "max_minutes": 3000.0, "war_per_vorp": 2.7,
       "horizons": [{"rate": [0.5, 1.0, 0.0, 0.0], "minutes": [0, 1000.0, 0, 0, 0, 0, 0, 0, 0], "sd": [1.0, 0.1]}]}


def test_predict_and_the_way_back_to_the_impact_scale():
    # rating next year = talent + 0.5 = 3.5, minutes = this season's 1968: 2.7 x 5.5 / 2 = 7.425
    m, r, age = np.array([[1968.0, 0.0, 0.0]]), np.array([[3.0, 0.0, 0.0]]), np.array([27.0])
    assert projection.predict(m, r, age, FIT)[0, 0] == pytest.approx(7.425)
    # BPM = 0.5 + 1.5 x impact, so a BPM of 3.5 is an impact of 2: 2.7 x 4 / 2 = 5.4
    assert projection.predict_impact(m, r, age, FIT, (0.5, 1.5))[0, 0] == pytest.approx(5.4)
    assert projection.spread(np.array([[7.0], [-3.0]]), FIT)[:, 0] == pytest.approx([1.7, 1.0])


def test_backtest_only_learns_from_earlier_results():
    # every player repeats a constant rating and minutes: the projection learns it and never sees the test season
    rng = np.random.default_rng(0)
    rows = [_season(f"p{i}", y, 500 + 20 * i, float(b)) | {"age": 22.0 + i % 12 + y - 2010}
            for i, b in enumerate(rng.normal(0, 3, 60)) for y in range(2010, 2020)]
    d = projection.origins(projection.season_rows(pl.DataFrame(rows), 2.7), 1)
    res, t, _ = projection.backtest(d, 2017, 1, weights=[1, 0, 0], k=0, r0=0, min_minutes=100, max_minutes=3000,
                                    war_per_vorp=2.7, total_years=1)
    assert res[0]["n"] == t.height == 120 and res[0]["r"] > 0.98   # origins 2017 and 2018; 2019 has no result yet


# ---- market price --------------------------------------------------------------------------------------------------

def test_max_share_by_years_in_the_league():
    out = market.max_share(np.array([0, 6, 7, 9, 10, 15]), {0: 0.25, 7: 0.30, 10: 0.35})
    assert out.tolist() == [0.25, 0.25, 0.30, 0.30, 0.35, 0.35]


def test_market_price_learns_the_line_and_stays_inside_the_rules():
    rng = np.random.default_rng(1)
    d = pl.DataFrame({f: rng.uniform(0, 10, 200) for f in market.BOX} | {"age": rng.uniform(20, 36, 200)})
    d = d.with_columns(share=0.02 * pl.col("pts_pg") + 0.01, years=pl.lit(3))
    f = market.fit_market(d, lam=1e-6)
    q = pl.concat([d.head(3), d.head(1).with_columns(pts_pg=pl.lit(40.0)), d.head(1).with_columns(pts_pg=pl.lit(-9.0))])
    x = market.predict_market(q, f, 0.008, {0: 0.25, 7: 0.30, 10: 0.35})
    assert x[:3] == pytest.approx(d["share"][:3].to_list(), abs=1e-4)
    assert x[3:] == pytest.approx([0.25, 0.008])   # the maximum for 3 years in the league; the minimum


def test_blend_seasons():
    # 30 games at 20 this season (x2), 60 at 14 last season: (2 x 30 x 20 + 60 x 14) / 120 = 17
    # games: this season's pace 30 / 41 x 82 = 60, last season 60 -> 60. No last season: this season alone.
    cur = pl.DataFrame({"player_id": [1, 2], "games": [30, 41], "team_games": [41, 41]}).with_columns(
        **{s: pl.Series([20.0, 8.0]) for s in market.BOX if s != "games"})
    prev = pl.DataFrame({"player_id": [1], "games": [60]}).with_columns(
        **{s: pl.lit(14.0) for s in market.BOX if s != "games"})
    out = market.blend_seasons(cur, prev, 2.0, 1.0, 82).sort("player_id")
    assert out["pts_pg"].to_list() == pytest.approx([17.0, 8.0])
    assert out["games"].to_list() == pytest.approx([60.0, 82.0])


# ---- value to his team ---------------------------------------------------------------------------------------------

def test_without_takes_the_rating_off_from_the_start_day():
    d = dt.date
    adj = pl.DataFrame({"team": ["A", "A", "B"], "date": [d(2026, 12, 1), d(2027, 1, 10), d(2026, 12, 1)],
                        "level": [-1.0, 0.0, -3.0]})
    out = {(r["team"], r["date"]): r["level"] for r in without(adj, "A", 2.5, d(2026, 12, 29)).iter_rows(named=True)}
    assert out == {("A", d(2026, 12, 1)): -1.0, ("A", d(2026, 12, 29)): -3.5, ("A", d(2027, 1, 10)): -2.5,
                   ("B", d(2026, 12, 1)): -3.0}
    assert without(None, "A", 2.5, d(2026, 12, 29)).rows() == [("A", d(2026, 12, 29), -2.5)]


def test_anchor_puts_the_odds_on_the_outlook_page():
    # the small simulation has the team at 20%, 5% without him (a quarter): on the Outlook's 18%, he is worth 13.5
    t = pl.DataFrame({"player_id": [1, 2], "team": ["A", "B"], "rtg_lost": [5.0, 1.0], "wins_lost": [8.0, 1.0],
                      "title_lost": [15.0, 0.0], "title_pct": [20.0, 0.0], "playoff_lost": [10.0, 2.0],
                      "playoff_pct": [100.0, 40.0]})
    sim = pl.DataFrame({"team": ["A", "B"], "title_pct": [18.0, 0.1], "playoff_pct": [99.0, 50.0]})
    a, b = anchor(t, sim).to_dicts()
    assert (a["title_with"], a["title_lost"], a["playoff_lost"]) == (18.0, pytest.approx(13.5), pytest.approx(9.9))
    assert (b["title_lost"], b["playoff_lost"], b["wins_lost"]) == (0.0, pytest.approx(2.5), 1.0)


# ---- the contracts page --------------------------------------------------------------------------------------------

def _row(pid: str, name: str, cells: str, attr: bool = True, cls: str = "") -> str:
    tag = f' data-append-csv="{pid}"' if attr else ""
    return f'<tr class="{cls}"><td data-stat="player"{tag}><a href="/players/x/{pid}.html">{name}</a></td>{cells}</tr>'


def _td(stat: str, value: str, cls: str = "") -> str:
    return f'<td data-stat="{stat}" class="{cls}">{value}</td>'


LEAGUE = '<table id="player-contracts"><tbody>' + "".join([
    _row("a01", "Ann A", _td("team_id", "MIL") + _td("y1", "$10") + _td("y2", "$11", "salary-pl")
         + _td("y3", "$12", "salary-tm") + _td("y4", "") + _td("remain_gtd", "$10")),
    _row("b01", "Bob B", _td("team_id", "MIL") + _td("y1", "$35") + _td("remain_gtd", "$35")),
    _row("b01", "Bob B", _td("team_id", "POR") + _td("y1", "$35") + _td("remain_gtd", "$35"))]) + "</tbody></table>"


def _team(cells: str, cls: str = "") -> str:   # team pages carry the player's id only in his link
    return f'<table id="contracts"><tbody>{_row("b01", "Bob B", cells, attr=False, cls=cls)}</tbody></table>'


def test_contracts_keep_every_season_and_option():
    c = bbref.parse_contracts(LEAGUE)
    a = c.filter(pl.col("bbref_id") == "a01").row(0, named=True)
    assert [a[f"y{i}"] for i in range(1, 5)] == [10.0, 11.0, 12.0, None]
    assert [a[f"o{i}"] for i in range(1, 5)] == [None, "player", "team", None]
    assert a["contract_years"] == 3 and not a["two_teams"]


def test_a_player_paid_by_two_teams_is_charged_to_each():
    # listed twice with the two teams' sum ($35): Milwaukee waived him and owes 22, Portland pays 13
    c, codes = bbref.parse_contracts(LEAGUE), bbref.two_team_codes(LEAGUE)
    assert codes == {"b01": ["MIL", "POR"]} and c.filter(pl.col("bbref_id") == "b01")["two_teams"].to_list() == [True]
    pages = {"MIL": bbref.parse_team_contracts(_team(_td("y1", "$22"), "partial_table"), "MIL"),
             "POR": bbref.parse_team_contracts(_team(_td("y1", "$13") + _td("y2", "$14")), "POR")}
    s = bbref.split_two_teams(c, codes, pages)
    assert dict(s.group_by("team_bbref").agg(pl.col("salary").sum()).iter_rows()) == {"MIL": 32.0, "POR": 13.0}
    p = {r["bbref_id"]: r for r in player_contracts(s).iter_rows(named=True)}
    assert (p["b01"]["salary"], p["b01"]["dead_salary"], p["b01"]["contract_years"]) == (13.0, 22.0, 2)
    assert (p["a01"]["salary"], p["a01"]["dead_salary"]) == (10.0, 0.0)
    # one team's page missing: the sum stays, once, and he stays marked
    kept = bbref.split_two_teams(c, codes, {"POR": pages["POR"]}).filter(pl.col("bbref_id") == "b01")
    assert kept["salary"].to_list() == [35.0] and kept["two_teams"].to_list() == [True]


def test_contract_tables_from_before_the_seasons_were_kept():
    old = pl.DataFrame({"bbref_id": ["a"], "name": ["A"], "team_bbref": ["MIL"], "salary": [5.0], "contract_years": [2],
                        "remain_gtd": [9.0]})
    assert player_contracts(old).row(0, named=True) == {"bbref_id": "a", "salary": 5.0, "contract_years": 2,
                                                        "remain_gtd": 9.0, "dead_salary": 0.0}


def test_contracts_table_uses_our_team_codes_and_ids():
    out = contracts_table(bbref.parse_contracts(LEAGUE), pl.DataFrame({"bbref_id": ["a01"], "player_id": [7]}),
                          pl.DataFrame({"team": ["MIL", "PHX"], "bbref": ["MIL", "PHO"]}))
    assert out.filter(pl.col("bbref_id") == "a01").select("player_id", "team", "y2", "o2").row(0) == (7, "MIL", 11.0,
                                                                                                    "player")
