"""Win drivers: which team stats produce net rating, and what each is worth in wins (W2 of
plans/win_drivers_moneyball.md).

Target: net rating (points per 100 possessions). Features: Dean Oliver's four factors on both ends, each as the
team's value minus that season's league average (so eras compare fairly). Points scored/allowed, ORtg, DRtg, MOV
and SRS are left out on purpose: they are the target restated.

Definitions (counts -> factors), identical for every season and for this season's ESPN box store:
  possessions  = 0.5 x (team + opponent) of FGA + 0.44 FTA - ORB + TOV
  eFG%   = (FG + 0.5 3P) / FGA            TOV% = TOV / (FGA + 0.44 FTA + TOV)
  ORB%   = ORB / (ORB + opp DRB)          FT rate = FT / FGA (made free throws per shot)
  defense: opp eFG%, opp TOV%, DRB% = DRB / (DRB + opp ORB), opp FT rate
Models: OLS (the published prices), ridge, lasso and gradient boosting as checks; leave-one-season-out and
forward-chaining validation; VIF; Shapley R² shares; rolling-era prices; wins per point of net rating.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

import numpy as np
import polars as pl

OFFENSE = ["efg_pct", "tov_pct", "orb_pct", "ftr"]
DEFENSE = ["opp_efg_pct", "opp_tov_pct", "drb_pct", "opp_ftr"]
FACTORS = OFFENSE + DEFENSE
STYLE = ["fg3a_rate", "fta_rate", "pace", "opp_fg3a_rate"]
LABELS = {"efg_pct": "Shooting (eFG%)", "tov_pct": "Turnovers (TOV%)", "orb_pct": "Offensive rebounding (ORB%)",
          "ftr": "Free throws (FT/FGA)", "opp_efg_pct": "Opponent shooting (opp eFG%)",
          "opp_tov_pct": "Forcing turnovers (opp TOV%)", "drb_pct": "Defensive rebounding (DRB%)",
          "opp_ftr": "Opponent free throws (opp FT/FGA)", "fg3a_rate": "3-point attempt rate",
          "fta_rate": "Free-throw attempt rate", "pace": "Pace", "opp_fg3a_rate": "Opponent 3-point attempt rate"}
# Dean Oliver's weights (Basketball on Paper): shooting 40%, turnovers 25%, rebounding 20%, free throws 15%.
OLIVER = {"efg_pct": 0.40, "tov_pct": -0.25, "orb_pct": 0.20, "ftr": 0.15,
          "opp_efg_pct": -0.40, "opp_tov_pct": 0.25, "drb_pct": 0.20, "opp_ftr": -0.15}


def _c(name: str) -> pl.Expr:
    return pl.col(name).cast(pl.Float64)


def team_factors(counts: pl.DataFrame) -> pl.DataFrame:
    """Box totals (team + opp_ columns; `mp` = team minutes, optional) -> factors, ratings, record, style."""
    poss_t = _c("fga") + 0.44 * _c("fta") - _c("orb") + _c("tov")
    poss_o = _c("opp_fga") + 0.44 * _c("opp_fta") - _c("opp_orb") + _c("opp_tov")
    df = counts.with_columns(poss=0.5 * (poss_t + poss_o))
    out = df.with_columns(
        ortg=100 * _c("pts") / pl.col("poss"), drtg=100 * _c("opp_pts") / pl.col("poss"),
        efg_pct=(_c("fg") + 0.5 * _c("fg3")) / _c("fga"),
        tov_pct=_c("tov") / (_c("fga") + 0.44 * _c("fta") + _c("tov")),
        orb_pct=_c("orb") / (_c("orb") + _c("opp_drb")), ftr=_c("ft") / _c("fga"),
        opp_efg_pct=(_c("opp_fg") + 0.5 * _c("opp_fg3")) / _c("opp_fga"),
        opp_tov_pct=_c("opp_tov") / (_c("opp_fga") + 0.44 * _c("opp_fta") + _c("opp_tov")),
        drb_pct=_c("drb") / (_c("drb") + _c("opp_orb")), opp_ftr=_c("opp_ft") / _c("opp_fga"),
        fg3a_rate=_c("fg3a") / _c("fga"), fta_rate=_c("fta") / _c("fga"),
        opp_fg3a_rate=_c("opp_fg3a") / _c("opp_fga"),
        win_pct=_c("w") / (_c("w") + _c("l")),
    ).with_columns(net_rtg=pl.col("ortg") - pl.col("drtg"), wins82=82 * pl.col("win_pct"))
    if "mp" in out.columns:
        out = out.with_columns(pace=pl.when(_c("mp") > 0).then(48 * pl.col("poss") / (_c("mp") / 5)))
    else:
        out = out.with_columns(pace=pl.lit(None, pl.Float64))
    return out


def league_relative(df: pl.DataFrame, cols: list[str] | None = None, by: str = "season") -> pl.DataFrame:
    """Adds d_<col> = col minus the season's mean over teams."""
    cols = [c for c in (cols or FACTORS + STYLE) if c in df.columns]
    return df.with_columns([(pl.col(c) - pl.col(c).mean().over(by)).alias(f"d_{c}") for c in cols])


