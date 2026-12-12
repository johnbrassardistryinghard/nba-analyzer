"""ESPN play-by-play stints vs stats.nba.com stints: do they agree, and does RAPM from ESPN predict as well?
Used by `nba rapm espn-compare` -> reports/rapm_espn.md (S11: cloud runs refit RAPM from ESPN)."""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl

from nba.config import RapmCfg
from nba.model.rapm import oos_mse, rapm_table


def player_seconds(st: pl.DataFrame) -> pl.DataFrame:
    """game_id, player_id, seconds on court in valid stints."""
    s = st.filter(pl.col("valid")).select("game_id", "seconds", pl.concat_list("home_ids", "away_ids").alias("p"))
    return s.explode("p").group_by("game_id", "p").agg(pl.col("seconds").sum()).rename({"p": "player_id"})


def agreement(nba: pl.DataFrame, espn: pl.DataFrame) -> dict:
    """Stint data agreement on the games both sources have."""
    common = set(nba["game_id"].unique().to_list()) & set(espn["game_id"].unique().to_list())
    n, e = nba.filter(pl.col("game_id").is_in(common)), espn.filter(pl.col("game_id").is_in(common))
    g = (e.group_by("game_id").agg(pl.col("poss").sum().alias("ep"), pl.col("home_pts").sum().alias("eh"),
                                   pl.col("away_pts").sum().alias("ea"))
         .join(n.group_by("game_id").agg(pl.col("poss").sum().alias("np"), pl.col("home_pts").sum().alias("nh"),
                                         pl.col("away_pts").sum().alias("na")), on="game_id"))
    sec = player_seconds(n).join(player_seconds(e), on=["game_id", "player_id"], how="full", coalesce=True,
                                 suffix="_e").fill_null(0.0)
    diff_min = (sec["seconds"] - sec["seconds_e"]).abs() / 60
    worst = g.with_columns((pl.col("ep") - pl.col("np")).alias("d")).sort(pl.col("d").abs(), descending=True).row(
        0, named=True)
    inv = n.filter(pl.col("game_id") == worst["game_id"])
    valid_share = lambda df: float(df.filter("valid")["seconds"].sum() / df["seconds"].sum())  # noqa: E731
    return {
        "games": len(common),
        "points_match": float(((g["eh"] == g["nh"]) & (g["ea"] == g["na"])).mean()),
        "poss_mean_diff": float((g["ep"] - g["np"]).mean()),
        "poss_abs_diff": float((g["ep"] - g["np"]).abs().mean()),
        "poss_r": float(np.corrcoef(g["ep"].to_numpy(), g["np"].to_numpy())[0, 1]),
        "valid_nba": valid_share(n), "valid_espn": valid_share(e),
        "min_mad": float(diff_min.mean()), "min_exact": float((diff_min < 0.05).mean()),
        "min_off_1": float((diff_min > 1).mean()),
        "worst": f"{worst['game_id']}: ESPN {worst['ep']:.0f} vs NBA {worst['np']:.0f} possessions "
                 f"(NBA stints without 5 v 5 on court: {int((~inv['valid']).sum())} of {inv.height})",
        "unmatched_players": int(sec.filter(pl.col("player_id") < 0)["player_id"].n_unique()),
    }


def rapm_agreement(nba: pl.DataFrame, espn: pl.DataFrame, cfg: RapmCfg) -> tuple[dict, pl.DataFrame]:
    common = set(nba["game_id"].unique().to_list()) & set(espn["game_id"].unique().to_list())
    tn, _ = rapm_table(nba.filter(pl.col("game_id").is_in(common)), cfg.lam)
    te, _ = rapm_table(espn.filter(pl.col("game_id").is_in(common)), cfg.lam)
    j = tn.join(te, on="player_id", suffix="_e").filter(pl.col("rapm_off_poss") >= cfg.min_poss_reliable)
    r = {c: float(np.corrcoef(j[c].to_numpy(), j[f"{c}_e"].to_numpy())[0, 1]) for c in ("rapm", "rapm_o", "rapm_d")}
    top_n = set(j.sort("rapm", descending=True).head(10)["player_id"].to_list())
    top_e = set(j.sort("rapm_e", descending=True).head(10)["player_id"].to_list())
    return {"players": j.height, **{f"r_{k}": v for k, v in r.items()},
            "mad": float((j["rapm"] - j["rapm_e"]).abs().mean()),
            "mad_se": float(((j["rapm"] - j["rapm_e"]).abs() / j["rapm_se"]).mean()),
            "top10_overlap": len(top_n & top_e) / 10}, j


