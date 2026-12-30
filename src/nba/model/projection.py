"""Projected wins (WAR) for each of the next seasons: what a player is likely to add over the rest of his contract.

Fitted on BBRef player seasons (data/ref/player_seasons.parquet: BPM, minutes, age; 2005 on). Everything is on one
scale: WAR = war_per_vorp x (BPM + 2) x MIN / (48 x 82), the site's own WAR (model/money.py) with BPM as the rating.

From a season t, for the season h years later:
  1. talent = minutes-weighted BPM of the last three seasons (weights w), with k minutes of a below-average player
     (rating r0) mixed in, so a small sample stays close to r0:
       talent = (sum w_j m_j r_j + w_0 k r0) / (sum w_j m_j + w_0 k)
  2. rating_h  = b . [1, talent, a, a^2]                         a = age that season - 27; weights = minutes played
  3. minutes_h = c . [1, m0, m1, m2, talent, talent m0, a, a^2, a m0]     (thousands; clipped to [0, max_minutes])
     fitted on EVERY player of season t, those who were out of the league h years later counting as 0 minutes, so
     injuries, decline and dropping out are all in the number.
  4. WAR_h = war_per_vorp x (rating_h + 2) x minutes_h / (48 x 82)
Spread: the miss's standard deviation grows with the projection, sd_h = s0 + s1 x max(WAR_h, 0); `corr` is how misses
in different years go together (a player who beats year 1 tends to beat year 2). Model/contract_value.py draws from it.

`backtest` refits before every test season on earlier seasons only. The rating here is BPM because the site's impact
blend has no history; `to_bpm_scale` puts this season's impact rating on the BPM scale before projecting and
`predict_impact` puts the result back.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from nba.model.ensemble import REPLACEMENT as REPL  # BBRef's VORP replacement level

FULL = 48 * 82         # minutes behind one full-season roster spot on the floor
AGE0 = 27.0
AGES = (19.0, 40.0)


def war(rating: np.ndarray, minutes: np.ndarray, war_per_vorp: float) -> np.ndarray:
    return war_per_vorp * (rating - REPL) * minutes / FULL


def season_rows(seasons: pl.DataFrame, war_per_vorp: float) -> pl.DataFrame:
    """bbref_id, season, age, m (minutes scaled to an 82-game season: 2012, 2020 and 2021 were short), bpm, war."""
    s = seasons.drop_nulls(["age", "mp", "bpm"]).unique(["bbref_id", "season"], keep="first", maintain_order=True)
    total = s.group_by("season").agg(pl.col("mp").sum().alias("_t"), pl.col("bbref_id").n_unique().alias("_n"))
    full = pl.when(pl.col("_n") >= 300).then(82 * 48 * 5 * 30 / pl.col("_t")).otherwise(1.0)   # tiny test tables: as is
    s = s.join(total, on="season").with_columns(m=pl.col("mp").cast(pl.Float64) * full)
    return s.select("bbref_id", "season", pl.col("age").cast(pl.Float64), "m", pl.col("bpm").cast(pl.Float64)) \
        .with_columns(war=war_per_vorp * (pl.col("bpm") - REPL) * pl.col("m") / FULL)


def origins(rows: pl.DataFrame, horizons: int) -> pl.DataFrame:
    """One row per player season with the two seasons before it (m1, r1, m2, r2; 0 if he did not play) and the
    `horizons` seasons after it (mf_h, rf_h, wf_h; 0 minutes and 0 wins if he was gone; null if not played yet)."""
    last = rows["season"].max()
    d = rows.rename({"m": "m0", "bpm": "r0"})
    for j in (1, 2):
        d = d.join(rows.select("bbref_id", pl.col("season") + j, pl.col("m").alias(f"m{j}"),
                               pl.col("bpm").alias(f"r{j}")), on=["bbref_id", "season"], how="left")
    d = d.with_columns(pl.col("m1", "m2", "r1", "r2").fill_null(0.0))
    for h in range(1, horizons + 1):
        d = d.join(rows.select("bbref_id", pl.col("season") - h, pl.col("m").alias(f"mf_{h}"),
                               pl.col("bpm").alias(f"rf_{h}"), pl.col("war").alias(f"wf_{h}")),
                   on=["bbref_id", "season"], how="left")
        known = pl.col("season") + h <= last
        d = d.with_columns(pl.when(known).then(pl.col(c).fill_null(0.0)) for c in (f"mf_{h}", f"rf_{h}", f"wf_{h}"))
    return d.sort("season", "bbref_id")


def talent(m: np.ndarray, r: np.ndarray, w: list[float], k: float, r0: float) -> np.ndarray:
    """m, r: players x 3 seasons (newest first)."""
    wm = m * np.asarray(w, dtype=float)
    return ((wm * r).sum(1) + w[0] * k * r0) / (wm.sum(1) + w[0] * k)


def _age(age: np.ndarray, h: int) -> np.ndarray:
    return np.clip(age + h, *AGES) - AGE0


def rate_design(t: np.ndarray, age: np.ndarray, h: int) -> np.ndarray:
    a = _age(age, h)
    return np.c_[np.ones_like(t), t, a, a * a]


def minutes_design(t: np.ndarray, age: np.ndarray, m: np.ndarray, h: int) -> np.ndarray:
    a, k = _age(age, h), m / 1000.0
    return np.c_[np.ones_like(t), k, t, t * k[:, 0], a, a * a, a * k[:, 0]]


def _wls(X: np.ndarray, y: np.ndarray, w: np.ndarray) -> np.ndarray:
    return np.linalg.solve(X.T @ (X * w[:, None]) + 1e-8 * np.eye(X.shape[1]), X.T @ (w * y))


def _arrays(d: pl.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    return d.select("m0", "m1", "m2").to_numpy(), d.select("r0", "r1", "r2").to_numpy(), d["age"].to_numpy()


def parts(m: np.ndarray, r: np.ndarray, age: np.ndarray, fit: dict) -> tuple[np.ndarray, np.ndarray]:
    """(ratings on the BPM scale, minutes), each players x horizons. m = minutes at an 82-game pace, r = ratings on
    the BPM scale, both players x 3 seasons, newest first. `fit['blend_m0']` (optional array) = minutes actually
    behind this season's rating."""
    mt = m if fit.get("blend_m0") is None else np.c_[fit["blend_m0"], m[:, 1:]]
    t = talent(mt, r, fit["weights"], fit["k"], fit["r0"])
    rate, mins = [], []
    for h, f in enumerate(fit["horizons"], 1):
        rate.append(rate_design(t, age, h) @ np.asarray(f["rate"]))
        mins.append(np.clip(minutes_design(t, age, m, h) @ np.asarray(f["minutes"]), 0, fit["max_minutes"]))
    return np.column_stack(rate), np.column_stack(mins)


