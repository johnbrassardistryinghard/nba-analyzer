"""Moneyball: hand-computed fixture (min salary 1, WAR = 2 x VORP)."""

from __future__ import annotations

import polars as pl
import pytest

from nba.config import Moneyball
from nba.ingest.bbref import parse_contracts
from nba.model.money import add_money

CFG = Moneyball(min_salary=1.0, war_per_vorp=2.0)


def _players() -> pl.DataFrame:
    # A: VORP 2 in 41 games -> WAR 4, pace 8.  B: no ensemble, BBRef VORP 0.5 -> WAR 1, pace 2.
    # C: VORP -1 in 82 -> pace -2 (counts as 0 wins).  D: two-way, no contract.
    return pl.DataFrame({
        "player_key": list("ABCD"), "team": ["T1", "T1", "T2", "T2"],
        "ensemble_vorp": [2.0, None, -1.0, 1.0], "vorp": [9.9, 0.5, 9.9, 9.9],
        "team_games": [41, 41, 82, 82], "salary": [9.0, 3.0, 2.0, None],
    })


def _teams() -> pl.DataFrame:
    # T1 payroll 15 includes 3 for an injured player who has not played
    return pl.DataFrame({"team": ["T1", "T2"], "games": [41, 82], "w": [30, 0], "payroll": [15.0, 2.0]})


def test_market_rate_value_and_surplus():
    p, _, rate = add_money(_players(), _teams(), CFG)
    # (9 + 3 + 2 - 3 x 1) / (8 + 2 + 0) = 11 / 10
    assert rate == pytest.approx(1.1)
    assert p["war"].to_list() == pytest.approx([4.0, 1.0, -2.0, 2.0])
    assert p["war_pace"].to_list() == pytest.approx([8.0, 2.0, -2.0, 2.0])
    assert p["value_usd"].to_list() == pytest.approx([9.8, 3.2, 1.0, 3.2])  # negative WAR -> minimum
    assert p["surplus"].to_list()[:3] == pytest.approx([0.8, 0.2, -1.0]) and p["surplus"][3] is None
    assert p.filter(pl.col("salary").is_not_null())["value_usd"].sum() == pytest.approx(14.0)  # = total salary


def test_dead_money_counts_in_the_price_of_a_win_only():
    # A is also paid 2.2 by a team that waived him: the league paid 13.2 above the minimum for 10 wins, not 11
    p, _, rate = add_money(_players().with_columns(dead_salary=pl.Series([2.2, 0.0, 0.0, 0.0])), _teams(), CFG)
    assert rate == pytest.approx(1.32)
    assert p["surplus"][0] == pytest.approx(1 + 8 * 1.32 - 9.0)   # against what his own team pays


def test_team_payroll_efficiency():
    _, t, _ = add_money(_players(), _teams(), CFG)
    t = {r["team"]: r for r in t.iter_rows(named=True)}
    assert t["T1"]["team_value"] == pytest.approx(13.0) and t["T1"]["team_surplus"] == pytest.approx(-2.0)
    assert t["T2"]["team_value"] == pytest.approx(1.0) and t["T2"]["team_surplus"] == pytest.approx(-1.0)
    assert t["T1"]["payroll_per_win"] == pytest.approx(15 * 41 / 82 / 30) and t["T2"]["payroll_per_win"] is None
    assert (t["T1"]["payroll_rank"], t["T2"]["payroll_rank"]) == (1, 2)
    assert (t["T1"]["surplus_rank"], t["T2"]["surplus_rank"]) == (2, 1)


def test_money_report_lines():
    from nba.model.money import money_report
    p, t, rate = add_money(_players().with_columns(pl.lit(True).alias("qualified"),
                                                    pl.Series("name", list("ABCD"))), _teams(), CFG)
    t = t.with_columns(pl.Series("win_pct", [0.7, 0.0]))
    md = money_report(p, t, rate * 1e6, "2026-12-09", n=2)       # rate 1.1 -> "$1.1M" when scaled to dollars
    assert "**$1.1M per WAR**" in md
    assert "3 of 4 qualified players" in md                    # D has no contract
    assert "| A | T1 | $0.0M | $0.0M | $0.0M | 8.0 |" in md     # tiny fixture dollars round to $0.0M
    assert md.index("Top 2 bargains") < md.index("| A |") < md.index("Top 2 overpays")


PAGE = """<table id="player-contracts"><tbody>
<tr><th data-stat="ranker">1</th><td data-append-csv="curryst01" data-stat="player"><a>Stephen Curry</a></td>
<td data-stat="team_id"><a>GSW</a></td><td data-stat="y1" csk="62587158">$62,587,158</td>
<td data-stat="y2" csk="55700000">$55,700,000</td><td data-stat="y3"></td><td data-stat="y4"></td>
<td data-stat="y5"></td><td data-stat="y6"></td><td data-stat="remain_gtd" csk="118287158">$118,287,158</td></tr>
<tr class="thead"><th data-stat="ranker">Rk</th></tr>
<tr><th data-stat="ranker">2</th><td data-append-csv="minnow01" data-stat="player"><a>Min Guy</a></td>
<td data-stat="team_id"><a>BOS</a></td><td data-stat="y1">$1,357,763</td><td data-stat="y2"></td>
<td data-stat="y3"></td><td data-stat="y4"></td><td data-stat="y5"></td><td data-stat="y6"></td>
<td data-stat="remain_gtd"></td></tr>
</tbody></table>"""


def test_parse_contracts():
    c = parse_contracts(PAGE).sort("bbref_id")
    assert c["bbref_id"].to_list() == ["curryst01", "minnow01"]
    assert c["salary"].to_list() == [62587158.0, 1357763.0]      # csk, else the $ text
    assert c["contract_years"].to_list() == [2, 1]
    assert c["remain_gtd"].to_list() == [118287158.0, None]
    assert c["team_bbref"].to_list() == ["GSW", "BOS"]
