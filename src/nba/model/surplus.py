"""Two-season, age-adjusted player value: the 'most underpaid player' story on money.html.

Owner choices (2026-12-16): this season and last count, this season more; rookie-scale and minimum deals get a
list of their own; ratings are adjusted for age. Since 2026-12-30 the rating is the site's impact rating (the player
formula is one of the robustness versions).

Steps, each in net points per 100 possessions on court:
  1. This season's rating r_now = the impact blend (impact_ensemble). The blend has no history, so last season's
     r_last is rebuilt from last season's BPM and RAPM with the weights that best rebuild this season's blend
     (fit_rating_map: impact = a + b BPM + c RAPM).
  2. Blend with shrinkage. A minute this season counts w_c, a minute last season w_p; k minutes of a typical
     player (rating r0) are added to every player, so a small sample stays close to r0:
       talent = (w_c m_c r_now + w_p m_p r_last + k r0) / (w_c m_c + w_p m_p + k)
     k and r0 are fitted (fit_shrink): last season's rating, shrunk, predicting this season's (minutes-weighted), both
     rebuilt from BPM and RAPM so neither season's rating contains the other.
  3. Age: talent + g(age + 1), g = average change in rating entering an age (delta method, fit_aging):
     g(a) = c0 + c1 (a - center) + c2 (a - center)^2, held flat outside `range`. The curve is fitted on BPM, whose
     spread is wider than the blend's, so scale_curve divides it by that ratio.
  4. Wins at this season's minutes pace (as model/money.py): wpp x (value - replacement) x MIN / (48 x team games);
     worth = minimum salary + max(wins, 0) x price of a win; surplus = worth - salary.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from nba.model.player_formula import apply_formula

VALUE_COLS = ["sv_talent", "sv_shrink", "sv_age_adj", "sv_value", "sv_wins", "sv_worth", "sv_surplus"]


def prev_totals(prev: pl.DataFrame, crosswalk: pl.DataFrame) -> pl.DataFrame:
    """BBRef per-game rows of last season -> season totals (per game x games) with NBA player ids and age."""
    def c(x):
        return pl.col(x).cast(pl.Float64)
    xw = crosswalk.select("bbref_id", pl.col("player_id").cast(pl.Int64))
    return prev.with_columns(min=c("mp_pg") * c("g"), fga=c("fga_pg") * c("g"), fta=c("fta_pg") * c("g"),
                             pts=c("pts_pg") * c("g"), ast=c("ast_pg") * c("g"), tov=c("tov_pg") * c("g"),
                             orb=c("orb_pg") * c("g"), fg3a=c("fg3a_pg") * c("g")).join(xw, on="bbref_id")


def prev_ratings(tot: pl.DataFrame, rapm_prior: pl.DataFrame | None, f: dict) -> pl.DataFrame:
    """Last season's formula rating per player: player_id, min_prev, off_prev, def_prev (RAPM D, 0 if missing)."""
    t, _ = apply_formula(tot.filter(pl.col("min") > 0), f)
    t = t.select(pl.col("player_id").cast(pl.Int64), pl.col("min").alias("min_prev"),
                 pl.col("pf_off").alias("off_prev"))
    if rapm_prior is not None:
        d = rapm_prior.select(pl.col("player_id").cast(pl.Int64), pl.col("d").cast(pl.Float64).alias("def_prev"))
        t = t.join(d, on="player_id", how="left")
    else:
        t = t.with_columns(def_prev=pl.lit(None, pl.Float64))
    return t.with_columns(pl.col("def_prev").fill_null(0.0)).unique("player_id", keep="first")


def fit_rating_map(p: pl.DataFrame, min_minutes: float, y: str = "impact_ensemble", minutes: str = "total_min"
                   ) -> list[float]:
    """[a, b, c] of y = a + b x BPM + c x RAPM, least squares weighted by minutes, players with min_minutes."""
    d = p.select(pl.col(x).cast(pl.Float64) for x in (y, "bpm", "rapm", minutes)).drop_nulls().filter(
        pl.col(minutes) >= min_minutes)
    X = np.c_[np.ones(d.height), d["bpm"].to_numpy(), d["rapm"].to_numpy()]
    w = d[minutes].to_numpy()
    return [float(v) for v in np.linalg.solve(X.T @ (X * w[:, None]), X.T @ (w * d[y].to_numpy()))]


def map_rating(coef: list[float]) -> pl.Expr:
    """a + b x BPM + c x RAPM; a player without a RAPM counts as average on it."""
    return coef[0] + coef[1] * pl.col("bpm").cast(pl.Float64) + coef[2] * pl.col("rapm").cast(pl.Float64).fill_null(0.0)


def scale_curve(curve: dict | None, k: float) -> dict | None:
    """The age curve in units k times as wide (k < 1: a rating less spread out than the one it was fitted on)."""
    return None if curve is None else curve | {"coef": [k * c for c in curve["coef"]]}


