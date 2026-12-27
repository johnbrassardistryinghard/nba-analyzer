"""Backtest of the season sim (`nba sim backtest` -> reports/sim.md). Every prediction uses data from before its date.

2025-26 (complete season, data/ref/games_2025-26.parquet): from every `every_days`-th day the rest of the season is
simulated with the game-results rating (ratings.fit_ratings, no prior: 2024-25 is not on file) and scored against
the final standings:
    final wins  CRPS (continuous ranked probability score, in wins; lower is better), MAE of the mean, share of
                teams inside the 10th-90th percentile range (80% if calibrated)
    top 6 / top 10 of the conference (standings.rank_conference tiebreakers)  Brier and log loss
2026-27 (season so far): from every game day, the games from that day through the last final game, with the live
rating (results + roster blend) rebuilt as of the day. Scored: each team's wins in that window (CRPS, range
coverage) and every game's P(home win) (sim.game_probs, closed form) by days ahead.
Arms differ only in the sim settings (drift, starting uncertainty, return dates); they share ratings and random
numbers.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable

import numpy as np
import polars as pl

from nba.config import TeamOutlook
from nba.model.sim import game_probs, simulate


def crps(samples: np.ndarray, y: np.ndarray) -> np.ndarray:
    """CRPS of sample forecasts, one per column: E|X - y| - 0.5 E|X - X'| (samples: sims x items, y: items)."""
    x = np.sort(np.asarray(samples, dtype=float), axis=0)
    m = x.shape[0]
    term1 = np.abs(x - np.asarray(y, dtype=float)[None, :]).mean(axis=0)
    i = np.arange(1, m + 1)[:, None]
    spread = 2.0 * ((2 * i - m - 1) * x).sum(axis=0) / (m * m)       # E|X - X'| from the order statistics
    return term1 - 0.5 * spread


def logloss(p: np.ndarray, y: np.ndarray) -> float:
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    y = np.asarray(y, dtype=float)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def brier(p: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean((np.asarray(p, dtype=float) - np.asarray(y, dtype=float)) ** 2))


# ---------------------------------------------------------------- inputs

def prev_season_games(prev_rows: pl.DataFrame, codes: list[str], exclude: list[dt.date]) -> pl.DataFrame:
    """Last season's team-game rows that count in the standings: NBA teams only, excluded dates dropped."""
    return prev_rows.filter(pl.col("team").is_in(codes) & pl.col("opp").is_in(codes)
                            & ~pl.col("game_date").is_in(exclude))


def final_standings(team_rows: pl.DataFrame, meta: pl.DataFrame) -> pl.DataFrame:
    """team, conference, w, l, seed (1-15) from a full season of team-game rows (meta: team, conference, division)."""
    from nba.model.standings import head_to_head, rank_conference, records
    t = team_rows.with_columns((pl.col("pts") > pl.col("opp_pts")).alias("win"))
    rec = records(t, meta)
    h2h = head_to_head(t)
    out = [rank_conference(rec, h2h, c)[0].select("team", "conference", "w", "l", "seed") for c in ("East", "West")]
    return pl.concat(out)


def state(games: pl.DataFrame, d: dt.date, conf: dict[str, str], ratings: dict[str, float]) -> pl.DataFrame:
    """The sim's teams frame as of the morning of d: record and games before d, rating."""
    g = games.filter(pl.col("game_date") < d)
    long = pl.concat([g.select(pl.col("home").alias("team"), (pl.col("margin") > 0).alias("win")),
                      g.select(pl.col("away").alias("team"), (pl.col("margin") < 0).alias("win"))])
    rec = long.group_by("team").agg(pl.col("win").sum().alias("w"), pl.len().alias("games"))
    teams = pl.DataFrame({"team": sorted(conf), "conference": [conf[t] for t in sorted(conf)]})
    return teams.join(rec, on="team", how="left").with_columns(
        pl.col("w").fill_null(0).cast(pl.Int64), pl.col("games").fill_null(0).cast(pl.Int64)).with_columns(
        (pl.col("games") - pl.col("w")).alias("l"),
        pl.col("team").replace_strict(ratings, default=0.0, return_dtype=pl.Float64).alias("game_rtg"))


def schedule_from(games: pl.DataFrame, d: dt.date) -> pl.DataFrame:
    """home, away, game_date, status (3 = played before d) for the season's games."""
    return games.select("home", "away", "game_date").with_columns(
        pl.when(pl.col("game_date") < d).then(3).otherwise(1).alias("status"))


def _cfg(outlook: TeamOutlook, sd_scale: float) -> TeamOutlook:
    return outlook if sd_scale == 1.0 else outlook.model_copy(
        update={"game_margin_sd": outlook.game_margin_sd * sd_scale})


