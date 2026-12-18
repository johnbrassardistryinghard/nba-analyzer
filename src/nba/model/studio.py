"""Weights Studio: everything the browser needs to re-rank players with its own weights.

The site ships each player's 0-100 metric inputs exactly as `scale.composite` sees them (after
shrinkage, the impact ensemble, position-group percentiles for defense and fallbacks). The page's
JS then repeats the two composite steps (metrics -> block scores -> Best Player), so at the default
weights it reproduces the published Best Player score (tests/test_studio.py checks this in node).

Presets live in config/presets.yaml. "Front Office" is fit by `nba studio fit`: Best Player block
weights that best predict next-season team net rating from this season's roster (the backtest's
out-of-sample objective). config/weights.yaml is never modified here.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl
import yaml

from nba import paths
from nba.config import Metric, Season, Weights
from nba.model.player import prepare_players, scoring_frame
from nba.model.scale import composite

# block key -> (label, weights.yaml block, extra metrics offered at weight 0: (metric, direction, label))
BLOCKS = {
    "offense": ("Offense", "player_offense", []),
    "defense": ("Defense", "player_defense", [("mrapm_d", 1, "Defensive mRAPM (ours, 2-season)"),
                                                  ("rapm_d", 1, "Defensive RAPM (ours)")]),
    "impact": ("Impact", None, [("bpm", 1, "Box Plus/Minus"), ("vorp", 1, "VORP"), ("per", 1, "PER"),
                                ("on_off", 1, "On-off net rating"), ("mrapm", 1, "mRAPM (ours, 2-season)"),
                                ("rapm", 1, "RAPM (ours, lineup-based)"),
                                ("darko_dpm", 1, "DARKO DPM")]),
    "workload": ("Workload", "player_workload", []),
}
SCORE_COL = {"offense": "offense_score", "defense": "defense_score", "impact": "impact_score",
             "workload": "workload_score"}
SHORT = {"pts_pg": "Points per game", "ts_pct": "True shooting %", "ast_pg": "Assists per game",
         "obpm": "Offensive BPM", "ows": "Offensive Win Shares", "usg_pct": "Usage rate",
         "tov_pct": "Turnover % (lower = better)", "dbpm": "Defensive BPM", "dws_per_48": "Defensive WS/48",
         "stl_pct": "Steal %", "blk_pct": "Block %", "drb_pct": "Defensive rebound %",
         "hustle_per36": "Deflections + contests /36", "dfg_diff": "Opp. FG% vs expected (lower = better)",
         "impact_ensemble": "Impact ensemble (DARKO+mRAPM+BPM…)", "ensemble_vorp": "Ensemble VORP (volume)",
         "ws_per_48": "Win Shares per 48", "mpg": "Minutes per game", "availability": "Games available",
         "total_min": "Total minutes"}


def presets_path():
    return paths.root() / "config" / "presets.yaml"


def block_metrics(w: Weights, key: str) -> list[Metric]:
    """The weights.yaml metrics of a studio block, then the zero-weight extras (not already present)."""
    _, name, extras = BLOCKS[key]
    base = list(w.block(name or w.impact_block))
    have = {m.metric for m in base}
    for metric, d, note in extras:
        if metric not in have:
            base.append(Metric.model_construct(metric=metric, weight=0.0, direction=d, note=note))
    return base


def studio_data(players_joined: pl.DataFrame, teams_joined: pl.DataFrame, scored: pl.DataFrame,
                w: Weights, season: Season) -> dict:
    """JSON-able payload for docs/data/studio.js. `scored` = the published scored players (for checks)."""
    p = prepare_players(players_joined, teams_joined, season)
    m, ref, qualified = scoring_frame(p, w)
    rel = w.reliability
    kw = {"min_coverage": rel.min_metric_coverage, "fallbacks": w.fallback_map()}
    group = m["pos_group"].fill_null("?").to_numpy() if "pos_group" in m.columns else None
    total_min = m["total_min"].cast(pl.Float64).fill_null(0).to_numpy()
    parts: dict[str, dict[str, np.ndarray]] = {}
    blocks = []
    for key, (label, _, _) in BLOCKS.items():
        ms = block_metrics(w, key)
        d: dict[str, np.ndarray] = {}
        composite(m, ms, ref, group=group if key == "defense" else None, parts=d, **kw)
        if key == "defense":  # no defense score under the minutes floor (model/defense.py)
            d = {k: np.where(total_min < rel.defense_min_minutes, np.nan, v) for k, v in d.items()}
        parts[key] = d
        bw = next((b.weight for b in w.block("best_player") if b.metric == SCORE_COL[key]), 0.0)
        blocks.append({"key": key, "label": label, "weight": bw, "min_cov": rel.min_metric_coverage,
                       "metrics": [{"m": x.metric, "label": SHORT.get(x.metric, x.note or x.metric),
                                    "w": float(x.weight)} for x in ms]})
    pub = scored.select("player_key", "best_player", "rank")
    pub_bp = dict(zip(pub["player_key"], pub["best_player"], strict=True))
    players = []
    for i, r in enumerate(p.select("player_key", "player_id", "name", "team", "pos_group", "age", "gp")
                          .iter_rows(named=True)):
        if not r["gp"]:
            continue
        x = [[None if not np.isfinite(v := parts[b["key"]][mm["m"]][i]) else round(float(v), 2)
              for mm in b["metrics"]] for b in blocks]
        players.append({"k": r["player_key"], "id": r["player_id"], "n": r["name"], "t": r["team"],
                        "pos": r["pos_group"], "age": r["age"], "q": bool(qualified[i]),
                        "bp": None if pub_bp.get(r["player_key"]) is None else round(float(pub_bp[r["player_key"]]), 3),
                        "x": x})
    return {"blocks": blocks, "best_min_cov": rel.best_player_min_coverage, "presets": load_presets(blocks),
            "players": players}


def load_presets(blocks: list[dict]) -> list[dict]:
    """Default (from weights.yaml) first, then config/presets.yaml entries, normalised for the page."""
    default = {"key": "default", "label": "Our Default", "note": "The published rankings: config/weights.yaml.",
               "blocks": {b["key"]: b["weight"] for b in blocks}, "metrics": {}}
    out = [default]
    f = presets_path()
    if f.exists():
        for key, pr in (yaml.safe_load(f.read_text(encoding="utf-8")) or {}).get("presets", {}).items():
            out.append({"key": key, "label": pr["label"], "note": pr.get("note", ""),
                        "blocks": {k: float(v) for k, v in pr.get("blocks", {}).items()},
                        "metrics": {b: {m: float(v) for m, v in ms.items()} for b, ms in pr.get("metrics", {}).items()},
                        "cv": pr.get("cv")})
    return out


# ---------------------------------------------------------------- Front Office fit
def fit_front_office(first: int = 2017, last: int | None = None) -> dict:
    """Block weights maximising next-season team net-rating correlation (leave-one-season-out),
    written into config/presets.yaml as `front_office`. Returns the entry."""
    from nba.config import load_season
    from nba.validate.backtest import COMPONENTS, blend, load_seasons, optimize_best_player, team_target
    last = last or load_season().first_game_date.year - 1
    seasons = load_seasons(first, last)
    pairs = [(y, y + 1) for y in range(first, last) if y + 1 in seasons]
    opt, cv = optimize_best_player(seasons, pairs)
    from nba.config import load_weights
    hand = np.array([next(b.weight for b in load_weights().block("best_player") if b.metric == c)
                     for c in COMPONENTS])
    hand_r = [float(np.corrcoef(*team_target(seasons[a], seasons[b], blend(seasons[a].players, hand)))[0, 1])
              for a, b in pairs]
    names = {"offense_score": "offense", "defense_score": "defense", "impact_score": "impact",
             "workload_score": "workload"}
    r_fo, r_def = float(np.mean(list(cv.values()))), float(np.mean(hand_r))
    entry = {
        "label": "Front Office",
        "note": (f"Fit to what wins next season: the block weights that best predict a roster's net rating the "
                 f"following year ({first}-{str(first + 1)[2:]} to {last}-{str(last + 1)[2:]}, tested on seasons "
                 f"the fit never saw). Out of sample r = {r_fo:.3f} vs {r_def:.3f} for our default"
                 + (", a tie, so the default stays." if abs(r_fo - r_def) < 0.01 else ".")
                 + " Past seasons have no RAPM or DARKO, so 'impact' there is box-score based, which is why "
                   "it gets little weight."),
        "blocks": {names[c]: round(float(v), 3) for c, v in zip(COMPONENTS, opt, strict=True)},
        "cv": {"r_front_office": round(r_fo, 4), "r_default": round(r_def, 4),
               "pairs": len(pairs), "fit_on": dt.date.today().isoformat()},
    }
    f = presets_path()
    doc = yaml.safe_load(f.read_text(encoding="utf-8")) if f.exists() else {}
    doc = doc or {}
    presets = {"front_office": entry, **{k: v for k, v in (doc.get("presets") or {}).items() if k != "front_office"}}
    header = ("# Weights Studio presets (site only; config/weights.yaml is never changed by these).\n"
              "# front_office is written by `nba studio fit`; the others are hand-set lenses.\n"
              "# blocks: Best Player block weights; metrics: optional within-block metric weights\n"
              "# (any block left out keeps its weights.yaml metric weights).\n")
    f.write_text(header + yaml.safe_dump({"presets": presets}, sort_keys=False, allow_unicode=True), encoding="utf-8")
    write_front_office_report(entry, hand, opt, pairs, cv, hand_r)
    return entry


def _season(y: int) -> str:
    return f"{y}-{str(y + 1)[2:]}"


def front_office_report(entry: dict, hand: np.ndarray, opt: np.ndarray, pairs: list[tuple[int, int]],
                        cv: dict[int, float], hand_r: list[float]) -> str:
    """Markdown: fitted vs default block weights and the leave-one-season-out correlations per pair."""
    from nba.validate.backtest import COMPONENTS
    c = entry["cv"]
    lines = [
        "# Front Office preset: out-of-sample report",
        "",
        f"Fit on {c['fit_on']} by `nba studio fit`. Target: a roster's next-season team net rating, predicted from "
        "this season's minutes-weighted Best Player scores. Each row's fitted r uses weights fit on the *other* "
        "season pairs only (leave-one-season-out), so it is out of sample.",
        "",
        "## Block weights",
        "",
        "| Block | Our default | Front Office |",
        "|---|---:|---:|",
        *[f"| {k.removesuffix('_score').title()} | {h:.3f} | {o:.3f} |"
          for k, h, o in zip(COMPONENTS, hand, opt, strict=True)],
        "",
        "## Next-season team net rating, correlation r",
        "",
        "| Season -> next | Default | Front Office (out of sample) | Gain |",
        "|---|---:|---:|---:|",
        *[f"| {_season(a)} -> {_season(b)} | {hr:.3f} | {cv[a]:.3f} | {cv[a] - hr:+.3f} |"
          for (a, b), hr in zip(pairs, hand_r, strict=True)],
        f"| **Mean** | **{c['r_default']:.3f}** | **{c['r_front_office']:.3f}** | "
        f"**{c['r_front_office'] - c['r_default']:+.3f}** |",
        "",
        "## Conclusion",
        "",
        ("The fit does not beat the hand-set weights out of sample (difference < 0.01), so config/weights.yaml "
         "stays as it is. Front Office is offered on the Weights Studio page as a lens, not a replacement."
         if abs(c["r_front_office"] - c["r_default"]) < 0.01 else
         "The fit differs from the default by at least 0.01 out of sample; review before considering any change "
         "to config/weights.yaml (this command never changes it)."),
        "",
        "Caveat: past seasons have no RAPM or DARKO, so the 'impact' block there is box-score based, which is "
        "why the fit gives it little weight. This says more about history's data than about today's impact block.",
        "",
    ]
    return "\n".join(lines)


def write_front_office_report(*args) -> None:
    out = paths.root() / "reports" / "front_office.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text(front_office_report(*args), encoding="utf-8")
