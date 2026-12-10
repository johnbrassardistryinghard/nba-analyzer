"""Trade machine: how a trade moves each team's rating for the rest of the season.

Team strength is the minutes-weighted sum of player impact (impact ensemble, points per 100 on the floor):
  S(team) = sum over its players of (x - repl) * minutes share * 5            (5 players on the floor)
Across teams, net rating ~ net_per_impact * S (fit below). A trade moves players, so for each team
  delta = net_per_impact * [ sum_in (x - repl) * mpg / 48  -  sum_out (x - repl) * mpg / 48 ]
The minutes an incoming player takes, or an outgoing player frees, are assumed to come from / go to
replacement-level players (repl). delta is added to the season-sim rating for the remaining games.
Salaries: a simplified CBA check (incoming <= salary_match_pct x outgoing + cushion); a warning, not a rule.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl

from nba.config import Trade


def _value(r: dict, cfg: Trade) -> float:
    """A player's contribution to team rating at his minutes (points per 100)."""
    x = r.get(cfg.impact_col)
    x = cfg.replacement_impact if x is None or x != x else x
    return cfg.net_per_impact * (x - cfg.replacement_impact) * (r.get("mpg") or 0.0) / 48.0


def trade_delta(players: pl.DataFrame, moves: list[tuple[str, str]], cfg: Trade) -> dict[str, float]:
    """moves: (player_key, destination team). Returns {team: rating change} for every team involved."""
    rows = {r["player_key"]: r for r in players.filter(pl.col("player_key").is_in([k for k, _ in moves]))
            .iter_rows(named=True)}
    out: dict[str, float] = {}
    for key, dest in moves:
        r = rows[key]
        v = _value(r, cfg)
        out[r["team"]] = out.get(r["team"], 0.0) - v
        out[dest] = out.get(dest, 0.0) + v
    return out


def salary_check(players: pl.DataFrame, moves: list[tuple[str, str]], cfg: Trade) -> dict[str, dict]:
    """{team: {out, in, ok}}; ok = incoming <= pct x outgoing + cushion (always ok when taking in less)."""
    rows = {r["player_key"]: r for r in players.filter(pl.col("player_key").is_in([k for k, _ in moves]))
            .iter_rows(named=True)}
    res: dict[str, dict] = {}
    for key, dest in moves:
        r = rows[key]
        s = r.get("salary") or 0.0
        res.setdefault(r["team"], {"out": 0.0, "in": 0.0})["out"] += s
        res.setdefault(dest, {"out": 0.0, "in": 0.0})["in"] += s
    for v in res.values():
        v["ok"] = v["in"] <= v["out"] or v["in"] <= cfg.salary_match_pct * v["out"] + cfg.salary_match_cushion
    return res


# ---------------------------------------------------------------- calibration + out-of-sample (nba trade fit)

def replacement_level(players: pl.DataFrame, impact_col: str, rotation: int = 9) -> float:
    """Minutes-weighted impact of each team's players outside its top `rotation` by minutes."""
    p = players.filter(pl.col(impact_col).is_not_null() & (pl.col("total_min") > 0))
    p = p.with_columns(pl.col("total_min").rank("ordinal", descending=True).over("team").alias("_r"))
    b = p.filter(pl.col("_r") > rotation)
    return float((b[impact_col] * b["total_min"]).sum() / b["total_min"].sum())


def strength(players: pl.DataFrame, minutes: str, impact_col: str, repl: float) -> pl.DataFrame:
    """team, S = sum (x - repl) * minutes share * 5 (unknown impact counts as replacement level)."""
    p = players.filter(pl.col(minutes) > 0).with_columns(pl.col(impact_col).fill_null(repl).alias("_x"))
    return p.group_by("team").agg(
        (((pl.col("_x") - repl) * pl.col(minutes)).sum() / pl.col(minutes).sum() * 5).alias("S"))


def fit_slope(players: pl.DataFrame, teams: pl.DataFrame, impact_col: str, repl: float) -> tuple[float, float]:
    """OLS of team net rating on strength (with intercept: strength is measured above replacement, so it averages
    well above 0 while net rating averages 0). Only the slope matters for a trade. Returns (slope, r)."""
    j = strength(players, "total_min", impact_col, repl).join(teams.select("team", "net_rtg"), on="team").drop_nulls()
    s, y = j["S"].to_numpy(), j["net_rtg"].to_numpy()
    return float(np.polyfit(s, y, 1)[0]), float(np.corrcoef(s, y)[0, 1])


