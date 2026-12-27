"""Trade machine: hand-computed 3-team trade, salary check, calibration helpers, and the JS sim port (node)."""

import json
import shutil
import subprocess
from pathlib import Path

import polars as pl
import pytest

from nba.config import Trade
from nba.model.trade import replacement_level, salary_check, strength, trade_delta

CFG = Trade(impact_col="impact_ensemble", replacement_impact=-1.0, net_per_impact=2.0, salary_match_pct=1.25,
            salary_match_cushion=0.25, browser_sims=1000)

# A (X): impact 3, 24 mpg, $10   -> value 2 * (3 + 1) * 24/48 = 4.0
# B (Y): impact 0, 36 mpg, $20   -> value 2 * (0 + 1) * 36/48 = 1.5
# C (Z): impact -1, 12 mpg, $2   -> value 2 * (-1 + 1) * 12/48 = 0.0
PLAYERS = pl.DataFrame({"player_key": ["A", "B", "C"], "team": ["X", "Y", "Z"], "impact_ensemble": [3.0, 0.0, -1.0],
                        "mpg": [24.0, 36.0, 12.0], "salary": [10.0, 20.0, 2.0]})
MOVES = [("A", "Y"), ("B", "Z"), ("C", "X")]


def test_three_team_delta():
    d = trade_delta(PLAYERS, MOVES, CFG)
    assert d["X"] == pytest.approx(-4.0)      # loses A (4.0), gains C (0.0)
    assert d["Y"] == pytest.approx(2.5)       # gains A (4.0), loses B (1.5)
    assert d["Z"] == pytest.approx(1.5)       # gains B (1.5), loses C (0.0)
    assert sum(d.values()) == pytest.approx(0.0)


def test_salary_check():
    s = salary_check(PLAYERS, MOVES, CFG)
    assert (s["X"]["out"], s["X"]["in"], s["X"]["ok"]) == (10.0, 2.0, True)
    assert (s["Y"]["out"], s["Y"]["in"], s["Y"]["ok"]) == (20.0, 10.0, True)
    assert (s["Z"]["out"], s["Z"]["in"]) == (2.0, 20.0)
    assert not s["Z"]["ok"]                   # 20 > 1.25 * 2 + 0.25


def test_replacement_and_strength():
    # team T by minutes: p1 100 min (x 2), p2 50 (x -1), p3 50 (x -3). Outside the top 1: (-50 - 150) / 100 = -2
    p = pl.DataFrame({"team": ["T"] * 3, "total_min": [100.0, 50.0, 50.0], "impact_ensemble": [2.0, -1.0, -3.0]})
    assert replacement_level(p, "impact_ensemble", rotation=1) == pytest.approx(-2.0)
    # S = (4*100 + 1*50 + (-1)*50) / 200 * 5 = 10
    assert strength(p, "total_min", "impact_ensemble", -2.0)["S"][0] == pytest.approx(10.0)


# ---------------------------------------------------------------- JS sim port
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node not installed")
CORE = Path(__file__).resolve().parents[1] / "src" / "nba" / "site" / "static" / "sim_core.js"


def run_js(T: dict, deltas: dict | None = None, sims: int = 2000) -> dict:
    js = (f"const S=require({json.dumps(str(CORE))});let d='';process.stdin.on('data',c=>d+=c);"
          "process.stdin.on('end',()=>{const {T,D,N}=JSON.parse(d);"
          "process.stdout.write(JSON.stringify(S.simulate(T,D||{},N)));});")
    res = subprocess.run([NODE, "-e", js], input=json.dumps({"T": T, "D": deltas, "N": sims}), capture_output=True,
                         text=True, timeout=120)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout)


def toy_league() -> dict:
    """30 teams (15 per conference: top 6 + play-in 7-10), ratings +7 .. -7 within each conference. Each team
    hosts its next 4 neighbours (index order) 5 times: 40 remaining games each, against varied opponents."""
    teams = [{"team": f"{c}{i}", "conf": "East" if c == "E" else "West", "w": 5, "l": 5,
              "rating": (7 - i) * 1.0, "sd": 1.0} for c in "EW" for i in range(15)]
    sched = [[i, (i + k) % 30] for i in range(30) for k in range(1, 5) for _ in range(5)]
    return {"teams": teams, "sched": sched, "cfg": {"coef": 0.033, "hca": 2.0, "seed": 7}}


@needs_node
def test_js_better_rating_wins_more_and_delta_helps():
    T = toy_league()
    base = run_js(T)
    w = {r["team"]: r["proj_w"] for r in base}
    assert w["E0"] > w["E14"] and w["W0"] > w["W14"]
    boosted = {r["team"]: r for r in run_js(T, {"E10": 8.0})}
    assert boosted["E10"]["proj_w"] > w["E10"] + 2
    assert boosted["E10"]["playoff_pct"] > {r["team"]: r for r in base}["E10"]["playoff_pct"]
    assert sum(r["playoff_pct"] for r in base) == pytest.approx(16 * 100.0, abs=0.01)   # 8 per conference
    total = sum(r["title_pct"] for r in base)
    assert total == pytest.approx(100.0, abs=0.01)


