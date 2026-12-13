"""This Week on a hand-computed two-snapshot fixture."""

import datetime as dt

import polars as pl
import pytest

from nba.model.weekly import (
    award_movers,
    base_date,
    headlines,
    player_movers,
    team_movers,
    to_markdown,
    week_span,
    weekly_report,
)

D0, D1 = dt.date(2026, 12, 1), dt.date(2026, 12, 8)


def players() -> pl.DataFrame:
    # A: 10 GP x 20.0 PPG -> 13 GP x 22.0 PPG: week = (286 - 200) / 3 = 28.667 PPG; score 60 -> 70, rank 20 -> 12
    # B: score 80 -> 71, rank 5 -> 11, no games this week
    # C: ranked 200 -> 190, outside the top-150 pool at both dates -> excluded
    # D: not qualified now -> excluded
    rows = [
        ("A", D0, 60.0, 20, True, 10, 20.0, 5.0, 3.0), ("A", D1, 70.0, 12, True, 13, 22.0, 5.0, 3.0),
        ("B", D0, 80.0, 5, True, 12, 25.0, 4.0, 6.0), ("B", D1, 71.0, 11, True, 12, 25.0, 4.0, 6.0),
        ("C", D0, 20.0, 200, True, 10, 5.0, 1.0, 1.0), ("C", D1, 30.0, 190, True, 12, 6.0, 1.0, 1.0),
        ("D", D0, 50.0, 100, True, 10, 9.0, 1.0, 1.0), ("D", D1, 40.0, None, False, 10, 9.0, 1.0, 1.0),
    ]
    cols = ["player_key", "snapshot_date", "best_player", "rank", "qualified", "gp", "pts_pg", "reb_pg", "ast_pg"]
    df = pl.DataFrame(rows, schema=cols, orient="row")
    return df.with_columns(pl.col("player_key").alias("name"), pl.lit("BOS").alias("team"))


def teams() -> pl.DataFrame:
    # X: 10 games, 6-4, mov +2.0 -> 13 games, 8-5, mov +3.0: week 2-1, margin (39 - 20) / 3 = +6.333
    # Y: power 40 -> 45 with rank 2 -> 1 ... X power 50 -> 48, rank 1 -> 2
    rows = [("X", D0, 10, 6, 4, 2.0, 50.0, 1), ("X", D1, 13, 8, 5, 3.0, 48.0, 2),
            ("Y", D0, 10, 4, 6, -2.0, 40.0, 2), ("Y", D1, 12, 6, 6, 0.0, 45.0, 1)]
    return pl.DataFrame(rows, schema=["team", "snapshot_date", "games", "w", "l", "mov", "power_score", "power_rank"],
                        orient="row")


def sims() -> pl.DataFrame:
    rows = [("X", D0, 80.0, 10.0, 50.0), ("X", D1, 75.0, 7.0, 49.0),
            ("Y", D0, 40.0, 2.0, 38.0), ("Y", D1, 55.0, 4.0, 42.0)]
    return pl.DataFrame(rows, schema=["team", "snapshot_date", "playoff_pct", "title_pct", "proj_w"], orient="row")


def test_base_date_and_span():
    dates = [dt.date(2026, 11, 30), D0, dt.date(2026, 12, 2), D1]
    assert base_date(dates, D1, 7) == D0
    assert base_date(dates, dt.date(2026, 12, 2), 7) is None
    assert week_span(D0, D1) == "Dec 1 – Dec 7"


def test_player_movers():
    m = player_movers(players(), D0, D1, pool_rank=150)
    assert m["player_key"].to_list() == ["A", "B"]          # C outside pool, D not qualified now
    a, b = m.row(0, named=True), m.row(1, named=True)
    assert a["delta"] == pytest.approx(10.0) and a["rank_change"] == 8 and a["week_gp"] == 3
    assert a["week_pts_pg"] == pytest.approx(86 / 3)
    assert b["delta"] == pytest.approx(-9.0) and b["rank_change"] == -6
    assert b["week_gp"] == 0 and b["week_pts_pg"] is None


