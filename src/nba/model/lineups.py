"""Lineups: 2-, 3- and 5-man unit ratings from play-by-play stints, and each team's closing lineup.

Each stint (10 fixed players) becomes two team-side rows: the unit, its points for/against, possessions and
whether it was "closing" time (stint midpoint in the last `clutch_seconds` of the 4th quarter or in overtime,
score within `clutch_margin` when the unit checked in). Units are aggregated per team:
  ortg / drtg / net = points for / against / difference per 100 possessions;
  exp_net = possession-weighted sum of the five on-court players' RAPM (for pairs and trios: the five who were
            actually out there with them), i.e. what the players' individual impact says the unit should do.
Closing lineups per team: "used" = the five-man unit with the most closing minutes (its real closing record);
"paper" = the highest exp_net among five-man units with at least `paper_min_minutes` together.
"""

from __future__ import annotations

from itertools import combinations

import numpy as np
import polars as pl

from nba.config import Lineups

REG_END = 28800  # tenths of a second at the end of regulation


def team_sides(stints: pl.DataFrame, schedule: pl.DataFrame, cfg: Lineups) -> pl.DataFrame:
    """One row per stint per team: game_id, team, unit (5 sorted ids), seconds, poss, pts_for, pts_against, clutch."""
    s = stints.filter(pl.col("valid")).sort("game_id", "start").with_columns(
        (pl.col("home_pts").cum_sum().over("game_id") - pl.col("home_pts")
         - pl.col("away_pts").cum_sum().over("game_id") + pl.col("away_pts")).alias("margin_start"),
        ((pl.col("start") + pl.col("end")) / 2).alias("mid"))
    s = s.with_columns(((pl.col("mid") >= REG_END - 10 * cfg.clutch_seconds)
                        & (pl.col("margin_start").abs() <= cfg.clutch_margin)).alias("clutch"))
    s = s.join(schedule.select("game_id", "home", "away"), on="game_id", how="inner")
    keep = ["game_id", "seconds", "poss", "clutch"]
    home = s.select(*keep, pl.col("home").alias("team"), pl.col("home_ids").alias("unit"),
                    pl.col("home_pts").alias("pts_for"), pl.col("away_pts").alias("pts_against"))
    away = s.select(*keep, pl.col("away").alias("team"), pl.col("away_ids").alias("unit"),
                    pl.col("away_pts").alias("pts_for"), pl.col("home_pts").alias("pts_against"))
    return pl.concat([home, away]).with_columns(pl.col("unit").list.sort())


def unit_ratings(sides: pl.DataFrame, size: int, rapm: dict[int, float] | None = None) -> pl.DataFrame:
    """Aggregate team sides into units of `size` players (5 = whole lineups; 2/3 = every pair/trio in them)."""
    df = sides
    if rapm is not None:
        df = df.with_columns(pl.col("unit").map_elements(lambda u: float(sum(rapm.get(int(i), 0.0) for i in u)),
                                                         return_dtype=pl.Float64).alias("_exp"))
    if size < 5:
        df = df.with_columns(pl.col("unit").map_elements(
            lambda u: [list(c) for c in combinations(sorted(u), size)],
            return_dtype=pl.List(pl.List(pl.Int64)))).explode("unit")
    df = df.with_columns(pl.col("unit").list.eval(pl.element().cast(pl.Utf8)).list.join("-").alias("key"))
    c = pl.col("clutch")
    aggs = [pl.col("unit").first(), (pl.col("seconds").sum() / 60).alias("minutes"), pl.col("poss").sum(),
            pl.col("pts_for").sum(), pl.col("pts_against").sum(),
            (pl.col("seconds").filter(c).sum() / 60).alias("clutch_minutes"),
            pl.col("poss").filter(c).sum().alias("clutch_poss"),
            (pl.col("pts_for").filter(c).sum() - pl.col("pts_against").filter(c).sum()).alias("clutch_diff")]
    if rapm is not None:
        aggs.append(((pl.col("_exp") * pl.col("poss")).sum() / pl.col("poss").sum()).alias("exp_net"))
    u = df.group_by("team", "key").agg(aggs)
    per100 = lambda num: pl.when(pl.col("poss") > 0).then(100 * num / pl.col("poss"))  # noqa: E731
    return u.with_columns(
        pl.lit(size).alias("size"), per100(pl.col("pts_for")).alias("ortg"),
        per100(pl.col("pts_against")).alias("drtg"), per100(pl.col("pts_for") - pl.col("pts_against")).alias("net"),
        pl.when(pl.col("clutch_poss") > 0).then(100 * pl.col("clutch_diff") / pl.col("clutch_poss"))
        .alias("clutch_net"),
    ).sort("team", "minutes", descending=[False, True])


