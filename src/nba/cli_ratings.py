"""`nba games pull-prev` and `nba games ratings` (game ratings v2, model/ratings.py)."""

from __future__ import annotations

import datetime as dt
import logging

import polars as pl
import typer
from rich.console import Console

from nba import paths
from nba.model.ratings import load_prev_games, prev_games_path

console = Console()
PREV_COLS = ["game_id", "game_date", "team", "opp", "home", "pts", "opp_pts", "fga", "fta", "oreb", "tov"]


def pull_prev(season: str = typer.Option(None, help="Season, e.g. 2025-26 (default season.yaml game_ratings)."),
              ) -> None:
    """Last season's final scores + possession inputs from ESPN summaries -> data/ref/games_<season>.parquet.
    Uses the summaries cached by `nba rapm prior` (no new calls when they are cached)."""
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s", force=True)
    from nba.config import load_season
    from nba.ingest.boxscores import parse_box
    from nba.ingest.espn_pbp import EspnStintSource
    season = season or load_season().game_ratings.prior_season
    if not season:
        console.print("[red]no game_ratings.prior_season in season.yaml[/red]")
        raise typer.Exit(1)
    y0 = int(season[:4])
    src = EspnStintSource()
    sched = src.season_schedule(dt.date(y0, 10, 1), dt.date(y0 + 1, 4, 30))
    rows, failed = [], []
    for g in sched.iter_rows(named=True):
        try:
            _, t = parse_box(src.summary(g["game_id"].removeprefix("espn:")), g["game_id"], g["game_date"], {})
            rows.append(t.select(PREV_COLS))
        except Exception as exc:  # a broken ESPN box: leave the game out, report it
            failed.append(f"{g['game_id']}: {exc}"[:120])
    out = pl.concat(rows).sort(["game_date", "game_id", "team"])
    f = prev_games_path(season)
    f.parent.mkdir(parents=True, exist_ok=True)
    out.write_parquet(f, compression="zstd", compression_level=19)
    console.print(f"{season}: {out['game_id'].n_unique()} of {sched.height} games ({len(failed)} failed) -> {f}")
    for msg in failed[:10]:
        console.print(f"  [yellow]{msg}")


def published_predictions(cur: pl.DataFrame) -> pl.DataFrame:
    """The shipped model's margin for each final game (snapshot of its own date, configured back-to-back)."""
    from nba.cli import _team_snaps
    from nba.config import load_season, load_weights
    from nba.model.games import backtest_games
    cfg, outlook = load_season().games, load_weights().team_outlook
    sched = cur.select("game_id", "game_date", "home", "away", pl.lit(3).alias("status"),
                       pl.col("pts_home").alias("home_pts"), pl.col("pts_away").alias("away_pts"))
    bt = backtest_games(_team_snaps(), sched, outlook, cfg)
    b2b = bt["b2b_away"].cast(pl.Float64) - bt["b2b_home"].cast(pl.Float64)
    return bt.select("game_date", "home", "away", (pl.col("margin_pred") + cfg.b2b_points * b2b).alias("pred"))


def stored_market() -> pl.DataFrame | None:
    """Market lines frozen with each day's slate (snapshots/<date>/games.parquet)."""
    from nba.clean.snapshot import snapshot_dates
    frames = []
    for d in snapshot_dates():
        f = paths.snapshots_dir() / d.isoformat() / "games.parquet"
        if f.exists():
            g = pl.read_parquet(f)
            if {"mkt_p_home", "mkt_spread"} <= set(g.columns):
                frames.append(g.select("game_date", "home", "away", "mkt_p_home", "mkt_spread"))
    return pl.concat(frames, how="vertical_relaxed") if frames else None


