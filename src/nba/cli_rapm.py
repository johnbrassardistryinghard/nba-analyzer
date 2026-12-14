"""`nba rapm ...`: pull stints, fit RAPM (with lambda CV), add RAPM to snapshot history."""

from __future__ import annotations

import datetime as dt
import logging

import polars as pl
import typer
from rich.console import Console
from rich.table import Table

rapm_app = typer.Typer(help="Our own RAPM from play-by-play stints.", no_args_is_help=True)
console = Console()


def _schedule() -> pl.DataFrame:
    from nba.ingest.nba_live import NbaLiveSource
    return NbaLiveSource().fetch(dt.date.today())["schedule"]


def _bpm_prior(date: dt.date | None = None) -> pl.DataFrame | None:
    from nba.clean.snapshot import read_joined, snapshot_dates
    dates = snapshot_dates()
    if not dates:
        return None
    pj, _ = read_joined(date or dates[-1])
    if "obpm" not in pj.columns or pj["obpm"].null_count() == pj.height:
        return None
    return pj.select("player_id", "obpm", "dbpm").filter(pl.col("player_id").is_not_null())


@rapm_app.command("pull")
def pull(through: str = typer.Option(None, help="Last game date (default yesterday)."),
         max_games: int = typer.Option(None, help="Limit games this run (for testing).")) -> None:
    """Fetch rotation + play-by-play for every final game not yet stored (cached forever)."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", force=True)
    from nba.ingest.stints import StintSource
    t = dt.date.fromisoformat(through) if through else dt.date.today() - dt.timedelta(days=1)
    st = StintSource().update(_schedule(), t, max_games=max_games)
    if st.height:
        console.print(f"{st['game_id'].n_unique()} games, {st.height} stints "
                      f"({int((~st['valid']).sum())} invalid), through {st['game_date'].max()}")


@rapm_app.command("migrate")
def migrate(rebuild: bool = typer.Option(False, "--rebuild",
                                         help="Rebuild every stats.nba.com game from the local cache first.")) -> None:
    """Move local stints into the committed store data/stints/ (one file per game day)."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", force=True)
    from nba.ingest.http import Fetcher
    from nba.ingest.stints import StintSource, add_to_store, build_stints, migrate_legacy, stints_path
    if not rebuild:
        console.print(f"migrated {migrate_legacy()} games")
        return
    legacy = pl.read_parquet(stints_path()).select("game_id", "game_date").unique().sort("game_date")
    src = StintSource(Fetcher("nba_stats", offline=True))
    new, failed = [], []
    for gid, gdate in legacy.iter_rows():
        try:
            new.append(build_stints(gid, gdate, src._rotation(gid), src._pbp(gid)))
        except Exception as exc:
            failed.append(gid)
            console.print(f"[yellow]{gid}: {exc}[/yellow]")
    if new:
        add_to_store(pl.concat(new).with_columns(pl.lit("nba").alias("source")))
    console.print(f"rebuilt {len(new)} games into the store ({len(failed)} failed)")


@rapm_app.command("espn-compare")
def espn_compare() -> None:
    """ESPN play-by-play stints vs stats.nba.com stints on the same games -> reports/rapm_espn.md."""
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s", force=True)
    from nba import paths
    from nba.clean.join import load_overrides
    from nba.config import load_rapm
    from nba.ingest.espn_pbp import EspnStintSource
    from nba.ingest.stints import load_stints
    from nba.model.rapm_compare import compare_report
    from nba.pipeline import _player_ref
    nba = load_stints().filter(pl.col("source") == "nba")
    games = nba["game_id"].unique().to_list()
    ref = _player_ref(pl.DataFrame(schema={"player_id": pl.Int64, "name": pl.Utf8, "team": pl.Utf8}))
    console.print(f"building ESPN stints for {len(games)} games (cached after the first run)...")
    espn, failed = EspnStintSource().game_stints(_schedule(), ref, load_overrides(), games=games)
    md = compare_report(nba, espn, failed, load_rapm(), _names())
    out = paths.root() / "reports" / "rapm_espn.md"
    out.write_text(md, encoding="utf-8")
    console.print(md)
    console.print(f"-> {out}")


def _names() -> dict[int, tuple[str, str]]:
    from nba.clean.snapshot import read_snapshot
    p, _, _ = read_snapshot()
    return {int(r["player_id"]): (r["name"], r["team"] or "") for r in p.filter(pl.col("player_id").is_not_null())
            .select("player_id", "name", "team").iter_rows(named=True)}