def closing(units5: pl.DataFrame, cfg: Lineups) -> pl.DataFrame:
    """Per team: key of the most-used closing unit and of the best five on paper."""
    used = units5.filter(pl.col("clutch_minutes") > 0).sort("clutch_minutes", "minutes", descending=True) \
        .group_by("team", maintain_order=True).first().select("team", pl.col("key").alias("used_key"))
    paper = units5.filter((pl.col("minutes") >= cfg.paper_min_minutes) & pl.col("exp_net").is_not_null()) \
        .sort("exp_net", descending=True).group_by("team", maintain_order=True).first() \
        .select("team", pl.col("key").alias("paper_key"))
    return used.join(paper, on="team", how="full", coalesce=True)


def lineup_table(stints: pl.DataFrame, schedule: pl.DataFrame, rapm: dict[int, float], cfg: Lineups) -> pl.DataFrame:
    """The slim per-snapshot table: per team and size, the most-used units plus the best-rated ones,
    flagged `rated` (above the minutes floor) and `closing_used` / `closing_paper`."""
    sides = team_sides(stints, schedule, cfg)
    out = []
    close = None
    for size in (5, 3, 2):
        u = unit_ratings(sides, size, rapm).with_columns(
            (pl.col("minutes") >= cfg.min_minutes.get(size, 0)).alias("rated"))
        if size == 5:
            close = closing(u, cfg)
            u = u.join(close, on="team", how="left").with_columns(
                (pl.col("key") == pl.col("used_key")).fill_null(False).alias("closing_used"),
                (pl.col("key") == pl.col("paper_key")).fill_null(False).alias("closing_paper"),
            ).drop("used_key", "paper_key")
        else:
            u = u.with_columns(pl.lit(False).alias("closing_used"), pl.lit(False).alias("closing_paper"))
        k = cfg.keep_per_team.get(size, 10)
        by_min = pl.col("minutes").rank("ordinal", descending=True).over("team") <= k
        by_net = (pl.when(pl.col("rated")).then(pl.col("net")).rank("ordinal", descending=True).over("team") <= k) \
            .fill_null(False)
        out.append(u.filter(by_min | by_net | pl.col("closing_used") | pl.col("closing_paper")))
    cols = ["team", "size", "key", "unit", "minutes", "poss", "ortg", "drtg", "net", "exp_net", "clutch_minutes",
            "clutch_net", "rated", "closing_used", "closing_paper"]
    nums = ["minutes", "poss", "ortg", "drtg", "net", "exp_net", "clutch_minutes", "clutch_net"]
    return pl.concat([o.select(cols) for o in out]).with_columns(pl.col(nums).round(2).cast(pl.Float32)) \
        .sort("team", "size", "minutes", descending=[False, True, True])


