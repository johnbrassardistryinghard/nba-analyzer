"""Shot quality: how good a shot diet is (selection) vs how well it is converted (making).

Five zones from stats.nba.com shot locations (backcourt heaves excluded): restricted area, paint (non-RA),
mid-range, corner 3, above-the-break 3. p_z = league FG% in zone z, v_z = 2 or 3.
  xefg           = sum fga_z * p_z * v_z / (2 * sum fga_z)   eFG% a league-average shooter makes on this diet
  efg_zones      = sum fgm_z * v_z / (2 * sum fga_z)          actual eFG% on the same shots (no heaves)
  shot_selection = xefg - league xefg                          + = better looks than average
  shot_making    = (efg_zones - xefg) * fga / (fga + k)        + = converts above the league rate, shrunk to 0
                   by k = making_k_fga (from the split-half reliability in reports/shot_quality.md)
  <zone>_freq    = fga_z / sum fga_z                           the diet itself
Teams get the same on offense and, with the opp_ prefix, on defense (shots allowed: lower is better).
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl

ZONES = ("ra", "paint", "mid", "c3", "atb3")
VALUE = {"ra": 2, "paint": 2, "mid": 2, "c3": 3, "atb3": 3}
ZONE_LABEL = {"ra": "Rim", "paint": "Paint", "mid": "Mid-range", "c3": "Corner 3", "atb3": "Above-break 3"}


def has_zones(df: pl.DataFrame, prefix: str = "") -> bool:
    return all(f"{prefix}{z}_fga" in df.columns for z in ZONES)


def zone_rates(df: pl.DataFrame, prefix: str = "") -> dict[str, float]:
    """League FG% per zone (sum fgm / sum fga over the rows given) plus '_xefg', the league eFG% on these zones."""
    s = df.select([pl.col(f"{prefix}{z}_{k}").cast(pl.Float64).fill_nan(None).sum().alias(f"{z}_{k}")
                   for z in ZONES for k in ("fgm", "fga")]).row(0, named=True)
    rates = {z: (s[f"{z}_fgm"] / s[f"{z}_fga"]) if s[f"{z}_fga"] else 0.0 for z in ZONES}
    fga = sum(s[f"{z}_fga"] for z in ZONES)
    rates["_xefg"] = sum(s[f"{z}_fga"] * rates[z] * VALUE[z] for z in ZONES) / (2 * fga) if fga else float("nan")
    return rates


def shot_quality(df: pl.DataFrame, rates: dict[str, float], k: float, prefix: str = "") -> pl.DataFrame:
    """Adds {prefix}zone_fga, xefg, efg_zones, shot_selection, shot_making_raw, shot_making and <zone>_freq.
    Rows without attempts get nulls; a frame without zone columns comes back unchanged."""
    if not has_zones(df, prefix):
        return df

    def c(z: str, s: str) -> pl.Expr:
        return pl.col(f"{prefix}{z}_{s}").cast(pl.Float64).fill_nan(0.0).fill_null(0.0)

    fga = pl.sum_horizontal([c(z, "fga") for z in ZONES])
    ok = fga > 0
    xpts = pl.sum_horizontal([c(z, "fga") * (rates[z] * VALUE[z]) for z in ZONES])
    pts = pl.sum_horizontal([c(z, "fgm") * VALUE[z] for z in ZONES])
    xefg = pl.when(ok).then(xpts / (2 * fga))
    efg = pl.when(ok).then(pts / (2 * fga))
    out = df.with_columns(fga.alias(f"{prefix}zone_fga"), xefg.alias(f"{prefix}xefg"),
                          efg.alias(f"{prefix}efg_zones"),
                          *[pl.when(ok).then(c(z, "fga") / fga).alias(f"{prefix}{z}_freq") for z in ZONES])
    raw = pl.col(f"{prefix}efg_zones") - pl.col(f"{prefix}xefg")
    return out.with_columns(
        (pl.col(f"{prefix}xefg") - rates["_xefg"]).alias(f"{prefix}shot_selection"),
        raw.alias(f"{prefix}shot_making_raw"),
        (raw * pl.col(f"{prefix}zone_fga") / (pl.col(f"{prefix}zone_fga") + k)).alias(f"{prefix}shot_making"))


def add_shots(players: pl.DataFrame, teams: pl.DataFrame, k: float) -> tuple[pl.DataFrame, pl.DataFrame]:
    """League zone rates come from team offense totals (exact league totals); players fall back to their own sum."""
    if has_zones(teams):
        rates = zone_rates(teams)
    elif has_zones(players):
        rates = zone_rates(players)
    else:
        return players, teams
    # teams: k scaled by ~ a rotation's share of shots would be arbitrary; team samples are big enough to skip it
    teams = shot_quality(shot_quality(teams, rates, 0.0), rates, 0.0, prefix="opp_")
    return shot_quality(players, rates, k), teams


# ---------------------------------------------------------------- out-of-sample check (nba shots)

def _wcorr(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    if np.std(x) == 0 or np.std(y) == 0:
        return float("nan")
    mx, my = np.average(x, weights=w), np.average(y, weights=w)
    cov = np.average((x - mx) * (y - my), weights=w)
    return float(cov / np.sqrt(np.average((x - mx) ** 2, weights=w) * np.average((y - my) ** 2, weights=w)))


def _rmse(pred: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    return float(np.sqrt(np.average((pred - y) ** 2, weights=w)))


def split_half(first: pl.DataFrame, second: pl.DataFrame, min_fga: float, key: str = "player_id") -> dict:
    """Players with >= min_fga zone shots in both halves. Each half is scored against its own league rates
    (k = 0). Returns split-half r for selection / making / eFG, the implied making k, and whether
    first-half xefg + shrunk making predicts second-half eFG better than first-half eFG."""
    a = shot_quality(first, zone_rates(first), 0.0)
    b = shot_quality(second, zone_rates(second), 0.0)
    cols = ["zone_fga", "xefg", "efg_zones", "shot_selection", "shot_making_raw"]
    j = (a.select(key, *cols).join(b.select(key, *cols), on=key, suffix="_2")
         .filter((pl.col("zone_fga") >= min_fga) & (pl.col("zone_fga_2") >= min_fga)))
    g = {c: j[c].to_numpy().astype(float) for c in j.columns if c != key}
    n = j.height
    ones = np.ones(n)
    r = {m: _wcorr(g[m], g[f"{m}_2"], ones) for m in ("shot_selection", "shot_making_raw", "efg_zones")}
    half_fga = float(np.mean((g["zone_fga"] + g["zone_fga_2"]) / 2))
    rm = r["shot_making_raw"]
    k = half_fga * (1 - rm) / rm if 0 < rm < 1 else float("inf")
    y, w = g["efg_zones_2"], g["zone_fga_2"]
    shrunk = g["shot_making_raw"] * g["zone_fga"] / (g["zone_fga"] + k) if np.isfinite(k) else 0 * g["xefg"]
    preds = {"first-half eFG": g["efg_zones"], "first-half xeFG (selection only)": g["xefg"],
             "first-half xeFG + shrunk making": g["xefg"] + shrunk}
    pred_scores = {name: (_wcorr(p, y, w), _rmse(p, y, w)) for name, p in preds.items()}
    return {"n": n, "r": r, "half_fga": half_fga, "k": k, "pred": pred_scores}


def shots_report(res_p: dict, res_t: dict[str, dict], split: dt.date, start: dt.date, end: dt.date,
                 k_config: float) -> str:
    """res_t: {"offense": split_half(...), "defense (allowed)": split_half(...)} for teams."""
    def f(v: float, d: int = 3) -> str:
        return "—" if v is None or not np.isfinite(v) else f"{v:.{d}f}"

    L = [
        "# Shot quality — out-of-sample check", "",
        f"Split by date: games {start} … {split} vs {split + dt.timedelta(days=1)} … {end}. Each half is scored "
        "against its own league zone FG%.", "",
        f"## Players (n = {res_p['n']}, ≥ {res_p.get('min_fga', '?')} zone FGA in each half; "
        f"mean {res_p['half_fga']:.0f} FGA per half)", "",
        "| metric | split-half r |", "|---|---|",
        f"| shot selection (xeFG − league) | {f(res_p['r']['shot_selection'])} |",
        f"| shot making (eFG − xeFG, unshrunk) | {f(res_p['r']['shot_making_raw'])} |",
        f"| eFG% (zones) | {f(res_p['r']['efg_zones'])} |", "",
        f"Implied making shrinkage k = FGA·(1−r)/r = **{f(res_p['k'], 0)} FGA** "
        f"(config `shot_quality.making_k_fga` = {k_config:g}).", "",
        "### Predicting second-half eFG% (FGA-weighted)", "",
        "| predictor (first half) | r | RMSE |", "|---|---|---|",
        *[f"| {name} | {f(rv)} | {f(rmse, 4)} |" for name, (rv, rmse) in res_p["pred"].items()], "",
        "k is estimated on this same split, so the shrunk-making row is mildly in-sample; the selection-only "
        "row has no fitted parameter. Shot making is mostly noise at this sample size, which is why the site "
        "shows it shrunk.", "",
    ]
    if res_t:
        sides = list(res_t)
        L += ["## Teams (30)", "", "| metric | " + " | ".join(sides) + " |", "|---|" + "---|" * len(sides),
              *[f"| {m} | " + " | ".join(f(res_t[s]["r"][m]) for s in sides) + " |"
                for m in ("shot_selection", "shot_making_raw", "efg_zones")], ""]
    return "\n".join(L)