def ratings(write: bool = typer.Option(True, help="Write reports/game_ratings.md.")) -> None:
    """Tune the game-results rating on last season, test it on every game this season -> reports/game_ratings.md."""
    from nba.config import load_season, load_weights
    from nba.ingest.boxscores import load_box
    from nba.model.ratings import final_ratings, game_results
    from nba.model.ratings_eval import report, sensitivity, test, tune
    season, outlook = load_season(), load_weights().team_outlook
    cfg, gcfg = season.game_ratings, season.games
    prev_rows = load_prev_games(cfg.prior_season)
    if prev_rows is None:
        console.print(f"[red]no data/ref/games_{cfg.prior_season}.parquet: run `nba games pull-prev` first[/red]")
        raise typer.Exit(1)
    home, b2b = outlook.home_court_points, gcfg.b2b_points
    prev = game_results(prev_rows)
    cur = game_results(load_box()[1])
    console.print(f"tuning on {cfg.prior_season}: {prev.height} games ...")
    t = tune(prev, cfg, outlook, home=home, b2b=b2b)
    b = t["best"]
    console.print(f"best: half-life {b['half_life']}, lambda {b['lam']}, SD {b['sd']}: log loss {b['logloss']:.4f} "
                  f"(published method {t['current']['logloss']:.4f})")
    prior = final_ratings(prev, cfg, home=home, b2b=b2b)
    pub = published_predictions(cur)
    r = test(cur, pub, stored_market(), cfg, t, prior, home=home, b2b=b2b,
             published_sd=gcfg.margin_sd)
    t["published_sd"], t["carry_until"] = gcfg.margin_sd, cfg.carryover_tune_until
    t["sensitivity"] = sensitivity(cur, pub, cfg, prior, r, home=home, b2b=b2b, published_sd=gcfg.margin_sd)
    a = r["all"]
    console.print(f"{season.season}: {a['n']} games, new {a['new']['logloss']:.4f} / {a['new']['brier']:.4f} vs "
                  f"published {a['pub']['logloss']:.4f} / {a['pub']['brier']:.4f} (log loss / Brier); "
                  f"carry-over {r['carryover']}; wins={r['wins']}")
    if write:
        out = paths.root() / "reports" / "game_ratings.md"
        out.write_text(report(t, r, cfg.prior_season, season.season, home, b2b), encoding="utf-8")
        console.print(f"-> {out}")


def _old_absences(rows: pl.DataFrame, box_players: pl.DataFrame) -> pl.DataFrame:
    """game_id, m1_adj: the Games page absence rule (value x share of games played) for the players who did not
    take the floor, from each day's snapshot (home minus away, per 100)."""
    from nba.clean.snapshot import read_snapshot
    from nba.config import load_season
    from nba.model.games import absence_adjust
    trade = load_season().trade
    played = box_players.filter(pl.col("player_id").is_not_null() & (pl.col("min").fill_null(0) > 0))
    on_floor = {}
    for gid, pid in played.select("game_id", "player_id").iter_rows():
        on_floor.setdefault(gid, set()).add(pid)
    out = []
    for (d,), grp in rows.group_by("game_date"):
        try:
            p, t, _ = read_snapshot(d)
        except Exception:  # no snapshot that day: no adjustment
            continue
        tg = dict(zip(t["team"].to_list(), [float(g or 0) for g in t["games"].to_list()], strict=True))
        p = p.filter(pl.col("gp").fill_null(0) > 0)
        for g in grp.iter_rows(named=True):
            seen = on_floor.get(g["game_id"], set())
            miss = p.filter(pl.col("team").is_in([g["home"], g["away"]]) & ~pl.col("player_id").is_in(list(seen)))
            adj, _ = absence_adjust(miss, miss["player_key"].to_list(), tg, trade)
            out.append({"game_id": g["game_id"], "m1_adj": adj.get(g["home"], 0.0) - adj.get(g["away"], 0.0)})
    return pl.DataFrame(out, schema={"game_id": pl.Utf8, "m1_adj": pl.Float64})


