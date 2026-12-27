"""Cloud (no stats.nba.com) snapshots: BBRef per-game/team stats, carry-forward, and the site-columns check."""

import datetime as dt
import json

import polars as pl

from nba.clean.carry import carry_forward, carry_from_full, latest_full
from nba.clean.join import _fill
from nba.ingest.bbref import parse_per_game, parse_team_page
from nba.validate.checks import run_checks


def _row(cells: dict, th: tuple | None = None) -> str:
    out = "<tr>" + (f'<th data-stat="{th[0]}">{th[1]}</th>' if th else "")
    for k, v in cells.items():
        out += f'<td data-stat="{k}">{v}</td>'
    return out + "</tr>"


def _player(pid, name, team, pts, trb, g=10):
    return ('<tr><th data-stat="ranker">1</th>'
            f'<td data-stat="name_display" data-append-csv="{pid}"><a>{name}</a></td>'
            f'<td data-stat="team_name_abbr">{team}</td><td data-stat="pos">SG</td>'
            f'<td data-stat="games">{g}</td><td data-stat="pts_per_g">{pts}</td>'
            f'<td data-stat="trb_per_g">{trb}</td><td data-stat="ast_per_g">3.0</td></tr>')


# Traded player: the 2TM total row comes first, then the per-team rows (last one = current team).
PER_GAME_HTML = ('<html><body><!--<table id="per_game_stats"><tbody>'
                 + _player("smithjo01", "John Smith", "2TM", "20.5", "6.0", 12)
                 + _player("smithjo01", "John Smith", "BOS", "18.0", "5.0", 5)
                 + _player("smithjo01", "John Smith", "MIA", "22.3", "6.7", 7)
                 + '<tr class="thead"><th>Rk</th></tr>'
                 + _player("doeja01", "Jane Doe", "BRK", "", "4.0")
                 + "</tbody></table>--></body></html>")


def test_parse_per_game():
    p = parse_per_game(PER_GAME_HTML)
    assert p["bbref_id"].to_list() == ["smithjo01", "doeja01"]
    assert p["team_bbref"].to_list() == ["MIA", "BRK"]          # last team for the traded player
    assert p["pts_pg"].to_list() == [20.5, None]                # season total row; blank cell -> null
    assert p["reb_pg"].to_list() == [6.0, 4.0] and p["games"].to_list() == [12.0, 10.0]


def _team(abbr, cells):
    return ('<tr><th data-stat="ranker">1</th>'
            f'<td data-stat="team"><a href="/teams/{abbr}/2027.html">Team {abbr}</a></td>'
            + "".join(f'<td data-stat="{k}">{v}</td>' for k, v in cells.items()) + "</tr>")


TEAM_HTML = (
    '<html><body><table id="per_game-team"><tbody>'
    + _team("BRK", {"g": "24", "fga": "88.0", "fta": "25.0", "orb": "10.0", "tov": "14.0", "fg3a": "39.7",
                    "stl": "8.1", "blk": "5.3", "pts": "119.4"})
    + '</tbody><tfoot><tr><td data-stat="team">League Average</td></tr></tfoot></table>'
    '<!--<table id="per_game-opponent"><tbody>'
    + _team("BRK", {"opp_fga": "85.0", "opp_fta": "20.0", "opp_orb": "12.0", "opp_tov": "16.0", "opp_pts": "102.7"})
    + '</tbody></table>--><!--<table id="advanced-team"><tbody>'
    + _team("BRK", {"orb_pct": "27.4", "drb_pct": "75.2", "fta_per_fga_pct": ".284", "opp_efg_pct": ".511",
                    "net_rtg": "+10.9"})
    + "</tbody></table>--></body></html>")


def test_parse_team_page():
    t = parse_team_page(TEAM_HTML).row(0, named=True)
    assert t["team_bbref"] == "BRK" and t["games"] == 24 and t["ppg"] == 119.4 and t["opp_ppg"] == 102.7
    assert t["tov_pct"] == 0.1359        # 14 / (88 + 0.44*25 - 10 + 14) = 14 / 103
    assert t["opp_tov_pct"] == 0.1636    # 16 / (85 + 0.44*20 - 12 + 16) = 16 / 97.8
    assert t["orb_pct"] == 0.274 and t["drb_pct"] == 0.752 and t["ftr"] == 0.284 and t["opp_efg_pct"] == 0.511


def test_fill_only_missing():
    df = pl.DataFrame({"bbref_id": ["a", "b", "c"], "pts_pg": [30.0, None, 5.0]})
    src = pl.DataFrame({"bbref_id": ["a", "b"], "pts_pg": [1.0, 12.0], "reb_pg": [7.0, 3.0]})
    out = _fill(df, src, "bbref_id", ["pts_pg", "reb_pg"])
    assert out["pts_pg"].to_list() == [30.0, 12.0, 5.0]         # stats.nba.com value kept; null filled
    assert out["reb_pg"].to_list() == [7.0, 3.0, None]          # absent column added


def test_carry_forward():
    today = pl.DataFrame({"player_id": [1, 2, 3], "rapm": [None, 0.5, None], "pts_pg": [20.0, 10.0, 3.0]})
    prior = pl.DataFrame({"player_id": [1, 2], "rapm": [2.0, -1.0], "position": ["G", "C"], "pts_pg": [99.0, 99.0]})
    out = carry_forward(today, prior, ["rapm", "position", "missing_col"], "player_id")
    assert out["rapm"].to_list() == [2.0, 0.5, None]            # fresh 0.5 kept; new player stays null
    assert out["position"].to_list() == ["G", "C", None]
    assert out["pts_pg"].to_list() == [20.0, 10.0, 3.0]          # not listed -> untouched