def predict(m: np.ndarray, r: np.ndarray, age: np.ndarray, fit: dict) -> np.ndarray:
    """Projected WAR on the BPM scale, players x horizons (see `parts`)."""
    rate, mins = parts(m, r, age, fit)
    return war(rate, mins, fit["war_per_vorp"])


def predict_impact(m: np.ndarray, r: np.ndarray, age: np.ndarray, fit: dict, scale: tuple[float, float]
                   ) -> np.ndarray:
    """Projected WAR in the site's own units: the projected ratings go back from the BPM scale to the impact blend's
    (scale = to_bpm_scale's a, b), so next season's wins and today's `war_pace` can be compared and priced alike."""
    rate, mins = parts(m, r, age, fit)
    a, b = scale
    return war((rate - a) / b, mins, fit["war_per_vorp"])


def spread(pred: np.ndarray, fit: dict) -> np.ndarray:
    s = np.array([f["sd"] for f in fit["horizons"]])
    return s[:, 0] + s[:, 1] * np.maximum(pred, 0)


def fit_projection(d: pl.DataFrame, horizons: int, weights: list[float], k: float, r0: float, min_minutes: float,
                   max_minutes: float, war_per_vorp: float) -> dict:
    """d = origins(). Fits every horizon on the origins whose outcome is known."""
    d = d.filter(pl.col("m0") >= min_minutes)
    fit = {"weights": [float(x) for x in weights], "k": float(k), "r0": float(r0), "max_minutes": float(max_minutes),
           "min_minutes": float(min_minutes), "war_per_vorp": float(war_per_vorp), "horizons": []}
    for h in range(1, horizons + 1):
        e = d.filter(pl.col(f"wf_{h}").is_not_null())
        m, r, age = _arrays(e)
        t = talent(m, r, fit["weights"], k, r0)
        mf, rf = e[f"mf_{h}"].to_numpy(), e[f"rf_{h}"].to_numpy()
        fit["horizons"].append({"rate": _wls(rate_design(t, age, h), rf, mf).tolist(),
                                "minutes": _wls(minutes_design(t, age, m, h), mf, np.ones(e.height)).tolist(),
                                "sd": [1.0, 0.0], "n": e.height})
    # spread: mean absolute miss is linear in the projection; x sqrt(pi / 2) turns it into a normal SD
    m, r, age = _arrays(d)
    pred = predict(m, r, age, fit)
    y = d.select(f"wf_{h}" for h in range(1, horizons + 1)).with_columns(pl.all().fill_null(np.nan)).to_numpy()
    for h in range(horizons):
        ok = np.isfinite(y[:, h])
        p = np.maximum(pred[ok, h], 0)
        b = _wls(np.c_[np.ones(ok.sum()), p], np.abs(y[ok, h] - pred[ok, h]) * np.sqrt(np.pi / 2), np.ones(ok.sum()))
        fit["horizons"][h]["sd"] = [float(max(b[0], 0.05)), float(max(b[1], 0.0))]
    z = (y - pred) / spread(pred, fit)
    c = np.eye(horizons)
    for i in range(horizons):
        for j in range(i):
            ok = np.isfinite(z[:, i]) & np.isfinite(z[:, j])
            c[i, j] = c[j, i] = float(np.corrcoef(z[ok, i], z[ok, j])[0, 1]) if ok.sum() > 2 else 0.0
    fit["corr"] = c.tolist()
    return fit