def out_of_sample(nba: pl.DataFrame, espn: pl.DataFrame, lam: float) -> dict:
    """Train on games before the median date from each source; score stats.nba.com stints after it."""
    common = set(nba["game_id"].unique().to_list()) & set(espn["game_id"].unique().to_list())
    n, e = nba.filter(pl.col("game_id").is_in(common)), espn.filter(pl.col("game_id").is_in(common))
    dates = sorted(n["game_date"].unique().to_list())
    split: dt.date = dates[len(dates) // 2]
    test = n.filter(pl.col("game_date") >= split)
    a = oos_mse(n.filter(pl.col("game_date") < split), test, lam)
    b = oos_mse(e.filter(pl.col("game_date") < split), test, lam)
    return {"split": split.isoformat(), "train_games": n.filter(pl.col("game_date") < split)["game_id"].n_unique(),
            "test_games": test["game_id"].n_unique(), "mse_nba": a["rapm"], "mse_espn": b["rapm"],
            "mse_intercept": a["intercept"]}


def compare_report(nba: pl.DataFrame, espn: pl.DataFrame, failed: list[str], cfg: RapmCfg,
                   names: dict[int, tuple[str, str]]) -> str:
    ag = agreement(nba, espn)
    ra, j = rapm_agreement(nba, espn, cfg)
    oos = out_of_sample(nba, espn, cfg.lam)
    gain_n = oos["mse_intercept"] - oos["mse_nba"]
    gain_e = oos["mse_intercept"] - oos["mse_espn"]
    ok = ra["r_rapm"] >= 0.9 and gain_e > 0
    top = j.sort("rapm", descending=True).head(10)
    rows = "\n".join(
        f"| {names.get(int(r['player_id']), (str(r['player_id']), ''))[0]} | {r['rapm']:+.2f} | {r['rapm_e']:+.2f} "
        f"| {r['rapm_se']:.2f} |" for r in top.iter_rows(named=True))
    return f"""# RAPM from ESPN play-by-play vs stats.nba.com

GitHub Actions cannot reach stats.nba.com, so cloud runs build stints from ESPN's game play-by-play
(src/nba/ingest/espn_pbp.py). This report compares the two sources on the same games.
Generated by `uv run nba rapm espn-compare`.

## 1. Stint data
| Check | Result |
|---|---|
| Games compared | {ag['games']} (ESPN failed on {len(failed)}) |
| Final score reproduced (both teams) | {ag['points_match']:.1%} of games |
| Player minutes per game: mean abs difference | {ag['min_mad']:.2f} min ({ag['min_exact']:.1%} identical, \
{ag['min_off_1']:.1%} off by > 1 min) |
| Possessions per game: mean difference (ESPN − NBA) | {ag['poss_mean_diff']:+.2f} (mean abs \
{ag['poss_abs_diff']:.2f}; r = {ag['poss_r']:.3f}) |
| Largest possession difference | {ag['worst']} |
| Time with 5 v 5 identified | NBA {ag['valid_nba']:.1%} · ESPN {ag['valid_espn']:.1%} |
| ESPN players not matched to an NBA id | {ag['unmatched_players']} |

## 2. RAPM on the same games (λ = {cfg.lam:g}, players with ≥ {cfg.min_poss_reliable:g} offensive possessions)
| | r (ESPN vs NBA) |
|---|---|
| RAPM | {ra['r_rapm']:.3f} |
| Offense | {ra['r_rapm_o']:.3f} |
| Defense | {ra['r_rapm_d']:.3f} |

{ra['players']} players. Mean |difference| {ra['mad']:.2f} points per 100 = {ra['mad_se']:.2f} standard errors.
Top-10 overlap {ra['top10_overlap']:.0%}.

| Top 10 (NBA stints) | RAPM (NBA) | RAPM (ESPN) | SE |
|---|---|---|---|
{rows}

## 3. Out of sample
RAPM fitted on games before {oos['split']} ({oos['train_games']} games) from each source, then scored on the
stats.nba.com stints after it ({oos['test_games']} games): possession-weighted squared error of points per 100.

| Model | MSE | Gain vs intercept |
|---|---|---|
| Intercept only (league average) | {oos['mse_intercept']:.1f} | — |
| RAPM from stats.nba.com stints | {oos['mse_nba']:.1f} | {gain_n:+.2f} |
| RAPM from ESPN stints | {oos['mse_espn']:.1f} | {gain_e:+.2f} |

Stint-level scoring is very noisy (a stint averages a handful of possessions), so gains are small in absolute
terms; what matters is the comparison between the two sources.

## Verdict
{"ESPN stints are a faithful stand-in: cloud runs refit RAPM from them daily, and local runs replace each game "
 "with the stats.nba.com version when they run." if ok else
 "ESPN stints are NOT close enough: cloud runs keep carrying RAPM forward from the last full snapshot."}
"""