def strength(write: bool = typer.Option(True, help="Write reports/team_strength.md."),
             grid: bool = typer.Option(True, help="Also run the sensitivity grid (~1 min).")) -> None:
    """Player-based team strength vs the game-results rating, walk-forward over this season ->
    reports/team_strength.md (blend weights for season.yaml team_strength)."""
    from nba.clean.snapshot import read_snapshot
    from nba.config import load_rapm, load_season, load_weights
    from nba.ingest.boxscores import load_box
    from nba.ingest.stints import load_stints
    from nba.model.rapm import fit_rapm, load_prev_prior
    from nba.model.ratings import final_ratings, fit_ratings, game_results, score
    from nba.model.strength import backtest_rows, impact_map
    from nba.model.strength_eval import evaluate, predictions, report
    season, outlook = load_season(), load_weights().team_outlook
    cfg, gcfg = season.team_strength, season.game_ratings
    home, b2b, sd = outlook.home_court_points, season.games.b2b_points, gcfg.margin_sd
    bp, bt = load_box()
    games = game_results(bt)
    teams = sorted(set(games["home"].to_list()) | set(games["away"].to_list()))
    prev_rows = load_prev_games(gcfg.prior_season)
    prior = None
    if prev_rows is not None and gcfg.carryover > 0:
        last = final_ratings(game_results(prev_rows), gcfg, home=home, b2b=b2b)
        prior = {t: gcfg.carryover * last.get(t, 0.0) for t in teams}
    stints, rcfg = load_stints(), load_rapm()
    prev = load_prev_prior(rcfg.prior_season)
    fits, imps = {}, {}

    def rate(d):
        if d not in fits:
            fits[d] = fit_ratings(games, d, gcfg, teams=teams, home=home, b2b=b2b, prior=prior)
        return fits[d]

    def impact(d):
        if d not in imps:
            s = stints.filter(pl.col("game_date") < d)
            if s.height == 0:
                imps[d] = {}
            else:
                t = fit_rapm(s, rcfg.lam, prior=prev, prior_scale=rcfg.prev_season_scale, prefix="m",
                             prior_cols=("o", "d")).table
                imps[d] = dict(zip(t["player_id"].to_list(), t["m"].to_list(), strict=True))
        return imps[d]
    console.print(f"walk-forward over {games.height} games ...")
    rows = backtest_rows(games, bp, rate, impact, cfg)
    rows = rows.join(_old_absences(rows, bp), on="game_id", how="left")
    mk = stored_market()
    if mk is not None:
        rows = rows.join(mk.select("game_date", "home", "away", "mkt_p_home").unique(["game_date", "home", "away"]),
                         on=["game_date", "home", "away"], how="left")
    pred, weights = predictions(rows, cfg, home=home, b2b=b2b)
    res = evaluate(pred, sd)
    a = res["all"]
    console.print(f"{a['n']} games: results {a['m1']['logloss']:.4f}, +absences {a['m1_abs']['logloss']:.4f}, "
                  f"blend floor {a['blend_avail']['logloss']:.4f}, blend roster {a['blend_roster']['logloss']:.4f}; "
                  f"weights {weights['avail'][0]:.3f} / {weights['avail'][1]:.3f}; "
                  f"live={res['wins_sim'] and res['wins_games']}")
    sens = []
    if grid:
        variants = [("recent games 5", {"recent_games": 5}), ("recent games 20", {"recent_games": 20}),
                    ("roster days 14", {"roster_days": 14}), ("roster days 30", {"roster_days": 30}),
                    ("unknown impact −3", {"unknown_impact": -3.0}), ("unknown impact 0", {"unknown_impact": 0.0}),
                    ("default minutes 4", {"default_min": 4.0}), ("default minutes 15", {"default_min": 15.0}),
                    ("blend k 25", {"blend_k": 25.0}), ("blend k 300", {"blend_k": 300.0})]
        for label, upd in variants:
            c = cfg.model_copy(update=upd)
            r2 = rows if set(upd) <= {"blend_k"} else backtest_rows(games, bp, rate, impact, c).join(
                rows.select("game_id", "m1_adj"), on="game_id", how="left")
            p2, _ = predictions(r2, c, home=home, b2b=b2b)
            e = evaluate(p2, sd)["all"]
            sens.append({"label": label, "blend_avail": e["blend_avail"]["logloss"],
                         "blend_roster": e["blend_roster"]["logloss"], "avail": e["avail"]["logloss"]})
    impacts = None
    snaps = {d: read_snapshot(d)[0] for d in sorted(rows["game_date"].unique().to_list()) if _has_snapshot(d)}
    snap_days = [d for d, p in snaps.items() if "darko_dpm" in p.columns and p["darko_dpm"].null_count() < p.height]
    if snap_days:
        scores = {}
        sources = (("mRAPM (live choice)", None), ("DARKO", "darko_dpm"), ("impact ensemble", "impact_ensemble"))
        for name, col in sources:
            def imp(d, col=col):
                if col is None:
                    return impact(d)
                return impact_map(snaps[d], cfg.model_copy(update={"impact_col": col, "fallback_col": col}))
            r3 = backtest_rows(games, bp, rate, imp, cfg, days=snap_days)
            k = r3["pace"].to_numpy() / 100
            p3 = r3["s_avail"].to_numpy() * k + home - b2b * r3["b2b_diff"].to_numpy()
            scores[name] = score(p3, r3["margin"].to_numpy(), sd)
        impacts = {"from": snap_days[0], "n": r3.height, "scores": scores}
    if write:
        out = paths.root() / "reports" / "team_strength.md"
        out.write_text(report(res, weights, cfg, season.season, sd=sd, home=home, b2b=b2b, sensitivity=sens,
                              impacts=impacts), encoding="utf-8")
        console.print(f"-> {out}")


def _has_snapshot(d) -> bool:
    return (paths.snapshots_dir() / d.isoformat() / "players.parquet").exists()