def minutes_shift_backtest(p_mid: pl.DataFrame, p_end: pl.DataFrame, t_mid: pl.DataFrame, t_end: pl.DataFrame,
                           impact_col: str) -> dict:
    """Freeze impacts, replacement level and slope at the midpoint. Predict each team's change in margin
    (second-half games vs first-half games) from the change in who played: first-half minutes vs second-half
    minutes, valued with midpoint impacts. Players new after the midpoint count as replacement level."""
    repl = replacement_level(p_mid, impact_col)
    slope, r_fit = fit_slope(p_mid, t_mid, impact_col, repl)
    mid = p_mid.select("player_key", "team", impact_col, pl.col("total_min").alias("min1"))
    end = p_end.select("player_key", pl.col("team").alias("team_end"), pl.col("total_min").alias("min_end"))
    j = end.join(mid, on="player_key", how="left").with_columns(
        (pl.col("min_end") - pl.col("min1").fill_null(0)).clip(lower_bound=0).alias("min2"))
    s1 = strength(mid.rename({"min1": "m"}), "m", impact_col, repl).rename({"S": "S1"})
    s2 = strength(j.select(pl.col("team_end").alias("team"), impact_col, pl.col("min2").alias("m")), "m",
                  impact_col, repl).rename({"S": "S2"})
    tm = t_mid.select("team", pl.col("mov").alias("mov1"), pl.col("games").alias("g1"))
    te = t_end.select("team", pl.col("mov").alias("mov_end"), pl.col("games").alias("g_end"))
    tt = te.join(tm, on="team").with_columns(
        ((pl.col("mov_end") * pl.col("g_end") - pl.col("mov1") * pl.col("g1")) / (pl.col("g_end") - pl.col("g1")))
        .alias("mov2"))
    d = tt.join(s1, on="team").join(s2, on="team").with_columns(
        (pl.col("mov2") - pl.col("mov1")).alias("actual"), (slope * (pl.col("S2") - pl.col("S1"))).alias("pred"))
    a, pr = d["actual"].to_numpy(), d["pred"].to_numpy()
    return {"repl": repl, "slope": slope, "r_fit": r_fit, "n": d.height,
            "r": float(np.corrcoef(pr, a)[0, 1]), "rmse_model": float(np.sqrt(np.mean((a - pr) ** 2))),
            "rmse_zero": float(np.sqrt(np.mean(a ** 2))), "teams": d.sort("pred")}


def trade_report(res: dict, full: tuple[float, float, float], mid: dt.date, end: dt.date) -> str:
    repl, slope, r = full
    t = res["teams"]

    def row(x: dict) -> str:
        return f"| {x['team']} | {x['S1']:+.2f} | {x['S2']:+.2f} | {x['pred']:+.1f} | {x['actual']:+.1f} |"

    L = ["# Trade machine — calibration and out-of-sample check", "",
         f"## Calibration (latest snapshot, {end})", "",
         f"- replacement level = **{repl:+.2f}** (minutes-weighted impact outside each team's top 9)",
         f"- team net rating ≈ **{slope:.2f}** × strength (r = {r:.2f}, 30 teams)", "",
         f"## Out of sample: does a change in who plays predict a change in results? (midpoint {mid})", "",
         "Impacts, replacement level and slope frozen at the midpoint snapshot. For each team, strength from "
         "first-half minutes vs second-half minutes (injuries, rotation changes, trades) predicts the change in "
         "average margin between the halves.", "",
         f"- midpoint fit: replacement {res['repl']:+.2f}, slope {res['slope']:.2f} (r {res['r_fit']:.2f})",
         f"- predicted vs actual change in margin: **r = {res['r']:.2f}** over {res['n']} teams",
         f"- RMSE {res['rmse_model']:.2f} points per game (model) vs {res['rmse_zero']:.2f} (predict no change)", "",
         "| team | strength 1st half | strength 2nd half | predicted Δ margin | actual Δ margin |",
         "|---|---|---|---|---|",
         *[row(x) for x in t.iter_rows(named=True)], ""]
    return "\n".join(L)
