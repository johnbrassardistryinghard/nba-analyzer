"""stats.nba.com via nba_api. NOT cloud-safe: never call from GitHub Actions."""

from __future__ import annotations

import datetime as dt
from typing import Any

import polars as pl
from nba_api.stats.endpoints import (
    leaguedashplayerclutch,
    leaguedashplayerstats,
    leaguedashptdefend,
    leaguedashteamstats,
    leaguegamelog,
    leaguehustlestatsplayer,
    playerindex,
)

from nba.config import Season, load_season
from nba.ingest.base import HealthResult, timed_health
from nba.ingest.http import Fetcher


def _pl(df) -> pl.DataFrame:
    out = pl.from_pandas(df)
    return out.rename({c: c.lower() for c in out.columns})


class NbaStatsSource:
    name = "nba_stats"
    cloud_safe = False

    def __init__(self, fetcher: Fetcher | None = None, season: Season | None = None,
                 immutable_day: dt.date | None = None) -> None:
        """immutable_day: for completed past seasons — cache under that day forever."""
        self.f = fetcher or Fetcher(self.name)
        self.season = season or load_season()
        self.immutable_day = immutable_day

    def _common(self, date_to: dt.date | None) -> dict[str, Any]:
        kw: dict[str, Any] = {
            "season": self.season.season,
            "season_type_all_star": self.season.season_type,
            "timeout": self.f.cfg.timeout_s,
        }
        if date_to is not None:
            kw["date_to_nullable"] = date_to.strftime("%m/%d/%Y")
        return kw

    def _call(self, endpoint: str, cls, run_date: dt.date, date_to: dt.date | None,
              cache_date: dt.date | None = None, **extra) -> pl.DataFrame:
        kw = self._common(date_to) | extra
        params = {k: v for k, v in kw.items() if k != "timeout"}
        return self.f.cached(endpoint, params, self.immutable_day or cache_date or run_date,
                             lambda: _pl(cls(**kw).get_data_frames()[0]), immutable=self.immutable_day is not None)

    def fetch(self, run_date: dt.date, date_to: dt.date | None = None) -> dict[str, pl.DataFrame]:
        today = dt.date.today()
        t: dict[str, pl.DataFrame] = {}
        P, T = leaguedashplayerstats.LeagueDashPlayerStats, leaguedashteamstats.LeagueDashTeamStats
        t["player_base"] = self._call("player_base", P, run_date, date_to, per_mode_detailed="PerGame")
        t["player_adv"] = self._call("player_adv", P, run_date, date_to,
                                     measure_type_detailed_defense="Advanced")
        t["player_hustle"] = self._call("player_hustle", leaguehustlestatsplayer.LeagueHustleStatsPlayer,
                                        run_date, date_to, per_mode_time="Totals")
        t["player_defend"] = self._call("player_defend", leaguedashptdefend.LeagueDashPtDefend,
                                        run_date, date_to, defense_category="Overall")
        t["player_clutch"] = self._call("player_clutch", leaguedashplayerclutch.LeagueDashPlayerClutch,
                                        run_date, date_to, per_mode_detailed="Totals")
        t["team_base"] = self._call("team_base", T, run_date, date_to, per_mode_detailed="PerGame")
        t["team_adv"] = self._call("team_adv", T, run_date, date_to,
                                   measure_type_detailed_defense="Advanced")
        t["team_ff"] = self._call("team_ff", T, run_date, date_to,
                                  measure_type_detailed_defense="Four Factors")
        t["team_opp"] = self._call("team_opp", T, run_date, date_to,
                                   measure_type_detailed_defense="Opponent", per_mode_detailed="PerGame")
        # Not date-filterable / slow-changing: cache once per real day, shared by backfill dates.
        cache_day = self.immutable_day or (today if date_to is not None else run_date)
        imm = self.immutable_day is not None
        pi_kw = {"season": self.season.season, "timeout": self.f.cfg.timeout_s}
        t["player_index"] = self.f.cached(
            "player_index", {"season": self.season.season}, cache_day,
            lambda: _pl(playerindex.PlayerIndex(**pi_kw).get_data_frames()[0]), immutable=imm)
        gl_kw = {"season": self.season.season, "season_type_all_star": self.season.season_type,
                 "player_or_team_abbreviation": "T", "timeout": self.f.cfg.timeout_s}
        games = self.f.cached(
            "team_gamelog", {k: v for k, v in gl_kw.items() if k != "timeout"}, cache_day,
            lambda: _pl(leaguegamelog.LeagueGameLog(**gl_kw).get_data_frames()[0]), immutable=imm)
        games = games.with_columns(pl.col("game_date").str.to_date(strict=False))
        if date_to is not None:
            games = games.filter(pl.col("game_date") <= date_to)
        t["team_gamelog"] = games
        return t

    def player_gamelogs(self, run_date: dt.date) -> pl.DataFrame:
        """Every player-game of the season (one call). Used to estimate shrinkage k."""
        kw = {"season": self.season.season, "season_type_all_star": self.season.season_type,
              "player_or_team_abbreviation": "P", "timeout": self.f.cfg.timeout_s}
        logs = self.f.cached("player_gamelog", {k: v for k, v in kw.items() if k != "timeout"}, run_date,
                             lambda: _pl(leaguegamelog.LeagueGameLog(**kw).get_data_frames()[0]))
        return logs.with_columns(pl.col("game_date").str.to_date(strict=False))

    def health(self) -> HealthResult:
        def probe():
            df = leaguedashteamstats.LeagueDashTeamStats(
                season=self.season.season, measure_type_detailed_defense="Advanced",
                timeout=20).get_data_frames()[0]
            return f"{len(df)} teams"
        return timed_health(self.name, probe)
