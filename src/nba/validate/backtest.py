"""Phase 6: backtest the model on completed seasons and tune the Best Player blend.

Targets (season s → s+1 unless noted):
 (a) player: Spearman(Best Player_s, BPM_{s+1}) among players qualified in both seasons.
     Partly circular (BPM feeds the score) — reported, not optimized.
 (b) team:   minutes_{s+1}-weighted roster average of Best Player_s (unknown players = 40)
     vs team net rating_{s+1}: Pearson r. The main "does it find winning players" test.
 (c) awards (same season): MVP / DPOY top-5 overlap with actual voting, and winner hit.

optimize_best_player(): Best Player blend weights (each ≥ 5%, sum 1) maximizing mean (b),
leave-one-season-out cross-validated. Results go to a report; weights.yaml is never modified.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np
import polars as pl
from scipy.optimize import minimize
from scipy.stats import spearmanr

from nba import paths
from nba.clean.ids import normalize_name
from nba.config import load_season, load_weights
from nba.history import awards_voting, score_season, season_str
from nba.model.awards import dpoy_score
from nba.model.value import add_value

COMPONENTS = ["offense_score", "defense_score", "impact_score", "workload_score"]
UNKNOWN_SCORE = 40.0


@dataclass
class SeasonData:
    start: int
    players: pl.DataFrame
    teams: pl.DataFrame


def load_seasons(first: int, last: int) -> dict[int, SeasonData]:
    out = {}
    w = load_weights()
    for y in range(first, last + 1):
        p, t = score_season(y, offline=True)
        if "most_valuable" not in p.columns:
            p = add_value(p, t, w)
        out[y] = SeasonData(y, p, t)
    return out


def blend(p: pl.DataFrame, weights: np.ndarray) -> np.ndarray:
    C = p.select(COMPONENTS).to_numpy().astype(float)
    W = np.where(np.isnan(C), 0.0, weights[None, :])
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.nansum(np.nan_to_num(C) * W, axis=1) / W.sum(axis=1)


def team_target(cur: SeasonData, nxt: SeasonData, best: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return (predicted roster strength, actual next-season net rating) per team."""
    scores = cur.players.select("player_id").with_columns(pl.Series("bp", best)) \
        .filter(pl.col("player_id").is_not_null() & pl.col("bp").is_not_nan()).unique("player_id")
    nx = nxt.players.select("player_id", "team", "total_min").join(scores, on="player_id", how="left") \
        .with_columns(pl.col("bp").fill_null(UNKNOWN_SCORE).fill_nan(UNKNOWN_SCORE))
    weighted = (pl.col("bp") * pl.col("total_min")).sum() / pl.col("total_min").sum()
    agg = nx.group_by("team").agg(weighted.alias("pred"))
    j = agg.join(nxt.teams.select("team", "net_rtg"), on="team").drop_nulls()
    return j["pred"].to_numpy(), j["net_rtg"].to_numpy()


def player_target(cur: SeasonData, nxt: SeasonData, best: np.ndarray) -> float:
    a = cur.players.select("player_id", "qualified").with_columns(pl.Series("bp", best)).filter(pl.col("qualified"))
    b = nxt.players.filter(pl.col("qualified")).select("player_id", pl.col("bpm").alias("bpm_next"))
    j = a.join(b, on="player_id").drop_nulls().filter(pl.col("bp").is_not_nan())
    return float(spearmanr(j["bp"].to_numpy(), j["bpm_next"].to_numpy()).statistic)


def award_hits(sd: SeasonData, votes: pl.DataFrame) -> dict[str, dict]:
    p = sd.players.with_columns(pl.col("name").map_elements(normalize_name, return_dtype=pl.Utf8).alias("_n"))
    tg = sd.teams.select("team", pl.col("games").alias("_tg"))
    p = p.join(tg, on="team", how="left")
    b = load_weights().blends.mvp
    full_season = float(sd.teams["games"].max() or 82)
    mvp_ok = (pl.col("gp") >= 0.75 * pl.col("_tg")) & (pl.col("gp") >= min(65, 0.79 * full_season))
    models = {
        "mvp": p.filter(mvp_ok).with_columns(
            (b.best_player_weight * pl.col("best_player") + b.most_valuable_weight * pl.col("most_valuable"))
            .alias("s")),
        "dpoy": p.with_columns(pl.Series("s", dpoy_score(p, load_weights())).fill_nan(None))
                 .filter(pl.col("s").is_not_null()),
    }
    out = {}
    for award, m in models.items():
        top = m.sort("s", descending=True, nulls_last=True).head(5)["_n"].to_list()
        v = votes.filter(pl.col("award") == award).with_columns(
            pl.col("name").map_elements(normalize_name, return_dtype=pl.Utf8).alias("_n")
        ).sort("share", descending=True)
        actual = v.head(5)["_n"].to_list()
        if not actual:
            continue
        out[award] = {"top5_overlap": len(set(top) & set(actual)) / 5, "winner_hit": bool(top and top[0] == actual[0]),
                      "model_top5": top, "actual_top5": actual}
    return out


