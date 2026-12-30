"""What a player's whole contract is worth to the team holding it: every season left, not just this one.

For season h of the deal (0 = this season), in TODAY's dollars (every amount divided by the growth of the salary cap
since this season, because a win's price and the salary rules move with the cap):
  worth_h   = min_salary + max(WAR_h, 0) x usd_per_war            WAR_h from model/projection.py
  cost_h    = salary_h / growth_h                                 growth_h = cap in season h / cap now
  surplus_h = worth_h - cost_h
This season counts only for the share of it still to be played (`left`), at the season's own pace, with the one-year
spread (an upper bound: the rest of a season is less uncertain than the next one).

Options, decided before the season with what is known then: a PLAYER leaves when he is worth more than the option pays
him (surplus > 0), a TEAM declines when he is worth less (surplus < 0). Either way the deal ends there. So a player
option can only cost the team, and a team option can only help it.

`draws` seasons are simulated per player from the projection's spread (misses in different years go together), the
options are decided inside each draw, and the total's mean and 10th/90th percentiles are reported. Buying a win costs
the same however good the player is; taxes, trade rules and fit are left out.
"""

from __future__ import annotations

import numpy as np
import polars as pl

NONE, PLAYER, TEAM = 0, 1, 2
OPTION = {None: NONE, "player": PLAYER, "team": TEAM}


def cap_growth(caps: dict[int, float], season: int, years: int, growth: float) -> np.ndarray:
    """cap(season + h) / cap(season) for h = 0..years-1: listed caps where there is one, else growing at `growth`."""
    out, cap = [], float(caps[season])
    for h in range(years):
        if h:
            cap = float(caps[season + h]) if season + h in caps else cap * (1 + growth)
        out.append(cap / float(caps[season]))
    return np.array(out)


def expected_next(z: np.ndarray, corr: np.ndarray, h: int) -> np.ndarray:
    """E[z_h | z_1..z_h-1] for standard normal misses with correlation `corr`. z: draws x horizons (h is 0-based)."""
    if h == 0:
        return np.zeros(z.shape[0])
    b = np.linalg.solve(corr[:h, :h], corr[:h, h])
    return z[:, :h] @ b


def value_contract(pace: float, war: np.ndarray, sd: np.ndarray, salary: list[float | None], option: list[str | None],
                   growth: np.ndarray, *, left: float, min_salary: float, usd_per_war: float, z: np.ndarray,
                   corr: np.ndarray) -> dict:
    """One contract. pace = this season's WAR pace; war, sd = projected WAR and its spread for the seasons after it;
    salary, option = y1.. and o1.. (None = no season); z = correlated standard normal draws x horizons.

    Returns seasons (list of {h, worth, cost, surplus, option, keep}) at the projection itself and total, lo, hi (the
    draws' mean and 10th / 90th percentile), all in today's dollars. keep = share of draws still under contract."""
    worth0 = min_salary + max(pace, 0.0) * usd_per_war
    s0 = worth0 - salary[0]
    rows = [{"h": 0, "worth": worth0, "cost": float(salary[0]), "surplus": s0, "option": None, "keep": 1.0}]
    total = left * (min_salary + np.maximum(pace + sd[0] * z[:, 0], 0) * usd_per_war - salary[0])
    alive = np.ones(z.shape[0], dtype=bool)
    for h in range(1, min(len(salary), len(war) + 1)):
        if salary[h] is None:
            break
        cost = salary[h] / growth[h]
        w, s = war[h - 1], sd[h - 1]
        opt = OPTION[option[h]]
        if opt != NONE:
            known = min_salary + np.maximum(w + s * expected_next(z, corr, h - 1), 0) * usd_per_war - cost
            alive &= (known <= 0) if opt == PLAYER else (known >= 0)
        drawn = min_salary + np.maximum(w + s * z[:, h - 1], 0) * usd_per_war - cost
        total += np.where(alive, drawn, 0.0)
        worth = min_salary + max(w, 0.0) * usd_per_war
        rows.append({"h": h, "worth": worth, "cost": cost, "surplus": worth - cost, "option": option[h],
                     "keep": float(alive.mean())})
    lo, hi = np.percentile(total, [10, 90])
    return {"seasons": rows, "total": float(total.mean()), "lo": float(lo), "hi": float(hi)}


def draws(n: int, corr: np.ndarray, seed: int) -> np.ndarray:
    """n x horizons standard normal draws with correlation `corr` (nudged to be positive definite if needed)."""
    vals, vecs = np.linalg.eigh(corr)
    root = vecs * np.sqrt(np.maximum(vals, 1e-9))
    return np.random.default_rng(seed).standard_normal((n, corr.shape[0])) @ root.T


def cap_sheet(contracts: pl.DataFrame, lines: dict[int, dict], season: int, growth: float, years: int = 5
              ) -> pl.DataFrame:
    """team, season, committed (every salary on the books, waived players included), firm (without option years),
    players (deals counted), and the lines cap, tax, apron1, apron2. A line without a published figure is the last
    published one grown with the cap; `est` lists which are estimates."""
    caps = {y: v["cap"] for y, v in lines.items()}
    g = cap_growth(caps, season, years, growth)
    out = []
    for h in range(years):
        yr, row, est = season + h, {}, []
        for k in ("cap", "tax", "apron1", "apron2"):
            known = {y: v[k] for y, v in lines.items() if v.get(k) is not None}
            if yr in known:
                row[k] = float(known[yr])
            else:
                last = max(y for y in known if y <= yr)
                row[k] = float(known[last]) * g[h] / g[last - season]
                est.append(k)
        c = contracts.select("team", pl.col(f"y{h + 1}").cast(pl.Float64).alias("_y"), pl.col(f"o{h + 1}").alias("_o"))
        firm = pl.when(pl.col("_o").is_null() | (h == 0)).then(pl.col("_y")).otherwise(0.0)   # this year's are settled
        out.append(c.group_by("team").agg(pl.col("_y").sum().alias("committed"), firm.sum().alias("firm"),
                                          pl.col("_y").is_not_null().sum().cast(pl.Int64).alias("players"))
                   .with_columns(pl.lit(yr).alias("season"), *[pl.lit(v).alias(k) for k, v in row.items()],
                                 pl.lit(",".join(est)).alias("est")))
    return pl.concat(out).sort("team", "season")