# ---------------------------------------------------------------- out-of-sample check
def split_backtest(stints: pl.DataFrame, schedule: pl.DataFrame, lam: float, cfg: Lineups,
                   min_minutes: dict[int, float] | None = None, prev: pl.DataFrame | None = None,
                   prev_scale: float = 0.5) -> dict:
    """Fit RAPM on games up to the median date only, then predict each unit's net rating in the later games
    from (a) its earlier raw net, (b) its players' earlier RAPM, (c) a 50/50 blend. With `prev` (last season's
    RAPM: player_id, o, d) the player side is mRAPM (that prior x prev_scale) instead of pure RAPM."""
    from nba.model.rapm import fit_rapm
    min_minutes = min_minutes or {5: 15.0, 2: 40.0}
    dates = stints["game_date"].unique().sort()
    split = dates[len(dates) // 2 - 1]
    first, second = stints.filter(pl.col("game_date") <= split), stints.filter(pl.col("game_date") > split)
    t = fit_rapm(first, lam).table if prev is None else \
        fit_rapm(first, lam, prior=prev, prior_scale=prev_scale, prior_cols=("o", "d")).table
    rapm = dict(zip(t["player_id"].to_list(), t["rapm"].to_list(), strict=True))
    s1, s2 = team_sides(first, schedule, cfg), team_sides(second, schedule, cfg)
    out: dict = {"split": split, "games_first": first["game_id"].n_unique(),
                 "games_second": second["game_id"].n_unique(), "min_minutes": min_minutes}
    for size, mm in min_minutes.items():
        out[size] = backtest_split(unit_ratings(s1, size, rapm), unit_ratings(s2, size), mm)
    return out


def lineup_report(res: dict, date: str, res_m: dict | None = None) -> str:
    """reports/lineups.md from split_backtest() (res_m: the same with mRAPM on the player side)."""
    names = {"raw": "Earlier raw net rating", "rapm": "Players' earlier RAPM (sum)", "blend": "50/50 blend"}
    lines = [f"# Lineups: out-of-sample check ({date})", "",
             f"Games through {res['split']} ({res['games_first']} games) predict the {res['games_second']} games "
             "after. RAPM is refit on the earlier games only, so nothing from the later games leaks in. Units need the "
             "minutes below in both halves; correlations and errors are weighted by later possessions.", ""]
    for size, label in ((5, "Five-man units"), (2, "Two-man pairs")):
        r = res.get(size, {})
        lines += [f"## {label} (≥ {res['min_minutes'][size]:g} min in each half, n = {r.get('n', 0)})", ""]
        if "r_raw" not in r:
            lines += ["Too few units qualify yet.", ""]
            continue
        lines += ["| Predictor of later net rating | r | RMSE (pts / 100) |", "|---|---:|---:|"]
        lines += [f"| {names[k]} | {r[f'r_{k}']:.2f} | {r[f'rmse_{k}']:.1f} |" for k in ("raw", "rapm", "blend")]
        rm = (res_m or {}).get(size, {})
        if "r_rapm" in rm:
            lines += [f"| Players' earlier mRAPM (sum; last season's RAPM as prior) | {rm['r_rapm']:.2f} | "
                      f"{rm['rmse_rapm']:.1f} |",
                      f"| 50/50 blend with mRAPM | {rm['r_blend']:.2f} | {rm['rmse_blend']:.1f} |"]
        best = max(("raw", "rapm", "blend"), key=lambda k: r[f"r_{k}"] if r[f"r_{k}"] == r[f"r_{k}"] else -9)
        lines += ["", f"Best predictor here: **{names[best]}**.", ""]
    lines += ["**Honest limits.** Early in the season both halves are small, so these numbers move a lot from day "
              "to day. A lineup's raw net rating over a few dozen minutes is mostly noise; that is why the team pages "
              "show the RAPM-based expected net next to it.", ""]
    return "\n".join(lines)



def _wcorr(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    mx, my = np.average(x, weights=w), np.average(y, weights=w)
    cov = np.average((x - mx) * (y - my), weights=w)
    var = np.average((x - mx) ** 2, weights=w) * np.average((y - my) ** 2, weights=w)
    return float(cov / np.sqrt(var)) if var > 0 else float("nan")   # a constant predictor has no correlation


def backtest_split(first: pl.DataFrame, second: pl.DataFrame, min_minutes: float) -> dict[str, float]:
    """first/second: unit_ratings of the two halves (first with exp_net from first-half RAPM). Units with
    >= min_minutes in both halves; predict second-half net, weighted by second-half possessions."""
    j = first.select("team", "key", pl.col("net").alias("net1"), "exp_net", pl.col("minutes").alias("m1")) \
        .join(second.select("team", "key", pl.col("net").alias("net2"), pl.col("poss").alias("w"),
                            pl.col("minutes").alias("m2")), on=["team", "key"]) \
        .filter((pl.col("m1") >= min_minutes) & (pl.col("m2") >= min_minutes)).drop_nulls()
    if j.height < 5:
        return {"n": j.height}
    y, w = j["net2"].to_numpy(), j["w"].to_numpy()
    res: dict[str, float] = {"n": j.height}
    for name, x in (("raw", j["net1"].to_numpy()), ("rapm", j["exp_net"].to_numpy()),
                    ("blend", 0.5 * (j["net1"].to_numpy() + j["exp_net"].to_numpy()))):
        res[f"r_{name}"] = _wcorr(x, y, w)
        res[f"rmse_{name}"] = float(np.sqrt(np.average((x - y) ** 2, weights=w)))
    return res
