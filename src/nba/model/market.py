"""Market price: what teams pay a veteran with these numbers at this age, whatever he is worth on the court.

Fitted on this season's salaries (share of the cap) of players NOT on rookie-scale deals, from LAST season's box
score, because contracts are signed on past production: ridge regression on per-game points, rebounds, assists,
blocks, steals and minutes, games played, age and age squared (standardized; the penalty leaves the intercept alone).
The prediction is held between the league minimum and the player's own maximum (25 / 30 / 35% of the cap by years in
the league). `cv` compares it with a points-only version on players left out of the fit.

It learns from deals already signed (some years ago, under a lower cap), so read it as the going rate, not an offer.
"""

from __future__ import annotations

import numpy as np
import polars as pl

BOX = ["pts_pg", "reb_pg", "ast_pg", "blk_pg", "stl_pg", "mpg", "games"]


def max_share(years: np.ndarray, table: dict[int, float]) -> np.ndarray:
    """The CBA maximum (share of the cap) for each player's years in the league; table: years from -> share."""
    out = np.full(years.shape, min(table.values()))
    for y in sorted(table):
        out = np.where(years >= y, table[y], out)
    return out


def _design(d: pl.DataFrame, feats: list[str]) -> np.ndarray:
    age = d["age"].cast(pl.Float64).to_numpy()
    return np.c_[d.select(pl.col(f).cast(pl.Float64) for f in feats).to_numpy(), age, age * age]


def _ridge(X: np.ndarray, y: np.ndarray, lam: float) -> dict:
    mu, sd = X.mean(0), X.std(0)
    sd = np.where(sd > 0, sd, 1.0)
    Z = (X - mu) / sd
    b = np.linalg.solve(Z.T @ Z + lam * np.eye(X.shape[1]), Z.T @ (y - y.mean()))
    return {"mean": mu.tolist(), "sd": sd.tolist(), "coef": b.tolist(), "intercept": float(y.mean())}


def _apply(X: np.ndarray, f: dict) -> np.ndarray:
    return f["intercept"] + (X - np.array(f["mean"])) / np.array(f["sd"]) @ np.array(f["coef"])


def fit_market(d: pl.DataFrame, lam: float, feats: list[str] | None = None) -> dict:
    """d: BOX, age, share (salary / cap). Returns the frozen model."""
    feats = feats or BOX
    return {"features": feats, "lam": float(lam), "n": d.height,
            **_ridge(_design(d, feats), d["share"].to_numpy(), lam)}


def predict_market(d: pl.DataFrame, f: dict, min_share: float, table: dict[int, float]) -> np.ndarray:
    """Share of the cap for each row (BOX, age, years); NaN where a stat is missing."""
    years = d["years"].cast(pl.Float64).fill_null(0).to_numpy()
    return np.clip(_apply(_design(d, f["features"]), f), min_share, max_share(years, table))


def cv(d: pl.DataFrame, lam: float, min_share: float, table: dict[int, float], folds: int = 10,
       repeats: int = 20, seed: int = 0) -> dict:
    """Repeated k-fold: the full model against points + age, on players left out. r2 and mean miss (share of cap) of
    each, and `wins` = in how many repeats the full model's squared error was smaller."""
    y, out, wins = d["share"].to_numpy(), {}, 0
    rng = np.random.default_rng(seed)
    acc = {"full": [], "points": []}
    for _ in range(repeats):
        idx, pred = rng.permutation(d.height), {k: np.empty(d.height) for k in acc}
        for part in np.array_split(idx, folds):
            tr, te = d[np.setdiff1d(idx, part)], d[part]
            for name, feats in (("full", BOX), ("points", ["pts_pg"])):
                pred[name][part] = predict_market(te, fit_market(tr, lam, feats), min_share, table)
        for k, p in pred.items():
            acc[k].append((float(np.mean((p - y) ** 2)), float(np.mean(np.abs(p - y)))))
        wins += acc["full"][-1][0] < acc["points"][-1][0]
    for k, v in acc.items():
        mse, mae = np.mean(v, axis=0)
        out[k] = {"r2": float(1 - mse / np.var(y)), "mae": float(mae)}
    return out | {"wins": int(wins), "repeats": repeats, "n": d.height}


def blend_seasons(cur: pl.DataFrame, prev: pl.DataFrame, w_cur: float, w_prev: float, season_games: int
                  ) -> pl.DataFrame:
    """Per-game stats a team would look at today: this season's and last season's games, a game this season counting
    w_cur and last season w_prev. Both frames: player_id, games, team_games (this season's only in cur) and per-game
    stats. games = the larger of last season's and this season's at an 82-game pace, blended the same way."""
    stats = [c for c in BOX if c != "games"]
    c = cur.select("player_id", *[pl.col(s).cast(pl.Float64) for s in stats], pl.col("games").cast(pl.Float64),
                   (pl.col("games") / pl.col("team_games") * season_games).cast(pl.Float64).alias("pace"))
    p = prev.select("player_id", *[pl.col(s).cast(pl.Float64).alias(f"{s}_p") for s in stats],
                    pl.col("games").cast(pl.Float64).alias("games_p"))
    j = c.join(p, on="player_id", how="left").with_columns(pl.col("games_p").fill_null(0.0))
    wc, wp = w_cur * pl.col("games"), w_prev * pl.col("games_p")
    return j.select("player_id", *[((wc * pl.col(s) + wp * pl.col(f"{s}_p").fill_null(0.0)) / (wc + wp)).alias(s)
                                   for s in stats],
                    pl.when(pl.col("games_p") > 0).then((w_cur * pl.col("pace") + w_prev * pl.col("games_p"))
                                                        / (w_cur + w_prev)).otherwise(pl.col("pace")).alias("games"))