# ---------------------------------------------------------------- 2025-26: whole season from each date

def season_backtest(games: pl.DataFrame, final: pl.DataFrame, rate: Callable[[dt.date], dict[str, float]],
                    dates: list[dt.date], arms: dict[str, dict], outlook: TeamOutlook, game_sd: float,
                    sims: int) -> pl.DataFrame:
    """One row per (arm, date, team): mean, p10, p90 and CRPS of final wins, P(top 6), P(top 10), mean seed, and the
    actual outcome. arms: name -> {drift, sd_scale}."""
    conf = dict(zip(final["team"].to_list(), final["conference"].to_list(), strict=True))
    act = final.sort("team")
    y_w, y_seed = act["w"].to_numpy().astype(float), act["seed"].to_numpy()
    rows = []
    for d in dates:
        teams = state(games, d, conf, rate(d))
        sched = schedule_from(games, d)
        for name, a in arms.items():
            res = simulate(teams, sched, _cfg(outlook, a.get("sd_scale", 1.0)), sims=sims, game_sd=game_sd,
                           drift=a.get("drift", 0.0), start=d, keep_samples=True)
            W = res.wins
            c = crps(W, y_w)
            t = res.teams.sort("team")
            for i, team in enumerate(res.codes):
                rows.append({"arm": name, "date": d, "team": team, "mean": float(W[:, i].mean()),
                             "p10": float(np.percentile(W[:, i], 10)), "p90": float(np.percentile(W[:, i], 90)),
                             "crps": float(c[i]), "p_top6": float(t["top6_pct"][i]) / 100,
                             "p_top10": float(t["top6_pct"][i] + t["playin_pct"][i]) / 100,
                             "avg_seed": float(t["avg_seed"][i]), "w": y_w[i], "seed": int(y_seed[i])})
    return pl.DataFrame(rows)


def summarize_season(rows: pl.DataFrame) -> pl.DataFrame:
    """Per arm: final-wins CRPS / MAE / 80% coverage, top-6 and top-10 Brier and log loss, seed MAE."""
    out = []
    for (arm,), g in rows.group_by("arm", maintain_order=True):
        y6 = (g["seed"] <= 6).to_numpy()
        y10 = (g["seed"] <= 10).to_numpy()
        out.append({"arm": arm, "n": g.height, "crps": float(g["crps"].mean()),
                    "mae": float((g["mean"] - g["w"]).abs().mean()),
                    "cover80": float(((g["w"] >= g["p10"]) & (g["w"] <= g["p90"])).mean()),
                    "brier6": brier(g["p_top6"].to_numpy(), y6), "ll6": logloss(g["p_top6"].to_numpy(), y6),
                    "brier10": brier(g["p_top10"].to_numpy(), y10), "ll10": logloss(g["p_top10"].to_numpy(), y10),
                    "seed_mae": float((g["avg_seed"] - g["seed"]).abs().mean())})
    return pl.DataFrame(out)


# ---------------------------------------------------------------- 2026-27: the games played since each date

def window_backtest(games: pl.DataFrame, conf: dict[str, str], rate: Callable[[dt.date], dict[str, float]],
                    dates: list[dt.date], arms: dict[str, dict], outlook: TeamOutlook, game_sd: float, sims: int,
                    adj_on: Callable[[dt.date, str], pl.DataFrame | None] | None = None
                    ) -> tuple[pl.DataFrame, pl.DataFrame]:
    """(team rows: arm, date, team, mean, p10, p90, crps, actual window wins; game rows: arm, date, game_id,
    days_ahead, p, y). arms: name -> {drift, sd_scale, returns (a mode for adj_on(d, mode), e.g. "outs")}."""
    team_rows, game_rows = [], []
    for d in dates:
        win = games.filter(pl.col("game_date") >= d)
        if win.height == 0:
            continue
        r = rate(d)
        teams = state(games, d, conf, r).with_columns(pl.lit(0).cast(pl.Int64).alias("w"),
                                                       pl.lit(0).cast(pl.Int64).alias("l"))
        sched = win.select("home", "away", "game_date").with_columns(pl.lit(1).alias("status"))
        long = pl.concat([win.select(pl.col("home").alias("team"), (pl.col("margin") > 0).alias("x")),
                          win.select(pl.col("away").alias("team"), (pl.col("margin") < 0).alias("x"))])
        actual = dict(long.group_by("team").agg(pl.col("x").sum()).iter_rows())
        y = (win["margin"] > 0).to_numpy()
        ahead = np.array([(g - d).days for g in win["game_date"].to_list()])
        adj_cache: dict[str, pl.DataFrame | None] = {}
        for name, a in arms.items():
            mode = a.get("returns")
            if mode and mode not in adj_cache:
                adj_cache[mode] = adj_on(d, mode) if adj_on else None
            adj = adj_cache.get(mode) if mode else None
            if mode and adj is None:
                continue
            cfg = _cfg(outlook, a.get("sd_scale", 1.0))
            res = simulate(teams, sched, cfg, sims=sims, game_sd=game_sd, drift=a.get("drift", 0.0), adj=adj,
                           start=d, keep_samples=True)
            W = res.wins
            yw = np.array([actual.get(t, 0) for t in res.codes], dtype=float)
            played = np.array([t in actual for t in res.codes])
            c = crps(W, yw)
            for i, team in enumerate(res.codes):
                if played[i]:
                    team_rows.append({"arm": name, "date": d, "team": team, "mean": float(W[:, i].mean()),
                                      "p10": float(np.percentile(W[:, i], 10)),
                                      "p90": float(np.percentile(W[:, i], 90)), "crps": float(c[i]), "w": yw[i]})
            p = game_probs(teams, win, cfg, game_sd, drift=a.get("drift", 0.0), adj=adj, start=d)
            for gid, k, pi, yi in zip(win["game_id"].to_list(), ahead.tolist(), p.tolist(), y.tolist(), strict=True):
                game_rows.append({"arm": name, "date": d, "game_id": gid, "days_ahead": k, "p": pi, "y": bool(yi)})
    return pl.DataFrame(team_rows), pl.DataFrame(game_rows)