def team_counts_from_box(teams_box: pl.DataFrame, season: int) -> pl.DataFrame:
    """ESPN team box rows (one per team-game) -> season totals per team with opponent totals and W/L, in the
    same columns as ingest/team_history.py."""
    t = teams_box.select(
        "game_id", "team", "win", pl.col("q").list.len().alias("periods"),
        *[pl.col(a).alias(b) for a, b in [("fgm", "fg"), ("fga", "fga"), ("fg3m", "fg3"), ("fg3a", "fg3a"),
                                          ("ftm", "ft"), ("fta", "fta"), ("oreb", "orb"), ("dreb", "drb"),
                                          ("ast", "ast"), ("stl", "stl"), ("blk", "blk"), ("tov", "tov"),
                                          ("pf", "pf"), ("pts", "pts")]])
    stats = ["fg", "fga", "fg3", "fg3a", "ft", "fta", "orb", "drb", "ast", "stl", "blk", "tov", "pf", "pts"]
    opp = t.select("game_id", pl.col("team").alias("opp_team"), *[pl.col(c).alias(f"opp_{c}") for c in stats])
    g = t.join(opp, on="game_id").filter(pl.col("team") != pl.col("opp_team"))
    g = g.with_columns(mp=(240 + 25 * (pl.col("periods") - 4).clip(lower_bound=0)).cast(pl.Float64))
    return (g.group_by("team").agg(
        pl.len().cast(pl.Float64).alias("g"), pl.col("win").cast(pl.Float64).sum().alias("w"),
        (~pl.col("win")).cast(pl.Float64).sum().alias("l"), pl.col("mp").sum(),
        *[pl.col(c).cast(pl.Float64).sum() for c in stats], *[pl.col(f"opp_{c}").cast(pl.Float64).sum() for c in stats])
        .with_columns(pl.lit(season).alias("season")).sort("team"))


# ---------------------------------------------------------------- linear algebra helpers (numpy only here)

