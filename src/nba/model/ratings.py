"""Team ratings from game results (M1): adjusted for opponents and recency, with a carry-over prior.

For a rating as of date d, every final game before d enters a weighted ridge on margin per 100 possessions:
    y_g   = 100 (pts_home - pts_away) / poss_g - home - b2b * (b2b_away - b2b_home)     (fixed offsets, per 100)
    y_g   = r_home - r_away + e
    w_g   = 0.5 ** (age_days / half_life)                                               (1 when half_life is None)
    r     = argmin  sum_g w_g (y_g - r_home + r_away)^2 + lambda * sum_t (r_t - prior_t)^2
    prior = carryover x last season's final rating (centred), else 0
lambda is in games: with no recency weights a team with g games ends up roughly g / (g + lambda) of the way from
its prior to its opponent-adjusted margin, the same shape as the season sim's g / (g + regress_games).
poss_g = mean of both teams' FGA + 0.44 FTA - OREB + TOV.

Preseason prior (S22, game_ratings.preseason_weight > 0): prior = carryover x last season's rating
    + preseason_weight x P, where P is the opening roster's strength from last season (`preseason_ratings`):
    P(team) = 5 x sum_i x_i m_i / sum_i m_i - league mean,  x_i = last season's RAPM (o + d) + age-curve change
    (win_drivers.yaml surplus.aging), m_i = last season's minutes per game (unknowns as team_strength).

`current_method` rebuilds the published rating (net x g/(g+20) + 15% last-10 margin, sim.team_ratings) from the
same game results, so both can be scored on a season with no snapshots (2025-26). `walk_forward` predicts every
game from games before its day; `score` reports log loss, Brier, picks right, margin RMSE and calibration.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import polars as pl

from nba import paths
from nba.config import GameRatings, TeamOutlook, TeamStrength


def _phi(x: np.ndarray) -> np.ndarray:
    from scipy.special import ndtr
    return ndtr(x)


def game_results(team_rows: pl.DataFrame) -> pl.DataFrame:
    """One row per final game from box-store team rows: home, away, margin, poss, y100, rest and back-to-back."""
    t = team_rows.with_columns(
        (pl.col("fga") + 0.44 * pl.col("fta") - pl.col("oreb") + pl.col("tov")).cast(pl.Float64).alias("_poss"))
    t = t.sort(["team", "game_date"]).with_columns(
        (pl.col("game_date") - pl.col("game_date").shift(1).over("team")).dt.total_days().alias("_rest"))
    h = t.filter(pl.col("home")).select(
        "game_id", "game_date", pl.col("team").alias("home"), pl.col("opp").alias("away"),
        pl.col("pts").alias("pts_home"), pl.col("opp_pts").alias("pts_away"), pl.col("_poss").alias("_ph"),
        pl.col("_rest").alias("rest_home"))
    a = t.filter(~pl.col("home")).select("game_id", pl.col("_poss").alias("_pa"), pl.col("_rest").alias("rest_away"))
    g = h.join(a, on="game_id", how="inner").with_columns(((pl.col("_ph") + pl.col("_pa")) / 2).alias("poss"))
    return g.with_columns(
        (pl.col("pts_home") - pl.col("pts_away")).alias("margin"),
        (100 * (pl.col("pts_home") - pl.col("pts_away")) / pl.col("poss")).alias("y100"),
        (pl.col("rest_home") == 1).fill_null(False).alias("b2b_home"),
        (pl.col("rest_away") == 1).fill_null(False).alias("b2b_away"),
    ).drop("_ph", "_pa").sort(["game_date", "game_id"])


@dataclass
class Fit:
    ratings: dict[str, float]   # per 100 possessions vs an average team
    games: dict[str, int]       # games each team had before the date
    pace: float                 # league possessions per game so far (for margin = rating gap x pace / 100)


def recency_weights(age_days: np.ndarray, half_life: float | None) -> np.ndarray:
    return np.ones_like(age_days, dtype=float) if half_life is None else 0.5 ** (age_days / half_life)


def fit_ratings(games: pl.DataFrame, as_of: dt.date, cfg: GameRatings, *, teams: list[str],
                home: float, b2b: float, prior: dict[str, float] | None = None,
                half_life: float | str | None = "cfg", lam: float | None = None) -> Fit:
    """Ratings from games before `as_of` (see module docstring). `home` and `b2b` are fixed per-100 offsets."""
    hl = cfg.half_life_days if half_life == "cfg" else half_life
    lam = cfg.lambda_games if lam is None else lam
    g = games.filter(pl.col("game_date") < as_of)
    ix = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    p0 = np.array([(prior or {}).get(t, 0.0) for t in teams])
    if g.height == 0:
        return Fit(dict(zip(teams, p0.tolist(), strict=True)), dict.fromkeys(teams, 0), 100.0)
    hi = np.array([ix[x] for x in g["home"].to_list()])
    ai = np.array([ix[x] for x in g["away"].to_list()])
    b2b_diff = g["b2b_away"].cast(float).to_numpy() - g["b2b_home"].cast(float).to_numpy()
    y = g["y100"].to_numpy() - home - b2b * b2b_diff
    age = np.array([(as_of - d).days for d in g["game_date"].to_list()], dtype=float)
    w = recency_weights(age, hl)
    A = np.zeros((n, n))
    rhs = np.zeros(n)
    np.add.at(A, (hi, hi), w)
    np.add.at(A, (ai, ai), w)
    np.add.at(A, (hi, ai), -w)
    np.add.at(A, (ai, hi), -w)
    np.add.at(rhs, hi, w * y)
    np.add.at(rhs, ai, -w * y)
    r = np.linalg.solve(A + lam * np.eye(n), rhs + lam * p0)
    cnt = np.bincount(hi, minlength=n) + np.bincount(ai, minlength=n)
    return Fit(dict(zip(teams, r.tolist(), strict=True)), dict(zip(teams, cnt.tolist(), strict=True)),
               float(g["poss"].mean()))


def current_method(games: pl.DataFrame, as_of: dt.date, outlook: TeamOutlook, teams: list[str]) -> Fit:
    """The published rating (sim.team_ratings) from game results: net per 100 x g/(g+k) + f x last-10 margin."""
    g = games.filter(pl.col("game_date") < as_of)
    long = pl.concat([
        g.select("game_date", pl.col("home").alias("team"), pl.col("margin").alias("m"), "poss"),
        g.select("game_date", pl.col("away").alias("team"), (-pl.col("margin")).alias("m"), "poss")])
    agg = long.sort("game_date").group_by("team").agg(
        pl.len().alias("g"), (100 * pl.col("m").sum() / pl.col("poss").sum()).alias("net"),
        pl.col("m").tail(10).mean().alias("l10"))
    d = {r["team"]: r for r in agg.iter_rows(named=True)}
    out, cnt = {}, {}
    for t in teams:
        r = d.get(t)
        gi = float(r["g"]) if r else 0.0
        net, l10 = (r["net"], r["l10"]) if r else (0.0, 0.0)
        g10 = min(gi, 10.0)
        season = net * gi / (gi + outlook.regress_games)
        recent = l10 * g10 / (g10 + outlook.regress_games)
        out[t] = (1 - outlook.recent_form_weight) * season + outlook.recent_form_weight * recent
        cnt[t] = int(gi)
    return Fit(out, cnt, float(g["poss"].mean()) if g.height else 100.0)


def walk_forward(games: pl.DataFrame, rate: Callable[[dt.date], Fit], *, home_pts: float, b2b_pts: float,
                 start: dt.date | None = None, end: dt.date | None = None) -> pl.DataFrame:
    """Predict each game from a rating fitted on games before its day: margin (points, home view)."""
    days = sorted(d for d in games["game_date"].unique().to_list()
                  if (start is None or d >= start) and (end is None or d < end))
    rows = []
    for d in days:
        f = rate(d)
        for r in games.filter(pl.col("game_date") == d).iter_rows(named=True):
            m = (f.ratings[r["home"]] - f.ratings[r["away"]]) * f.pace / 100 + home_pts \
                - b2b_pts * (float(r["b2b_home"]) - float(r["b2b_away"]))
            rows.append({"game_id": r["game_id"], "game_date": d, "home": r["home"], "away": r["away"],
                         "pred": m, "margin": r["margin"], "min_games": min(f.games[r["home"]], f.games[r["away"]])})
    return pl.DataFrame(rows, schema={"game_id": pl.Utf8, "game_date": pl.Date, "home": pl.Utf8, "away": pl.Utf8,
                                      "pred": pl.Float64, "margin": pl.Int64, "min_games": pl.Int64})


def score(pred: np.ndarray, margin: np.ndarray, sd: float) -> dict:
    """Log loss, Brier, picks right and margin RMSE of margin predictions (P(home) = Phi(pred / sd))."""
    y = (margin > 0).astype(float)
    p = np.clip(_phi(pred / sd), 1e-6, 1 - 1e-6)
    return {"n": int(y.size), "logloss": float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))),
            "brier": float(np.mean((p - y) ** 2)), "accuracy": float(np.mean((pred > 0) == (y == 1))),
            "rmse": float(math.sqrt(np.mean((margin - pred) ** 2)))}


SD_GRID = np.arange(9.0, 17.01, 0.25)


def best_sd(pred: np.ndarray, margin: np.ndarray, grid=SD_GRID) -> float:
    """Margin SD with the lowest log loss for these predictions."""
    return float(min(grid, key=lambda s: score(pred, margin, s)["logloss"]))


def calibration(pred: np.ndarray, margin: np.ndarray, sd: float) -> list[dict]:
    p = _phi(pred / sd)
    fav = np.maximum(p, 1 - p)
    won = np.where(p >= 0.5, margin > 0, margin < 0).astype(float)
    out = []
    for lo, hi in ((0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 1.01)):
        sel = (fav >= lo) & (fav < hi)
        out.append({"bin": f"{lo:.0%}–{min(hi, 1):.0%}", "n": int(sel.sum()),
                    "pred": float(fav[sel].mean()) if sel.any() else None,
                    "won": float(won[sel].mean()) if sel.any() else None})
    return out


def final_ratings(games: pl.DataFrame, cfg: GameRatings, *, home: float, b2b: float) -> dict[str, float]:
    """A season's end-of-season ratings (the carry-over prior for the next season), centred on zero."""
    teams = sorted(set(games["home"].to_list()) | set(games["away"].to_list()))
    end = games["game_date"].max() + dt.timedelta(days=1)
    r = fit_ratings(games, end, cfg, teams=teams, home=home, b2b=b2b).ratings
    mean = float(np.mean(list(r.values())))
    return {t: v - mean for t, v in r.items()}