@rapm_app.command("fit")
def fit(cv: bool = typer.Option(False, "--cv", help="Choose lambda by game-grouped CV and save it."),
        n: int = typer.Option(15, "-n", help="Rows to show.")) -> None:
    """Fit RAPM on all stored stints and print leaders + diagnostics."""
    from nba.config import load_rapm, rapm_path
    from nba.ingest.stints import load_stints
    from nba.model.rapm import cv_lambda, rapm_table

    stints = load_stints()
    cfg = load_rapm()
    lam = cfg.lam
    if cv:
        scores = cv_lambda(stints, cfg.lambda_grid, cfg.cv_folds)
        best = min(scores, key=scores.get)
        t = Table(title="Lambda CV (weighted out-of-fold MSE, points per 100 poss squared)")
        t.add_column("lambda")
        t.add_column("MSE")
        for k, v in scores.items():
            t.add_row(f"{k:g}" + (" ←" if k == best else ""), f"{v:,.1f}")
        console.print(t)
        text = rapm_path().read_text(encoding="utf-8")
        import re
        rapm_path().write_text(re.sub(r"(?m)^lambda: .*$", f"lambda: {best:g}", text), encoding="utf-8")
        load_rapm.cache_clear()
        lam = best
    table, info = rapm_table(stints, lam, bpm_prior=_bpm_prior(), prior_scale=cfg.bpm_prior_scale)
    console.print(f"lambda={lam:g}  games={info.n_games}  stints={info.n_stints}  "
                  f"home advantage={info.home_adv:+.2f} pts/100  residual SD={info.resid_sd:.1f}")
    names = _names()
    reliable = table.filter(pl.col("rapm_off_poss") >= cfg.min_poss_reliable)
    for title, df in [("Top RAPM", reliable.sort("rapm", descending=True).head(n)),
                      ("Bottom RAPM", reliable.sort("rapm").head(min(n, 8)))]:
        t = Table(title=f"{title} (≥ {cfg.min_poss_reliable:g} off. possessions)")
        for c in ["player", "tm", "RAPM", "O", "D", "±SE", "xRAPM", "poss"]:
            t.add_column(c)
        for r in df.iter_rows(named=True):
            nm, tm = names.get(r["player_id"], (str(r["player_id"]), ""))
            t.add_row(nm, tm, f"{r['rapm']:+.2f}", f"{r['rapm_o']:+.2f}", f"{r['rapm_d']:+.2f}",
                      f"{r['rapm_se']:.2f}", f"{r.get('xrapm', float('nan')):+.2f}", f"{r['rapm_off_poss']:.0f}")
        console.print(t)


@rapm_app.command("history")
def history(latest: bool = typer.Option(False, help="Only the newest snapshot.")) -> None:
    """Add as-of-date RAPM/xRAPM/mRAPM to every stored snapshot's joined table, then rescore."""
    from nba.clean.snapshot import read_joined, read_snapshot, snapshot_dates, write_joined
    from nba.config import load_rapm
    from nba.ingest.stints import load_stints
    from nba.model.rapm import load_prev_prior, rapm_table
    from nba.pipeline import rescore
    stints = load_stints()
    cfg = load_rapm()
    prev = load_prev_prior(cfg.prior_season)
    dates = snapshot_dates()[-1:] if latest else snapshot_dates()
    for d in dates:
        _, _, meta = read_snapshot(d)
        through = dt.date.fromisoformat(str(meta.get("stats_through", d - dt.timedelta(days=1))))
        if stints.filter(pl.col("game_date") <= through).height == 0:
            continue
        pj, tj = read_joined(d)
        prior = None
        if "obpm" in pj.columns and pj["obpm"].null_count() < pj.height:
            prior = pj.select("player_id", "obpm", "dbpm").filter(pl.col("player_id").is_not_null())
        table, _ = rapm_table(stints, cfg.lam, through=through, bpm_prior=prior, prior_scale=cfg.bpm_prior_scale,
                              prev_prior=prev, prev_scale=cfg.prev_season_scale)
        pj = pj.drop([c for c in pj.columns if c.startswith(("rapm", "xrapm", "mrapm"))]) \
            .join(table, on="player_id", how="left")
        write_joined(d, pj, tj)
        rescore(d)
    console.print(f"RAPM added to {len(dates)} snapshot(s)")


def prior_path():
    from nba import paths
    return paths.data_dir() / "ref" / "rapm_prior.parquet"


def prev_stints_path(season: str):
    from nba import paths
    return paths.data_dir() / "warehouse" / "rapm_prev" / f"{season}.parquet"