def choose_shrink(d: pl.DataFrame, before: int, ks: list[float], r0s: list[float], **kw) -> tuple[float, float]:
    """k and r0 with the smallest one-year miss, using only seasons whose outcome came before `before` (the first test
    season), so the walk-forward test below never saw them being chosen. Fits on the older half, scores the newer."""
    e = d.filter(pl.col("season") + 1 < before)
    mid = int(np.median(e["season"].unique().to_numpy()))
    best, out = np.inf, (ks[0], r0s[0])
    te = e.filter((pl.col("season") > mid) & (pl.col("m0") >= kw["min_minutes"]))
    m, r, age = _arrays(te)
    for k in ks:
        for r0 in r0s:
            f = fit_projection(e.filter(pl.col("season") <= mid).with_columns(
                pl.when(pl.col("season") + 1 <= mid).then(pl.col("wf_1")).alias("wf_1")), 1, k=k, r0=r0, **kw)
            mse = float(np.mean((predict(m, r, age, f)[:, 0] - te["wf_1"].to_numpy()) ** 2))
            if mse < best:
                best, out = mse, (k, r0)
    return out


def backtest(d: pl.DataFrame, first_test: int, horizons: int, z80: float = 1.2816, total_years: int = 3,
             n_draws: int = 2000, **kw) -> tuple[list[dict], pl.DataFrame, dict]:
    """Walk forward: for each origin season y >= first_test, fit on outcomes known by the end of season y and project
    the seasons after it. Returns a summary per horizon against 'he repeats this season', the per-player rows
    (season, bbref_id, h, pred, sd, naive, actual), and how often the 80% range of the next `total_years` seasons'
    summed wins (negative seasons count 0, as in a contract's worth) held the real sum: {years, n, cover, cover_top}."""
    from nba.model.contract_value import draws
    last, rows, tot = int(d["season"].max()), [], []
    for y in range(first_test, last):
        known = d.with_columns(pl.when(pl.col("season") + h <= y).then(pl.col(f"{c}_{h}")).alias(f"{c}_{h}")
                               for h in range(1, horizons + 1) for c in ("mf", "rf", "wf")).filter(pl.col("season") < y)
        fit = fit_projection(known, horizons, **kw)
        te = d.filter((pl.col("season") == y) & (pl.col("m0") >= kw["min_minutes"]))
        m, r, age = _arrays(te)
        pred = predict(m, r, age, fit)
        sd = spread(pred, fit)
        if total_years <= min(horizons, last - y):
            k = total_years
            z = draws(n_draws, np.array(fit["corr"]), y)[:, :k]
            act = np.maximum(te.select(f"wf_{h}" for h in range(1, k + 1)).to_numpy(), 0).sum(1)
            for i in range(te.height):
                lo, hi = np.percentile(np.maximum(pred[i, :k] + sd[i, :k] * z, 0).sum(1), [10, 90])
                tot.append((pred[i, :k].sum(), lo - 1e-9 <= act[i] <= hi + 1e-9))
        for h in range(1, min(horizons, last - y) + 1):
            rows.append(te.select("season", "bbref_id", pl.lit(h).alias("h"), pl.Series("pred", pred[:, h - 1]),
                                  pl.Series("sd", sd[:, h - 1]), pl.col("war").alias("naive"),
                                  pl.col(f"wf_{h}").alias("actual")))
    t = pl.concat(rows)
    out = []
    for h in range(1, horizons + 1):
        q = t.filter(pl.col("h") == h)
        if q.is_empty():
            continue
        p, n, a, s = (q[c].to_numpy() for c in ("pred", "naive", "actual", "sd"))
        top = n >= np.quantile(n, 0.9)
        inside = (np.maximum(a, 0) >= np.maximum(p - z80 * s, 0)) & (np.maximum(a, 0) <= np.maximum(p + z80 * s, 0))
        out.append({"h": h, "n": q.height, "rmse": float(np.sqrt(np.mean((p - a) ** 2))),
                    "rmse_naive": float(np.sqrt(np.mean((n - a) ** 2))), "bias": float(np.mean(p - a)),
                    "bias_naive": float(np.mean(n - a)), "r": float(np.corrcoef(p, a)[0, 1]),
                    "r_naive": float(np.corrcoef(n, a)[0, 1]), "top_actual": float(a[top].mean()),
                    "top_pred": float(p[top].mean()), "top_naive": float(n[top].mean()),
                    "cover": float(inside.mean()), "cover_top": float(inside[top].mean())})
    p3, ok3 = np.array([x[0] for x in tot]), np.array([x[1] for x in tot], dtype=float)
    top = p3 >= np.quantile(p3, 0.9) if p3.size else p3
    total = {"years": total_years, "n": len(tot), "cover": float(ok3.mean()) if tot else None,
             "cover_top": float(ok3[top].mean()) if tot else None}
    return out, t, total


def to_bpm_scale(impact: np.ndarray, bpm: np.ndarray, minutes: np.ndarray, min_minutes: float) -> tuple[float, float]:
    """(a, b) of BPM ~ a + b x impact, minutes-weighted over players with enough minutes: the impact blend is less
    spread out than BPM (its members are already pulled toward average), and the projection was fitted on BPM."""
    ok = np.isfinite(impact) & np.isfinite(bpm) & (minutes >= min_minutes)
    if ok.sum() < 30:
        return 0.0, 1.0
    b = _wls(np.c_[np.ones(ok.sum()), impact[ok]], bpm[ok], minutes[ok])
    return float(b[0]), float(b[1])
