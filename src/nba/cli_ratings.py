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