def _snap(root, day, coverage, players):
    d = root / "data" / "snapshots" / day
    d.mkdir(parents=True)
    players.write_parquet(d / "players.parquet")
    pl.DataFrame({"team": ["BOS"], "xefg": [0.55]}).write_parquet(d / "teams.parquet")
    (d / "meta.json").write_text(json.dumps({"coverage": coverage}))


def test_carry_from_newest_full(tmp_path, monkeypatch):
    monkeypatch.setenv("NBA_ROOT", str(tmp_path))
    _snap(tmp_path, "2026-12-08", "full", pl.DataFrame({"player_id": [1], "rapm": [1.0]}))
    _snap(tmp_path, "2026-12-09", "full", pl.DataFrame({"player_id": [1], "rapm": [2.0]}))
    _snap(tmp_path, "2026-12-10", "partial", pl.DataFrame({"player_id": [1], "rapm": [9.0]}))
    assert latest_full(dt.date(2026, 12, 11)) == dt.date(2026, 12, 9)   # partial days are never a source
    p, t, info = carry_from_full(pl.DataFrame({"player_id": [1]}), pl.DataFrame({"team": ["BOS"]}),
                                 dt.date(2026, 12, 11), {"players": ["rapm"], "teams": ["xefg"]})
    assert p["rapm"].to_list() == [2.0] and t["xefg"].to_list() == [0.55]
    assert info == {"from": "2026-12-09", "columns": ["rapm", "team.xefg"]}
    # fresh RAPM (ESPN stints on a cloud run): only nulls are filled and RAPM is not reported as carried
    p, _, info = carry_from_full(pl.DataFrame({"player_id": [1, 2], "rapm": [5.0, None]}),
                                 pl.DataFrame({"team": ["BOS"]}), dt.date(2026, 12, 11),
                                 {"players": ["rapm"], "teams": ["xefg"]})
    assert p["rapm"].to_list() == [5.0, None] and info["columns"] == ["team.xefg"]


def test_cloud_banner_names_only_carried_groups():
    from nba.site.components import cloud_banner
    meta = {"carried_forward": {"from": "2026-12-09", "columns": ["position", "rapm", "clutch_pm", "team.xefg"]}}
    assert cloud_banner(meta) == ("Cloud refresh: box scores are current; position, RAPM, clutch and shot quality "
                                  "as of 2026-12-09.")
    meta["carried_forward"]["columns"] = ["position", "clutch_pm", "xefg"]
    assert "RAPM" not in cloud_banner(meta) and "position, clutch and shot quality" in cloud_banner(meta)


def _site_check(players, teams, meta=None):
    return next(c for c in run_checks(players, teams, meta or {}) if c.name == "site stat columns present")


def test_site_columns_check():
    n = 50
    base = {"player_key": [str(i) for i in range(n)], "qualified": [True] * n, "tier": ["x"] * n,
            **{c: [1.0] * n for c in ("offense_score", "defense_score", "impact_score", "workload_score",
                                     "best_player")}}
    full = {**base, **{c: [1.0] * n for c in ("pts_pg", "reb_pg", "ast_pg", "stl_pg", "blk_pg", "net_rtg")},
            "position": ["G"] * n}
    teams = pl.DataFrame({"team": ["BOS"], "ppg": [110.0], "tov_pct": [0.14], "orb_pct": [0.3]})
    assert _site_check(pl.DataFrame(full), teams).ok
    bad = _site_check(pl.DataFrame(base), teams.drop("ppg"))
    assert not bad.ok and "pts_pg (absent)" in bad.detail and "team.ppg (absent)" in bad.detail
    one_null = pl.DataFrame({**full, "reb_pg": [None] + [1.0] * (n - 1)})   # 1 of 50 = 2%: allowed
    assert _site_check(one_null, teams).ok
    names = [c.name for c in run_checks(pl.DataFrame(base), teams, {"coverage": "backfill"})]
    assert "site stat columns present" not in names                       # backfill days are exempt


def test_bbref_present_check():
    """Dec 27: BBRef served empty tables; the source said ok and every BPM/salary was null."""
    n = 50
    base = {"player_key": [str(i) for i in range(n)], "qualified": [True] * n, "tier": ["x"] * n,
            **{c: [1.0] * n for c in ("offense_score", "defense_score", "impact_score", "workload_score",
                                     "best_player")}}
    teams = pl.DataFrame({"team": ["BOS"]})
    meta = {"coverage": "full", "sources": {"bbref": "ok (4 tables)"}}

    def chk(cols, m=meta):
        return [c for c in run_checks(pl.DataFrame({**base, **cols}), teams, m)
                if c.name == "BBRef advanced + contracts present"]
    good = chk({"bpm": [1.0] * n, "salary": [None] + [1e6] * (n - 1)})
    assert len(good) == 1 and good[0].ok
    bad = chk({"bpm": [None] * n, "salary": [None] * n})
    assert not bad[0].ok and bad[0].severity == "warn" and "no bpm, salary values" in bad[0].detail
    assert chk({}, {"coverage": "backfill", "sources": {"bbref": "ok"}}) == []      # backfills never have BBRef
