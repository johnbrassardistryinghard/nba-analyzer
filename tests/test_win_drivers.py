"""Win drivers (plans/win_drivers_moneyball.md): hand-computed fixtures for the history parser, the factor
definitions, the league-relative transform, OLS / Shapley R², and the player factor ratings."""

from __future__ import annotations

import numpy as np
import polars as pl
import pytest

from nba.ingest.team_history import parse_league_season, validate_team_seasons
from nba.model import win_drivers as wd

COUNT_COLS = ["g", "mp", "fg", "fga", "fg3", "fg3a", "ft", "fta", "orb", "drb", "ast", "stl", "blk", "tov", "pf",
              "pts"]


def _tr(abbr: str, cells: dict, prefix: str = "") -> str:
    tds = "".join(f'<td data-stat="{prefix}{k}">{v}</td>' for k, v in cells.items())
    return f'<tr><td data-stat="team"><a href="/teams/{abbr}/1997.html">{abbr}</a></td>{tds}</tr>'


def _page() -> str:
    a = dict(g=82, mp=19780, fg=3000, fga=6600, fg3=500, fg3a=1400, ft=1500, fta=2000, orb=1000, drb=2600, ast=1900,
             stl=600, blk=400, tov=1200, pf=1700, pts=8000)
    b = dict(a, fg=2900, pts=7800, orb=900)
    opp_a = {k: v for k, v in b.items() if k != "g"}
    opp_b = {k: v for k, v in a.items() if k != "g"}
    tm = _tr("AAA", a) + _tr("BBB", b)
    op = _tr("AAA", opp_a, "opp_") + _tr("BBB", opp_b, "opp_")
    adv = _tr("AAA", {"wins": 50, "losses": 32}) + _tr("BBB", {"wins": 32, "losses": 50})
    league = '<tr><td data-stat="team">League Average</td><td data-stat="g">82</td></tr>'
    # tables on BBRef sit inside HTML comments; the parser strips them
    return (f'<table id="totals-team"><tbody>{tm}{league}</tbody></table><!--<table id="totals-opponent"><tbody>'
            f'{op}</tbody></table>--><table id="advanced-team"><tbody>{adv}</tbody></table>')


def test_parse_league_season() -> None:
    df = parse_league_season(_page(), 1997)
    assert df["team_bbref"].to_list() == ["AAA", "BBB"]
    a = df.row(0, named=True)
    assert (a["w"], a["l"], a["g"], a["fga"], a["opp_pts"], a["opp_orb"]) == (50, 32, 82, 6600, 7800, 900)
    assert validate_team_seasons(df, min_teams=2) == []
    bad = df.with_columns(pl.when(pl.col("team_bbref") == "AAA").then(51.0).otherwise(pl.col("w")).alias("w"))
    assert any("wins" in p for p in validate_team_seasons(bad, min_teams=2))


def test_team_factors_by_hand() -> None:
    f = wd.team_factors(parse_league_season(_page(), 1997)).row(0, named=True)
    # AAA: possessions 0.5 x ((6600 + 880 - 1000 + 1200) + (6600 + 880 - 900 + 1200)) = 7730
    assert f["poss"] == pytest.approx(7730)
    assert f["efg_pct"] == pytest.approx((3000 + 250) / 6600)
    assert f["tov_pct"] == pytest.approx(1200 / (6600 + 880 + 1200))
    assert f["orb_pct"] == pytest.approx(1000 / (1000 + 2600))
    assert f["drb_pct"] == pytest.approx(2600 / (2600 + 900))
    assert f["ftr"] == pytest.approx(1500 / 6600)
    assert f["opp_efg_pct"] == pytest.approx((2900 + 250) / 6600)
    assert f["net_rtg"] == pytest.approx(100 * 200 / 7730)
    assert f["pace"] == pytest.approx(48 * 7730 / (19780 / 5))
    assert f["wins82"] == pytest.approx(50)


def test_league_relative() -> None:
    df = pl.DataFrame({"season": [1, 1, 2, 2], "efg_pct": [0.50, 0.52, 0.53, 0.55]})
    out = wd.league_relative(df, ["efg_pct"])
    assert out["d_efg_pct"].to_list() == pytest.approx([-0.01, 0.01, -0.01, 0.01])