def horizon_label(k: int, horizons: list[int]) -> str:
    lo = 0
    for h in horizons:
        if k <= h:
            return f"{lo}–{h} days"
        lo = h + 1
    return f"{lo}+ days"


def summarize_window(team_rows: pl.DataFrame, game_rows: pl.DataFrame, horizons: list[int],
                     dates: list[dt.date] | None = None) -> pl.DataFrame:
    """Per arm: window-wins CRPS and 80% coverage, per-game log loss and Brier overall and by days ahead.
    dates: only these start dates (e.g. the days every arm ran)."""
    tr, gr = team_rows, game_rows
    if dates is not None:
        tr = tr.filter(pl.col("date").is_in(dates))
        gr = gr.filter(pl.col("date").is_in(dates))
    out = []
    for (arm,), g in tr.group_by("arm", maintain_order=True):
        gg = gr.filter(pl.col("arm") == arm)
        row = {"arm": arm, "dates": g["date"].n_unique(), "team_windows": g.height, "crps": float(g["crps"].mean()),
               "cover80": float(((g["w"] >= g["p10"]) & (g["w"] <= g["p90"])).mean()),
               "games": gg.height, "logloss": logloss(gg["p"].to_numpy(), gg["y"].to_numpy()),
               "brier": brier(gg["p"].to_numpy(), gg["y"].to_numpy())}
        lab = gg.with_columns(pl.col("days_ahead").map_elements(lambda k: horizon_label(k, horizons),
                                                                return_dtype=pl.Utf8).alias("_h"))
        for (h,), hg in lab.group_by("_h", maintain_order=True):
            row[f"ll {h}"] = logloss(hg["p"].to_numpy(), hg["y"].to_numpy())
            row[f"n {h}"] = hg.height
        out.append(row)
    return pl.DataFrame(out)


# ---------------------------------------------------------------- preseason prior (M1 walk-forward)

def prior_grid(games: pl.DataFrame, teams: list[str], last: dict[str, float], pre: dict[str, float],
               gcfg, carry_grid: list[float], pre_grid: list[float], tune_until: dt.date, *, home: float,
               b2b: float) -> pl.DataFrame:
    """M1 walk-forward over this season for every (carryover, preseason_weight): log loss and Brier on games
    before tune_until (tuning), from it (test) and all."""
    from nba.model.ratings import fit_ratings, score, season_prior, walk_forward
    rows = []
    for a in carry_grid:
        for b in pre_grid:
            c = gcfg.model_copy(update={"carryover": a, "preseason_weight": b})
            prior = season_prior(last, pre, teams, c)
            wf = walk_forward(games, lambda d, prior=prior: fit_ratings(games, d, gcfg, teams=teams, home=home,
                                                                        b2b=b2b, prior=prior),
                              home_pts=home, b2b_pts=b2b)
            row = {"carryover": a, "preseason": b}
            for lab, part in (("tune", wf.filter(pl.col("game_date") < tune_until)),
                              ("test", wf.filter(pl.col("game_date") >= tune_until)), ("all", wf)):
                sc = score(part["pred"].to_numpy(), part["margin"].to_numpy(), gcfg.margin_sd)
                row |= {f"n_{lab}": sc["n"], f"ll_{lab}": sc["logloss"], f"brier_{lab}": sc["brier"]}
            rows.append(row)
    return pl.DataFrame(rows)
