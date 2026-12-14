"""Our own RAPM (regularized adjusted plus-minus), ridge regression on stints.

Each valid stint gives two observations:
    home offense:  y = 100*home_pts/poss,  O-columns = home five, D-columns = away five, home = 1
    away offense:  y = 100*away_pts/poss,  O-columns = away five, D-columns = home five, home = 0
weighted by possessions. Columns: O_j (points per 100 added on offense), D_j (points per
100 ALLOWED on defense), home, intercept. Penalty lambda on player columns only:

    beta = beta0 + (X'WX + lambda*P)^-1 X'W (y - X beta0)

beta0 = 0 gives pure RAPM; beta0 = scale*BPM gives xRAPM (box-score prior).
Reported: rapm_o = O, rapm_d = -D (positive = good defense), rapm = rapm_o + rapm_d.
Standard errors use the Bayesian-ridge posterior s^2 * (X'WX + lambda*P)^-1.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl
import scipy.sparse as sp


@dataclass
class Design:
    X: sp.csr_matrix
    y: np.ndarray
    w: np.ndarray
    players: np.ndarray  # player_id per player column index
    game: np.ndarray     # game_id per row (for grouped CV)

    @property
    def n_players(self) -> int:
        return self.players.size


def build_design(stints: pl.DataFrame) -> Design:
    s = stints.filter(pl.col("valid") & (pl.col("poss") > 0)).with_row_index("i")
    players = np.unique(np.concatenate([
        s["home_ids"].explode().drop_nulls().to_numpy(), s["away_ids"].explode().drop_nulls().to_numpy()]))
    n_p = players.size
    col = {int(p): k for k, p in enumerate(players)}
    n_s = s.height
    rows, cols = [], []

    def add(list_col: str, row_offset: int, col_offset: int) -> None:
        ex = s.select("i", list_col).explode(list_col).drop_nulls()
        rows.append(2 * ex["i"].to_numpy() + row_offset)
        cols.append(np.array([col[int(p)] for p in ex[list_col].to_numpy()]) + col_offset)

    add("home_ids", 0, 0)        # home offense row: home O
    add("away_ids", 0, n_p)      #                   away D
    add("away_ids", 1, 0)        # away offense row: away O
    add("home_ids", 1, n_p)      #                   home D
    home_rows = 2 * np.arange(n_s)
    rows += [home_rows, np.arange(2 * n_s)]
    cols += [np.full(n_s, 2 * n_p), np.full(2 * n_s, 2 * n_p + 1)]  # home flag, intercept
    r, c = np.concatenate(rows), np.concatenate(cols)
    X = sp.csr_matrix((np.ones(r.size), (r, c)), shape=(2 * n_s, 2 * n_p + 2))

    poss = s["poss"].to_numpy()
    y = np.empty(2 * n_s)
    y[0::2] = 100 * s["home_pts"].to_numpy() / poss
    y[1::2] = 100 * s["away_pts"].to_numpy() / poss
    w = np.repeat(poss, 2)
    game = np.repeat(s["game_id"].to_numpy(), 2)
    return Design(X, y, w, players, game)


def _penalty(n_p: int, lam: float) -> np.ndarray:
    pen = np.full(2 * n_p + 2, lam, dtype=float)
    pen[-2:] = 1e-8  # home + intercept effectively unpenalized
    return pen


def solve(X: sp.csr_matrix, y: np.ndarray, w: np.ndarray, lam: float, beta0: np.ndarray,
          return_inverse: bool = False):
    n_p = (X.shape[1] - 2) // 2
    XtW = X.T.multiply(w).tocsr()
    A = (XtW @ X).toarray() + np.diag(_penalty(n_p, lam))
    b = XtW @ (y - X @ beta0)
    if return_inverse:
        A_inv = np.linalg.inv(A)
        return beta0 + A_inv @ b, A_inv
    return beta0 + np.linalg.solve(A, b), None


def prior_vector(d: Design, prior: pl.DataFrame | None, scale: float, o_col: str = "obpm",
                 d_col: str = "dbpm") -> np.ndarray:
    """prior: columns player_id, o_col, d_col, both "higher is better" (OBPM / DBPM, or last season's RAPM O / D).
    O prior = scale * o; D prior (points allowed) = -scale * d. Players missing from the prior get 0."""
    beta0 = np.zeros(2 * d.n_players + 2)
    if prior is None or prior.height == 0:
        return beta0
    m = dict(zip(prior["player_id"].to_list(), zip(prior[o_col].to_list(), prior[d_col].to_list(), strict=True),
                 strict=True))
    for k, pid in enumerate(d.players):
        o, de = m.get(int(pid), (None, None))
        if o is not None and np.isfinite(o):
            beta0[k] = scale * o
        if de is not None and np.isfinite(de):
            beta0[d.n_players + k] = -scale * de
    beta0[-1] = 0.0
    return beta0


@dataclass
class RapmFit:
    table: pl.DataFrame
    lam: float
    n_games: int
    n_stints: int
    home_adv: float     # home team points per 100 possessions advantage (offense side)
    resid_sd: float     # per-possession residual SD (points per possession * 100 / sqrt)


def fit_rapm(stints: pl.DataFrame, lam: float, prior: pl.DataFrame | None = None, prior_scale: float = 1.0,
             prefix: str = "rapm", prior_cols: tuple[str, str] = ("obpm", "dbpm")) -> RapmFit:
    d = build_design(stints)
    beta0 = prior_vector(d, prior, prior_scale, *prior_cols)
    beta, A_inv = solve(d.X, d.y, d.w, lam, beta0, return_inverse=True)
    n_p = d.n_players
    resid = d.y - d.X @ beta
    # effective parameters for the variance estimate
    XtWX = (d.X.T.multiply(d.w).tocsr() @ d.X).toarray()
    df_model = float(np.trace(A_inv @ XtWX))
    s2 = float(np.sum(d.w * resid**2) / max(1.0, d.y.size - df_model))
    o, dd = beta[:n_p], beta[n_p:2 * n_p]
    # SE of (O_j - D_j) relative to the average player. Every row has exactly five O and five D
    # players plus an intercept, so a common shift of all players is unidentified except through the
    # penalty; that direction carries no information about who is better and is projected out.
    S = A_inv[:2 * n_p, :2 * n_p]
    B = S[:n_p, :n_p] - S[:n_p, n_p:] - S[n_p:, :n_p] + S[n_p:, n_p:]   # Cov(O - D)
    var_centered = np.diag(B) - 2 * B.mean(axis=1) + B.mean()
    se = np.sqrt(np.clip(s2 * var_centered, 0, None))
    off_rows = d.X[:, :n_p].multiply(d.w[:, None]).sum(axis=0).A1
    table = pl.DataFrame({
        "player_id": d.players.astype(np.int64),
        f"{prefix}_o": o, f"{prefix}_d": -dd, prefix: o - dd, f"{prefix}_se": se,
        f"{prefix}_off_poss": off_rows,
    })
    return RapmFit(table, lam, int(np.unique(d.game).size), d.y.size // 2, float(beta[2 * n_p]),
                   float(np.sqrt(s2)))


def cv_lambda(stints: pl.DataFrame, grid: list[float], folds: int = 5, seed: int = 0) -> dict[float, float]:
    """Game-grouped K-fold CV; returns weighted out-of-fold MSE per lambda (prior 0)."""
    d = build_design(stints)
    games = np.unique(d.game)
    rng = np.random.default_rng(seed)
    fold_of = dict(zip(games, rng.permutation(np.arange(games.size) % folds), strict=True))
    fold = np.array([fold_of[g] for g in d.game])
    beta0 = np.zeros(d.X.shape[1])
    out: dict[float, float] = {}
    for lam in grid:
        sse, wsum = 0.0, 0.0
        for f in range(folds):
            tr, te = fold != f, fold == f
            beta, _ = solve(d.X[tr], d.y[tr], d.w[tr], lam, beta0)
            r = d.y[te] - d.X[te] @ beta
            sse += float(np.sum(d.w[te] * r**2))
            wsum += float(np.sum(d.w[te]))
        out[lam] = sse / wsum
    return out


def rapm_table(stints: pl.DataFrame, lam: float, through=None, bpm_prior: pl.DataFrame | None = None,
               prior_scale: float = 1.0, prev_prior: pl.DataFrame | None = None,
               prev_scale: float = 0.5) -> tuple[pl.DataFrame, RapmFit]:
    """RAPM as of `through` (inclusive). Adds xRAPM columns when a BPM prior is given, and mRAPM (multi-season:
    prior = prev_scale x last season's RAPM; prev_prior columns player_id, o, d) when a prior table is given."""
    s = stints if through is None else stints.filter(pl.col("game_date") <= through)
    pure = fit_rapm(s, lam)
    table = pure.table
    if bpm_prior is not None and bpm_prior.height:
        x = fit_rapm(s, lam, prior=bpm_prior, prior_scale=prior_scale, prefix="xrapm")
        table = table.join(x.table.drop("xrapm_off_poss"), on="player_id", how="left")
    if prev_prior is not None and prev_prior.height:
        m = fit_rapm(s, lam, prior=prev_prior, prior_scale=prev_scale, prefix="mrapm", prior_cols=("o", "d"))
        table = table.join(m.table.drop("mrapm_off_poss", "mrapm_se"), on="player_id", how="left")
    return table, pure


def load_prev_prior(season: str | None) -> pl.DataFrame | None:
    """data/ref/rapm_prior.parquet (`nba rapm prior`) when it holds `season`; None otherwise."""
    from nba import paths
    f = paths.data_dir() / "ref" / "rapm_prior.parquet"
    if not season or not f.exists():
        return None
    t = pl.read_parquet(f)
    return t if t.height and (t["season"] == season).all() else None


def team_consistency(players: pl.DataFrame, teams: pl.DataFrame) -> float:
    """Correlation between minutes-weighted team RAPM (x5) and team net rating."""
    p = players.filter(pl.col("rapm").is_not_null() & pl.col("total_min").is_not_null())
    agg = p.group_by("team").agg(((pl.col("rapm") * pl.col("total_min")).sum() / pl.col("total_min").sum() * 5)
                                 .alias("team_rapm"))
    j = agg.join(teams.select("team", "net_rtg"), on="team").drop_nulls()
    if j.height <= 5:
        return float("nan")
    return float(np.corrcoef(j["team_rapm"].to_numpy(), j["net_rtg"].to_numpy())[0, 1])


def oos_mse(train: pl.DataFrame, test: pl.DataFrame, lam: float) -> dict[str, float]:
    """Fit pure RAPM on `train` stints, score `test` stints (possession-weighted squared error of points per 100).
    Returns {"rapm": mse, "intercept": mse of the train mean}. Train and test must not share game ids."""
    tr_games = set(train["game_id"].unique().to_list())
    both = pl.concat([train, test], how="diagonal_relaxed")
    d = build_design(both)
    tr = np.isin(d.game, list(tr_games))
    te = ~tr
    beta, _ = solve(d.X[tr], d.y[tr], d.w[tr], lam, np.zeros(d.X.shape[1]))
    w = d.w[te]
    r = d.y[te] - d.X[te] @ beta
    mean = float(np.sum(d.w[tr] * d.y[tr]) / np.sum(d.w[tr]))
    return {"rapm": float(np.sum(w * r**2) / np.sum(w)),
            "intercept": float(np.sum(w * (d.y[te] - mean) ** 2) / np.sum(w))}


# ---------------------------------------------------------------- multi-season prior check (nba rapm prior-test)

PRIOR_ONLY_LAMBDA = 1e12   # penalty so large that player ratings stay at the prior: "last season alone"


def prior_oos(train: pl.DataFrame, test: pl.DataFrame, lam: float, prev: pl.DataFrame, scales: list[float]
              ) -> dict[str, tuple[float, float]]:
    """Fit on `train`, score `test` (no shared games). Returns {model: (weighted SSE, weight sum)} for intercept
    only, pure RAPM, mRAPM at each scale, and last season alone (scale 1, no current-season player data), so cuts
    can be pooled. Squared error is on points per 100 possessions, weighted by possessions."""
    tr_games = set(train["game_id"].unique().to_list())
    d = build_design(pl.concat([train, test], how="diagonal_relaxed"))
    tr = np.isin(d.game, list(tr_games))
    te = ~tr
    w, y = d.w[te], d.y[te]

    def score(lam_: float, beta0: np.ndarray) -> tuple[float, float]:
        beta, _ = solve(d.X[tr], d.y[tr], d.w[tr], lam_, beta0)
        r = y - d.X[te] @ beta
        return float(np.sum(w * r**2)), float(np.sum(w))

    mean = float(np.sum(d.w[tr] * d.y[tr]) / np.sum(d.w[tr]))
    out = {"intercept only": (float(np.sum(w * (y - mean) ** 2)), float(np.sum(w))),
           "RAPM (prior 0)": score(lam, np.zeros(d.X.shape[1]))}
    for s in scales:
        out[f"mRAPM, scale {s:g}"] = score(lam, prior_vector(d, prev, s, "o", "d"))
    out["last season alone"] = score(PRIOR_ONLY_LAMBDA, prior_vector(d, prev, 1.0, "o", "d"))
    return out


def prior_report(per_cut: dict[str, dict[str, tuple[float, float]]], stability: dict[str, dict[str, float]],
                 season: str, lam: float, horizon: int, n_prior: int, best: str) -> str:
    models = list(next(iter(per_cut.values())))
    pooled = {m: sum(c[m][0] for c in per_cut.values()) / sum(c[m][1] for c in per_cut.values()) for m in models}
    L = ["# Multi-season RAPM prior (mRAPM): out-of-sample check", "",
         f"Prior: {season} RAPM from ESPN play-by-play ({n_prior} players, λ = {lam:g}). mRAPM = this season's ridge "
         "with prior mean = scale × last season's O / D (players new to the league: 0). For each cut date the "
         f"models are fit on this season's stints up to the cut and scored on the next {horizon} days of stints: "
         "possession-weighted mean squared error of points per 100 possessions (lower is better). Stint-level "
         "scoring is very noisy, so differences are small in absolute terms; what matters is the ordering and "
         "whether it holds at every cut.", "",
         "| model | " + " | ".join(f"through {c}" for c in per_cut) + " | pooled |",
         "|---|" + "---|" * (len(per_cut) + 1)]
    for m in models:
        L.append(f"| {m} | " + " | ".join(f"{c[m][0] / c[m][1]:.1f}" for c in per_cut.values())
                 + f" | **{pooled[m]:.1f}** |")
    gain = pooled["RAPM (prior 0)"] - pooled[best]
    lowest = min((m for m in models if m.startswith("mRAPM")), key=pooled.get)
    L += ["", f"Chosen: **{best}**, the lowest pooled error among scales that beat pure RAPM at every cut "
          f"({gain:+.1f} MSE vs pure RAPM pooled; intercept only is {pooled['intercept only'] - pooled[best]:+.1f} "
          f"worse). Lowest pooled overall: {lowest} ({pooled[lowest]:.1f})"
          + ("." if lowest == best else ", but it loses to pure RAPM at one or more cuts.")
          + " Config `prev_season_scale` is set from this.", ""]
    if stability:
        L += ["## Stability: values at each cut vs the season-to-date fit", "",
              "Correlation with the fit on every stint through the latest game (players with ≥ 250 offensive "
              "possessions by then). Higher = the early value already pointed where the player ended up. The "
              "reference is the pure fit, which contains the cut's own games, so this table leans toward pure RAPM.",
              "",
              "| model | " + " | ".join(f"through {c}" for c in stability) + " |", "|---|" + "---|" * len(stability)]
        for m in next(iter(stability.values())):
            L.append(f"| {m} | " + " | ".join(f"{v[m]:.3f}" for v in stability.values()) + " |")
        L.append("")
    L += ["mRAPM is shown next to RAPM on the site. Rankings still use pure RAPM (impact ensemble, DPOY) until the "
          "owner decides otherwise.", ""]
    return "\n".join(L)
