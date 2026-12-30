"""Shot charts: the per-shot store parse, hex binning and the player hexes vs league (model/shot_chart.py), and the
browser renderer's pure helpers (static/shotchart.js, run in node). Expected numbers are hand-computed."""

import datetime as dt
import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from nba.config import ShotChart
from nba.ingest.shots_espn import _clock_s, parse_shot_xy, parse_shots, xy_zone_counts
from nba.model.shot_chart import hex_bins, hex_center, payload, player_hexes
from test_shots_espn import GEO, _summary

D = dt.date(2026, 12, 1)
NODE = shutil.which("node")
JS = Path(__file__).resolve().parents[1] / "src" / "nba" / "site" / "static" / "shotchart.js"


def test_clock_seconds():
    assert [_clock_s(v) for v in ("11:32", "0:07", "45.3", None, "", "x")] == [692, 7, 45, None, None, None]


def test_parse_shot_xy_hand_computed():
    xy = parse_shot_xy(_summary(), "g1", D, {"11": 101, "12": -12, "21": 201})
    assert xy.height == 6                                        # 6 located field-goal attempts; the free throw is not
    assert xy["espn_id"].to_list() == ["11", "11", "11", "12", "21", "21"]
    assert xy["team"].to_list() == ["ATL"] * 4 + ["BOS"] * 2 and xy["opp"].to_list()[-1] == "ATL"
    assert xy["player_id"].to_list() == [101, 101, 101, None, 201, 201]   # 12 unmatched (negative id)
    assert xy["made"].to_list() == [True, False, False, True, True, False]
    assert (xy["x"].to_list()[1], xy["y"].to_list()[1], xy["pa"].to_list()[1]) == (1, 2, 3)
    assert xy["period"].to_list() == [1] * 6 and xy["clock_s"].to_list() == [300] * 6     # "5:00"


def test_xy_rebuilds_the_zone_counts():
    """The per-shot store and the zone store agree: zones rebuilt from xy = parse_shots (heave left out of both)."""
    ids = {"11": 101, "12": -12, "21": 201}
    zones = parse_shots(_summary(), "g1", D, ids, GEO)
    rebuilt = xy_zone_counts(parse_shot_xy(_summary(), "g1", D, ids), GEO)
    cols = [c for c in rebuilt.columns if c.endswith("_fga") or c.endswith("_fgm")]
    assert zones.select("espn_id", *cols).sort("espn_id").equals(rebuilt.select("espn_id", *cols).sort("espn_id"))


def test_hex_bins_hand_computed():
    # size 1.5: hex (1, 0) is centred 1.5 * sqrt(3) = 2.598 ft right of the hoop; (0, 1) at (+1.299, 2.25)
    q, r = hex_bins(np.array([25, 26, 27, 26, 24]), np.array([0, 0, 0, 2, 2]), 1.5)
    assert q.tolist() == [0, 0, 1, 0, -1] and r.tolist() == [0, 0, 0, 1, 1]
    cx, cy = hex_center(np.array([1, 0, -1]), np.array([0, 1, 1]), 1.5)
    assert cx.tolist() == pytest.approx([25 + 1.5 * math.sqrt(3), 25 + 0.75 * math.sqrt(3), 25 - 0.75 * math.sqrt(3)])
    assert cy.tolist() == pytest.approx([0.0, 2.25, 2.25])


def _xy(rows):
    return pl.DataFrame([{"game_id": "g", "player_id": p, "x": x, "y": y, "made": m} for p, x, y, m in rows],
                        schema={"game_id": pl.Utf8, "player_id": pl.Int64, "x": pl.Int8, "y": pl.Int8,
                                "made": pl.Boolean})