def fit_home_b2b(games: pl.DataFrame, lam: float = 1.0) -> tuple[float, float, float, float]:
    """(home edge, back-to-back effect, their SEs) per 100 from a full season: one ridge with free team ratings."""
    teams = sorted(set(games["home"].to_list()) | set(games["away"].to_list()))
    ix = {t: i for i, t in enumerate(teams)}
    n = len(teams)
    X = np.zeros((games.height, n + 2))
    X[np.arange(games.height), [ix[x] for x in games["home"].to_list()]] = 1.0
    X[np.arange(games.height), [ix[x] for x in games["away"].to_list()]] = -1.0
    X[:, n] = 1.0
    X[:, n + 1] = games["b2b_away"].cast(float).to_numpy() - games["b2b_home"].cast(float).to_numpy()
    y = games["y100"].to_numpy()
    P = np.diag([lam] * n + [1e-9, 1e-9])
    XtX = X.T @ X + P
    b = np.linalg.solve(XtX, X.T @ y)
    resid = y - X @ b
    cov = np.linalg.inv(XtX) * float(resid.var())
    return float(b[n]), float(b[n + 1]), float(math.sqrt(cov[n, n])), float(math.sqrt(cov[n + 1, n + 1]))


def prev_games_path(season: str):
    return paths.data_dir() / "ref" / f"games_{season}.parquet"