def fit_shrink(pairs: pl.DataFrame, ks: list[float]) -> dict:
    """pairs: r_cur, m_cur, r_prev, m_prev. For each k, prediction r0 (1 - s) + r_prev s, s = m_prev / (m_prev + k);
    r0 by weighted least squares (weights m_cur), closed form. Returns the k with the lowest weighted mean squared
    error, its r0, and the grid."""
    rc, mc, rp, mp = (pairs[c].cast(pl.Float64).to_numpy() for c in ["r_cur", "m_cur", "r_prev", "m_prev"])
    grid = []
    for k in ks:
        s = mp / (mp + k)
        x = 1 - s
        r0 = float(np.sum(mc * x * (rc - rp * s)) / np.sum(mc * x * x))
        grid.append({"k": float(k), "r0": r0, "mse": float(np.sum(mc * (rc - r0 * x - rp * s) ** 2) / mc.sum())})
    best = min(grid, key=lambda g: g["mse"])
    return {"k": best["k"], "r0": best["r0"], "mse": best["mse"], "n": len(rc), "grid": grid}


def bpm_deltas(seasons: pl.DataFrame, min_minutes: float) -> pl.DataFrame:
    """Player seasons (bbref_id, season, age, mp, bpm) -> one row per pair of back-to-back seasons with min_minutes
    in both: age (second season), delta (BPM change), weight (harmonic mean of the two seasons' minutes)."""
    s = seasons.drop_nulls(["age", "mp", "bpm"]).filter(pl.col("mp") >= min_minutes)
    nxt = s.select("bbref_id", (pl.col("season") - 1).alias("season"), pl.col("age").alias("age2"),
                   pl.col("mp").alias("mp2"), pl.col("bpm").alias("bpm2"))
    d = s.join(nxt, on=["bbref_id", "season"])
    return d.select(pl.col("age2").cast(pl.Float64).alias("age"), (pl.col("bpm2") - pl.col("bpm")).alias("delta"),
                    (2 / (1 / pl.col("mp") + 1 / pl.col("mp2"))).alias("weight"))


def pair_deltas(pairs: pl.DataFrame, k: float, r0: float) -> pl.DataFrame:
    """Provisional age data from this season and last alone (before player_seasons.parquet exists): delta = this
    season's rating minus last season's shrunk toward r0, weight = this season's minutes."""
    s = pl.col("m_prev") / (pl.col("m_prev") + k)
    return pairs.drop_nulls(["age"]).select(pl.col("age").cast(pl.Float64),
                                            (pl.col("r_cur") - r0 * (1 - s) - pl.col("r_prev") * s).alias("delta"),
                                            pl.col("m_cur").cast(pl.Float64).alias("weight"))


def fit_aging(deltas: pl.DataFrame, age_range: tuple[float, float], center: float = 27.0) -> dict:
    """Weighted quadratic of delta on age (ages clipped to age_range). Returns coef [c0, c1, c2], center, range, n,
    and the weighted mean change at each age with at least 30 pairs (for the report and chart)."""
    a = deltas["age"].cast(pl.Float64).clip(*age_range).to_numpy() - center
    y, w = deltas["delta"].cast(pl.Float64).to_numpy(), deltas["weight"].cast(pl.Float64).to_numpy()
    X = np.c_[np.ones_like(a), a, a * a]
    coef = np.linalg.solve(X.T @ (X * w[:, None]), X.T @ (w * y))
    by = (deltas.with_columns(pl.col("age").round(0)).group_by("age")
          .agg(((pl.col("delta") * pl.col("weight")).sum() / pl.col("weight").sum()).alias("mean"), pl.len().alias("n"))
          .filter(pl.col("n") >= 30).sort("age"))
    return {"coef": [round(float(c), 5) for c in coef], "center": center, "range": list(age_range), "n": len(y),
            "by_age": {int(r["age"]): round(float(r["mean"]), 3) for r in by.iter_rows(named=True)}}


def age_change(age: pl.Expr, curve: dict) -> pl.Expr:
    """g(age): expected change in rating entering this age, from a fit_aging curve."""
    c0, c1, c2 = curve["coef"]
    a = age.cast(pl.Float64).clip(*curve["range"]) - curve["center"]
    return c0 + c1 * a + c2 * a * a


