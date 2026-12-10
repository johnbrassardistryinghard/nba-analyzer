import polars as pl

from nba.site.team_pages import focus_quadrant, identity_chart, league_rank, ordinal


def test_ordinal():
    assert [ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 30)] == \
        ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "30th"]


def _teams():
    return pl.DataFrame({"team": ["A", "B", "C", "D"], "ortg": [118.0, 110.0, 114.0, 108.0],
                         "drtg": [112.0, 105.0, 109.0, 115.0], "pace": [98.0, 101.0, 99.0, 100.0]})


def test_league_rank_respects_direction():
    t = _teams()
    assert league_rank(t, "ortg", 1) == {"A": 1, "C": 2, "B": 3, "D": 4}
    assert league_rank(t, "drtg", -1)["B"] == 1          # lowest DRtg is best
    assert league_rank(t, "pace", 0)["B"] == 1           # style rows rank from the highest


def test_identity_chart_percentiles():
    fig = identity_chart(_teams(), "A")
    bar = fig.data[0]
    got = dict(zip(bar.y, bar.x, strict=True))
    assert got["Offensive rating"] == 100 and got["Defensive rating"] == 100 * 1 / 3
    assert any("1st" in s for s in bar.text)


def test_focus_quadrant_lights_up_team():
    n = 20
    q = pl.DataFrame({"name": [f"P{i} Last{i}" for i in range(n)], "team": ["BOS"] * 3 + ["NYK"] * (n - 3),
                      "x": [float(i) for i in range(n)], "y": [float(n - i) for i in range(n)],
                      "tier": ["x"] * n, "mpg": [30.0] * n})
    fig = focus_quadrant(q, "BOS", "x", "y", hover_cols=["team"], x_title="X", y_title="Y")
    team_trace = fig.data[-1]
    assert team_trace.name == "BOS" and list(team_trace.text) == ["Last0", "Last1", "Last2"]
    assert len(fig.data[0].x) == n                       # league trace keeps everyone (greyed)
    assert focus_quadrant(q, "LAL", "x", "y") is None   # no players → no chart
