"""The Moneyball player formula: a box-score formula fitted to last season's RAPM offense (SPM style).

Owner choices (2026-12-16): a new fitted formula scores players; defense comes from RAPM D (on-court results).

Features are per 36 minutes, from a season's totals:
  scoring  = (PTS - 2 x lgTS x TSA) x 36 / MIN    points above league-average shooting, TSA = FGA + 0.44 FTA
  volume   = TSA x 36 / MIN                         shot attempts
  ast36, tov36, orb36, fg3a36                       assists, turnovers, offensive rebounds, 3-point attempts
Weighted ridge (weights = RAPM possessions, penalty lambda) of RAPM O on the features, players with enough minutes.

Applied to a season, each player's offense rating is written so it reads like a whiteboard:
  off = base + sum_f w_f x (x_f - league_f)
with league_f the league-average per-36 rate this season (total x 36 / total minutes) and base the rating of a
player who is exactly league average in every stat. Each term w_f x (x_f - league_f) is that stat's contribution.
Rating = off + RAPM D (net points per 100 possessions on court). Wins at full-season pace (as factor_value.py):
  wins_pace = wins_per_point x (rating - replacement) x MIN / (48 x team games)
and worth = minimum salary + max(wins_pace, 0) x the league price of a win on this scale (money.market_rate).
"""

from __future__ import annotations

import numpy as np
import polars as pl

FEATURES = ["scoring", "volume", "ast36", "tov36", "orb36", "fg3a36"]
LABELS = {"scoring": "Points above league-average shooting", "volume": "Shot attempts", "ast36": "Assists",
          "tov36": "Turnovers", "orb36": "Offensive rebounds", "fg3a36": "3-point attempts", "defense": "Defense"}
TOTALS = ["min", "fga", "fta", "pts", "ast", "tov", "orb", "fg3a"]


def league_ts(tot: pl.DataFrame) -> float:
    """League true-shooting rate from season totals: PTS / (2 x (FGA + 0.44 FTA))."""
    return float(tot["pts"].sum() / (2 * (tot["fga"] + 0.44 * tot["fta"]).sum()))


def per36(tot: pl.DataFrame, lg_ts: float) -> pl.DataFrame:
    """Adds the formula's per-36 features (null for zero minutes)."""
    def c(x):
        return pl.col(x).cast(pl.Float64)
    k = 36 / pl.when(c("min") > 0).then(c("min"))
    tsa = c("fga") + 0.44 * c("fta")
    return tot.with_columns(scoring=(c("pts") - 2 * lg_ts * tsa) * k, volume=tsa * k, ast36=c("ast") * k,
                            tov36=c("tov") * k, orb36=c("orb") * k, fg3a36=c("fg3a") * k)


def ridge(X: np.ndarray, y: np.ndarray, w: np.ndarray, lam: float) -> tuple[np.ndarray, float, np.ndarray]:
    """Weighted ridge on centered data (the intercept is not penalized). Returns (coef, intercept, weighted means)."""
    xm = np.average(X, axis=0, weights=w)
    ym = float(np.average(y, weights=w))
    xc = X - xm
    ww = w / w.mean()
    b = np.linalg.solve(xc.T @ (xc * ww[:, None]) + lam * np.eye(X.shape[1]), xc.T @ (ww * (y - ym)))
    return b, ym - float(xm @ b), xm


def fit_formula(train: pl.DataFrame, lam: float, min_minutes: float, folds: int = 10, seed: int = 0) -> dict:
    """train: season totals (TOTALS) + `o` (RAPM offense) + `poss`. Returns the frozen formula (see module doc)."""
    lg = league_ts(train)
    d = per36(train, lg).filter(pl.col("min") >= min_minutes).drop_nulls([*FEATURES, "o", "poss"])
    X, y, w = d.select(FEATURES).to_numpy(), d["o"].to_numpy(), d["poss"].cast(pl.Float64).to_numpy()
    idx = np.random.default_rng(seed).permutation(len(y))
    pred = np.empty(len(y))
    for f in np.array_split(idx, folds):
        tr = np.setdiff1d(idx, f)
        b, a, _ = ridge(X[tr], y[tr], w[tr], lam)
        pred[f] = a + X[f] @ b
    b, a, xm = ridge(X, y, w, lam)
    return {"weights": {f: round(float(v), 4) for f, v in zip(FEATURES, b, strict=True)},
            "train_means": {f: round(float(v), 4) for f, v in zip(FEATURES, xm, strict=True)},
            "base": round(float(a + xm @ b), 4), "lg_ts": round(lg, 4), "n": len(y),
            "cv_r": round(float(np.corrcoef(pred, y)[0, 1]), 3), "lam": lam, "min_minutes": min_minutes}


