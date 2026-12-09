"""cdn.nba.com static/live feeds. Cloud-safe (not IP-blocked).

Provides the full league schedule with final scores, which is enough for
W-L, MOV, last-10 form, our own SRS/SOS, the freshness check and (later) the
remaining-schedule simulation.
"""

from __future__ import annotations

import datetime as dt

import polars as pl

from nba.ingest.base import HealthResult, timed_health
from nba.ingest.http import Fetcher

SCHEDULE_URL = "https://cdn.nba.com/static/json/staticData/scheduleLeagueV2.json"
SCOREBOARD_URL = "https://cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json"
HEADERS = {"Accept": "application/json", "Referer": "https://www.nba.com/", "Origin": "https://www.nba.com"}


def parse_schedule(payload: dict) -> pl.DataFrame:
    rows = []
    for day in payload["leagueSchedule"]["gameDates"]:
        for g in day["games"]:
            gid = g["gameId"]
            if not gid.startswith("002"):  # regular season only (001 preseason, 004 playoffs, 006 cup final)
                continue
            h, a = g["homeTeam"], g["awayTeam"]
            rows.append({
                "game_id": gid,
                "game_date": dt.datetime.fromisoformat(g["gameDateEst"].replace("Z", "")).date(),
                "status": int(g["gameStatus"]),  # 1 scheduled, 2 live, 3 final
                "home": h["teamTricode"], "away": a["teamTricode"],
                "home_id": int(h["teamId"]), "away_id": int(a["teamId"]),
                "home_pts": int(h["score"] or 0), "away_pts": int(a["score"] or 0),
            })
    return pl.DataFrame(rows).sort(["game_date", "game_id"])


class NbaLiveSource:
    name = "nba_live"
    cloud_safe = True

    def __init__(self, fetcher: Fetcher | None = None) -> None:
        self.f = fetcher or Fetcher(self.name)

    def fetch(self, run_date: dt.date, date_to: dt.date | None = None) -> dict[str, pl.DataFrame]:
        cache_day = dt.date.today() if date_to is not None else run_date
        payload = self.f.cached("schedule", {"url": SCHEDULE_URL}, cache_day,
                                lambda: self.f.get(SCHEDULE_URL, headers=HEADERS).json(), kind="json")
        games = parse_schedule(payload)
        if date_to is not None:
            # Rewind: games after date_to are "not yet played" as of that snapshot.
            later = pl.col("game_date") > date_to
            games = games.with_columns(
                pl.when(later).then(1).otherwise(pl.col("status")).alias("status"),
                pl.when(later).then(0).otherwise(pl.col("home_pts")).alias("home_pts"),
                pl.when(later).then(0).otherwise(pl.col("away_pts")).alias("away_pts"),
            )
        return {"schedule": games}

    def health(self) -> HealthResult:
        def probe():
            j = self.f.get(SCOREBOARD_URL, headers=HEADERS).json()
            return f"scoreboard {j['scoreboard']['gameDate']}: {len(j['scoreboard']['games'])} games"
        return timed_health(self.name, probe)
