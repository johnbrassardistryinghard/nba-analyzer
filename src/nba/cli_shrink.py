"""`nba shrink ...`: estimate shrinkage k values and compare small-sample methods."""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl
import typer
from rich.console import Console
from rich.table import Table
from scipy.stats import spearmanr

shrink_app = typer.Typer(help="Empirical-Bayes shrinkage: estimate k, compare methods.", no_args_is_help=True)
console = Console()


def _prepared(date: dt.date | None) -> tuple[dt.date, pl.DataFrame]:
    from nba.clean.snapshot import read_joined, snapshot_dates
    from nba.config import load_season
    from nba.model.player import prepare_players
    d = date or snapshot_dates()[-1]
    pj, tj = read_joined(d)
    return d, prepare_players(pj, tj, load_season())


def _f(v, nd=1):
    return "—" if v is None or (isinstance(v, float) and not np.isfinite(v)) else f"{v:.{nd}f}"


@shrink_app.command("estimate")
def estimate(date: str = typer.Option(None, help="Snapshot whose joined data to use (default latest)."),
             dry_run: bool = typer.Option(False, help="Print only; do not write config/shrinkage.yaml.")) -> None:
    """Estimate k per metric (split-half from game logs, else method of moments) and write it to config."""
    from nba.config import load_shrinkage
    from nba.ingest.nba_stats import NbaStatsSource
    from nba.model.shrink import estimate_all, updated_config, write_config

    d, players = _prepared(dt.date.fromisoformat(date) if date else None)
    cfg = load_shrinkage()
    logs = None
    try:
        logs = NbaStatsSource().player_gamelogs(dt.date.today())
        logs = logs.filter(pl.col("game_date") < d)
        console.print(f"game logs: {logs.height} player-games through {logs['game_date'].max()}")
    except Exception as exc:  # cloud / offline: moments only
        console.print(f"[yellow]game logs unavailable ({exc}); split-half metrics fall back to moments")
    ests = estimate_all(players, logs, cfg)

    t = Table(title=f"Shrinkage k (minutes) estimated from {d}")
    for c in ["metric", "type", "method", "k", "reliability", "n", "w @ 200 min", "w @ 800 min", "note"]:
        t.add_column(c)
    for e in ests:
        mc = cfg.metrics[e.metric]
        w2 = None if e.k is None else 200 / (200 + e.k)
        w8 = None if e.k is None else 800 / (800 + e.k)
        t.add_row(e.metric, mc.type, e.method, _f(e.k, 0), _f(e.reliability_half, 2), str(e.n),
                  _f(w2, 2), _f(w8, 2), e.note)
    console.print(t)
    if not dry_run:
        write_config(updated_config(cfg, ests, d))
        load_shrinkage.cache_clear()
        console.print("wrote config/shrinkage.yaml")


@shrink_app.command("compare")
def compare(date: str = typer.Option(None, help="Snapshot date (default latest)."),
            top: int = typer.Option(50, help="Size of the overall top-N used for the low-minute test."),
            low_minutes: float = typer.Option(None, help="'Low-minute' threshold (default: half the median "
                                                          "minutes of qualified players).")) -> None:
    """Score one snapshot with excel_baseline, empirical_bayes and none; show how low-minute
    players move and how the qualified rankings agree."""
    from nba.config import load_season, load_weights
    from nba.model.player import score_players

    d, players = _prepared(dt.date.fromisoformat(date) if date else None)
    w0, season = load_weights(), load_season()
    out: dict[str, pl.DataFrame] = {}
    for method in ("excel_baseline", "empirical_bayes", "none"):
        w = w0.model_copy(deep=True)
        w.reliability.small_sample_method = method
        out[method] = score_players(players, w, season).select(
            "player_key", "name", "team", "total_min", "qualified", "best_player")

    if low_minutes is None:
        q_min = out["none"].filter(pl.col("qualified"))["total_min"]
        low_minutes = round(0.5 * float(q_min.median()), -1) if q_min.len() else 400.0
    summ = Table(title=f"Small-sample methods — {d} (overall top {top}, all players)")
    for c in ["method", f"< {low_minutes:.0f} min in top {top}", "names", "top-10 (qualified)"]:
        summ.add_column(c, overflow="fold")
    for method, df in out.items():
        topn = df.sort("best_player", descending=True, nulls_last=True).head(top)
        low = topn.filter(pl.col("total_min") < low_minutes)
        names = ", ".join(f"{r['name']} ({r['total_min']:.0f}m)" for r in low.head(6).iter_rows(named=True))
        t10 = ", ".join(df.filter(pl.col("qualified")).sort("best_player", descending=True).head(10)["name"]
                        .map_elements(lambda s: s.split()[-1], return_dtype=pl.Utf8).to_list())
        summ.add_row(method, str(low.height), names + (" …" if low.height > 6 else ""), t10)
    console.print(summ)

    a, b = out["excel_baseline"], out["empirical_bayes"]
    j = a.join(b.select("player_key", pl.col("best_player").alias("eb")), on="player_key")
    q = j.filter(pl.col("qualified") & pl.col("best_player").is_not_null() & pl.col("eb").is_not_null())
    rho = spearmanr(q["best_player"].to_numpy(), q["eb"].to_numpy()).statistic
    console.print(f"Spearman(excel_baseline, empirical_bayes) on {q.height} qualified players: {rho:.3f}")

    q = q.with_columns(
        pl.col("best_player").rank(descending=True).alias("rank_excel"),
        pl.col("eb").rank(descending=True).alias("rank_eb"),
    ).with_columns((pl.col("rank_excel") - pl.col("rank_eb")).alias("moved"))
    mv = Table(title="Biggest movers among qualified players (positive = higher under empirical_bayes)")
    for c in ["player", "team", "min", "rank excel", "rank EB", "moved"]:
        mv.add_column(c)
    for r in pl.concat([q.sort("moved", descending=True).head(6), q.sort("moved").head(6)]).iter_rows(named=True):
        mv.add_row(r["name"], r["team"] or "", f"{r['total_min']:.0f}", f"{r['rank_excel']:.0f}",
                   f"{r['rank_eb']:.0f}", f"{r['moved']:+.0f}")
    console.print(mv)
