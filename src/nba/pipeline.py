"""Orchestration: ingest → join → model → validate → snapshot."""

from __future__ import annotations

import datetime as dt
import logging
import time
from dataclasses import dataclass, field

import polars as pl

from nba import paths
from nba.clean import snapshot
from nba.clean.join import build_players, build_teams
from nba.config import load_season, load_sources, load_weights
from nba.ingest import schemas
from nba.ingest.base import Source
from nba.ingest.bbref import BbrefSource
from nba.ingest.csv_metrics import CsvMetricsSource
from nba.ingest.darko import DarkoSource
from nba.ingest.espn import EspnSource
from nba.ingest.freshness import check_freshness
from nba.ingest.http import Fetcher
from nba.ingest.nba_live import NbaLiveSource
from nba.ingest.nba_stats import NbaStatsSource
from nba.ingest.pbpstats import PbpStatsSource
from nba.model.player import prepare_players, score_players
from nba.model.team import score_teams

log = logging.getLogger(__name__)


class PipelineError(RuntimeError):
    pass


def make_sources(*, offline: bool = False) -> list[Source]:
    return [
        NbaStatsSource(Fetcher("nba_stats", offline=offline)),
        NbaLiveSource(Fetcher("nba_live", offline=offline)),
        BbrefSource(Fetcher("bbref", offline=offline)),
        PbpStatsSource(Fetcher("pbpstats", offline=offline)),
        CsvMetricsSource(),
        DarkoSource(Fetcher("darko", offline=offline)),  # after csv_metrics: auto pull replaces a stale CSV
        EspnSource(Fetcher("espn", offline=offline)),    # injuries + today's line for the Games page
    ]


@dataclass
class IngestResult:
    tables: dict[str, pl.DataFrame] = field(default_factory=dict)
    status: dict[str, str] = field(default_factory=dict)
    network_calls: int = 0
    cache_hits: int = 0


def ingest(run_date: dt.date, *, date_to: dt.date | None = None, cloud_safe_only: bool = False,
           offline: bool = False, sources: list[Source] | None = None) -> IngestResult:
    cfg = load_sources().sources
    res = IngestResult()
    for src in sources or make_sources(offline=offline):
        scfg = cfg[src.name]
        if not scfg.enabled:
            res.status[src.name] = "disabled"
            continue
        if cloud_safe_only and not src.cloud_safe:
            res.status[src.name] = "skipped (not cloud-safe)"
            continue
        try:
            tables = src.fetch(run_date, date_to=date_to)
            res.tables.update(tables)
            res.status[src.name] = f"ok ({len(tables)} tables)" if tables else "ok (no data for this mode)"
            if tables and getattr(src, "through", None):
                res.status[src.name] += f", ratings through {src.through}"
            if getattr(src, "schedule_source", "") == "espn":
                res.status[src.name] += ", schedule from ESPN (cdn.nba.com failed)"
        except Exception as exc:
            res.status[src.name] = f"FAILED: {type(exc).__name__}: {exc}"[:300]
            log.error("source %s failed: %s", src.name, exc)
            if scfg.required and not cloud_safe_only:
                raise PipelineError(f"required source {src.name} failed: {exc}") from exc
        f = getattr(src, "f", None)
        if f is not None:
            res.network_calls += f.stats.network_calls
            res.cache_hits += f.stats.cache_hits
    return res


def _prior_crosswalk() -> pl.DataFrame | None:
    p = paths.ref_dir() / "crosswalk_bbref.parquet"
    return pl.read_parquet(p) if p.exists() else None


def _save_crosswalk(new: pl.DataFrame) -> None:
    if new.height == 0:
        return
    p = paths.ref_dir() / "crosswalk_bbref.parquet"
    p.parent.mkdir(parents=True, exist_ok=True)
    old = _prior_crosswalk()
    merged = pl.concat([new, old]) if old is not None else new
    merged.unique("bbref_id", keep="first").sort("bbref_id").write_parquet(p)