def test_player_hexes_vs_league_hand_computed():
    cfg = ShotChart(hex_size=1.5, min_fga=2, shrink_fga=2, show_y_max=32)
    xy = _xy([(1, 25, 0, True), (1, 25, 0, False), (1, 27, 0, True), (1, 25, 40, True),   # heave: not drawn
              (2, 25, 0, True), (2, 25, 0, True),
              (3, 26, 2, False)])                                                         # 1 attempt: no chart
    h = player_hexes(xy, cfg)
    assert sorted(set(h["player_id"].to_list())) == [1, 2]
    rows = {(p, q, r): x for p, q, r, x in zip(h["player_id"], h["q"], h["r"], h.iter_rows(named=True), strict=True)}
    # league: hex (0, 0) 3 of 4 = 0.75, hex (1, 0) 1 of 1
    a = rows[(1, 0, 0)]
    assert (a["att"], a["made"], a["pct"], a["lg_pct"]) == (2, 1, 0.5, 0.75)
    assert a["diff"] == pytest.approx((1 - 2 * 0.75) / (2 + 2))                     # -0.125
    b = rows[(1, 1, 0)]
    assert (b["att"], b["pct"], b["lg_pct"]) == (1, 1.0, 1.0) and b["diff"] == pytest.approx(0.0)
    c = rows[(2, 0, 0)]
    assert c["diff"] == pytest.approx((2 - 2 * 0.75) / 4)                            # +0.125
    pl1 = payload(h.filter(pl.col("player_id") == 1), cfg)
    assert (pl1["att"], pl1["made"], pl1["size"], pl1["clip"]) == (3, 2, 1.5, cfg.diff_clip)
    assert pl1["rows"][0] == [25.0, 0.0, 2, 1, 0.75, -0.125]


def run_js(expr: str):
    res = subprocess.run([NODE, "-e", f"const S=require({json.dumps(str(JS))});"
                          f"process.stdout.write(JSON.stringify({expr}));"],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_js_hex_color_size_and_shapes():
    assert run_js("[S.hexColor(0.15, 0.15), S.hexColor(-1, 0.15), S.hexColor(0, 0.15), S.hexColor(0.075, 0.15)]") == \
        ["rgb(57,135,229)", "rgb(208,59,59)", "rgb(74,86,112)", "rgb(66,111,171)"]   # halfway: 65.5, 110.5, 170.5
    assert run_js("[S.hexScale(9, 9), S.hexScale(1, 9), S.hexScale(4, 9)]") == pytest.approx([1.0, 0.35, 2 / 3])
    assert run_js("S.hexRef([1,2,3,4,5,6,7,8,9,10].map(a => [0, 0, a]))") == 10    # 90th percentile, at least 3
    h = run_js("S.hexShapes({size: 1.5, clip: 0.15, rows: [[25, 0, 9, 6, 0.6, 0.05], [27.6, 0, 1, 0, 0.5, -0.15]]})")
    assert len(h["shapes"]) == 2 and h["shapes"][1]["fillcolor"] == "rgb(208,59,59)"
    assert h["hx"] == [25, 27.6] and h["text"][0] == "6/9 (67%)<br>League here 60%"
    assert len(run_js("S.court(32)")) == 9


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_js_box_dots_made_missed_and_highlight():
    shots = "[[0,25,0,1,2,1,700],[1,25,0,0,2,2,30],[0,3,2,1,3,5,5]]"
    t = run_js(f"S.dotTraces({shots}, ['A', 'B'], '#f00', 0)")
    made, missed = t
    assert made["name"] == "Made" and made["x"] == [25, 3] and made["selectedpoints"] == [0, 1]   # both A's
    assert missed["selectedpoints"] == []                       # B is not highlighted
    # the second shot on (25, 0) moves 0.32 ft along the golden angle (2 x 2.399963 rad)
    assert missed["x"][0] == pytest.approx(25 + 0.32 * math.cos(2 * 2.399963))
    assert missed["y"][0] == pytest.approx(0.32 * math.sin(2 * 2.399963))
    assert made["text"][1] == "A<br>OT1 0:05 · 3PT made" and missed["text"][0] == "B<br>Q2 0:30 · 2PT missed"
    assert run_js(f"S.dotTraces({shots}, ['A', 'B'], '#f00', -1)[0].selectedpoints") is None