def test_ols_and_shapley() -> None:
    # y = 1 + 2 x1 - 3 x2 exactly (orthogonal, centered x): R² = 1, Shapley shares = variance shares 4:9
    x1 = np.array([1.0, -1.0, 1.0, -1.0])
    x2 = np.array([1.0, 1.0, -1.0, -1.0])
    y = 1 + 2 * x1 - 3 * x2
    X = np.column_stack([x1, x2])
    beta, _, r2 = wd.ols(X, y)
    assert beta == pytest.approx([1, 2, -3])
    assert r2 == pytest.approx(1)
    sh = wd.shapley_r2(X, y)
    assert sh == pytest.approx([4 / 13, 9 / 13])
    assert wd.vif(X) == pytest.approx([1, 1])


def test_fit_recovers_prices_and_wins_line() -> None:
    rng = np.random.default_rng(0)
    n = 300
    d = {f"d_{f}": rng.normal(0, 0.02, n) for f in wd.FACTORS}
    true = dict(zip(wd.FACTORS, [160, -130, 50, 40, -160, 130, 50, -40], strict=True))
    net = sum(true[f] * d[f"d_{f}"] for f in wd.FACTORS)
    df = pl.DataFrame({"season": np.repeat(np.arange(10), 30), "net_rtg": net, "wins82": 41 + 2.7 * net, **d})
    m = wd.fit(df)
    for f in wd.FACTORS:
        assert m.coef[f] == pytest.approx(true[f], rel=1e-6)
    assert m.wins_per_point == pytest.approx(2.7)
    assert m.wins_intercept == pytest.approx(41)
    back = wd.from_config(wd.to_config(m))
    assert back.predict(df) == pytest.approx(m.predict(df), abs=1e-2)
    cv = wd.cross_validate(df, models=["zero", "ols"], forward_min_train=5)
    assert cv["ols"]["loso_rmse"] < 1e-6 < cv["zero"]["loso_rmse"]


def test_team_counts_from_box() -> None:
    def row(gid, team, win, pts, opp_pts, q):
        return dict(game_id=gid, team=team, win=win, pts=pts, opp_pts=opp_pts, q=q, fgm=40, fga=90, fg3m=10,
                    fg3a=30, ftm=15, fta=20, oreb=10, dreb=35, ast=25, stl=8, blk=5, tov=14, pf=20)
    box = pl.DataFrame([row("1", "AAA", True, 105, 100, [25] * 4), row("1", "BBB", False, 100, 105, [25] * 4),
                        row("2", "AAA", False, 110, 112, [22] * 5), row("2", "BBB", True, 112, 110, [22] * 5)])
    c = wd.team_counts_from_box(box, 2027).row(0, named=True)
    assert (c["team"], c["g"], c["w"], c["l"], c["mp"], c["pts"], c["opp_pts"]) == ("AAA", 2, 1, 1, 505, 215, 212)


def _model(**prices) -> wd.WinDrivers:
    coef = {f: 0.0 for f in wd.FACTORS} | prices
    return wd.WinDrivers(features=wd.FACTORS, intercept=0.0, coef=coef, se=dict.fromkeys(wd.FACTORS, 0.0),
                         sd=dict.fromkeys(wd.FACTORS, 0.01), r2=1.0, wins_per_point=2.5, wins_intercept=41.0,
                         seasons=(1, 2), n=2)