def ols(X: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """OLS with intercept -> (coefficients incl. intercept first, standard errors, R²)."""
    A = np.column_stack([np.ones(len(y)), X])
    beta, *_ = np.linalg.lstsq(A, y, rcond=None)
    resid = y - A @ beta
    dof = max(len(y) - A.shape[1], 1)
    s2 = resid @ resid / dof
    cov = s2 * np.linalg.pinv(A.T @ A)
    r2 = 1 - (resid @ resid) / ((y - y.mean()) @ (y - y.mean()))
    return beta, np.sqrt(np.diag(cov)), float(r2)


def r2_of(X: np.ndarray, y: np.ndarray) -> float:
    if X.shape[1] == 0:
        return 0.0
    return ols(X, y)[2]


def vif(X: np.ndarray) -> np.ndarray:
    out = np.empty(X.shape[1])
    for j in range(X.shape[1]):
        r2 = r2_of(np.delete(X, j, axis=1), X[:, j])
        out[j] = 1 / (1 - r2) if r2 < 1 else np.inf
    return out


def shapley_r2(X: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Each feature's average gain in R² over all orders it can enter (dominance analysis). Sums to full R²."""
    k = X.shape[1]
    cache: dict[tuple[int, ...], float] = {}

    def r2s(s: tuple[int, ...]) -> float:
        if s not in cache:
            cache[s] = r2_of(X[:, list(s)], y)
        return cache[s]
    from math import comb
    out = np.zeros(k)
    for j in range(k):
        others = [i for i in range(k) if i != j]
        for size in range(k):
            w = 1 / (k * comb(k - 1, size))
            for s in combinations(others, size):
                out[j] += w * (r2s(tuple(sorted((*s, j)))) - r2s(s))
    return out


# ---------------------------------------------------------------- fitting

@dataclass
class WinDrivers:
    features: list[str]
    intercept: float
    coef: dict[str, float]           # net rating points per 1.0 of the factor (fraction units)
    se: dict[str, float]
    sd: dict[str, float]             # team-to-team SD of the league-relative factor
    r2: float
    wins_per_point: float            # wins over 82 games per +1 net rating
    wins_intercept: float
    seasons: tuple[int, int]
    n: int
    extra: dict = field(default_factory=dict)

    def per_sd(self, f: str) -> float:
        return self.coef[f] * self.sd[f]

    def predict(self, df: pl.DataFrame) -> np.ndarray:
        X = np.column_stack([df[f"d_{f}"].cast(pl.Float64).to_numpy() for f in self.features])
        return self.intercept + X @ np.array([self.coef[f] for f in self.features])


def matrix(df: pl.DataFrame, feats: list[str]) -> np.ndarray:
    return np.column_stack([df[f"d_{f}"].cast(pl.Float64).to_numpy() for f in feats])


def fit(df: pl.DataFrame, feats: list[str] | None = None) -> WinDrivers:
    """OLS of net rating on league-relative factors + the wins-per-point line (wins82 on net rating)."""
    feats = feats or FACTORS
    d = df.drop_nulls([f"d_{f}" for f in feats] + ["net_rtg"])
    X, y = matrix(d, feats), d["net_rtg"].to_numpy()
    beta, se, r2 = ols(X, y)
    w = d.drop_nulls("wins82")
    (b0, b1), *_ = ols(w["net_rtg"].to_numpy()[:, None], w["wins82"].to_numpy())
    return WinDrivers(features=feats, intercept=float(beta[0]),
                      coef={f: float(b) for f, b in zip(feats, beta[1:], strict=True)},
                      se={f: float(s) for f, s in zip(feats, se[1:], strict=True)},
                      sd={f: float(X[:, i].std(ddof=1)) for i, f in enumerate(feats)}, r2=r2,
                      wins_per_point=float(b1), wins_intercept=float(b0),
                      seasons=(int(d["season"].min()), int(d["season"].max())), n=d.height)


def _oliver_index(X: np.ndarray, sd: np.ndarray, feats: list[str]) -> np.ndarray:
    return (X / sd) @ np.array([OLIVER.get(f, 0.0) for f in feats])


def _model_preds(name: str, Xtr, ytr, Xte, feats, seed=0) -> np.ndarray:
    if name == "zero":
        return np.zeros(len(Xte))
    if name == "oliver":
        sd = Xtr.std(axis=0, ddof=1)
        itr = _oliver_index(Xtr, sd, feats)
        c = float(itr @ ytr / (itr @ itr))
        return c * _oliver_index(Xte, sd, feats)
    if name == "ols":
        beta, *_ = ols(Xtr, ytr)
        return beta[0] + Xte @ beta[1:]
    from sklearn.linear_model import LassoCV, RidgeCV
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    if name == "ridge":
        m = make_pipeline(StandardScaler(), RidgeCV(alphas=np.logspace(-3, 3, 25)))
    elif name == "lasso":
        m = make_pipeline(StandardScaler(), LassoCV(cv=5, random_state=seed, max_iter=20000))
    elif name == "boost":
        from sklearn.ensemble import HistGradientBoostingRegressor
        m = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_leaf_nodes=15,
                                          min_samples_leaf=20, random_state=seed)
    else:
        raise ValueError(name)
    m.fit(Xtr, ytr)
    return m.predict(Xte)


MODELS = ["zero", "oliver", "ols", "ridge", "lasso", "boost"]


def cross_validate(df: pl.DataFrame, feats: list[str] | None = None, models: list[str] | None = None,
                   forward_min_train: int = 10) -> dict[str, dict[str, float]]:
    """RMSE (net rating points) per model: leave-one-season-out and forward chaining (train on earlier seasons
    only, from `forward_min_train` seasons on)."""
    feats = feats or FACTORS
    models = models or MODELS
    d = df.drop_nulls([f"d_{f}" for f in feats] + ["net_rtg"])
    X, y, s = matrix(d, feats), d["net_rtg"].to_numpy(), d["season"].to_numpy()
    seasons = np.unique(s)
    out: dict[str, dict[str, float]] = {}
    for name in models:
        loso, fwd = np.full(len(y), np.nan), np.full(len(y), np.nan)
        for k, sea in enumerate(seasons):
            te = s == sea
            loso[te] = _model_preds(name, X[~te], y[~te], X[te], feats)
            if k >= forward_min_train:
                tr = s < sea
                fwd[te] = _model_preds(name, X[tr], y[tr], X[te], feats)
        ok = ~np.isnan(fwd)
        out[name] = {"loso_rmse": float(np.sqrt(np.mean((loso - y) ** 2))),
                     "forward_rmse": float(np.sqrt(np.mean((fwd[ok] - y[ok]) ** 2))) if ok.any() else float("nan")}
    return out


def permutation_importance_loso(df: pl.DataFrame, feats: list[str] | None = None, repeats: int = 5,
                                seed: int = 0) -> dict[str, float]:
    """Gradient boosting, leave-one-season-out: mean rise in held-out MSE when one factor is shuffled."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.inspection import permutation_importance
    feats = feats or FACTORS
    d = df.drop_nulls([f"d_{f}" for f in feats] + ["net_rtg"])
    X, y, s = matrix(d, feats), d["net_rtg"].to_numpy(), d["season"].to_numpy()
    tot = np.zeros(len(feats))
    seasons = np.unique(s)
    for sea in seasons:
        te = s == sea
        m = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=20,
                                          random_state=seed).fit(X[~te], y[~te])
        r = permutation_importance(m, X[te], y[te], n_repeats=repeats, random_state=seed,
                                   scoring="neg_mean_squared_error")
        tot += r.importances_mean
    return {f: float(v / len(seasons)) for f, v in zip(feats, tot, strict=True)}


def era_prices(df: pl.DataFrame, window: int = 5, feats: list[str] | None = None) -> pl.DataFrame:
    """OLS on rolling windows of `window` seasons: net rating points per 1 SD (SD within the window)."""
    feats = feats or FACTORS
    seasons = sorted(df["season"].unique().to_list())
    rows = []
    for i in range(len(seasons) - window + 1):
        span = seasons[i:i + window]
        d = df.filter(pl.col("season").is_in(span)).drop_nulls([f"d_{f}" for f in feats] + ["net_rtg"])
        X = matrix(d, feats)
        beta, _, r2 = ols(X, d["net_rtg"].to_numpy())
        rows.append({"season_end": span[-1], "r2": r2,
                     **{f: float(b * X[:, j].std(ddof=1)) for j, (f, b) in enumerate(zip(feats, beta[1:],
                                                                                         strict=True))}})
    return pl.DataFrame(rows)


def in_season_check(teams_box: pl.DataFrame, split: object, model: WinDrivers) -> dict[str, float]:
    """This season: do first-half factors (priced by the historical model) predict second-half margin per game
    better than first-half record or first-half margin? Returns correlations with second-half margin."""
    b = teams_box.with_columns(pl.col("game_date").cast(pl.Date))
    h1, h2 = b.filter(pl.col("game_date") <= split), b.filter(pl.col("game_date") > split)
    f1 = league_relative(team_factors(team_counts_from_box(h1, 0)), FACTORS)
    m1 = h1.group_by("team").agg((pl.col("pts") - pl.col("opp_pts")).mean().alias("m1"),
                                 pl.col("win").cast(pl.Float64).mean().alias("wp1"))
    m2 = h2.group_by("team").agg((pl.col("pts") - pl.col("opp_pts")).mean().alias("m2"))
    j = f1.with_columns(pl.Series("pred", model.predict(f1))).join(m1, on="team").join(m2, on="team")

    def r(a: str) -> float:
        return float(np.corrcoef(j[a].to_numpy(), j["m2"].to_numpy())[0, 1])
    return {"teams": float(j.height), "factors": r("pred"), "record": r("wp1"), "margin": r("m1")}


def to_config(m: WinDrivers) -> dict:
    """Frozen prices for config/win_drivers.yaml (read by the site and the player model)."""
    return {"seasons": list(m.seasons), "n_team_seasons": m.n, "r2": round(m.r2, 4),
            "intercept": round(m.intercept, 4), "wins_per_point": round(m.wins_per_point, 4),
            "wins_intercept": round(m.wins_intercept, 3),
            "prices": {f: {"per_unit": round(m.coef[f], 3), "se": round(m.se[f], 3), "sd": round(m.sd[f], 5),
                           "per_sd": round(m.per_sd(f), 3)} for f in m.features},
            **m.extra}


def from_config(cfg: dict) -> WinDrivers:
    pr = cfg["prices"]
    feats = list(pr)
    return WinDrivers(features=feats, intercept=cfg["intercept"], coef={f: pr[f]["per_unit"] for f in feats},
                      se={f: pr[f]["se"] for f in feats}, sd={f: pr[f]["sd"] for f in feats}, r2=cfg["r2"],
                      wins_per_point=cfg["wins_per_point"], wins_intercept=cfg["wins_intercept"],
                      seasons=tuple(cfg["seasons"]), n=cfg["n_team_seasons"],
                      extra={k: v for k, v in cfg.items() if k in ("shapley", "cv", "importance", "fit_date")})