def add_rapm(players: pl.DataFrame, tables: dict[str, pl.DataFrame], through: dt.date, *,
             fetch_new: bool, offline: bool = False) -> tuple[pl.DataFrame, str]:
    """Join as-of-`through` RAPM (pure) and xRAPM (BPM prior) onto the players table.
    fetch_new: pull rotation/play-by-play for new final games first (stats.nba.com)."""
    from nba.config import load_rapm
    from nba.ingest.stints import StintSource, stints_path
    from nba.model.rapm import rapm_table
    try:
        if fetch_new and "schedule" in tables:
            stints = StintSource(Fetcher("nba_stats", offline=offline)).update(tables["schedule"], through)
        elif stints_path().exists():
            stints = pl.read_parquet(stints_path())
        else:
            return players, "no stints stored"
        stints = stints.filter(pl.col("game_date") <= through)
        if stints.height == 0:
            return players, "no stints before date"
        cfg = load_rapm()
        prior = None
        if "obpm" in players.columns and players["obpm"].null_count() < players.height:
            prior = players.select("player_id", "obpm", "dbpm").filter(pl.col("player_id").is_not_null())
        table, info = rapm_table(stints, cfg.lam, bpm_prior=prior, prior_scale=cfg.bpm_prior_scale)
        old = [c for c in players.columns if c.startswith(("rapm", "xrapm"))]
        players = players.drop(old).join(table, on="player_id", how="left")
        return players, f"ok ({info.n_games} games, lambda={cfg.lam:g})"
    except Exception as exc:  # RAPM is additive; never block the daily snapshot on it
        log.error("RAPM failed: %s", exc)
        return players, f"FAILED: {type(exc).__name__}: {exc}"[:200]