def test_offense_ratings_by_hand() -> None:
    from nba.model.factor_value import league_rates, offense_ratings
    teams = pl.DataFrame({"g": [10.0], "fg": [400.0], "fg3": [100.0], "fga": [900.0], "ft": [150.0], "fta": [200.0],
                          "orb": [100.0], "drb": [350.0], "tov": [140.0], "opp_drb": [300.0]})
    lg = league_rates(teams)
    assert lg["efg"] == pytest.approx(0.5)                      # (400 + 50) / 900
    assert lg["fga_pg"] == pytest.approx(90)
    assert lg["chances_pg"] == pytest.approx(40)                # (100 + 300) / 10
    assert lg["orb"] == pytest.approx(0.25)
    m = _model(efg_pct=150.0, ftr=30.0, tov_pct=-120.0, orb_pct=40.0)
    p = pl.DataFrame({"min": [480.0, 480.0], "fg": [50.0, 60.0], "fg3": [0.0, 10.0], "fga": [100.0, 100.0],
                      "ft": [15.0, 15.0], "fta": [20.0, 20.0], "tov": [10.0, 10.0], "orb": [20.0, 20.0]})
    r = offense_ratings(p, lg, m)
    # player 2: eFG makes 65 vs 0.5 x 100 = 50 expected -> 150 x 15 x 48 / (90 x 480) = 2.5 points per 100
    assert r["r_shooting"].to_list() == pytest.approx([0.0, 2.5])
    # ORB: expected 0.25 x 40 x 480 / 240 = 20 -> zero credit for 20 offensive rebounds
    assert r["r_off_rebounding"].to_list() == pytest.approx([0.0, 0.0])
    # FT: expected L_ftr x FGA = 150 / 900 x 100 = 16.67 -> 30 x (15 - 16.67) x 48 / (90 x 480) = -0.0556
    assert r["r_free_throws"][0] == pytest.approx(30 * (15 - 100 / 6) * 48 / (90 * 480))


def test_replacement_and_fwar() -> None:
    from nba.model.factor_value import replacement_level
    p = pl.DataFrame({"team": ["A"] * 3, "min": [300.0, 200.0, 100.0], "r": [2.0, 0.0, -3.0]})
    assert replacement_level(p, "r", top_n=1) == pytest.approx((0 * 200 - 3 * 100) / 300)


def test_team_contributions_and_skill_wins():
    from nba.model.factor_value import skill_wins_pace, team_contributions
    from nba.model.win_drivers import WinDrivers
    feats = ["efg_pct", "tov_pct", "orb_pct", "ftr", "opp_efg_pct", "opp_tov_pct", "drb_pct", "opp_ftr"]
    coef = dict(zip(feats, [150.0, -140.0, 50.0, 30.0, -145.0, 130.0, 40.0, -30.0], strict=True))
    m = WinDrivers(features=feats, intercept=0.0, coef=coef, se=dict.fromkeys(feats, 0.0), sd=dict.fromkeys(feats, 1.0),
                   r2=1.0, wins_per_point=2.5, wins_intercept=41.0, seasons=(1, 2), n=2, extra={})
    tf = pl.DataFrame({"team": ["A"], "d_efg_pct": [0.02], "d_opp_efg_pct": [0.01], "d_tov_pct": [-0.01],
                       "d_opp_tov_pct": [0.0], "d_orb_pct": [0.0], "d_drb_pct": [0.05], "d_ftr": [0.1],
                       "d_opp_ftr": [0.0]})
    r = team_contributions(tf, m).row(0, named=True)
    # shooting 150*.02 - 145*.01 = 1.55 ; turnovers -140*-.01 = 1.4 ; rebounding 40*.05 = 2 ; FT 30*.1 = 3
    assert r["Shooting"] == pytest.approx(1.55) and r["Turnovers"] == pytest.approx(1.4)
    assert r["Rebounding"] == pytest.approx(2.0) and r["Free throws"] == pytest.approx(3.0)
    assert r["predicted"] == pytest.approx(7.95)
    p = pl.DataFrame({"min": [960.0], "team_games": [20], "r_shooting": [2.0], "r_def": [-1.0]})
    w = skill_wins_pace(p, m, ["shooting", "defense"]).row(0, named=True)
    # 2.5 x 960/48 / 20 = 2.5 wins per point -> shooting 5.0, defense -2.5, sum 2.5
    assert w["w_shooting"] == pytest.approx(5.0) and w["w_defense"] == pytest.approx(-2.5)
    assert w["skills_wins"] == pytest.approx(2.5)
    g = pl.DataFrame({"min": [960.0, 480.0, 960.0], "team_games": [20, 20, 20], "pos_group": ["C", "C", "G"],
                      "r_off_rebounding": [3.0, 0.0, -1.0]})
    w = skill_wins_pace(g, m, ["off_rebounding"], by="pos_group")
    # C mean = (3*960 + 0*480)/1440 = 2 -> +1 and -2 ; G alone -> 0 ; k = 2.5*20/20 = 2.5 and 1.25
    assert w["w_off_rebounding"].to_list() == pytest.approx([2.5, -2.5, 0.0])