@rapm_app.command("prior")
def prior(season: str = typer.Option(None, help="Season to fit as the prior, e.g. 2025-26 (default rapm.yaml)."),
          refit: bool = typer.Option(False, help="Refit from stints already built (no ESPN calls).")) -> None:
    """Last season's RAPM from ESPN play-by-play -> data/ref/rapm_prior.parquet (the mRAPM prior). One-time:
    ~1,400 cached ESPN calls (about 2.5 h the first time)."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", force=True)
    from nba import paths
    from nba.clean.join import load_overrides
    from nba.config import load_rapm
    from nba.ingest.espn_pbp import EspnStintSource
    from nba.model.rapm import fit_rapm
    from nba.pipeline import _player_ref
    cfg = load_rapm()
    season = season or cfg.prior_season
    if not season:
        console.print("[red]no prior_season in config/rapm.yaml[/red]")
        raise typer.Exit(1)
    out = prev_stints_path(season)
    if refit and out.exists():
        st = pl.read_parquet(out)
    else:
        y0 = int(season[:4])
        src = EspnStintSource()
        sched = src.season_schedule(dt.date(y0, 10, 1), dt.date(y0 + 1, 4, 30))
        console.print(f"{season}: {sched.height} regular-season games on ESPN")
        hist = paths.data_dir() / "warehouse" / "history" / season / "players.parquet"
        ref = _player_ref(pl.DataFrame(schema={"player_id": pl.Int64, "name": pl.Utf8, "team": pl.Utf8}))
        if hist.exists():
            ref = pl.concat([pl.read_parquet(hist, columns=["player_id", "name", "team"])
                             .with_columns(pl.col("player_id").cast(pl.Int64)), ref], how="vertical_relaxed")
        st, failed = src.game_stints(sched, ref.unique("player_id", keep="first"), load_overrides())
        console.print(f"stints: {st['game_id'].n_unique() if st.height else 0} games, {len(failed)} failed")
        out.parent.mkdir(parents=True, exist_ok=True)
        st.write_parquet(out, compression="zstd")
    fit = fit_rapm(st, cfg.lam)
    t = fit.table.filter(pl.col("player_id") > 0).select(
        "player_id", pl.col("rapm_o").alias("o"), pl.col("rapm_d").alias("d"), pl.col("rapm_off_poss").alias("poss"),
        pl.lit(season).alias("season"))
    unmatched = fit.table.filter(pl.col("player_id") < 0).height
    t.sort("player_id").write_parquet(prior_path(), compression="zstd")
    console.print(f"prior: {t.height} players ({unmatched} unmatched ESPN ids left out), {fit.n_games} games, "
                  f"lambda={cfg.lam:g} -> {prior_path()}")


@rapm_app.command("prior-test")
def prior_test() -> None:
    """Out-of-sample check of the multi-season prior (cut dates in rapm.yaml); writes reports/rapm_prior.md."""
    from nba import paths
    from nba.config import load_rapm
    from nba.ingest.stints import load_stints
    from nba.model.rapm import fit_rapm, load_prev_prior, prior_oos, prior_report
    cfg = load_rapm()
    prev = load_prev_prior(cfg.prior_season)
    if prev is None:
        console.print("[red]no prior: run `nba rapm prior` first[/red]")
        raise typer.Exit(1)
    st = load_stints()
    last = st["game_date"].max()
    per_cut, stab = {}, {}
    full = fit_rapm(st, cfg.lam).table.filter(pl.col("rapm_off_poss") >= 250).select("player_id", "rapm")
    for c in cfg.prior_test_cuts:
        cut = dt.date.fromisoformat(c)
        train = st.filter(pl.col("game_date") <= cut)
        test = st.filter((pl.col("game_date") > cut)
                         & (pl.col("game_date") <= cut + dt.timedelta(days=cfg.prior_test_horizon_days)))
        if train.height == 0 or test.height == 0:
            continue
        per_cut[c] = prior_oos(train, test, cfg.lam, prev, cfg.prior_test_scales)
        stab[c] = {}
        for name, kw in [("RAPM (prior 0)", {})] + [(f"mRAPM, scale {s:g}", {"prior": prev, "prior_scale": s,
                                                                            "prior_cols": ("o", "d")})
                                                   for s in cfg.prior_test_scales]:
            t = fit_rapm(train, cfg.lam, **kw).table.select("player_id", pl.col("rapm").alias("cut"))
            j = full.join(t, on="player_id")
            stab[c][name] = float(j.select(pl.corr("rapm", "cut")).item())
    models = [m for m in next(iter(per_cut.values())) if m.startswith("mRAPM")]
    pooled = {m: sum(v[m][0] for v in per_cut.values()) / sum(v[m][1] for v in per_cut.values()) for m in models}
    # the scale must beat pure RAPM at every cut (robust), then the lowest pooled error; else the lowest pooled
    steady = [m for m in models if all(v[m][0] / v[m][1] < v["RAPM (prior 0)"][0] / v["RAPM (prior 0)"][1]
                                      for v in per_cut.values())]
    best = min(steady or models, key=pooled.get)
    md = prior_report(per_cut, stab, cfg.prior_season, cfg.lam, cfg.prior_test_horizon_days, prev.height, best)
    md += f"\nStints through {last}.\n"
    out = paths.root() / "reports" / "rapm_prior.md"
    out.write_text(md, encoding="utf-8")
    console.print(md)
    console.print(f"→ {out}")