def test_player_movers_exact_from_game_log():
    # A (id 1) plays Dec 1 (30/4/2) and Dec 7 (20/6/4); the Dec 8 game is outside the window (snapshot D1 = stats
    # through Dec 7). B (id 2) has only a Nov 30 game -> 0 games this week.
    p = players().with_columns(pl.col("player_key").replace_strict({"A": 1, "B": 2, "C": 3, "D": 4}).alias("player_id"))
    logs = pl.DataFrame({"player_id": [1, 1, 1, 2],
                         "game_date": [D0, dt.date(2026, 12, 7), D1, dt.date(2026, 11, 30)],
                         "pts": [30, 20, 50, 10], "reb": [4, 6, 9, 1], "ast": [2, 4, 9, 1]})
    m = player_movers(p, D0, D1, pool_rank=150, logs=logs)
    a, b = m.row(0, named=True), m.row(1, named=True)
    assert a["week_gp"] == 2 and a["week_exact"]
    assert (a["week_pts_pg"], a["week_reb_pg"], a["week_ast_pg"]) == (25.0, 5.0, 3.0)
    assert b["week_gp"] == 0 and b["week_pts_pg"] is None


def test_team_movers():
    t = team_movers(teams(), sims(), D0, D1)
    assert t["team"].to_list() == ["Y", "X"]
    x = t.filter(pl.col("team") == "X").row(0, named=True)
    assert (x["week_w"], x["week_l"], x["week_games"]) == (2, 1, 3)
    assert x["week_mov"] == pytest.approx(19 / 3)
    assert x["delta"] == pytest.approx(-2.0) and x["rank_change"] == -1
    assert x["d_title_pct"] == pytest.approx(-3.0) and x["d_playoff_pct"] == pytest.approx(-5.0)


def test_award_movers_and_report():
    aw = pl.DataFrame({"award": ["MVP", "MVP", "DPOY", "MVP"], "rank": [1, 2, 1, 1], "name": ["A", "B", "C", "B"],
                       "team": ["BOS"] * 4, "score": [40.0, 30.0, 90.0, 45.0],
                       "snapshot_date": [D1, D1, D1, D0]})
    m = award_movers(aw, D0, D1)
    assert m["award"].to_list() == ["MVP", "MVP", "DPOY"]
    assert m["rank_0"].to_list() == [None, 1, None]
    assert m["depth_0"].to_list() == [1, 1, None]   # MVP kept 1 deep on D0; DPOY not tracked on D0
    from nba.model.weekly import ago_label
    assert [ago_label(r) for r in m.iter_rows(named=True)] == [">#1", "#1", "—"]
    rep = weekly_report(players(), teams(), sims(), aw, D1, 7, 150)
    assert rep["d0"] == D0
    h = headlines(rep)
    assert h[0].startswith("**A** (BOS) made the biggest jump: +10.0")
    assert any("**Y** gained the most power" in s for s in h)
    assert any("MVP favorite: **A** at 40%" in s for s in h)
    md = to_markdown(rep)
    assert md.startswith("# Week in review: Dec 1 – Dec 7")
    assert "| A | BOS | 70.0 | +10.0 | #12 (↑8) | 3 G · ≈ 28.7 / 5.0 / 3.0 |" in md
    assert "| B | BOS | 71.0 | -9.0 | #11 (↓6) | no games |" in md


def test_md_to_html_subset_and_escaping():
    from nba.site.posts import md_to_html
    md = ("# Week in review: Dec 1 – Dec 7\n\nIntro <script>x</script> line\ncontinues.\n\n"
          "- **A** jumped\n- O'Neal & co\n\n## Risers\n\n| Player | Change |\n|---|---|\n| A | +10.0 |\n\n"
          "*Footnote: 2 * 3 stays.*\n")
    h = md_to_html(md)
    assert "<h1>Week in review: Dec 1 – Dec 7</h1>" in h
    assert "<p>Intro &lt;script&gt;x&lt;/script&gt; line continues.</p>" in h
    assert "<ul><li><b>A</b> jumped</li><li>O'Neal &amp; co</li></ul>" in h
    assert "<h2>Risers</h2>" in h
    assert "<thead><tr><th>Player</th><th>Change</th></tr></thead><tbody><tr><td>A</td><td>+10.0</td></tr>" in h
    assert "<p><i>Footnote: 2 * 3 stays.</i></p>" in h
    assert "<script>" not in h


