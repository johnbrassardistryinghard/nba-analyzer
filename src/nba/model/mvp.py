"""MVP voter model: predicts how the media actually votes, next to our "who deserves it" ranking.

Why: our Best Player / Most Valuable blend rates who is *best*. Voters also reward team record and seed,
scoring volume and games played (and, since 2023-24, require 65 games). The voter model learns those
weights from real ballots (BBRef vote shares, 2017-18 onward).

Model: conditional logit over each season's candidates. Features are z-scored within the season, so the
coefficients say "how much one standard deviation of X moves a candidate's vote share". Fit to the
normalised vote shares with L2 regularisation; lambda and the win-probability temperature T are chosen
by leave-one-season-out CV. Coefficients live in config/mvp_model.yaml (written by `nba mvp fit`), so the
daily run only applies them.

In season, team strength comes from the simulation's projected final record and seed (voters judge the
final standings), and counting stats (VORP, WS) are paced to a full season.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np
import polars as pl
import yaml
from scipy.optimize import minimize

from nba import paths
from nba.clean.ids import normalize_name

# Games played and Win Shares were tried and dropped (2026-12-09): games are already handled by eligibility
# (their coefficient came out ~0/negative) and WS duplicates VORP/BPM; the 8-feature model scored the same or
# better out of sample (7/9 winners, top-5 overlap 0.78 vs 0.76).
FEATURES = ["best_player", "most_valuable", "pts_pg", "team_win_pct", "seed_score", "bpm", "vorp_pace",
            "best_on_team"]
LABELS = {"best_player": "Best Player score", "most_valuable": "Most Valuable score", "pts_pg": "Points per game",
          "team_win_pct": "Team win %", "seed_score": "Conference seed", "gp_share": "Games played share",
          "bpm": "BPM", "vorp_pace": "VORP (full-season pace)", "ws_pace": "Win Shares (pace)",
          "best_on_team": "Best player on his team"}
GAMES_RULE_FROM = 2023          # 65-game eligibility rule (2023-24 onward)
MIN_GP_SHARE = 0.5              # before the rule: voters ignore half-season players


def model_path():
    return paths.config_dir() / "mvp_model.yaml"


# ------------------------------------------------------------------ features
def candidates(players: pl.DataFrame, teams: pl.DataFrame, *, season_start: int,
               projected: pl.DataFrame | None = None, season_games: int = 82) -> pl.DataFrame:
    """Eligible candidates with raw features. projected: sim table (team, proj_w, avg_seed) for in-season use."""
    t = teams.select("team", "conference", pl.col("win_pct").alias("team_win_pct"),
                     pl.col("games").cast(pl.Float64).alias("_tg"), "w", "l")
    if projected is not None and projected.height and {"proj_w", "avg_seed"} <= set(projected.columns):
        pr = projected.select("team", (pl.col("proj_w") / season_games).alias("_pw"), pl.col("avg_seed").alias("_ps"))
        t = t.join(pr, on="team", how="left").with_columns(
            pl.coalesce("_pw", "team_win_pct").alias("team_win_pct"),
            pl.coalesce("_ps", pl.col("team_win_pct").rank(descending=True).over("conference")).alias("seed"))
    else:
        t = t.with_columns(pl.col("team_win_pct").rank("min", descending=True).over("conference").alias("seed"))
    p = players.filter(pl.col("qualified").fill_null(False)).join(t, on="team", how="inner")
    tg = pl.col("_tg").clip(lower_bound=1)
    p = p.with_columns(
        (pl.col("gp") / tg).alias("gp_share"),
        (pl.col("vorp").fill_null(0) * season_games / tg).alias("vorp_pace"),
        (pl.col("ws").fill_null(0) * season_games / tg).alias("ws_pace"),
        (-pl.col("seed").cast(pl.Float64)).alias("seed_score"),
        (pl.col("best_player") == pl.col("best_player").max().over("team")).cast(pl.Float64).alias("best_on_team"),
        (pl.col("gp") * season_games / tg).alias("gp_pace"),
    )
    if season_start >= GAMES_RULE_FROM:
        p = p.filter(pl.col("gp_pace") >= 65 * season_games / 82)
    else:
        p = p.filter(pl.col("gp_share") >= MIN_GP_SHARE)
    keep = ["player_id", "name", "team", "w", "l", "gp", *FEATURES]
    return p.select([c for c in keep if c in p.columns]).with_columns(
        [pl.col(c).cast(pl.Float64) for c in FEATURES])


def zmatrix(c: pl.DataFrame) -> np.ndarray:
    """Within-season z-scores. A feature missing for everyone (e.g. BPM on backfill days) becomes 0,
    so the model falls back on the features it has."""
    X = c.select(FEATURES).to_numpy().astype(float)
    allnan = np.isnan(X).all(axis=0)
    X[:, allnan] = 0.0
    X = np.where(np.isnan(X), np.nanmean(X, axis=0), X)
    sd = X.std(axis=0)
    sd[sd == 0] = 1
    return (X - X.mean(axis=0)) / sd


# ------------------------------------------------------------------ fitting
@dataclass
class Season:
    year: int
    cand: pl.DataFrame
    X: np.ndarray
    share: np.ndarray            # normalised vote share (sums to 1)
    winner: int                  # row index of the actual winner (-1 if not a candidate)
    top5: list[str] = field(default_factory=list)


def label_season(year: int, cand: pl.DataFrame, votes: pl.DataFrame) -> Season:
    v = votes.filter(pl.col("award") == "mvp").with_columns(
        pl.col("name").map_elements(normalize_name, return_dtype=pl.Utf8).alias("_n")).sort("share", descending=True)
    sh = dict(zip(v["_n"], v["share"], strict=True))
    names = [normalize_name(n) for n in cand["name"]]
    s = np.array([sh.get(n, 0.0) for n in names], dtype=float)
    s = s / s.sum() if s.sum() > 0 else s
    win = names.index(v["_n"][0]) if v.height and v["_n"][0] in names else -1
    return Season(year, cand, zmatrix(cand), s, win, v.head(5)["_n"].to_list())


def _softmax(z: np.ndarray) -> np.ndarray:
    e = np.exp(z - z.max())
    return e / e.sum()


def fit_beta(seasons: list[Season], lam: float) -> np.ndarray:
    k = seasons[0].X.shape[1]

    def loss(b):
        val, grad = 0.5 * lam * b @ b, lam * b
        for s in seasons:
            q = _softmax(s.X @ b)
            val -= float(s.share @ np.log(q + 1e-12))
            grad = grad - s.X.T @ (s.share - q)
        return val, grad
    return minimize(loss, np.zeros(k), jac=True, method="L-BFGS-B").x


def _win_ll(seasons: list[Season], scores: list[np.ndarray], T: float) -> float:
    return sum(np.log(_softmax(sc / T)[s.winner] + 1e-12) for s, sc in zip(seasons, scores, strict=True)
               if s.winner >= 0)


@dataclass
class CvResult:
    lam: float
    T: float
    by_season: list[dict]
    winner_hits: int
    top5_overlap: float
    baseline_hits: int
    baseline_top5: float


def evaluate(seasons: list[Season], lam_grid=(0.1, 0.3, 1.0, 3.0, 10.0)) -> tuple[np.ndarray, CvResult]:
    """Leave-one-season-out: choose lambda by held-out winner log-likelihood, then T; refit on all seasons."""
    def loso_scores(lam):
        return [s.X @ fit_beta([o for o in seasons if o is not s], lam) for s in seasons]

    best = None
    for lam in lam_grid:
        sc = loso_scores(lam)
        T_grid = np.linspace(0.15, 3.0, 58)
        lls = [_win_ll(seasons, sc, T) for T in T_grid]
        j = int(np.argmax(lls))
        if best is None or lls[j] > best[0]:
            best = (lls[j], lam, float(T_grid[j]), sc)
    _, lam, T, sc = best
    rows, hits, ov, bhits, bov = [], 0, [], 0, []
    for s, score in zip(seasons, sc, strict=True):
        names = [normalize_name(n) for n in s.cand["name"]]
        order = np.argsort(-score)
        top = [names[i] for i in order[:5]]
        base = (0.7 * s.cand["best_player"].to_numpy() + 0.3 * s.cand["most_valuable"].to_numpy())
        btop = [names[i] for i in np.argsort(-np.nan_to_num(base, nan=-1))[:5]]
        hit, bhit = bool(s.top5 and top[0] == s.top5[0]), bool(s.top5 and btop[0] == s.top5[0])
        hits += hit
        bhits += bhit
        ov.append(len(set(top) & set(s.top5)) / 5)
        bov.append(len(set(btop) & set(s.top5)) / 5)
        p = _softmax(score / T)
        rows.append({"season": f"{s.year}-{str(s.year + 1)[-2:]}", "actual": s.top5[0] if s.top5 else "?",
                     "model": top[0], "model_p_actual": float(p[s.winner]) if s.winner >= 0 else None,
                     "deserves": btop[0], "hit": hit, "baseline_hit": bhit})
    beta = fit_beta(seasons, lam)
    return beta, CvResult(lam, T, rows, hits, float(np.mean(ov)), bhits, float(np.mean(bov)))


def save_model(beta: np.ndarray, cv: CvResult, years: list[int]) -> None:
    doc = {"fitted": dt.date.today().isoformat(), "seasons": [f"{y}-{str(y + 1)[-2:]}" for y in years],
           "lambda": cv.lam, "temperature": round(cv.T, 4),
           "coefficients": {f: round(float(b), 4) for f, b in zip(FEATURES, beta, strict=True)},
           "cv": {"winner_hits": cv.winner_hits, "seasons": len(cv.by_season),
                  "top5_overlap": round(cv.top5_overlap, 3),
                  "baseline_winner_hits": cv.baseline_hits, "baseline_top5_overlap": round(cv.baseline_top5, 3)}}
    model_path().write_text("# Written by `nba mvp fit`. Do not hand-edit; refit instead.\n"
                            + yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")


def load_model() -> dict | None:
    p = model_path()
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else None


# ------------------------------------------------------------------ applying
def season_temperature(T: float, progress: float | None) -> float:
    """T was calibrated on final, end-of-season numbers. Mid-season the standings and stats still move,
    so odds are flattened: T × (1 + 2 × share of season left). Heuristic until in-season snapshots
    from several seasons allow calibrating it (BACKLOG)."""
    if progress is None:
        return T
    return T * (1 + 2 * (1 - min(1.0, max(0.0, progress))))


def voter_odds(players: pl.DataFrame, teams: pl.DataFrame, *, season_start: int, projected: pl.DataFrame | None,
               model: dict | None = None, progress: float | None = None) -> pl.DataFrame:
    """Current candidates with voter-model score and win probability (%), best first.
    progress: share of the regular season played (None = final numbers)."""
    model = model or load_model()
    if model is None:
        return pl.DataFrame()
    for col in ("bpm", "vorp", "ws"):
        if col not in players.columns:
            players = players.with_columns(pl.lit(None, pl.Float64).alias(col))
    c = candidates(players, teams, season_start=season_start, projected=projected)
    if c.height < 3:
        return pl.DataFrame()
    beta = np.array([model["coefficients"][f] for f in FEATURES])
    X = zmatrix(c)
    s = X @ beta
    p = _softmax(s / season_temperature(model["temperature"], progress))
    contrib = X * beta                                   # per-feature pull, for the "why" line
    why = []
    for i in range(c.height):
        j = np.argsort(-contrib[i])[:2]
        why.append(" + ".join(LABELS[FEATURES[k]] for k in j if contrib[i, k] > 0))
    return c.with_columns(pl.Series("voter_score", s), pl.Series("odds", 100 * p), pl.Series("why", why)) \
        .sort("odds", descending=True)


def explain_season(s: Season, beta: np.ndarray) -> str:
    """Markdown: actual winner vs the voter model's and our 'deserves' pick, by feature contribution."""
    names = [normalize_name(n) for n in s.cand["name"]]
    score = s.X @ beta
    m = int(np.argmax(score))
    base = 0.7 * s.cand["best_player"].to_numpy() + 0.3 * s.cand["most_valuable"].to_numpy()
    d = int(np.nanargmax(base))
    w = s.winner
    lines = [f"### {s.year}-{str(s.year + 1)[-2:]}: winner **{s.cand['name'][w] if w >= 0 else '?'}**", ""]
    picks = [("Actual winner", w), ("Voter model #1", m), ("'Who deserves it' #1", d)]
    lines.append("| feature (z within season) | " + " | ".join(f"{lab}: {s.cand['name'][i]}" for lab, i in picks
                                                         if i >= 0) + " |")
    lines.append("|---" * (1 + sum(i >= 0 for _, i in picks)) + "|")
    for k, f in enumerate(FEATURES):
        lines.append(f"| {LABELS[f]} | " + " | ".join(f"{s.X[i, k]:+.2f}" for _, i in picks if i >= 0) + " |")
    if w >= 0 and d != w:
        gap = (s.X[w] - s.X[d]) * beta
        top = [k for k in np.argsort(-gap)[:3] if gap[k] > 0 and beta[k] > 0 and s.X[w, k] > s.X[d, k]]
        lines += ["", f"Why voters preferred {s.cand['name'][w]} over our 'deserves' pick {s.cand['name'][d]}: "
                  + ("; ".join(f"higher {LABELS[FEATURES[k]].lower()} ({s.X[w, k]:+.1f} vs {s.X[d, k]:+.1f} SD)"
                               for k in top) or "narrative factors outside the box score") + "."]
    elif w >= 0:
        lines += ["", "Our 'deserves' ranking agreed with the voters."]
    _ = names
    return "\n".join(lines) + "\n"
