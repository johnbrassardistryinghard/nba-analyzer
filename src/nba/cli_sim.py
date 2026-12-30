"""`nba sim backtest`: the season sim scored from past dates (model/sim_eval.py -> reports/sim.md)."""

from __future__ import annotations

import datetime as dt
import logging

import polars as pl
import typer
from rich.console import Console

from nba import paths

console = Console()
RETURN_MODES = {"outs": "outs until return", "both": "outs + absent rejoin", "rejoin": "absent rejoin only"}


def _meta() -> pl.DataFrame:
    """team, conference, division from the newest snapshot."""
    from nba.clean.snapshot import snapshot_dates
    d = snapshot_dates()[-1]
    return pl.read_parquet(paths.snapshots_dir() / d.isoformat() / "teams.parquet").select(
        "team", "conference", "division")


def match_ids(inj: pl.DataFrame, box_players: pl.DataFrame) -> pl.DataFrame:
    """ESPN injury rows -> player_id by normalized name (+ team, else a unique name) from the box store."""
    from nba.clean.ids import normalize_name
    norm = pl.col("name").map_elements(normalize_name, return_dtype=pl.Utf8)
    ids = box_players.filter(pl.col("player_id").is_not_null()).sort("game_date").group_by("player_id").agg(
        pl.col("name").last(), pl.col("team").last()).with_columns(norm.alias("_n"))
    on_team = inj.with_columns(norm.alias("_n")).join(ids.select("_n", "team", "player_id"), on=["_n", "team"],
                                                      how="left")
    unique = ids.group_by("_n").agg(pl.col("player_id").first().alias("_p"), pl.len().alias("_c")).filter(
        pl.col("_c") == 1).drop("_c")
    return on_team.join(unique, on="_n", how="left").with_columns(
        pl.coalesce("player_id", "_p").alias("player_id")).drop("_n", "_p")