# ---------------------------------------------------------------- week lines from the ESPN box store (S11)

def _box_rows():
    from nba.ingest.boxscores import PLAYER_SCHEMA
    base = {"game_id": "g", "team": "ATL", "opp": "BOS", "home": True, "espn_id": "x", "name": "n",
            "starter": True, "reason": None, "pm": 0}
    rows = [  # player 1: two games in the week (20/4/2 and 30/6/4) + one the week before; 2: DNP; 3: blank minutes
        {"player_id": 1, "game_date": D0, "dnp": False, "min": 30.0, "pts": 20, "reb": 4, "ast": 2},
        {"player_id": 1, "game_date": D0 + dt.timedelta(days=2), "dnp": False, "min": 34.0, "pts": 30, "reb": 6,
         "ast": 4},
        {"player_id": 1, "game_date": D0 - dt.timedelta(days=1), "dnp": False, "min": 30.0, "pts": 99, "reb": 9,
         "ast": 9},
        {"player_id": 2, "game_date": D0, "dnp": True, "min": None, "pts": None, "reb": None, "ast": None},
        {"player_id": 3, "game_date": D0, "dnp": False, "min": None, "pts": 0, "reb": 0, "ast": 0},
        {"player_id": None, "game_date": D0, "dnp": False, "min": 10.0, "pts": 5, "reb": 1, "ast": 0},  # unmatched
    ]
    return pl.DataFrame([base | r for r in rows], schema=PLAYER_SCHEMA)


def test_player_logs_and_week_box_from_box_store():
    from nba.ingest.boxscores import player_logs
    from nba.model.weekly import week_box
    logs = player_logs(_box_rows())
    assert logs["player_id"].to_list() == [1, 1, 1]          # DNP, blank minutes and unmatched rows dropped
    w = week_box(logs, D0, D1).row(0, named=True)            # games D0 .. D1 - 1 only
    # (20 + 30) / 2 = 25.0 PTS, (4 + 6) / 2 = 5.0 REB, (2 + 4) / 2 = 3.0 AST over 2 games
    assert (w["player_id"], w["week_gp"], w["week_pts_pg"], w["week_reb_pg"], w["week_ast_pg"]) == (1, 2, 25.0, 5.0,
                                                                                                    3.0)


def test_season_logs_uses_box_store_on_github(tmp_path, monkeypatch):
    from nba.ingest.boxscores import add_to_box_store
    from nba.site import posts
    monkeypatch.setenv("NBA_ROOT", str(tmp_path))
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert posts.season_logs() is None                       # empty store on GitHub: no stats.nba.com fallback
    add_to_box_store(_box_rows(), pl.DataFrame())
    logs = posts.season_logs()
    assert logs is not None and logs.height == 3


def test_compare_week_lines_counts_differences():
    from nba.model.weekly import compare_week_lines
    a = pl.DataFrame({"player_id": [1, 1, 2], "game_date": [D0, D0 + dt.timedelta(days=1), D0],
                      "pts": [10, 20, 8], "reb": [5, 5, 2], "ast": [1, 1, 0]})
    b = a.with_columns(pl.when(pl.col("player_id") == 2).then(3).otherwise(pl.col("reb")).alias("reb"))
    r = compare_week_lines(a, b, [(D0, D1)])
    # 2 player-weeks; games identical for both; player 2 has REB 2.0 vs 3.0
    assert (r["player_weeks"], r["gp_same"], r["pts_same"], r["reb_same"], r["reb_max"]) == (2, 1.0, 1.0, 0.5, 1.0)
