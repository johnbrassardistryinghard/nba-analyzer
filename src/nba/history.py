"""Completed past seasons, scored with the same pipeline as the current season.

Used by MIP (last season's Best Player) and the Phase 6 backtest. Per season: ~12
stats.nba.com calls + 1 BBRef page + 2 pbpstats calls, cached permanently (completed
seasons never change). Output: data/warehouse/history/<season>/{players,teams}.parquet
"""

from __future__ import annotations

import datetime as dt
import logging

import polars as pl

from nba import paths
from nba.clean.join import build_players, build_teams
from nba.config import Season, load_season, load_weights
from nba.ingest.bbref import BbrefSource
from nba.ingest.nba_stats import NbaStatsSource
from nba.ingest.pbpstats import PbpStatsSource
from nba.model.player import prepare_players, score_players
from nba.model.team import score_teams

log = logging.getLogger(__name__)
FOREVER = dt.date(2000, 1, 1)


def season_str(start_year: int) -> str:
    return f"{start_year}-{(start_year + 1) % 100:02d}"


def season_cfg(start_year: int) -> Season:
    cur = load_season()
    return cur.model_copy(update={"season": season_str(start_year), "bbref_year": start_year + 1,
                                  "first_game_date": dt.date(start_year, 10, 1)})


def schedule_from_gamelog(gl: pl.DataFrame) -> pl.DataFrame:
    """Team game log (two rows per game) → one row per game with home/away and final score."""
    g = gl.select("game_id", "game_date", pl.col("team_abbreviation").alias("team"), "matchup", "pts")
    home = g.filter(pl.col("matchup").str.contains(" vs. ")).select(
        "game_id", "game_date", pl.col("team").alias("home"), pl.col("pts").alias("home_pts"))
    away = g.filter(pl.col("matchup").str.contains(" @ ")).select(
        "game_id", pl.col("team").alias("away"), pl.col("pts").alias("away_pts"))
    return home.join(away, on="game_id").with_columns(pl.lit(3).alias("status")).sort("game_date")


def history_dir(season: str):
    return paths.warehouse_dir() / "history" / season


def pull_season(start_year: int, *, offline: bool = False) -> dict[str, pl.DataFrame]:
    from nba.ingest.http import Fetcher
    cfg = season_cfg(start_year)
    t = NbaStatsSource(Fetcher("nba_stats", offline=offline), season=cfg, immutable_day=FOREVER).fetch(FOREVER)
    try:
        t |= BbrefSource(Fetcher("bbref", offline=offline), season=cfg, immutable_day=FOREVER).fetch(FOREVER)
    except Exception as exc:
        log.warning("bbref %s failed: %s", cfg.season, exc)
    try:
        t |= PbpStatsSource(Fetcher("pbpstats", offline=offline), season=cfg, immutable_day=FOREVER).fetch(FOREVER)
    except Exception as exc:
        log.warning("pbpstats %s failed: %s", cfg.season, exc)
    t["schedule"] = schedule_from_gamelog(t["team_gamelog"])
    return t


def score_season(start_year: int, *, offline: bool = False, force: bool = False
                 ) -> tuple[pl.DataFrame, pl.DataFrame]:
    """End-of-season players/teams scored with the current weights (cached)."""
    cfg = season_cfg(start_year)
    d = history_dir(cfg.season)
    if not force and (d / "players.parquet").exists():
        return pl.read_parquet(d / "players.parquet"), pl.read_parquet(d / "teams.parquet")
    t = pull_season(start_year, offline=offline)
    players_j, _, _ = build_players(t)
    teams_j = build_teams(t)
    w = load_weights()
    teams = score_teams(teams_j, w)
    players = score_players(prepare_players(players_j, teams_j, cfg), w, cfg)
    players = players.with_columns(pl.lit(cfg.season).alias("season"))
    teams = teams.with_columns(pl.lit(cfg.season).alias("season"))
    d.mkdir(parents=True, exist_ok=True)
    players.write_parquet(d / "players.parquet")
    teams.write_parquet(d / "teams.parquet")
    return players, teams


def score_season_cloud(start_year: int, *, force: bool = False) -> tuple[pl.DataFrame, pl.DataFrame]:
    """A past season scored from cloud-safe sources only (BBRef advanced + per-game + league page, pbpstats):
    what a cloud run can rebuild when the stats.nba.com history cache is missing. Same inputs as a cloud
    current-season snapshot, so MIP deltas compare like with like. Cached in history/<season>-cloud/."""
    from nba.ingest.http import Fetcher
    cfg = season_cfg(start_year)
    d = history_dir(f"{cfg.season}-cloud")
    if not force and (d / "players.parquet").exists():
        return pl.read_parquet(d / "players.parquet"), pl.read_parquet(d / "teams.parquet")
    t = BbrefSource(Fetcher("bbref"), season=cfg, immutable_day=FOREVER).fetch(FOREVER)
    try:
        t |= PbpStatsSource(Fetcher("pbpstats"), season=cfg, immutable_day=FOREVER).fetch(FOREVER)
    except Exception as exc:
        log.warning("pbpstats %s failed: %s", cfg.season, exc)
    xw = paths.ref_dir() / "crosswalk_bbref.parquet"
    players_j, _, _ = build_players(t, prior_xw=pl.read_parquet(xw) if xw.exists() else None)
    teams_j = build_teams(t)
    if "bbref_team" in t:   # no schedule for a past season in the cloud: games played from the league page
        g = t["bbref_team"].select(pl.col("team_bbref").alias("bbref"), pl.col("games").cast(pl.Int64))
        teams_j = teams_j.join(g, on="bbref", how="left")
    w = load_weights()
    teams = score_teams(teams_j, w)
    players = score_players(prepare_players(players_j, teams_j, cfg), w, cfg)
    players = players.with_columns(pl.lit(cfg.season).alias("season"))
    teams = teams.with_columns(pl.lit(cfg.season).alias("season"))
    d.mkdir(parents=True, exist_ok=True)
    players.write_parquet(d / "players.parquet")
    teams.write_parquet(d / "teams.parquet")
    return players, teams


def awards_voting(start_year: int) -> pl.DataFrame:
    return BbrefSource(season=season_cfg(start_year)).awards_voting(start_year + 1) \
        .with_columns(pl.lit(season_str(start_year)).alias("season"))