def backtest(write: bool = typer.Option(True, help="Write reports/sim.md."),
             grid: bool = typer.Option(True, help="Also the starting-uncertainty grid on 2025-26 (proposal only)."),
             ) -> None:
    """Season sim backtest: 2025-26 from every 7th day vs the final standings, 2026-27 from every game day vs the
    games played since (drift and return-date arms against the current sim) -> reports/sim.md."""
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s", force=True)
    from nba.config import load_rapm, load_season, load_weights
    from nba.ingest.boxscores import load_box
    from nba.ingest.espn import cached_injuries
    from nba.ingest.stints import load_stints
    from nba.model import sim_eval as E
    from nba.model.rapm import fit_rapm, load_prev_prior
    from nba.model.ratings import final_ratings, fit_ratings, game_results, load_prev_games
    from nba.model.strength import project_minutes, return_schedule, rosters, strength_of
    season, outlook = load_season(), load_weights().team_outlook
    scfg, gcfg, ts = season.sim, season.game_ratings, season.team_strength
    bt_cfg = scfg.backtest
    home, b2b, sd = outlook.home_court_points, season.games.b2b_points, gcfg.margin_sd
    meta = _meta()
    codes = sorted(meta["team"].to_list())
    conf = dict(zip(meta["team"].to_list(), meta["conference"].to_list(), strict=True))
    drift_arms = {f"drift {x:g}": {"drift": x} for x in bt_cfg.drift_grid}

    # ---- 2025-26
    prev_rows = load_prev_games(gcfg.prior_season)
    if prev_rows is None:
        console.print("[red]no last-season games (nba games pull-prev)[/red]")
        raise typer.Exit(1)
    prev = E.prev_season_games(prev_rows, codes, bt_cfg.exclude_dates)
    g25 = game_results(prev)
    final = E.final_standings(prev, meta)
    fits25: dict = {}

    def rate25(d):
        if d not in fits25:
            fits25[d] = fit_ratings(g25, d, gcfg, teams=codes, home=home, b2b=b2b).ratings
        return fits25[d]
    first, last = g25["game_date"].min(), g25["game_date"].max()
    dates25 = [first + dt.timedelta(days=k) for k in range(bt_cfg.start_day, (last - first).days - 6,
                                                            bt_cfg.every_days)]
    console.print(f"2025-26: {len(dates25)} start dates x {len(drift_arms)} drift arms ...")
    rows25 = E.season_backtest(g25, final, rate25, dates25, drift_arms, outlook, sd, bt_cfg.sims)
    sum25 = E.summarize_season(rows25)
    joint = None
    if grid:
        arms = {f"sd x{s:g}, drift {x:g}": {"drift": x, "sd_scale": s}
                for s in bt_cfg.sd_scale_grid for x in bt_cfg.drift_grid}
        console.print(f"2025-26 joint grid: {len(arms)} arms ...")
        joint = E.summarize_season(E.season_backtest(g25, final, rate25, dates25, arms, outlook, sd, bt_cfg.sims))

    # ---- 2026-27: the live rating rebuilt for each day (as `nba games strength`)
    bp, bt = load_box()
    g26 = game_results(bt)
    prior = None
    if gcfg.carryover > 0:
        lastr = final_ratings(g25, gcfg, home=home, b2b=b2b)
        prior = {t: gcfg.carryover * lastr.get(t, 0.0) for t in codes}
    # ---- preseason prior: the M1 prior with the opening roster's strength (walk-forward on this season)
    from nba.clean.snapshot import read_snapshot, snapshot_dates
    from nba.model.ratings import load_preseason
    pre = load_preseason(bp, read_snapshot(snapshot_dates()[-1])[0], season.first_game_date, ts,
                         days=gcfg.opening_roster_days)
    pgrid = None
    if pre is not None and gcfg.carryover_tune_until:
        console.print("preseason prior grid ...")
        pgrid = E.prior_grid(g26, codes, final_ratings(g25, gcfg, home=home, b2b=b2b), pre, gcfg,
                             sorted({*gcfg.carryover_grid, 1.0}), gcfg.preseason_grid, gcfg.carryover_tune_until,
                             home=home, b2b=b2b)
    stints, rcfg = load_stints(), load_rapm()
    prevp = load_prev_prior(rcfg.prior_season)
    cache: dict = {}

    def pieces(d):
        if d not in cache:
            m1 = fit_ratings(g26, d, gcfg, teams=codes, home=home, b2b=b2b, prior=prior).ratings
            s = stints.filter(pl.col("game_date") < d)
            if s.height:
                t = fit_rapm(s, rcfg.lam, prior=prevp, prior_scale=rcfg.prev_season_scale, prefix="m",
                             prior_cols=("o", "d")).table
                x = dict(zip(t["player_id"].to_list(), t["m"].to_list(), strict=True))
            else:
                x = {}
            proj = project_minutes(bp, d, ts)
            pm = dict(zip(proj["player_id"].to_list(), proj["proj_min"].to_list(), strict=True))
            ros = rosters(proj, d, ts)
            raw = {t: strength_of(ros.get(t, []), x, pm, ts) for t in codes}
            mean = sum(raw.values()) / len(raw)
            r = {t: (ts.w_results * m1[t] + ts.w_players * (raw[t] - mean)) if ts.enabled else m1[t] for t in codes}
            cache[d] = {"rating": r, "x": x, "pm": pm, "ros": ros}
        return cache[d]
    season_end = pl.read_parquet(paths.data_dir() / "ref" / "schedule_ids.parquet")["game_date"].max()

    def adj_on(d, mode):
        inj = cached_injuries(d)
        if inj is None or not ts.enabled:
            return None
        p = pieces(d)
        inj = match_ids(inj, bp.filter(pl.col("game_date") < d))
        adj, _ = return_schedule(p["ros"], inj, p["pm"], p["x"], d, season_end, ts, season.games.out_statuses,
                                 outs=mode in ("outs", "both"), returns=mode in ("rejoin", "both"))
        return adj
    dates26 = sorted(g26["game_date"].unique().to_list())
    best = _best(sum25)
    ret_arms = {}
    for x in sorted({0.0, best}):
        for mode, label in RETURN_MODES.items():
            ret_arms[f"drift {x:g} + {label}"] = {"drift": x, "returns": mode}
    arms26 = {**drift_arms, **ret_arms}
    console.print(f"2026-27: {len(dates26)} start dates through {g26['game_date'].max()} ...")
    tr, gr = E.window_backtest(g26, conf, lambda d: pieces(d)["rating"], dates26, arms26, outlook, sd,
                               bt_cfg.sims, adj_on=adj_on)
    is_ret = pl.col("arm").str.contains(" + ", literal=True)
    sum26 = E.summarize_window(tr.filter(~is_ret), gr.filter(~is_ret), bt_cfg.horizons)
    ret_dates = sorted(tr.filter(is_ret)["date"].unique().to_list())
    keep = [f"drift {x:g}" for x in sorted({0.0, best})] + list(ret_arms)
    sum_ret = None
    if ret_dates:
        sel = pl.col("arm").is_in(keep)
        sum_ret = E.summarize_window(tr.filter(sel), gr.filter(sel), bt_cfg.horizons, dates=ret_dates)
        halves = [ret_dates[: len(ret_dates) // 2], ret_dates[len(ret_dates) // 2:]]
        sum_ret = sum_ret.join(pl.concat([
            E.summarize_window(tr.filter(sel), gr.filter(sel), bt_cfg.horizons, dates=h).select(
                "arm", pl.col("logloss").alias(f"logloss half {i + 1}")) for i, h in enumerate(halves)],
            how="align"), on="arm", how="left")
    dump = paths.root() / "data" / "sim_backtest"
    dump.mkdir(exist_ok=True)
    for name, df in (("sum25", sum25), ("joint", joint), ("sum26", sum26), ("sum_ret", sum_ret), ("pgrid", pgrid),
                     ("rows25", rows25), ("team26", tr), ("games26", gr)):
        if df is not None:
            df.write_parquet(dump / f"{name}.parquet")
    console.print(f"best drift on 2025-26: {best:g}; tables in {dump}")
    if write:
        from nba.model.sim_report import report
        text = report(sum25=sum25, joint=joint, sum26=sum26, sum_ret=sum_ret, pgrid=pgrid, best_drift=best, cfg=scfg,
                      gcfg=gcfg, outlook=outlook, n25=len(dates25), first25=dates25[0], last25=dates25[-1],
                      first26=dates26[0], last26=g26["game_date"].max(), ret_dates=ret_dates)
        out = paths.root() / "reports" / "sim.md"
        out.write_text(text, encoding="utf-8", newline="\n")
        console.print(f"wrote {out}")


def _best(sum25: pl.DataFrame) -> float:
    """Drift with the lowest final-wins CRPS on 2025-26."""
    r = sum25.filter(pl.col("arm").str.starts_with("drift ")).sort("crps").row(0, named=True)
    return float(r["arm"].split()[-1])