def box_totals(box_players: pl.DataFrame) -> pl.DataFrame:
    """ESPN box rows -> season totals per player (all teams) with the formula's columns, minutes > 0."""
    p = box_players.filter(~pl.col("dnp").fill_null(True) & (pl.col("min").fill_null(0) > 0)
                           & pl.col("player_id").is_not_null())
    cols = {"min": "min", "fga": "fga", "fta": "fta", "pts": "pts", "ast": "ast", "tov": "tov", "oreb": "orb",
            "fg3a": "fg3a"}
    return p.group_by("player_id").agg(*[pl.col(a).cast(pl.Float64).sum().alias(b) for a, b in cols.items()])


def apply_formula(tot: pl.DataFrame, f: dict) -> tuple[pl.DataFrame, dict]:
    """Adds pf_<feature> contributions, pf_base and pf_off. Returns (table, league per-36 averages this season)."""
    lg = league_ts(tot)
    t = per36(tot, lg)
    mins = tot["min"].cast(pl.Float64).sum()
    league = {"scoring": 0.0, "volume": float((tot["fga"] + 0.44 * tot["fta"]).sum() * 36 / mins),
              "ast36": float(tot["ast"].sum() * 36 / mins), "tov36": float(tot["tov"].sum() * 36 / mins),
              "orb36": float(tot["orb"].sum() * 36 / mins), "fg3a36": float(tot["fg3a"].sum() * 36 / mins)}
    w, tm = f["weights"], f["train_means"]
    base = f["base"] + sum(w[k] * (league[k] - tm[k]) for k in FEATURES)
    t = t.with_columns(pf_base=pl.lit(base), **{f"pf_{k}": w[k] * (pl.col(k) - league[k]) for k in FEATURES})
    return t.with_columns(pf_off=pl.col("pf_base") + pl.sum_horizontal([f"pf_{k}" for k in FEATURES])), \
        league | {"lg_ts": lg, "base": base}


def add_formula_value(players: pl.DataFrame, box_players: pl.DataFrame, f: dict, wins_per_point: float,
                      top_n: int, teams: pl.DataFrame | None = None) -> tuple[pl.DataFrame, dict]:
    """Snapshot players + per-36 stats, pf_* contributions, pf_def (RAPM D), pf_rating, pf_wins_pace.
    Returns (players, info with replacement and league averages)."""
    from nba.model.factor_value import replacement_level
    t, league = apply_formula(box_totals(box_players), f)
    keep = ["player_id", "min", *FEATURES, "pf_base", *[f"pf_{k}" for k in FEATURES], "pf_off"]
    if "team_games" not in players.columns and teams is not None and "games" in teams.columns:
        players = players.join(teams.select("team", pl.col("games").alias("team_games")), on="team", how="left")
    p = players.drop([c for c in keep if c != "player_id"] + ["pf_def", "pf_rating", "pf_wins_pace"],
                     strict=False).join(t.select(keep), on="player_id", how="left")
    rd = pl.col("rapm_d").cast(pl.Float64) if "rapm_d" in p.columns else pl.lit(0.0)
    p = p.with_columns(pf_def=rd.fill_null(0.0)).with_columns(pf_rating=pl.col("pf_off") + pl.col("pf_def"))
    repl = replacement_level(p, "pf_rating", top_n)
    tg = pl.col("team_games").cast(pl.Float64)
    p = p.with_columns(pf_wins_pace=pl.when(tg > 0).then(
        wins_per_point * (pl.col("pf_rating") - repl) * pl.col("min") / (48 * tg)))
    return p, {"replacement": repl, "league": league}


def price_players(p: pl.DataFrame, min_salary: float, usd_per_win: float) -> pl.DataFrame:
    """pf_worth = minimum salary + max(wins pace, 0) x price of a win; pf_surplus = worth - salary."""
    worth = min_salary + pl.col("pf_wins_pace").clip(lower_bound=0) * usd_per_win
    return p.with_columns(pf_worth=worth).with_columns(
        pf_surplus=pl.col("pf_worth") - pl.col("salary").cast(pl.Float64))