def model(players_joined: pl.DataFrame, teams_joined: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    from nba.model.roles import add_roles
    from nba.model.value import add_value
    w, season = load_weights(), load_season()
    teams = score_teams(teams_joined, w)
    players = score_players(prepare_players(players_joined, teams_joined, season), w, season)
    players = add_value(players, teams, w)
    if season.moneyball is not None:
        from nba.model.money import add_money
        players, teams, _ = add_money(players, teams, season.moneyball, season.regular_season_games)
    if season.shot_quality is not None:
        from nba.model.shots import add_shots
        players, teams = add_shots(players, teams, season.shot_quality.making_k_fga)
    try:
        players = add_roles(players, w, season)
    except Exception as exc:  # clustering is additive; never block a snapshot
        log.error("roles failed: %s", exc)
    schemas.players_scored.validate(players)
    schemas.teams_scored.validate(teams)
    return players, teams


def write_awards(date: dt.date, players: pl.DataFrame, teams: pl.DataFrame) -> str:
    """Award races → data/snapshots/<date>/awards.parquet. MIP uses last season from history (cached)."""
    from nba.model.awards import award_races
    try:
        prev = None
        try:
            from nba.history import score_season
            prev, _ = score_season(load_season().first_game_date.year - 1, offline=True)
        except Exception as exc:
            try:  # cloud runs have no stats.nba.com history cache: rebuild last season from BBRef + pbpstats
                from nba.history import score_season_cloud
                prev, _ = score_season_cloud(load_season().first_game_date.year - 1)
                log.info("MIP prior season from cloud-safe sources (%s)", exc)
            except Exception as exc2:
                log.warning("no prior season for MIP: %s / %s", exc, exc2)
        simf = paths.snapshots_dir() / date.isoformat() / "sim.parquet"
        sim = pl.read_parquet(simf) if simf.exists() else None
        a = award_races(players, teams, load_weights(), load_season(), prev, sim=sim)
        a.write_parquet(paths.snapshots_dir() / date.isoformat() / "awards.parquet", compression="zstd")
        return f"ok ({a['award'].n_unique()} awards)"
    except Exception as exc:
        log.error("awards failed: %s", exc)
        return f"FAILED: {exc}"[:200]


def run_sim(date: dt.date, teams: pl.DataFrame, schedule: pl.DataFrame) -> str:
    """Monte Carlo rest of season → data/snapshots/<date>/{sim,seeds}.parquet."""
    from nba.model.sim import simulate
    try:
        res = simulate(teams, schedule, load_weights().team_outlook)
        d = paths.snapshots_dir() / date.isoformat()
        res.teams.write_parquet(d / "sim.parquet", compression="zstd")
        res.seeds.filter(pl.col("pct") > 0).write_parquet(d / "seeds.parquet", compression="zstd")
        return f"ok ({res.seconds:.1f}s)"
    except Exception as exc:
        log.error("simulation failed: %s", exc)
        return f"FAILED: {exc}"[:200]


@dataclass
class RunSummary:
    snapshot_date: dt.date
    coverage: str
    players: pl.DataFrame
    teams: pl.DataFrame
    meta: dict


def write_lineups(date: dt.date, players: pl.DataFrame, schedule: pl.DataFrame, through: dt.date) -> str:
    """2/3/5-man units + closing lineups → data/snapshots/<date>/lineups.parquet (needs local stints)."""
    from nba.ingest.stints import stints_path
    from nba.model.lineups import lineup_table
    cfg = load_season().lineups
    if cfg is None or not stints_path().exists():
        return "skipped (no config or no stints)"
    try:
        stints = pl.read_parquet(stints_path()).filter(pl.col("game_date") <= through)
        rapm = {} if "rapm" not in players.columns else dict(
            players.filter(pl.col("player_id").is_not_null() & pl.col("rapm").is_not_null())
            .select("player_id", "rapm").iter_rows())
        t = lineup_table(stints, schedule, rapm, cfg)
        t.drop("key").write_parquet(paths.snapshots_dir() / date.isoformat() / "lineups.parquet",
                                    compression="zstd", compression_level=19)
        return f"ok ({t.height} units)"
    except Exception as exc:  # additive: never block a snapshot
        log.error("lineups failed: %s", exc)
        return f"FAILED: {exc}"[:200]


def write_games(date: dt.date, players: pl.DataFrame, teams: pl.DataFrame, tables: dict[str, pl.DataFrame],
                *, allow_network: bool) -> str:
    """Today's slate frozen before tip-off → snapshots/<date>/{games,injuries,props}.parquet (Games page).
    Props use the stats.nba.com game log when allowed (local runs), else season averages (marked approximate)."""
    import os

    from nba.model.games import slate, team_inputs
    from nba.model.props import form_from_snapshot, player_form, tonight
    season = load_season()
    cfg, trade = season.games, season.trade
    if cfg is None or trade is None or "schedule" not in tables:
        return "skipped (no config or schedule)"
    try:
        d = paths.snapshots_dir() / date.isoformat()
        outlook = load_weights().team_outlook
        games, inj = slate(date, tables["schedule"], teams, players, tables.get("espn_injuries"),
                           tables.get("espn_lines") if cfg.market else None, outlook, cfg, trade)
        if games.height == 0:
            return "ok (no games today)"
        games.write_parquet(d / "games.parquet", compression="zstd")
        inj.write_parquet(d / "injuries.parquet", compression="zstd")
        exact = allow_network and not os.environ.get("GITHUB_ACTIONS")
        form = None
        if exact:
            try:
                from nba.ingest.nba_stats import NbaStatsSource
                form, _ = player_form(NbaStatsSource().player_gamelogs(dt.date.today()), date, cfg)
            except Exception as exc:
                log.warning("game log unavailable, props from season averages: %s", exc)
                exact = False
        if form is None:
            form = form_from_snapshot(players)
        T, lg = team_inputs(teams, outlook, cfg)
        out_ids = set(players.filter(pl.col("player_key").is_in(
            inj.filter(pl.col("is_out") & pl.col("player_key").is_not_null())["player_key"].to_list()))
            ["player_id"].drop_nulls().to_list())
        names = {r["player_id"]: r for r in players.select("player_id", "player_key", "name").iter_rows(named=True)
                 if r["player_id"] is not None}
        g = [{"home": r["home"], "away": r["away"], "pace": r["pace"], "game_id": r["game_id"]}
             for r in games.iter_rows(named=True)]
        props = tonight(form, g, T, lg, cfg, out_ids, names)
        if props.height:
            props.with_columns(pl.lit(exact).alias("exact")).write_parquet(d / "props.parquet", compression="zstd")
        return f"ok ({games.height} games, {props.height} props{'' if exact else ' ≈'})"
    except Exception as exc:  # additive: never block a snapshot
        log.error("games failed: %s", exc)
        return f"FAILED: {exc}"[:200]


def run_update(run_date: dt.date, *, date_to: dt.date | None = None, cloud_safe_only: bool = False,
               offline: bool = False, skip_freshness: bool = False) -> RunSummary:
    t0 = time.time()
    started = dt.datetime.now()
    backfill = date_to is not None
    ing = ingest(run_date, date_to=date_to, cloud_safe_only=cloud_safe_only, offline=offline)

    players_j, unmatched, xw = build_players(ing.tables, prior_xw=_prior_crosswalk())
    teams_j = build_teams(ing.tables)
    through = date_to or (run_date - dt.timedelta(days=1))
    players_j, rapm_status = add_rapm(players_j, ing.tables, through,
                                      fetch_new=not (backfill or cloud_safe_only), offline=offline)
    ing.status["rapm"] = rapm_status
    carried = None
    if cloud_safe_only and not backfill:  # no stats.nba.com: slow-moving columns from the newest full snapshot
        from nba.clean.carry import carry_from_full
        players_j, teams_j, carried = carry_from_full(players_j, teams_j, run_date,
                                                      load_season().cloud_carry_forward)
        log.info("carried forward %d columns from %s", len(carried["columns"]), carried["from"])
    schemas.players_joined.validate(players_j)
    schemas.teams_joined.validate(teams_j)

    fresh_msg = "skipped (backfill)" if backfill else "skipped"
    if not backfill and not skip_freshness:
        gl = ing.tables.get("team_gamelog")
        data_max = gl["game_date"].max() if gl is not None and gl.height else None
        if data_max is None and "schedule" in ing.tables:  # cloud-safe: CDN finals are the data
            fin = ing.tables["schedule"].filter(pl.col("status") == 3)
            data_max = fin["game_date"].max() if fin.height else None
        fr = check_freshness(ing.tables.get("schedule"), run_date, data_max)
        fresh_msg = fr.message + (f" | warning: {fr.warning}" if fr.warning else "")
        if not fr.ok:
            raise PipelineError(f"freshness check failed: {fr.message}")

    players, teams = model(players_j, teams_j)

    failed = [k for k, v in ing.status.items()
              if k not in ("rapm", "darko", "espn") and (v.startswith("FAILED") or v.startswith("skipped"))]
    coverage = "backfill" if backfill else ("partial" if cloud_safe_only or failed else "full")
    bb_rows = ing.tables["bbref_advanced"].height if "bbref_advanced" in ing.tables else 0
    bb_unmatched = unmatched.filter(pl.col("source") == "bbref").height if unmatched.height else 0
    meta = {
        "snapshot_date": run_date, "stats_through": date_to or (run_date - dt.timedelta(days=1)),
        "coverage": coverage, "sources": ing.status, "freshness": fresh_msg,
        "small_sample_method": load_weights().reliability.small_sample_method,
        "players": players.height, "qualified": int(players["qualified"].sum()), "teams": teams.height,
        "unmatched": unmatched.height,
        "unmatched_pct_bbref": round(100 * bb_unmatched / bb_rows, 2) if bb_rows else None,
        "network_calls": ing.network_calls, "cache_hits": ing.cache_hits,
    }
    if carried is not None:
        meta["carried_forward"] = carried
    snapshot.write_joined(run_date, players_j, teams_j)
    snapshot.write_snapshot(run_date, players, teams, meta)
    if "schedule" in ing.tables:          # sim first: the MVP voter model uses projected records
        meta["sim"] = run_sim(run_date, teams, ing.tables["schedule"])
        meta["lineups"] = write_lineups(run_date, players, ing.tables["schedule"], through)
    meta["awards"] = write_awards(run_date, players, teams)
    snapshot.write_snapshot(run_date, players, teams, meta)
    if not backfill:
        meta["games"] = write_games(run_date, players, teams, ing.tables, allow_network=not cloud_safe_only)
        snapshot.write_snapshot(run_date, players, teams, meta)
        from nba.site.posts import monday_post
        # Monday: write this week's post once (kept as published afterwards)
        if (post := monday_post(run_date, allow_network=not cloud_safe_only)) is not None:
            log.info("weekly post: %s", post)
        _save_crosswalk(xw)
        um_path = paths.data_dir() / "unmatched.csv"
        if unmatched.height:
            unmatched.write_csv(um_path)
        else:
            um_path.unlink(missing_ok=True)
    games = teams["games"].sum() // 2 if "games" in teams.columns else None
    snapshot.append_run({
        "started": started, "snapshot_date": run_date, "mode": coverage, "duration_s": round(time.time() - t0, 1),
        "players": players.height, "teams": teams.height, "games_total": games,
        "network_calls": ing.network_calls, "cache_hits": ing.cache_hits,
        "sources": "; ".join(f"{k}={v}" for k, v in ing.status.items()), "ok": True,
    })
    snapshot.refresh_duckdb()
    return RunSummary(run_date, coverage, players, teams, meta)


def rescore(date: dt.date) -> RunSummary:
    """Re-run models for one date from its stored joined tables (after a weight change)."""
    players_j, teams_j = snapshot.read_joined(date)
    players, teams = model(players_j, teams_j)
    _, _, meta = snapshot.read_snapshot(date)
    meta["rescored_at"] = dt.datetime.now()
    meta["small_sample_method"] = load_weights().reliability.small_sample_method
    snapshot.write_snapshot(date, players, teams, meta)
    try:  # replay the schedule as of this snapshot (cached CDN schedule, no extra calls)
        through = dt.date.fromisoformat(str(meta.get("stats_through", date - dt.timedelta(days=1))))
        sched = NbaLiveSource(Fetcher("nba_live")).fetch(dt.date.today(), date_to=through)["schedule"]
        meta["sim"] = run_sim(date, teams, sched)
        meta["lineups"] = write_lineups(date, players, sched, through)
    except Exception as exc:
        meta["sim"] = f"skipped: {exc}"[:120]
    meta["awards"] = write_awards(date, players, teams)
    snapshot.write_snapshot(date, players, teams, meta)
    return RunSummary(date, meta.get("coverage", "?"), players, teams, meta)
