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


def fit_formula(train: pl.DataFrame, lam: float, min_minutes: float, folds: int = 10, seed: int = 0,
                boot: int = 200) -> dict:
    """train: season totals (TOTALS) + `o` (RAPM offense) + `poss`. Returns the frozen formula (see module doc);
    `se` = bootstrap standard error of each weight (players resampled `boot` times)."""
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
    rng = np.random.default_rng(seed + 1)
    bs = np.array([ridge(X[i], y[i], w[i], lam)[0] for i in (rng.integers(0, len(y), len(y)) for _ in range(boot))])
    return {"weights": {f: round(float(v), 4) for f, v in zip(FEATURES, b, strict=True)},
            "se": {f: round(float(v), 4) for f, v in zip(FEATURES, bs.std(axis=0, ddof=1), strict=True)},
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


def stat_wins(p: pl.DataFrame, wins_per_point: float, replacement: float) -> pl.DataFrame:
    """Splits pf_wins_pace into the wins each piece adds at full-season pace (they sum to pf_wins_pace):
    w_<feature> and w_defense against a league-average player, w_minutes = what a league-average player adds over
    replacement just by playing these minutes. Needs pf_* columns, min and team_games."""
    k = wins_per_point * pl.col("min") / (48 * pl.col("team_games").cast(pl.Float64))
    return p.with_columns(**{f"w_{f}": k * pl.col(f"pf_{f}") for f in FEATURES}, w_defense=k * pl.col("pf_def"),
                          w_minutes=k * (pl.col("pf_base") - replacement))


def player_drivers(p: pl.DataFrame) -> pl.DataFrame:
    """The piece that adds the most wins and the one that costs the most (stats and defense, from stat_wins), so a
    team page can say why each player helps or hurts: best_piece/best_w and worst_piece/worst_w. A player with no
    piece below zero gets worst_piece null (and no piece above zero gets best_piece null)."""
    pieces = [*FEATURES, "defense"]
    m = p.select(pl.concat_list([pl.col(f"w_{c}").fill_null(0.0) for c in pieces]).alias("_w"))["_w"]
    best = [(pieces[int(np.argmax(w))], float(max(w))) if max(w) > 0 else (None, None) for w in m.to_list()]
    worst = [(pieces[int(np.argmin(w))], float(min(w))) if min(w) < 0 else (None, None) for w in m.to_list()]
    return p.with_columns(best_piece=pl.Series([b[0] for b in best], dtype=pl.Utf8),
                          best_w=pl.Series([b[1] for b in best], dtype=pl.Float64),
                          worst_piece=pl.Series([b[0] for b in worst], dtype=pl.Utf8),
                          worst_w=pl.Series([b[1] for b in worst], dtype=pl.Float64))


def team_wins_check(p: pl.DataFrame, teams: pl.DataFrame, wins_per_point: float, wins_intercept: float,
                    games: int = 82) -> tuple[pl.DataFrame, float]:
    """Team net rating from its players: sum of (rating - league average) x on-court share (shares sum to 5),
    turned into wins at full-season pace, against the team's real win pace. Returns (table, r)."""
    q = p.drop_nulls(["pf_rating", "min", "team_games"]).filter(pl.col("min") > 0)
    lg = float((q["pf_rating"] * q["min"]).sum() / q["min"].sum())
    t = q.group_by("team").agg(
        ((pl.col("pf_rating") - lg) * pl.col("min") / (48 * pl.col("team_games").cast(pl.Float64))).sum()
        .alias("pred_net"))
    t = t.with_columns(pred_wins=wins_intercept + wins_per_point * pl.col("pred_net")).join(
        teams.select("team", (pl.col("win_pct").cast(pl.Float64) * games).alias("actual_wins")), on="team")
    r = float(np.corrcoef(t["pred_wins"].to_numpy(), t["actual_wins"].to_numpy())[0, 1]) if t.height > 2 else np.nan
    return t.sort("pred_wins", descending=True), r


def position_filter(p: pl.DataFrame, star: dict, match: str = "overlap") -> pl.Expr:
    """Who may stand in for a star by position. overlap: shares at least one listed position with the star
    ("G-F" shares with G, F, G-F, F-G, F-C); group: same G/F/C group; any: no rule. A star with no listed
    position gets no rule; a candidate with none never matches a rule."""
    if match == "any":
        return pl.lit(True)
    if match == "group":
        g = star.get("pos_group")
        return pl.lit(True) if not g or "pos_group" not in p.columns else pl.col("pos_group") == g
    if match != "overlap":
        raise ValueError(f"unknown position match {match!r} (overlap | group | any)")
    pos = star.get("position")
    if not pos or "position" not in p.columns:
        return pl.lit(True)
    mine = set(pos.split("-"))
    return pl.col("position").str.split("-").list.eval(pl.element().is_in(list(mine))).list.any().fill_null(False)


def replace_star(p: pl.DataFrame, star_id: int, n: int = 3, match: str = "any") -> list[dict]:
    """The movie's 'replace him in the aggregate': the cheapest one or two players (not on the star's team, both
    with salary and positive wins pace, each matching the star's position under `match`, see position_filter)
    whose wins above replacement add up to at least the star's, for less money. Wins above replacement add, so
    two 5-win players replace a 10-win star if their minutes come from the bench. Returns up to n combos, cheapest
    first: {"ids", "names", "teams", "pos", "wins", "salary"}."""
    s = p.filter(pl.col("player_id") == star_id).row(0, named=True)
    w0, s0 = s["pf_wins_pace"], s["salary"]
    c = p.filter((pl.col("player_id") != star_id) & (pl.col("team") != s["team"]) & pl.col("salary").is_not_null()
                 & (pl.col("pf_wins_pace") > 0) & position_filter(p, s, match))
    c = c.select("player_id", "name", "team", "pf_wins_pace", pl.col("salary").cast(pl.Float64),
                 (pl.col("position") if "position" in c.columns else pl.lit(None, pl.String)).alias("position"))
    if w0 is None or s0 is None or c.is_empty():
        return []
    ids, w, sal = c["player_id"].to_numpy(), c["pf_wins_pace"].to_numpy(), c["salary"].to_numpy()
    out = [((sal[i],), (i,)) for i in np.flatnonzero((w >= w0) & (sal < s0))]
    i, j = np.triu_indices(len(w), 1)
    ok = (w[i] + w[j] >= w0) & (sal[i] + sal[j] < s0)
    out += [((sal[a] + sal[b],), (a, b)) for a, b in zip(i[ok], j[ok], strict=True)]
    out.sort(key=lambda x: x[0][0])
    names, teams, pos = c["name"].to_list(), c["team"].to_list(), c["position"].to_list()
    return [{"ids": [int(ids[k]) for k in ks], "names": [names[k] for k in ks], "teams": [teams[k] for k in ks],
             "pos": [pos[k] for k in ks], "wins": float(sum(w[k] for k in ks)), "salary": float(tot[0])}
            for tot, ks in out[:n]]