@needs_node
def test_js_matches_python_sim_on_latest_snapshot():
    from nba import paths
    from nba.clean.snapshot import snapshot_dates
    from nba.site.data import load
    from nba.site.payloads import trade_payload

    dates = snapshot_dates()
    if not dates or not (paths.warehouse_dir() / dates[-1].isoformat()).exists():
        pytest.skip("no local warehouse for the latest snapshot")
    D = load()
    T = trade_payload(D)
    js = {r["team"]: r for r in run_js(T, sims=5000)}
    py = {r["team"]: r for r in D["sim"].iter_rows(named=True)}
    for tm, r in py.items():
        assert js[tm]["proj_w"] == pytest.approx(r["proj_w"], abs=1.0), tm
        assert js[tm]["playoff_pct"] == pytest.approx(r["playoff_pct"], abs=4.0), tm
        assert js[tm]["title_pct"] == pytest.approx(r["title_pct"], abs=4.0), tm


@needs_node
def test_js_phi_matches_python_sim_on_a_toy_league():
    """With cfg.sd both use the Games page formula Phi((rh - ra + hca) / sd) (game ratings on since 2026-12-17)."""
    from nba.config import TeamOutlook
    from nba.model.sim import simulate
    T = toy_league()
    T["cfg"]["sd"] = 12.0
    # Python: sd per team = game_margin_sd / sqrt(g + regress) = 1.0 with g = 5 + 5 = 10, regress 15, margin sd 5
    cfg = TeamOutlook(recent_form_weight=0.0, games=82, win_pct_per_srs_point=0.033, regress_games=15,
                      home_court_points=2.0, game_margin_sd=5.0, sims=5000, seed=7)
    teams = pl.DataFrame([{"team": t["team"], "conference": t["conf"], "games": 10, "w": 5, "l": 5, "net_rtg": 0.0,
                           "last10_mov": 0.0, "game_rtg": t["rating"]} for t in T["teams"]])
    codes = [t["team"] for t in T["teams"]]
    sched = pl.DataFrame([{"home": codes[h], "away": codes[a], "status": 1} for h, a in T["sched"]])
    py = {r["team"]: r for r in simulate(teams, sched, cfg, game_sd=12.0).teams.iter_rows(named=True)}
    js = {r["team"]: r for r in run_js(T, sims=5000)}
    lin = {r["team"]: r for r in run_js(toy_league(), sims=5000)}
    assert abs(js["E0"]["proj_w"] - lin["E0"]["proj_w"]) > 0.5          # the sd branch really ran
    for tm, r in py.items():
        assert js[tm]["proj_w"] == pytest.approx(r["proj_w"], abs=0.6), tm
        assert js[tm]["playoff_pct"] == pytest.approx(r["playoff_pct"], abs=4.0), tm
        assert js[tm]["title_pct"] == pytest.approx(r["title_pct"], abs=3.0), tm


@needs_node
def test_js_drift_and_adjustments_match_python_sim():
    """Sim v2: weekly rating drift and per-game adjustments (return dates), JS against Python on a toy league."""
    import datetime as dt

    from nba.config import TeamOutlook
    from nba.model.sim import adj_final, adj_levels, simulate, week_index
    T = toy_league()
    d0 = dt.date(2026, 12, 1)
    dates = [d0 + dt.timedelta(days=(3 * j) % 140) for j in range(len(T["sched"]))]
    codes = [t["team"] for t in T["teams"]]
    adj = pl.DataFrame({"team": ["E0", "E0", "W3"], "date": [d0, d0 + dt.timedelta(days=50), d0],
                        "level": [-6.0, 0.0, -3.0]})       # E0 out for 50 days, W3 out all season
    wk, _ = week_index(dates, d0, 7)
    lv = adj_levels(adj, codes, dates)
    end = adj_final(adj, codes)
    T["sched"] = [[h, a, int(k), float(lv[g, h]), float(lv[g, a])]
                  for g, ((h, a), k) in enumerate(zip(T["sched"], wk.tolist(), strict=True))]
    for i, t in enumerate(T["teams"]):
        if end[i]:
            t["adjEnd"] = float(end[i])
    T["cfg"] |= {"sd": 12.0, "drift": 1.0, "step": 7}
    cfg = TeamOutlook(recent_form_weight=0.0, games=82, win_pct_per_srs_point=0.033, regress_games=15,
                      home_court_points=2.0, game_margin_sd=5.0, sims=5000, seed=7)
    teams = pl.DataFrame([{"team": t["team"], "conference": t["conf"], "games": 10, "w": 5, "l": 5, "net_rtg": 0.0,
                           "last10_mov": 0.0, "game_rtg": t["rating"]} for t in T["teams"]])
    sched = pl.DataFrame([{"home": codes[h], "away": codes[a], "status": 1, "game_date": d}
                          for (h, a, *_), d in zip(T["sched"], dates, strict=True)])
    py = {r["team"]: r for r in simulate(teams, sched, cfg, game_sd=12.0, drift=1.0, adj=adj, start=d0)
          .teams.iter_rows(named=True)}
    js = {r["team"]: r for r in run_js(T, sims=5000)}
    flat = {r["team"]: r for r in simulate(teams, sched, cfg, game_sd=12.0, start=d0).teams.iter_rows(named=True)}
    assert py["E0"]["proj_w"] < flat["E0"]["proj_w"] - 1.5        # the adjustment really ran
    for tm, r in py.items():
        assert js[tm]["proj_w"] == pytest.approx(r["proj_w"], abs=0.6), tm
        assert js[tm]["playoff_pct"] == pytest.approx(r["playoff_pct"], abs=4.0), tm
        assert js[tm]["title_pct"] == pytest.approx(r["title_pct"], abs=3.0), tm