def value(p: pl.DataFrame, prm: dict) -> pl.DataFrame:
    """Adds VALUE_COLS. p needs the two rating columns prm["now"] and prm["last"] (r_now, r_last unless named), min,
    min_prev (null = no last season), team_games, salary and age. prm: w_cur, w_prev, k, r0, curve (or None),
    wins_per_point, replacement, min_salary, usd_per_win. sv_shrink = the share of talent that is the typical player
    r0 (1 = no minutes at all)."""
    def f(x):
        return pl.col(x).cast(pl.Float64)
    now, last = f(prm.get("now", "r_now")), f(prm.get("last", "r_last"))
    wc = prm["w_cur"] * f("min").fill_null(0.0)
    wp = prm["w_prev"] * pl.when(last.is_not_null()).then(f("min_prev")).fill_null(0.0)
    den = wc + wp + prm["k"]
    talent = (wc * now.fill_null(0.0) + wp * last.fill_null(0.0) + prm["k"] * prm["r0"]) / den
    adj = age_change(f("age") + 1, prm["curve"]) if prm.get("curve") else pl.lit(0.0)
    out = p.with_columns(sv_talent=pl.when(now.is_not_null()).then(talent), sv_shrink=prm["k"] / den,
                         sv_age_adj=pl.when(f("age").is_not_null()).then(adj).otherwise(0.0))
    tg = f("team_games")
    out = out.with_columns(sv_value=pl.col("sv_talent") + pl.col("sv_age_adj")).with_columns(
        sv_wins=pl.when(tg > 0).then(prm["wins_per_point"] * (pl.col("sv_value") - prm["replacement"]) * f("min")
                                     / (48 * tg)))
    worth = prm["min_salary"] + pl.col("sv_wins").clip(lower_bound=0) * prm["usd_per_win"]
    return out.with_columns(sv_worth=worth).with_columns(sv_surplus=pl.col("sv_worth") - f("salary"))


def season_wins(p: pl.DataFrame, wins_per_point: float, replacement: float, games: int = 82) -> pl.DataFrame:
    """Wins above replacement each season, 'not one hot year': sv_wins_prev = last season's rating (r_last) and
    minutes over a full season; this season is war_pace (full-season pace)."""
    return p.with_columns(sv_wins_prev=wins_per_point * (pl.col("r_last") - replacement) * pl.col("min_prev")
                          / (48 * games))


def contract_type(p: pl.DataFrame, bbref_year: int, rookie_seasons: int, min_deal_max: float) -> pl.DataFrame:
    """sv_deal: 'rookie' (first-round pick drafted in the last rookie_seasons drafts), 'minimum' (salary at or under
    min_deal_max), else 'veteran'; null without a salary."""
    rookie = (pl.col("draft_number").cast(pl.Float64) <= 30) & (
        pl.col("draft_year").cast(pl.Float64) >= bbref_year - rookie_seasons)
    sal = pl.col("salary").cast(pl.Float64)
    return p.with_columns(sv_deal=pl.when(sal.is_null()).then(None).when(rookie.fill_null(False)).then(pl.lit("rookie"))
                          .when(sal <= min_deal_max).then(pl.lit("minimum")).otherwise(pl.lit("veteran")))


def variants(base: dict) -> list[tuple[str, dict]]:
    """The robustness grid: change one choice at a time. base["box"] = the parameters that switch to the box-score
    formula's ratings, price and bench level."""
    return [("Our model", base),
            ("Both seasons count the same", base | {"w_cur": 1.0, "w_prev": 1.0}),
            ("This season only", base | {"w_prev": 0.0}),
            ("Twice the pull toward typical", base | {"k": base["k"] * 2}),
            ("Half the pull toward typical", base | {"k": base["k"] / 2}),
            ("No age adjustment", base | {"curve": None}),
            ("A win costs 20% less", base | {"usd_per_win": base["usd_per_win"] * 0.8}),
            ("A win costs 20% more", base | {"usd_per_win": base["usd_per_win"] * 1.2}),
            ("Bench level 0.5 points higher", base | {"replacement": base["replacement"] + 0.5}),
            ("Bench level 0.5 points lower", base | {"replacement": base["replacement"] - 0.5}),
            *([("Box-score formula instead of the impact rating", base | base["box"])] if base.get("box") else [])]


def robustness(p: pl.DataFrame, base: dict, eligible: pl.Expr, top: int = 10) -> tuple[int | None, list[dict]]:
    """Re-ranks the eligible players by surplus under each variant. Returns (hero = #1 under our model, rows with
    label, hero_rank, hero_surplus, kept = how many of our top `top` stay in that variant's top `top`)."""
    rows, hero, top0 = [], None, set()
    for label, prm in variants(base):
        q = value(p, prm).filter(eligible & pl.col("sv_surplus").is_not_null()).sort("sv_surplus", descending=True)
        ids = q["player_id"].to_list()
        if hero is None:
            if not ids:
                return None, []
            hero, top0 = ids[0], set(ids[:top])
        rank = ids.index(hero) + 1 if hero in ids else None
        sur = q.filter(pl.col("player_id") == hero)["sv_surplus"]
        rows.append({"label": label, "hero_rank": rank, "hero_surplus": float(sur[0]) if sur.len() else None,
                     "kept": len(top0 & set(ids[:top]))})
    return hero, rows