def load_prev_games(season: str | None) -> pl.DataFrame | None:
    """Last season's team-game rows (data/ref/games_<season>.parquet, `nba games pull-prev`), or None."""
    if not season:
        return None
    f = prev_games_path(season)
    return pl.read_parquet(f) if f.exists() else None


def preseason_ratings(roster: pl.DataFrame, prev: pl.DataFrame, rapm_prior: pl.DataFrame | None,
                      aging: dict | None, cfg: TeamStrength) -> dict[str, float]:
    """{team: preseason strength, centred} from roster (player_id, team, age), prev (player_id, mp_pg) and last
    season's RAPM (player_id, o, d). A player missing from prev gets default_min, one missing RAPM unknown_impact."""
    from nba.model.strength import team_strength
    from nba.model.surplus import age_change
    r = roster.join(prev.select(pl.col("player_id").cast(pl.Int64), pl.col("mp_pg").cast(pl.Float64)),
                    on="player_id", how="left")
    if rapm_prior is not None:
        r = r.join(rapm_prior.select(pl.col("player_id").cast(pl.Int64), (pl.col("o") + pl.col("d")).alias("x")),
                   on="player_id", how="left")
    else:
        r = r.with_columns(pl.lit(None, dtype=pl.Float64).alias("x"))
    if aging is not None:
        r = r.with_columns(pl.when(pl.col("x").is_not_null() & pl.col("age").is_not_null())
                           .then(pl.col("x") + age_change(pl.col("age"), aging)).otherwise(pl.col("x")).alias("x"))
    raw = {t: team_strength(g["x"].to_list(), g["mp_pg"].to_list(), cfg)
           for (t,), g in r.group_by("team")}
    mean = float(np.mean(list(raw.values()))) if raw else 0.0
    return {t: v - mean for t, v in raw.items()}


