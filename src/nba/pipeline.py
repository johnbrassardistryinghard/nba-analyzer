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


def model(players_joined: pl.DataFrame, teams_joined: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    w, season = load_weights(), load_season()
    teams = score_teams(teams_joined, w)
    players = score_players(prepare_players(players_joined, teams_joined, season), w, season)
    schemas.players_scored.validate(players)
    schemas.teams_scored.validate(teams)
    return players, teams


@dataclass
class RunSummary:
    snapshot_date: dt.date
    coverage: str
    players: pl.DataFrame
    teams: pl.DataFrame
    meta: dict


def run_update(run_date: dt.date, *, date_to: dt.date | None = None, cloud_safe_only: bool = False,
               offline: bool = False, skip_freshness: bool = False) -> RunSummary:
    t0 = time.time()
    started = dt.datetime.now()
    backfill = date_to is not None
    ing = ingest(run_date, date_to=date_to, cloud_safe_only=cloud_safe_only, offline=offline)

    players_j, unmatched, xw = build_players(ing.tables, prior_xw=_prior_crosswalk())
    teams_j = build_teams(ing.tables)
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

    failed = [k for k, v in ing.status.items() if v.startswith("FAILED") or v.startswith("skipped")]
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
    snapshot.write_joined(run_date, players_j, teams_j)
    snapshot.write_snapshot(run_date, players, teams, meta)
    if not backfill:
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
    return RunSummary(date, meta.get("coverage", "?"), players, teams, meta)
