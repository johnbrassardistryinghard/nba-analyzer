"""pbpstats API: possession-based totals. Used for on/off net rating (and later
shot-zone profiles for role clustering). Cloud-safe; cache aggressively."""

from __future__ import annotations

import datetime as dt

import polars as pl

from nba.config import Season, load_season
from nba.ingest.base import HealthResult, timed_health
from nba.ingest.http import Fetcher

URL = "https://api.pbpstats.com/get-totals/nba"
KEEP_PLAYER = ["EntityId", "Name", "TeamAbbreviation", "TeamId", "Minutes", "GamesPlayed", "OffPoss", "DefPoss",
               "OnOffRtg", "OnDefRtg", "PlusMinus", "AtRimFrequency", "ShortMidRangeFrequency",
               "LongMidRangeFrequency", "Corner3Frequency", "Arc3Frequency", "AtRimAccuracy"]
KEEP_TEAM = ["EntityId", "Name", "TeamAbbreviation", "OffPoss", "DefPoss", "Points", "OpponentPoints",
             "EfgPct", "Pace"]


def _rows(payload: dict, keep: list[str]) -> pl.DataFrame:
    rows = [{k: r.get(k) for k in keep} for r in payload["multi_row_table_data"]]
    df = pl.DataFrame(rows, infer_schema_length=None)
    return df.rename({c: c.lower() for c in df.columns})


def _off_court(team_pts: str, on_rtg: str, team_poss: str, on_poss: str) -> pl.Expr:
    """Team rating (per 100) for the possessions the player sat."""
    on_pts = pl.col(on_rtg) * pl.col(on_poss) / 100
    return (pl.col(team_pts) - on_pts) / (pl.col(team_poss) - pl.col(on_poss)) * 100


def on_off(players: pl.DataFrame, teams: pl.DataFrame) -> pl.DataFrame:
    """on_off = on-court net rating minus the team's net rating while the player sits."""
    t = teams.select(pl.col("teamabbreviation").alias("team"), pl.col("offposs").alias("t_off"),
                     pl.col("defposs").alias("t_def"), pl.col("points").alias("t_pts"),
                     pl.col("opponentpoints").alias("t_opp"))
    p = players.join(t, left_on="teamabbreviation", right_on="team", how="left")
    return p.with_columns(
        (pl.col("onoffrtg") - pl.col("ondefrtg")).alias("on_net"),
        (_off_court("t_pts", "onoffrtg", "t_off", "offposs")
         - _off_court("t_opp", "ondefrtg", "t_def", "defposs")).alias("off_net"),
    ).with_columns((pl.col("on_net") - pl.col("off_net")).alias("on_off")).select(
        pl.col("entityid").cast(pl.Int64).alias("player_id"), "on_net", "off_net", "on_off",
        "atrimfrequency", "shortmidrangefrequency", "longmidrangefrequency", "corner3frequency",
        "arc3frequency", "atrimaccuracy")


class PbpStatsSource:
    name = "pbpstats"
    cloud_safe = True

    def __init__(self, fetcher: Fetcher | None = None, season: Season | None = None,
                 immutable_day: dt.date | None = None) -> None:
        self.f = fetcher or Fetcher(self.name)
        self.season = season or load_season()
        self.immutable_day = immutable_day

    def _get(self, typ: str, run_date: dt.date) -> dict:
        params = {"Season": self.season.season, "SeasonType": self.season.season_type, "Type": typ}
        return self.f.cached(f"totals_{typ.lower()}", params, self.immutable_day or run_date,
                             lambda: self.f.get(URL, params=params).json(), kind="json",
                             immutable=self.immutable_day is not None)

    def fetch(self, run_date: dt.date, date_to: dt.date | None = None) -> dict[str, pl.DataFrame]:
        if date_to is not None:
            return {}  # season-to-date only
        players = _rows(self._get("Player", run_date), KEEP_PLAYER)
        teams = _rows(self._get("Team", run_date), KEEP_TEAM)
        team_rt = teams.select(
            pl.col("teamabbreviation").alias("team"),
            (pl.col("points") / pl.col("offposs") * 100).alias("pbp_ortg"),
            (pl.col("opponentpoints") / pl.col("defposs") * 100).alias("pbp_drtg"),
            pl.col("efgpct").alias("pbp_efg_pct"), pl.col("pace").alias("pbp_pace"))
        return {"pbp_onoff": on_off(players, teams), "pbp_team": team_rt}

    def health(self) -> HealthResult:
        def probe():
            r = self.f.get(URL, params={"Season": self.season.season, "SeasonType": self.season.season_type,
                                        "Type": "Team"})
            return f"{len(r.json()['multi_row_table_data'])} teams"
        return timed_health(self.name, probe)
