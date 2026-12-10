"""Weights Studio: the browser re-ranking (studio_core.js, run in node) must reproduce Python's composites."""

from __future__ import annotations

import json
import shutil
import subprocess

import numpy as np
import polars as pl
import pytest

from nba import paths
from nba.config import Metric
from nba.model.scale import composite

CORE = paths.root() / "src" / "nba" / "site" / "static" / "studio_core.js"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node not installed")


def run_core(S: dict, preset: dict | None = None) -> list[dict]:
    """rankAll(S, presetWeights(S, preset)) in node -> [{k, best, blocks, rank}]. Payload goes via stdin."""
    js = (f"const C=require({json.dumps(str(CORE))});let s='';process.stdin.on('data',d=>s+=d);"
          "process.stdin.on('end',()=>{const {S,P}=JSON.parse(s);"
          "const out=C.rankAll(S,C.presetWeights(S,P)).map(r=>({k:r.p.k,best:r.best,blocks:r.blocks,rank:r.rank??null,"
          "W:C.presetWeights(S,P)}));process.stdout.write(JSON.stringify(out));});")
    res = subprocess.run([NODE, "-e", js], input=json.dumps({"S": S, "P": preset}), capture_output=True,
                         text=True, encoding="utf-8", check=True)
    return json.loads(res.stdout)


def test_composite_parts_are_the_scaled_inputs():
    # a: percentiles of [1,2,3] = [16.67, 50, 83.33]; b (direction -1) ranks [-3,-1,-2] -> [16.67, 83.33, 50]
    df = pl.DataFrame({"a": [1.0, 2.0, 3.0], "b": [3.0, 1.0, 2.0]})
    ms = [Metric(metric="a", weight=0.5, direction=1), Metric(metric="b", weight=0.5, direction=-1)]
    parts: dict[str, np.ndarray] = {}
    out = composite(df, ms, np.ones(3, bool), parts=parts)
    assert parts["a"] == pytest.approx([100 / 6, 50.0, 500 / 6])
    assert parts["b"] == pytest.approx([100 / 6, 500 / 6, 50.0])
    assert out == pytest.approx([100 / 6, 200 / 3, 200 / 3])


# Two blocks: A = 0.6*a1 + 0.4*a2 (block weight 0.7), B = 0.5*b1 + 0.5*b2 (0.3). Coverage floors 0.4 / 0.5.
S_TINY = {
    "best_min_cov": 0.5,
    "blocks": [
        {"key": "A", "label": "A", "weight": 0.7, "min_cov": 0.4,
         "metrics": [{"m": "a1", "label": "a1", "w": 0.6}, {"m": "a2", "label": "a2", "w": 0.4}]},
        {"key": "B", "label": "B", "weight": 0.3, "min_cov": 0.4,
         "metrics": [{"m": "b1", "label": "b1", "w": 0.5}, {"m": "b2", "label": "b2", "w": 0.5}]},
    ],
    "presets": [],
    "players": [
        {"k": "P1", "q": True, "x": [[80, 60], [40, None]]},    # A 72, B 40 (half covered), best 62.4
        {"k": "P2", "q": True, "x": [[50, 50], [90, 70]]},      # A 50, B 80, best 59
        {"k": "P3", "q": False, "x": [[None, 100], [None, None]]},  # A 100 (cov 0.4), B null, best 100, unranked
        {"k": "P4", "q": True, "x": [[None, None], [20, 20]]},  # A null, B 20, best cov 0.3 < 0.5 -> null
    ],
}


@needs_node
def test_core_blend_hand_computed():
    out = {r["k"]: r for r in run_core(S_TINY)}
    assert out["P1"]["blocks"] == pytest.approx([72.0, 40.0]) and out["P1"]["best"] == pytest.approx(62.4)
    assert out["P2"]["blocks"] == pytest.approx([50.0, 80.0]) and out["P2"]["best"] == pytest.approx(59.0)
    assert out["P3"]["blocks"][0] == pytest.approx(100.0) and out["P3"]["blocks"][1] is None
    assert out["P3"]["best"] == pytest.approx(100.0)
    assert out["P4"]["blocks"][0] is None and out["P4"]["best"] is None
    # ranks only qualified players with a score: P3 (unqualified) and P4 (no score) get none
    assert [out[k]["rank"] for k in ("P1", "P2", "P3", "P4")] == [1, 2, None, None]


@needs_node
def test_preset_weights_fall_back_to_defaults():
    W = run_core(S_TINY, {"blocks": {"A": 1.0}, "metrics": {"B": {"b1": 1.0}}})[0]["W"]
    assert W["blocks"] == {"A": 1.0, "B": 0.3}            # B keeps its default block weight
    assert W["metrics"] == {"A": [0.6, 0.4], "B": [1.0, 0]}  # A defaults; B's unlisted metric -> 0


def test_front_office_report_rows_and_verdict():
    from nba.model.studio import front_office_report
    entry = {"cv": {"r_front_office": 0.785, "r_default": 0.780, "pairs": 2, "fit_on": "2026-12-09"}}
    md = front_office_report(entry, np.array([0.35, 0.2, 0.35, 0.1]), np.array([0.6, 0.3, 0.05, 0.05]),
                             [(2023, 2024), (2024, 2025)], {2023: 0.80, 2024: 0.77}, [0.79, 0.77])
    assert "| 2023-24 -> 2024-25 | 0.790 | 0.800 | +0.010 |" in md
    assert "| 2024-25 -> 2025-26 | 0.770 | 0.770 | +0.000 |" in md
    assert "| Offense | 0.350 | 0.600 |" in md
    assert "**+0.005**" in md and "stays as it is" in md   # gap < 0.01 -> default kept


@needs_node
def test_core_matches_python_on_latest_snapshot():
    """Backlog S4 'done when': at default weights the JS Best Player is within 0.05 of Python's."""
    from nba.clean.snapshot import read_joined, snapshot_dates
    from nba.config import load_season, load_weights
    from nba.model.studio import studio_data
    from nba.pipeline import model

    dates = snapshot_dates()
    if not dates or not (paths.warehouse_dir() / dates[-1].isoformat()).exists():
        pytest.skip("no local warehouse for the latest snapshot")
    pj, tj = read_joined(dates[-1])
    players, _ = model(pj, tj)
    S = studio_data(pj, tj, players, load_weights(), load_season())
    js = {r["k"]: r for r in run_core(S)}
    checked = 0
    for p in S["players"]:
        got, want = js[p["k"]]["best"], p["bp"]
        assert (got is None) == (want is None), p["n"]
        if want is not None:
            assert abs(got - want) <= 0.05, (p["n"], got, want)
            checked += 1
    assert checked > 200