def optimize_best_player(seasons: dict[int, SeasonData], pairs: list[tuple[int, int]],
                         floor: float = 0.05) -> tuple[np.ndarray, dict[int, float]]:
    def objective(wv: np.ndarray, use: list[tuple[int, int]]) -> float:
        rs = []
        for a, b in use:
            pred, act = team_target(seasons[a], seasons[b], blend(seasons[a].players, wv))
            rs.append(np.corrcoef(pred, act)[0, 1])
        return -float(np.mean(rs))

    def fit(use):
        best, best_val = None, np.inf
        rng = np.random.default_rng(0)
        starts = [np.full(4, .25)] + [rng.dirichlet(np.ones(4)) * (1 - 4 * floor) + floor for _ in range(5)]
        for x0 in starts:
            r = minimize(objective, x0, args=(use,), method="SLSQP", bounds=[(floor, 1)] * 4,
                         constraints=[{"type": "eq", "fun": lambda x: x.sum() - 1}])
            if r.fun < best_val:
                best, best_val = r.x, r.fun
        return best

    cv = {}
    for held in pairs:
        wv = fit([pr for pr in pairs if pr != held])
        pred, act = team_target(seasons[held[0]], seasons[held[1]], blend(seasons[held[0]].players, wv))
        cv[held[0]] = float(np.corrcoef(pred, act)[0, 1])
    return fit(pairs), cv


def run_backtest(first: int = 2017, last: int | None = None) -> str:
    last = last or load_season().first_game_date.year - 1      # last completed season
    seasons = load_seasons(first, last)
    pairs = [(y, y + 1) for y in range(first, last)]
    w = load_weights()
    hand = np.array([next(m.weight for m in w.block("best_player") if m.metric == c.replace("_score", "_score"))
                     for c in COMPONENTS])
    opt, cv = optimize_best_player(seasons, pairs)

    rows = []
    for a, b in pairs:
        hb, ob = blend(seasons[a].players, hand), blend(seasons[a].players, opt)
        ph, ah = team_target(seasons[a], seasons[b], hb)
        po, ao = team_target(seasons[a], seasons[b], ob)
        rows.append({"season": season_str(a), "team_r_hand": np.corrcoef(ph, ah)[0, 1],
                     "team_r_opt_insample": np.corrcoef(po, ao)[0, 1], "team_r_opt_cv": cv[a],
                     "player_rho_hand": player_target(seasons[a], seasons[b], hb),
                     "player_rho_opt": player_target(seasons[a], seasons[b], ob)})
    res = pl.DataFrame(rows)
    awards = []
    for y in range(first, last + 1):
        try:
            for k, v in award_hits(seasons[y], awards_voting(y)).items():
                awards.append({"season": season_str(y), "award": k.upper(), **{x: v[x] for x in
                               ("top5_overlap", "winner_hit")}, "model": ", ".join(v["model_top5"][:3]),
                               "actual": ", ".join(v["actual_top5"][:3])})
        except Exception as exc:
            awards.append({"season": season_str(y), "award": "ERR", "model": str(exc)[:60]})
    aw = pl.DataFrame(awards)
    return _report(res, aw, hand, opt)


def _report(res: pl.DataFrame, aw: pl.DataFrame, hand: np.ndarray, opt: np.ndarray) -> str:
    def fmt(x):
        return f"{x:.3f}" if isinstance(x, float) else str(x)
    lines = [f"# Backtest report — {dt.date.today()}", "",
             "Model scored on completed seasons with the current weights (history.py). weights.yaml is NOT modified.",
             "", "## Best Player blend weights", "", "| component | hand-set | optimized (all seasons) |",
             "|---|---|---|"]
    for c, h, o in zip(COMPONENTS, hand, opt, strict=True):
        lines.append(f"| {c} | {h:.2f} | {o:.2f} |")
    m = res.select(pl.all().exclude("season").mean())
    lines += ["", "## Season → next season", "",
              "team_r = correlation of minutes-weighted roster Best Player (season s) with team net rating (s+1).",
              "team_r_opt_cv = optimized on the OTHER seasons only (honest out-of-sample).",
              "player_rho = Spearman of Best Player (s) with BPM (s+1), qualified both seasons (partly circular).", "",
              "| season | " + " | ".join(res.columns[1:]) + " |", "|---" * len(res.columns) + "|"]
    for r in res.iter_rows(named=True):
        lines.append(f"| {r['season']} | " + " | ".join(fmt(r[c]) for c in res.columns[1:]) + " |")
    lines.append("| **mean** | " + " | ".join(fmt(m[c][0]) for c in res.columns[1:]) + " |")
    if aw.height and "top5_overlap" in aw.columns:
        s = aw.filter(pl.col("award") != "ERR").group_by("award").agg(
            pl.col("top5_overlap").mean().alias("top5_overlap"), pl.col("winner_hit").mean().alias("winner_hit_rate"))
        lines += ["", "## Awards (same season, vs actual voting)", "",
                  "| award | mean top-5 overlap | winner hit rate |",
                  "|---|---|---|"]
        for r in s.sort("award").iter_rows(named=True):
            lines.append(f"| {r['award']} | {r['top5_overlap']:.2f} | {r['winner_hit_rate']:.2f} |")
        lines += ["", "| season | award | overlap | winner | model top 3 | actual top 3 |", "|---|---|---|---|---|---|"]
        for r in aw.iter_rows(named=True):
            lines.append(f"| {r['season']} | {r['award']} | {fmt(r.get('top5_overlap'))} | {r.get('winner_hit')} | "
                         f"{r.get('model')} | {r.get('actual')} |")
    text = "\n".join(lines) + "\n"
    out = paths.root() / "reports" / f"backtest_{dt.date.today()}.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return str(out)