def opening_roster(box_players: pl.DataFrame, first_day: dt.date, days: int) -> pl.DataFrame:
    """player_id, team: each player's team in his first game, for players seen in the season's first `days` days
    (the opening rosters; published before tip-off, so no performance look-ahead)."""
    b = box_players.filter(pl.col("player_id").is_not_null()
                           & (pl.col("game_date") < first_day + dt.timedelta(days=days)))
    return b.sort("game_date").group_by("player_id").agg(pl.col("team").first()).select(
        pl.col("player_id").cast(pl.Int64), "team")


def load_preseason(box_players: pl.DataFrame, players: pl.DataFrame, first_day: dt.date,
                   cfg: TeamStrength, *, days: int) -> dict[str, float] | None:
    """preseason_ratings from the committed ref files (last season's minutes and RAPM, the age curve), the opening
    rosters from the box store and ages from a snapshot's players. None when the ref files are missing."""
    from nba.model.surplus import prev_totals
    from nba.model.wins_data import load_surplus, prev_players_path
    ref = paths.data_dir() / "ref"
    if not prev_players_path().exists() or not (ref / "crosswalk_bbref.parquet").exists():
        return None
    prev = prev_totals(pl.read_parquet(prev_players_path()), pl.read_parquet(ref / "crosswalk_bbref.parquet"))
    rp = pl.read_parquet(ref / "rapm_prior.parquet") if (ref / "rapm_prior.parquet").exists() else None
    ages = players.filter(pl.col("player_id").is_not_null()).select(
        pl.col("player_id").cast(pl.Int64), pl.col("age").cast(pl.Float64)) if "age" in players.columns else None
    roster = opening_roster(box_players, first_day, days)
    roster = roster.join(ages, on="player_id", how="left") if ages is not None else \
        roster.with_columns(pl.lit(None, dtype=pl.Float64).alias("age"))
    if roster.height == 0:
        return None
    return preseason_ratings(roster, prev, rp, (load_surplus() or {}).get("aging"), cfg)


def season_prior(last: dict[str, float] | None, pre: dict[str, float] | None, teams: list[str], cfg: GameRatings
                 ) -> dict[str, float] | None:
    """The ridge prior: carryover x last season's rating + preseason_weight x preseason strength."""
    if not last and not pre:
        return None
    use_pre = pre is not None and cfg.preseason_weight > 0
    return {t: cfg.carryover * (last or {}).get(t, 0.0) + (cfg.preseason_weight * pre.get(t, 0.0) if use_pre else 0.0)
            for t in teams}


def live_ratings(team_rows: pl.DataFrame, teams: list[str], through: dt.date, cfg: GameRatings, *, home: float,
                 b2b: float, prev_rows: pl.DataFrame | None, preseason: dict[str, float] | None = None
                 ) -> dict[str, float]:
    """Ratings with stats through `through`: this season's box store + the season prior (`season_prior`)."""
    games = game_results(team_rows)
    names = sorted(set(teams) | set(games["home"].to_list()) | set(games["away"].to_list()))
    last = final_ratings(game_results(prev_rows), cfg, home=home, b2b=b2b) \
        if prev_rows is not None and cfg.carryover > 0 else None
    prior = season_prior(last, preseason, names, cfg)
    fit = fit_ratings(games, through + dt.timedelta(days=1), cfg, teams=names, home=home, b2b=b2b, prior=prior)
    return {t: fit.ratings[t] for t in teams if t in fit.ratings}
