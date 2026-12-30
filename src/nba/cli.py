"""`nba` command-line interface."""

from __future__ import annotations

import datetime as dt
import logging
import subprocess
import sys
from pathlib import Path

import polars as pl
import typer
from rich.console import Console
from rich.logging import RichHandler
from rich.table import Table

from nba import paths

for _stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

app = typer.Typer(help="NBA Season Analyzer v2", no_args_is_help=True, add_completion=False)
schedule_app = typer.Typer(help="Install/remove the daily Windows scheduled task.")
app.add_typer(schedule_app, name="schedule")
from nba.cli_shrink import shrink_app  # noqa: E402

app.add_typer(shrink_app, name="shrink")
from nba.cli_rapm import rapm_app  # noqa: E402

app.add_typer(rapm_app, name="rapm")
from nba.cli_mvp import mvp_app  # noqa: E402
from nba.cli_studio import studio_app  # noqa: E402

app.add_typer(mvp_app, name="mvp")
app.add_typer(studio_app, name="studio")
from nba.cli_wins import wins_app  # noqa: E402

app.add_typer(wins_app, name="wins")
console = Console()
TASK_NAME = "nba-update"


def _setup_logging(verbose: bool, logfile: Path | None = None) -> None:
    handlers: list[logging.Handler] = [RichHandler(console=console, show_path=False)]
    if logfile:
        logfile.parent.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(logfile, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        handlers.append(fh)
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, handlers=handlers, force=True,
                        format="%(message)s")
    for noisy in ("urllib3", "requests"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _date(s: str | None) -> dt.date:
    return dt.date.fromisoformat(s) if s else dt.date.today()


def _print_top(players: pl.DataFrame, teams: pl.DataFrame, n: int = 10) -> None:
    t = Table(title=f"Top {n} players (Best Player, qualified)")
    for c in ["#", "Player", "Tm", "Pos", "Best", "Off", "Def", "Imp", "2-Way", "Tier"]:
        t.add_column(c)
    top = players.filter(pl.col("qualified")).sort("best_player", descending=True, nulls_last=True).head(n)

    def f(v):
        return "—" if v is None else f"{v:.1f}"
    for i, r in enumerate(top.iter_rows(named=True), 1):
        t.add_row(str(i), r["name"], r["team"] or "", r.get("pos_group") or "", f(r["best_player"]),
                  f(r["offense_score"]), f(r["defense_score"]), f(r["impact_score"]), f(r["two_way_score"]),
                  r["tier"] or "")
    console.print(t)
    tt = Table(title=f"Top {n} teams (Power)")
    for c in ["#", "Team", "W-L", "NRtg", "SRS", "Power", "Off#", "Def#"]:
        tt.add_column(c)
    for r in teams.sort("power_score", descending=True, nulls_last=True).head(n).iter_rows(named=True):
        tt.add_row(str(r["power_rank"]), r["team"], f"{r.get('w')}-{r.get('l')}", f(r.get("net_rtg")),
                   f(r.get("srs")), f(r["power_score"]), str(r["offense_rank"]), str(r["defense_rank"]))
    console.print(tt)


@app.command()
def doctor(offline: bool = typer.Option(False, help="Only report cache/config state.")) -> None:
    """Health-check every data source with one cheap request each."""
    _setup_logging(False)
    from nba.config import load_season, load_sources, load_weights
    load_weights(), load_season()
    cfg = load_sources().sources
    t = Table(title="Source health")
    for c in ["source", "cloud-safe", "enabled", "ok", "latency", "message"]:
        t.add_column(c)
    from nba.pipeline import make_sources
    bad = 0
    for src in make_sources(offline=offline):
        h = src.health() if not offline else None
        ok = h.ok if h else None
        bad += 0 if ok in (True, None) or not cfg[src.name].required else 1
        t.add_row(src.name, str(src.cloud_safe), str(cfg[src.name].enabled),
                  "[green]yes" if ok else ("[red]NO" if ok is False else "-"),
                  f"{h.latency_s:.1f}s" if h else "", h.message if h else "")
    console.print(t)
    raise typer.Exit(1 if bad else 0)


@app.command()
def update(date: str = typer.Option(None, help="Run date YYYY-MM-DD (default today)."),
           cloud_safe_only: bool = typer.Option(False, "--cloud-safe-only", help="Skip stats.nba.com."),
           offline: bool = typer.Option(False, help="Use cache only; fail on cache miss."),
           skip_freshness: bool = typer.Option(False, help="Don't fail on stale data."),
           allow_downgrade: bool = typer.Option(False, "--allow-downgrade",
                                                help="Let a partial run replace today's full snapshot."),
           verbose: bool = False) -> None:
    """Ingest all sources, run models, write today's snapshot."""
    run_date = _date(date)
    _setup_logging(verbose, paths.logs_dir() / f"update-{run_date}.log")
    from nba.clean.snapshot import SnapshotDowngrade
    from nba.pipeline import PipelineError, run_update
    try:
        res = run_update(run_date, cloud_safe_only=cloud_safe_only, offline=offline, skip_freshness=skip_freshness,
                         allow_downgrade=allow_downgrade)
    except SnapshotDowngrade as exc:
        logging.getLogger("nba").error("UPDATE REFUSED: %s", exc)
        raise typer.Exit(3) from exc
    except PipelineError as exc:
        logging.getLogger("nba").error("UPDATE FAILED: %s", exc)
        raise typer.Exit(2) from exc
    m = res.meta
    console.print(f"[bold]Snapshot {res.snapshot_date}[/] coverage={res.coverage} players={m['players']} "
                  f"(qualified {m['qualified']}) teams={m['teams']} unmatched={m['unmatched']} "
                  f"network_calls={m['network_calls']} cache_hits={m['cache_hits']}")
    console.print(f"freshness: {m['freshness']}")
    for k, v in m["sources"].items():
        console.print(f"  {k}: {v}")
    _print_top(res.players, res.teams)


@app.command()
def backfill(start: str = typer.Option(None, help="First stats-through date (default: first game)."),
             end: str = typer.Option(None, help="Last stats-through date (default: 2 days ago)."),
             force: bool = typer.Option(False, help="Rebuild snapshots that already exist.")) -> None:
    """Rebuild one snapshot per day from date-filtered stats.nba.com data.
    Snapshot dated D+1 holds stats through D (like a 7 AM run)."""
    _setup_logging(False, paths.logs_dir() / f"backfill-{dt.date.today()}.log")
    from nba.clean.snapshot import snapshot_dates
    from nba.config import load_season
    from nba.pipeline import run_update
    s = _date(start) if start else load_season().first_game_date
    e = _date(end) if end else dt.date.today() - dt.timedelta(days=2)
    have = set(snapshot_dates())
    d = s
    log = logging.getLogger("nba.backfill")
    while d <= e:
        snap = d + dt.timedelta(days=1)
        if snap in have and not force:
            d += dt.timedelta(days=1)
            continue
        try:
            res = run_update(snap, date_to=d)
            log.info("backfilled %s (through %s): %d players, net calls %d", snap, d, res.players.height,
                     res.meta["network_calls"])
        except Exception as exc:  # keep going; report at the end
            log.error("backfill %s failed: %s", snap, exc)
        d += dt.timedelta(days=1)


@app.command()
def build(date: str = typer.Option(None, help="Snapshot date to rescore (default latest)."),
          all_dates: bool = typer.Option(False, "--all", help="Rescore every snapshot (after a weight change)."),
          site: bool = typer.Option(True, "--site/--no-site", help="Also build the static site (docs/)."),
          partial: bool = typer.Option(False, help="Show the 'partial refresh' banner on the site.")) -> None:
    """Re-run the models from stored joined data, then build the static site."""
    _setup_logging(False)
    from nba.clean.snapshot import snapshot_dates
    from nba.config import load_weights
    from nba.pipeline import rescore
    load_weights.cache_clear()
    dates = snapshot_dates() if all_dates else [_date(date) if date else snapshot_dates()[-1]]
    res = None
    for d in dates:
        res = rescore(d)
    console.print(f"rescored {len(dates)} snapshot(s)")
    if res is not None and not all_dates:
        _print_top(res.players, res.teams)
    if site:
        _build_site(partial)


def _build_site(partial: bool = False) -> None:
    import time

    from nba.site.build import build as build_site
    t = time.time()
    out = build_site(partial=partial)
    n = len(list((out / "players").glob("*.html")))
    console.print(f"site → {out} ({n} player pages, {time.time() - t:.0f}s)")
    _check_site(out)


def _check_site(docs: Path) -> None:
    """Exit 4 unless docs/ passes site/validate.py (nothing broken gets published)."""
    from nba.clean.snapshot import read_snapshot
    from nba.config import load_season
    from nba.site.components import NAV
    from nba.site.validate import check_docs
    try:
        n_players = read_snapshot(None)[0].height
    except Exception:
        n_players = 0
    problems = check_docs(docs, [page for page, _ in NAV], n_players, load_season().site_check)
    if problems:
        for msg in problems:
            console.print(f"[red]site check: {msg}")
        raise typer.Exit(4)
    console.print("site check: ok")


@app.command()
def site(partial: bool = typer.Option(False, help="Show the 'partial refresh' banner.")) -> None:
    """Build only the static site from the latest snapshot → docs/ (then check it; exit 4 if broken)."""
    _setup_logging(False)
    _build_site(partial)


@app.command(name="site-check")
def site_check(docs: Path = typer.Option(None, help="Built site folder (default docs/).")) -> None:
    """Check an already-built site without rebuilding it (publish_pages.ps1 runs this before pushing)."""
    _check_site(docs or paths.root() / "docs")


@app.command()
def watchdog(date: str = typer.Option(None, help="Day to check (default: today in New York)."),
             max_pages_age: float = typer.Option(None, help="Hours since the last gh-pages publish before alarming "
                                                 "(default season.yaml site_check.max_pages_age_hours)."),
             ) -> None:
    """Exit 1 if today's refresh is missing (no snapshot on a game day, or a stale gh-pages). Read-only."""
    from zoneinfo import ZoneInfo

    from nba.validate.watchdog import check_today
    day = _date(date) if date else dt.datetime.now(ZoneInfo("America/New_York")).date()
    from nba.config import load_season
    reasons = check_today(day, max_pages_age or load_season().site_check.max_pages_age_hours)
    for r in reasons:
        console.print(f"[red]stale: {r}")
    if reasons:
        raise typer.Exit(1)
    console.print(f"watchdog {day}: ok")


@app.command(name="import")
def import_cmd(metric: str = typer.Argument(..., help="darko, lebron or epm"),
               file: Path = typer.Argument(None, help="CSV to import (default: newest matching file in Downloads)."),
               ) -> None:
    """Import a downloaded impact-metric CSV (validates columns, reports the player match rate)."""
    from nba.clean.snapshot import read_snapshot
    from nba.ingest.csv_metrics import downloads_dir, import_file
    _setup_logging(False)
    metric = metric.lower()
    if file is None:
        cands = sorted((p for p in downloads_dir().glob("*.csv") if metric in p.name.lower()),
                       key=lambda p: p.stat().st_mtime)
        if not cands:
            console.print(f"[red]No *{metric}*.csv in {downloads_dir()}. Save the export there or pass a file path.")
            raise typer.Exit(1)
        file = cands[-1]
    try:
        players, _, _ = read_snapshot(None)
    except Exception:
        players = None
    try:
        rep = import_file(metric, file, ref=players)
    except ValueError as exc:
        console.print(f"[red]{exc}")
        raise typer.Exit(1) from exc
    console.print(f"[green]Imported[/] {rep.summary()}")
    if rep.unmatched:
        console.print(f"[yellow]Unmatched names[/] (add to config/id_overrides.csv if they matter): "
                      f"{', '.join(map(str, rep.unmatched))}")
    console.print("Used from the next update. Rebuild now with: uv run nba build --all")


@app.command()
def check(date: str = typer.Option(None, help="Snapshot date (default latest).")) -> None:
    """Run the Model Check suite on a snapshot. Exit 1 on any error-level failure."""
    from nba.clean.snapshot import read_snapshot
    from nba.validate.checks import run_checks
    players, teams, meta = read_snapshot(_date(date) if date else None)
    results = run_checks(players, teams, meta)
    t = Table(title=f"Model Check — {meta.get('snapshot_date', '?')} ({meta.get('coverage', '?')})")
    for c in ["check", "result", "detail"]:
        t.add_column(c)
    failed = 0
    for r in results:
        tag = "[green]PASS" if r.ok else ("[yellow]WARN" if r.severity == "warn" else "[red]FAIL")
        failed += (not r.ok and r.severity == "error")
        t.add_row(r.name, tag, r.detail)
    console.print(t)
    raise typer.Exit(1 if failed else 0)


@app.command()
def top(n: int = typer.Option(10, "-n", "--n", help="How many rows."), date: str = typer.Option(None)) -> None:
    """Print the top-N players and teams from a snapshot."""
    from nba.clean.snapshot import read_snapshot
    players, teams, _ = read_snapshot(_date(date) if date else None)
    _print_top(players, teams, n)


@app.command()
def lineups(date: str = typer.Option(None, help="Use stints through this date (default: latest snapshot's).")) -> None:
    """Lineups out-of-sample check (earlier games predict later ones); writes reports/lineups.md."""
    from nba.clean.snapshot import snapshot_dates
    from nba.config import load_rapm, load_season
    from nba.ingest.http import Fetcher
    from nba.ingest.nba_live import NbaLiveSource
    from nba.ingest.stints import load_stints
    from nba.model.lineups import lineup_report, split_backtest
    d = _date(date) if date else snapshot_dates()[-1]
    cfg = load_season().lineups
    stints = load_stints(d - dt.timedelta(days=1))
    if cfg is None or stints.height == 0:
        console.print("[red]no lineups config or no stints stored[/red]")
        raise typer.Exit(1)
    sched = NbaLiveSource(Fetcher("nba_live")).fetch(dt.date.today(), date_to=d - dt.timedelta(days=1))["schedule"]
    from nba.model.rapm import load_prev_prior
    rc = load_rapm()
    prev = load_prev_prior(rc.prior_season)
    res_m = split_backtest(stints, sched, rc.lam, cfg, prev=prev, prev_scale=rc.prev_season_scale) \
        if prev is not None else None
    md = lineup_report(split_backtest(stints, sched, rc.lam, cfg), d.isoformat(), res_m)
    out = paths.root() / "reports" / "lineups.md"
    out.write_text(md, encoding="utf-8")
    console.print(md)
    console.print(f"→ {out}")


@app.command()
def shots(through: str = typer.Option(None, help="Last game date (default yesterday)."),
          espn: bool = typer.Option(False, "--espn", help="Compare ESPN coordinate zones (data/shots/) with "
                                    "stats.nba.com; writes reports/shot_quality_espn.md. Local only.")) -> None:
    """Shot quality out-of-sample check (first half of the season vs second); writes reports/shot_quality.md."""
    from nba.config import load_season
    from nba.ingest.nba_stats import NbaStatsSource
    from nba.model.shots import shots_report, split_half
    season = load_season()
    if season.shot_quality is None:
        console.print("[red]no shot_quality config[/red]")
        raise typer.Exit(1)
    end = _date(through) if through else dt.date.today() - dt.timedelta(days=1)
    start = season.first_game_date
    split = start + (end - start) / 2
    src, today = NbaStatsSource(), dt.date.today()
    if espn:
        _shots_espn(src, today, start, split, end, season.shot_quality)
        return
    a = src.shot_locations(today, date_to=split)
    b = src.shot_locations(today, date_to=end, date_from=split + dt.timedelta(days=1))
    min_fga = season.shot_quality.min_fga / 2
    res_p = split_half(a["player_shotloc"], b["player_shotloc"], min_fga) | {"min_fga": min_fga}
    res_t ={"offense": split_half(a["team_shotloc"], b["team_shotloc"], 0, key="team_id"),
             "defense (allowed)": split_half(a["team_shotloc_opp"], b["team_shotloc_opp"], 0, key="team_id")}
    md = shots_report(res_p, res_t, split, start, end, season.shot_quality.making_k_fga)
    out = paths.root() / "reports" / "shot_quality.md"
    out.write_text(md, encoding="utf-8")
    console.print(md)
    console.print(f"→ {out}")


@app.command()
def post(date: str = typer.Option(None, help="Monday snapshot date (default: latest Monday snapshot)."),
         all_: bool = typer.Option(False, "--all", help="Write every Monday post that is missing."),
         force: bool = typer.Option(False, help="Rewrite posts that already exist.")) -> None:
    """Monday post: posts/<date>.md (week in review from the snapshots)."""
    from nba.clean.snapshot import snapshot_dates
    from nba.site.posts import MONDAY, write_post
    mondays = [d for d in snapshot_dates() if d.weekday() == MONDAY]
    todo = mondays if all_ else [_date(date)] if date else mondays[-1:]
    if not todo:
        console.print("[yellow]no Monday snapshot yet[/yellow]")
        return
    for d in todo:
        console.print(f"{d}: {write_post(d, force=force)}")


@app.command()
def weekly(compare_logs: bool = typer.Option(False, "--compare-logs", help="Compare week lines from the ESPN box "
                                              "store with the stats.nba.com game log; writes reports/weekly_lines.md. "
                                              "Local only.")) -> None:
    """Do this week's risers keep rising? Writes reports/weekly.md."""
    from nba.clean.snapshot import read_history
    from nba.config import load_season
    from nba.model.weekly import persistence, persistence_report
    cfg = load_season().weekly
    if cfg is None:
        console.print("[red]no weekly config[/red]")
        raise typer.Exit(1)
    if compare_logs:
        from nba.ingest.boxscores import player_logs
        from nba.ingest.nba_stats import NbaStatsSource
        from nba.model.weekly import compare_week_lines, week_lines_report
        box = player_logs()
        ref = NbaStatsSource().player_gamelogs(dt.date.today()).select(
            pl.col("player_id").cast(pl.Int64), "game_date", "pts", "reb", "ast")
        start, end = box["game_date"].min(), box["game_date"].max()
        d1 = start + dt.timedelta(days=(7 - start.weekday()) % 7 or 7)   # first Monday after opening night
        wins = []
        while d1 <= end + dt.timedelta(days=1):
            wins.append((d1 - dt.timedelta(days=cfg.window_days), d1))
            d1 += dt.timedelta(days=7)
        md = week_lines_report(compare_week_lines(box, ref, wins), start, end)
        out = paths.root() / "reports" / "weekly_lines.md"
        out.write_text(md, encoding="utf-8")
        console.print(md)
        console.print(f"→ {out}")
        return
    md = persistence_report(persistence(read_history("players"), read_history("teams"), cfg.window_days,
                                        cfg.pool_rank))
    out = paths.root() / "reports" / "weekly.md"
    out.write_text(md, encoding="utf-8")
    console.print(md)
    console.print(f"→ {out}")


trade_app = typer.Typer(help="Trade machine calibration.")
app.add_typer(trade_app, name="trade")


@trade_app.command("fit")
def trade_fit() -> None:
    """Replacement level + net-per-impact slope, and the midpoint minutes-shift check; writes reports/trade.md."""
    from nba.clean.snapshot import snapshot_dates
    from nba.config import load_season
    from nba.model.trade import fit_slope, minutes_shift_backtest, replacement_level, trade_report
    cfg = load_season()
    if cfg.trade is None:
        console.print("[red]no trade config[/red]")
        raise typer.Exit(1)
    dates = snapshot_dates()
    end = dates[-1]
    mid = min(dates, key=lambda d: abs((d - cfg.first_game_date) - (end - cfg.first_game_date) / 2))

    def snap(d: dt.date, kind: str) -> pl.DataFrame:
        return pl.read_parquet(paths.snapshots_dir() / d.isoformat() / f"{kind}.parquet")

    col = cfg.trade.impact_col
    p_end, t_end = snap(end, "players"), snap(end, "teams")
    repl = replacement_level(p_end, col)
    slope, r = fit_slope(p_end, t_end, col, repl)
    res = minutes_shift_backtest(snap(mid, "players"), p_end, snap(mid, "teams"), t_end, col)
    md = trade_report(res, (repl, slope, r), mid, end)
    out = paths.root() / "reports" / "trade.md"
    out.write_text(md, encoding="utf-8")
    console.print(md)
    console.print(f"→ {out}\nSet season.yaml trade.replacement_impact = {repl:.2f}, net_per_impact = {slope:.2f}")


games_app = typer.Typer(help="Games page: game odds and player props.")
app.add_typer(games_app, name="games")

def _register_ratings() -> None:
    from nba.cli_ratings import pull_prev, ratings, strength
    games_app.command("pull-prev")(pull_prev)
    games_app.command("ratings")(ratings)
    games_app.command("strength")(strength)


_register_ratings()


def _team_snaps() -> dict[dt.date, pl.DataFrame]:
    from nba.clean.snapshot import snapshot_dates
    return {d: pl.read_parquet(paths.snapshots_dir() / d.isoformat() / "teams.parquet") for d in snapshot_dates()}


@games_app.command("fit")
def games_fit(grid: bool = typer.Option(True, help="Also run the props settings grid (~1 min)."),
              compare_box: bool = typer.Option(False, "--compare-box", help="Props backtest from the ESPN box store "
                                               "vs the stats.nba.com game log; writes reports/props_box.md.")) -> None:
    """Walk-forward check of game odds and player props (+ dispersion fit); writes reports/games.md.
    Needs the stats.nba.com player game log: run locally, never on GitHub Actions."""
    from nba.config import load_season, load_weights
    from nba.ingest.http import Fetcher
    from nba.ingest.nba_live import NbaLiveSource
    from nba.ingest.nba_stats import NbaStatsSource
    from nba.model.games import backtest_games, evaluate_games, games_report
    from nba.model.props import backtest_props, evaluate_props, grid_search
    season, outlook = load_season(), load_weights().team_outlook
    cfg = season.games
    if cfg is None:
        console.print("[red]no games config[/red]")
        raise typer.Exit(1)
    if compare_box:
        from nba.ingest.boxscores import gamelog
        from nba.model.props import compare_report, compare_sources
        snaps, start = _team_snaps(), season.first_game_date + dt.timedelta(days=10)
        bt_box = backtest_props(gamelog(), snaps, outlook, cfg, start)
        bt_nba = backtest_props(NbaStatsSource().player_gamelogs(dt.date.today()), snaps, outlook, cfg, start)
        pdays = sorted(bt_nba["game_date"].unique().to_list())
        md = compare_report(compare_sources(bt_box, bt_nba, pdays[len(pdays) // 2], cfg))
        out = paths.root() / "reports" / "props_box.md"
        out.write_text(md, encoding="utf-8")
        console.print(md)
        console.print(f"→ {out}")
        return
    sched = NbaLiveSource(Fetcher("nba_live")).fetch(dt.date.today())["schedule"]
    snaps = _team_snaps()
    bt = backtest_games(snaps, sched, outlook, cfg)
    days = sorted(bt["game_date"].unique().to_list())
    split = days[len(days) // 2]
    g = evaluate_games(bt, split, cfg)
    pr, gr = None, None
    try:
        logs = NbaStatsSource().player_gamelogs(dt.date.today())
        start = season.first_game_date + dt.timedelta(days=10)
        pbt = backtest_props(logs, snaps, outlook, cfg, start)
        pdays = sorted(pbt["game_date"].unique().to_list())
        psplit = pdays[len(pdays) // 2]
        pr = evaluate_props(pbt, psplit, cfg)
        gr = grid_search(logs, snaps, outlook, cfg, start, psplit) if grid else None
    except Exception as exc:  # game log is stats.nba.com: unavailable on cloud IPs
        console.print(f"[yellow]props skipped: {exc}[/yellow]")
    md = games_report(g, pr, gr)
    out = paths.root() / "reports" / "games.md"
    out.write_text(md, encoding="utf-8")
    import json
    keys = ("n_test", "brier", "brier_rec", "brier_home", "accuracy", "margin_rmse", "margin_rmse_zero",
            "total_mae", "total_mae_lg")
    summary = {"games": {k: g[k] for k in keys} | {"split": str(g["split"]), "last": str(g["last"])},
               "props": None if pr is None else {
                   "n_test": pr["n_test"], "split": str(pr["split"]),
                   "stats": {s: {k: v[k] for k in ("mae", "mae_avg", "coverage")} for s, v in pr["stats"].items()}}}
    (paths.root() / "reports" / "games.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    console.print(md)
    if pr:
        d = ", ".join(f"{k}: {v:.2f}" for k, v in pr["dispersion"].items())
        console.print(f"→ {out}\nSet season.yaml games.dispersion = {{{d}}}")


@games_app.command("today")
def games_today(date: str = typer.Option(None, help="Snapshot date (default latest).")) -> None:
    """Print the stored slate (snapshots/<date>/games.parquet)."""
    from nba.clean.snapshot import snapshot_dates
    d = _date(date) if date else snapshot_dates()[-1]
    f = paths.snapshots_dir() / d.isoformat() / "games.parquet"
    if not f.exists():
        console.print(f"[yellow]no games.parquet for {d}[/yellow]")
        raise typer.Exit(1)
    g = pl.read_parquet(f)
    t = Table(title=f"Games {d}")
    for c in ["away @ home", "home win", "spread", "total", "market", "out (rating)"]:
        t.add_column(c)
    for r in g.iter_rows(named=True):
        mk = (f"{r['mkt_spread']:+.1f} / {r['mkt_total']:.1f}" if r.get("mkt_spread") is not None
              and r.get("mkt_total") is not None else "—")
        t.add_row(f"{r['away']} @ {r['home']}", f"{100 * r['p_home']:.0f}%", f"{r['spread']:+.1f}",
                  f"{r['total']:.1f}", mk, f"{r['adj_home']:+.1f} / {r['adj_away']:+.1f}")
    console.print(t)


@games_app.command("card")
def games_card(write: bool = typer.Option(True, help="Write reports/report_card.md.")) -> None:
    """Grade the stored pre-game picks and props against the ESPN box store -> reports/report_card.md."""
    from nba.clean.snapshot import read_history
    from nba.config import load_season
    from nba.ingest.boxscores import load_box
    from nba.model import report_card as rc
    box_p, box_t = load_box()
    picks = rc.summarize_picks(rc.grade_picks(read_history("games"), box_t))
    props = rc.summarize_props(rc.prop_rows(read_history("props"), box_p, box_t), load_season().games.dispersion)
    md = rc.report(picks, props, dt.date.today())
    if picks:
        console.print(f"picks: {picks['n']} games, right {picks['accuracy']:.1%}, Brier {picks['brier']:.4f}, "
                      f"log loss {picks['logloss']:.4f}")
    if props:
        console.print(f"props: {props['n']} player-games graded, {props['n_dnp']} did not play")
    if write:
        out = paths.root() / "reports" / "report_card.md"
        out.write_text(md, encoding="utf-8")
        console.print(f"→ {out}")


def _shots_espn(src, today: dt.date, start: dt.date, split: dt.date, end: dt.date, sq) -> None:
    from nba.clean.join import teams_ref
    from nba.ingest.shots_espn import load_shots
    from nba.model.shots import ZONE_COUNTS, espn_agreement, espn_out_of_sample, espn_report, zone_tables
    ids = teams_ref().select(pl.col("team_id").cast(pl.Int64), "team")
    counts = [pl.col(c).cast(pl.Float64) for c in ZONE_COUNTS]

    def by_team(df: pl.DataFrame) -> pl.DataFrame:
        return df.select(pl.col("team_id").cast(pl.Int64), *counts).join(ids, on="team_id").drop("team_id")

    def nba(t: dict) -> dict:  # stats.nba.com tables -> the zone_tables() layout
        return {"players": t["player_shotloc"].select(pl.col("player_id").cast(pl.Int64), *counts),
                "teams": by_team(t["team_shotloc"]),
                "teams_opp": by_team(t["team_shotloc_opp"]).rename({c: f"opp_{c}" for c in ZONE_COUNTS})}

    shots = load_shots(end)
    full = src.shot_locations(today, date_to=end)
    a = src.shot_locations(today, date_to=split)
    b = src.shot_locations(today, date_to=end, date_from=split + dt.timedelta(days=1))
    agree = espn_agreement(zone_tables(shots), nba(full), sq.min_fga)
    oos = espn_out_of_sample(zone_tables(shots.filter(pl.col("game_date") <= split)), nba(a), nba(b),
                             sq.min_fga / 2, sq.making_k_fga)
    md = espn_report(agree, oos, start=start, end=end, split=split, espn_games=shots["game_id"].n_unique(),
                     min_fga=sq.min_fga)
    out = paths.root() / "reports" / "shot_quality_espn.md"
    out.write_text(md, encoding="utf-8")
    console.print(md)
    console.print(f"→ {out}")


@app.command()
def box(through: str = typer.Option(None, help="Last game date (default yesterday)."),
        xy_backfill: bool = typer.Option(False, "--xy-backfill", help="Only fill data/shots_xy/ for games in the box "
                                         "store (cached ESPN summaries first), then check it against data/shots/.")
        ) -> None:
    """Pull ESPN box scores and shot zones for every final game not yet in data/boxscores/ or data/shots/
    (cloud-safe; the daily update does this too)."""
    _setup_logging(False)
    from nba.clean.join import load_overrides
    from nba.ingest.boxscores import BoxScoreSource, load_box
    from nba.ingest.nba_live import NbaLiveSource
    from nba.pipeline import _player_ref
    t = _date(through) if through else dt.date.today() - dt.timedelta(days=1)
    ref = _player_ref(pl.DataFrame(schema={"player_id": pl.Int64, "name": pl.Utf8, "team": pl.Utf8}))
    if xy_backfill:
        _xy_backfill(t, ref, load_overrides())
        return
    sched = NbaLiveSource().fetch(dt.date.today())["schedule"]
    added, failed = BoxScoreSource().update(sched, t, ref, load_overrides())
    from nba.ingest.shots_espn import ShotSource, load_shots
    s_added, s_failed = ShotSource().update(sched, t, ref, load_overrides())
    sh = load_shots()
    console.print(f"shot zones: +{s_added} games ({s_failed} failed); store has {sh['game_id'].n_unique()} games")
    p, g = load_box()
    unmatched = p.filter(pl.col("player_id").is_null() & ~pl.col("dnp"))
    console.print(f"box scores: +{added} games ({failed} failed); store has {g['game_id'].n_unique()} games, "
                  f"{p.height} player rows; {unmatched['espn_id'].n_unique()} players who played have no NBA id")
    if unmatched.height:
        console.print(unmatched.unique("espn_id").select("name", "team").sort("team"))


def _xy_backfill(through: dt.date, ref: pl.DataFrame, overrides: pl.DataFrame) -> None:
    from nba.config import load_season
    from nba.ingest.shots_espn import ZONES, backfill_xy, load_shots, load_shots_xy, xy_zone_counts
    season = load_season()
    added, missing = backfill_xy(through, ref, overrides, since=season.first_game_date)
    xy = load_shots_xy(through)
    console.print(f"shot charts: +{added} games; store has {xy['game_id'].n_unique()} games, "
                  f"{xy.height} shots; {len(missing)} games not in the cache or failing: {missing[:10]}")
    zones = load_shots(through)
    cols = [f"{z}_{k}" for z in ZONES for k in ("fga", "fgm")]
    rebuilt = xy_zone_counts(xy, season.shot_quality.espn)
    both = sorted(set(zones["game_id"]) & set(rebuilt["game_id"]))
    same = 0
    for gid in both:
        a = zones.filter(pl.col("game_id") == gid).select("espn_id", *cols).sort("espn_id")
        b = rebuilt.filter(pl.col("game_id") == gid).select("espn_id", *cols).sort("espn_id")
        a = a.filter(pl.sum_horizontal(cols) > 0)
        same += a.equals(b)
    console.print(f"consistency: {same} of {len(both)} games have identical zone counts in data/shots/ and "
                  f"data/shots_xy/")


@app.command()
def money(date: str = typer.Option(None, help="Snapshot date (default latest).")) -> None:
    """Moneyball: market price of a win, bargains and overpays; writes reports/moneyball.md."""
    from nba.clean.snapshot import read_joined, snapshot_dates
    from nba.config import load_season
    from nba.model.money import add_money, money_report
    from nba.pipeline import model
    d = _date(date) if date else snapshot_dates()[-1]
    players, teams = model(*read_joined(d))
    cfg = load_season()
    if cfg.moneyball is None or "salary" not in players.columns:
        console.print("[red]no contract data (moneyball config or BBRef contracts missing)[/red]")
        raise typer.Exit(1)
    players, teams, rate = add_money(players, teams, cfg.moneyball, cfg.regular_season_games)
    md = money_report(players, teams, rate, d.isoformat())
    out = paths.root() / "reports" / "moneyball.md"
    out.write_text(md, encoding="utf-8")
    console.print(md)
    console.print(f"→ {out}")


sim_app = typer.Typer(help="Season simulation.", invoke_without_command=True)
app.add_typer(sim_app, name="sim")


@sim_app.callback()
def sim(ctx: typer.Context, date: str = typer.Option(None, help="Snapshot date (default latest)."),
        rerun: bool = typer.Option(False, help="Re-simulate from the snapshot instead of reading sim.parquet.")) -> None:
    """Season simulation: projected W-L, playoff / play-in / title odds (`nba sim backtest`: score it on past dates)."""
    if ctx.invoked_subcommand:
        return
    from nba.clean.snapshot import read_snapshot, snapshot_dates
    from nba.pipeline import run_sim
    d = _date(date) if date else snapshot_dates()[-1]
    path = paths.snapshots_dir() / d.isoformat() / "sim.parquet"
    if rerun or not path.exists():
        from nba.ingest.nba_live import NbaLiveSource
        sched = NbaLiveSource().fetch(dt.date.today(), date_to=d - dt.timedelta(days=1))["schedule"]
        _, teams, _ = read_snapshot(d)
        console.print(run_sim(d, teams, sched))
    s = pl.read_parquet(path)
    t = Table(title=f"Season simulation — {d}")
    for c in ["Team", "Conf", "Rating", "Proj W-L", "10–90%", "Playoffs", "Play-in", "Finals", "Title"]:
        t.add_column(c)
    for r in s.iter_rows(named=True):
        t.add_row(r["team"], r["conference"], f"{r['sim_rating']:+.1f}", f"{r['proj_w']:.1f}-{r['proj_l']:.1f}",
                  f"{r['w_p10']:.0f}–{r['w_p90']:.0f}", f"{r['playoff_pct']:.1f}%", f"{r['playin_pct']:.1f}%",
                  f"{r['finals_pct']:.1f}%", f"{r['title_pct']:.1f}%")
    console.print(t)


from nba.cli_sim import backtest as _sim_backtest  # noqa: E402

sim_app.command("backtest")(_sim_backtest)


@app.command()
def backtest(first: int = typer.Option(2017, help="First season start year."),
             last: int = typer.Option(None, help="Last completed season start year.")) -> None:
    """Backtest on completed seasons and tune Best Player weights (writes reports/backtest_<date>.md)."""
    _setup_logging(False)
    from nba.validate.backtest import run_backtest
    path = run_backtest(first, last)
    console.print(Path(path).read_text(encoding="utf-8"))
    console.print(f"[bold]report: {path}")


def _current_full(date: str | None = None) -> pl.DataFrame:
    """Full scored player table (joined + model) for a snapshot — richer than the slim snapshot."""
    from nba.clean.snapshot import read_joined, snapshot_dates
    from nba.pipeline import model
    pj, tj = read_joined(_date(date) if date else snapshot_dates()[-1])
    players, _ = model(pj, tj)
    return players


def _history_all() -> pl.DataFrame:
    hist = sorted((paths.warehouse_dir() / "history").glob("*/players.parquet"))
    return pl.concat([pl.read_parquet(h) for h in hist], how="diagonal_relaxed") if hist else pl.DataFrame()


@app.command()
def h2h(player_a: str, player_b: str, date: str = typer.Option(None)) -> None:
    """Head-to-head: side-by-side stats, edges, percentiles, strengths/weaknesses, verdict."""
    _setup_logging(False)
    from nba.model.comps import head_to_head
    r = head_to_head(_current_full(date), player_a, player_b)
    t = Table(title=f"{r.a}  vs  {r.b}")
    for c in [r.a, "pct", "", "category", "", "pct ", r.b]:
        t.add_column(c, justify="center")
    for row in r.table.iter_rows(named=True):
        pa = "" if row["a_pct"] != row["a_pct"] else f"{row['a_pct']:.0f}"
        pb = "" if row["b_pct"] != row["b_pct"] else f"{row['b_pct']:.0f}"
        t.add_row(row["a"], pa, "◀" if row["edge"] == "◀" else "", row["category"],
                  "▶" if row["edge"] == "▶" else "", pb, row["b"])
    console.print(t)
    console.print(f"[bold]{r.verdict}")
    for nm in (r.a, r.b):
        console.print(f"{nm}: strengths {', '.join(r.strengths[nm])} | weaknesses {', '.join(r.weaknesses[nm])}")
    for w in r.warnings:
        console.print(f"[yellow]⚠ {w}")


@app.command(name="comps")
def comps_cmd(player: str, n: int = typer.Option(5, "-n"), date: str = typer.Option(None)) -> None:
    """Most similar current players and historical player-seasons (2017-18 onward)."""
    _setup_logging(False)
    from nba.model.comps import comps
    cur, hist = comps(_current_full(date), player, _history_all(), n)
    for title, df in (("Most similar this season", cur), ("Most similar player-seasons (history)", hist)):
        t = Table(title=title)
        for c in df.columns:
            t.add_column(c)
        for r in df.iter_rows():
            t.add_row(*[f"{v:.3f}" if isinstance(v, float) else str(v) for v in r])
        console.print(t)


@app.command()
def quadrant(x: str, y: str, reverse_x: bool = typer.Option(False, "--reverse-x"),
             reverse_y: bool = typer.Option(False, "--reverse-y"), size: str = typer.Option(None),
             color: str = typer.Option("pos_group"), all_players: bool = typer.Option(False, "--all"),
             date: str = typer.Option(None)) -> None:
    """Render an ad-hoc player quadrant to a temporary HTML file (opens in any browser)."""
    import tempfile

    import plotly.io as pio

    from nba.site.charts.quadrant import quadrant as qd
    _setup_logging(False)
    p = _current_full(date)
    if not all_players:
        p = p.filter(pl.col("qualified"))
    for c in (x, y):
        if c not in p.columns:
            console.print(f"[red]unknown column {c!r}")
            raise typer.Exit(1)
    fig = qd(p, x, y, size=size, color=color, reverse_x=reverse_x, reverse_y=reverse_y,
             hover=["team", "tier", "best_player"], title=f"{y} vs {x}",
             quadrant_labels=("High / high", f"High {x}", f"High {y}", "Low / low"))
    out = Path(tempfile.gettempdir()) / f"nba_quadrant_{x}_{y}.html"
    pio.write_html(fig, out, include_plotlyjs="cdn")
    console.print(f"quadrant → {out}")


TASK_XML = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>NBA Season Analyzer daily update (nba update + check + commit)</Description></RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>2026-12-09T{time}:00</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>
    </CalendarTrigger>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <Delay>PT5M</Delay>
    </LogonTrigger>
  </Triggers>
  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <WakeToRun>true</WakeToRun>
    <ExecutionTimeLimit>PT1H</ExecutionTimeLimit>
    <RestartOnFailure><Interval>PT15M</Interval><Count>3</Count></RestartOnFailure>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>powershell.exe</Command>
      <Arguments>-NoProfile -ExecutionPolicy Bypass -File "{script}"</Arguments>
      <WorkingDirectory>{root}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def render_task_xml(time: str = "07:00") -> str:
    root = paths.root()
    return TASK_XML.format(time=time, script=root / "scripts" / "daily_update.ps1", root=root)


@schedule_app.command("install")
def schedule_install(time: str = typer.Option("07:00", help="Local time HH:MM (PC is on Eastern time).")) -> None:
    """Register the daily task (wake-to-run, run-if-missed, and at logon: the script exits early when today's
    full snapshot is already committed and pushed)."""
    if sys.platform != "win32":
        console.print("Only Windows Task Scheduler is supported (see scripts/ for a launchd template).")
        raise typer.Exit(1)
    xml_path = paths.root() / "scripts" / "nba-update-task.xml"
    xml_path.write_text(render_task_xml(time), encoding="utf-16")
    r = subprocess.run(["schtasks", "/Create", "/TN", TASK_NAME, "/XML", str(xml_path), "/F"],
                       capture_output=True, text=True)
    console.print(r.stdout or r.stderr)
    raise typer.Exit(r.returncode)


@schedule_app.command("remove")
def schedule_remove() -> None:
    r = subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"], capture_output=True, text=True)
    console.print(r.stdout or r.stderr)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
