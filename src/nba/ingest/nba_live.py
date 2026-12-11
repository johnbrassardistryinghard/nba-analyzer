"""League schedule with final scores: cdn.nba.com, with an ESPN fallback for cloud runs.

Provides the full league schedule with final scores, which is enough for
W-L, MOV, last-10 form, our own SRS/SOS, the freshness check and the
remaining-schedule simulation.

cdn.nba.com returns 403 to cloud IPs (GitHub Actions, Codespaces) since 2026-12-11. When it fails,
the schedule is rebuilt from ESPN's per-team schedules (30 cached requests, regular season only, NBA Cup
final excluded like the CDN's 006 ids). ESPN has no NBA game ids, so every successful CDN fetch (the
local daily run) writes data/ref/schedule_ids.parquet (committed) and ESPN games are mapped onto it;
games it cannot place get `espn:<event id>`.
"""

from __future__ import annotations

import datetime as dt
import logging
from zoneinfo import ZoneInfo

import polars as pl

from nba import paths
from nba.ingest.base import HealthResult, timed_health
from nba.ingest.espn import nba_code
from nba.ingest.http import Fetcher

log = logging.getLogger(__name__)

SCHEDULE_URL = "https://cdn.nba.com/static/json/staticData/scheduleLeagueV2.json"
SCOREBOARD_URL = "https://cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json"
HEADERS = {"Accept": "application/json", "Referer": "https://www.nba.com/", "Origin": "https://www.nba.com"}
ESPN_TEAM_SCHEDULE_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams/{tid}/schedule"
ESPN_TEAM_IDS = range(1, 31)   # ESPN NBA team ids are 1..30
ET = ZoneInfo("America/New_York")
SCHEDULE_SCHEMA = {"game_id": pl.Utf8, "game_date": pl.Date, "status": pl.Int64, "home": pl.Utf8, "away": pl.Utf8,
                   "home_id": pl.Int64, "away_id": pl.Int64, "home_pts": pl.Int64, "away_pts": pl.Int64}
REF_COLS = ["game_id", "game_date", "home", "away"]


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


def _score(v) -> int:
    if isinstance(v, dict):
        v = v.get("value", v.get("displayValue"))
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def parse_espn_schedule(payloads: list[dict]) -> pl.DataFrame:
    """ESPN team-schedule payloads -> the parse_schedule schema (game_id = `espn:<event id>`, deduplicated)."""
    from nba.site.brand import TEAM_ID
    seen: dict[str, dict] = {}
    for payload in payloads:
        for ev in payload.get("events", []):
            comp = (ev.get("competitions") or [{}])[0]
            if ((ev.get("seasonType") or {}).get("type", 2) != 2
                    or (comp.get("type") or {}).get("abbreviation", "STD") != "STD"):   # CC = NBA Cup final
                continue
            side = {c.get("homeAway"): c for c in comp.get("competitors", [])}
            h, a = side.get("home"), side.get("away")
            if not h or not a:
                continue
            home = nba_code((h.get("team") or {}).get("abbreviation"))
            away = nba_code((a.get("team") or {}).get("abbreviation"))
            if home not in TEAM_ID or away not in TEAM_ID:
                continue
            st = (comp.get("status") or {}).get("type") or {}
            status = 3 if st.get("completed") else (2 if st.get("state") == "in" else 1)
            start = dt.datetime.fromisoformat(ev["date"].replace("Z", "+00:00"))
            seen[str(ev["id"])] = {
                "game_id": f"espn:{ev['id']}", "game_date": start.astimezone(ET).date(), "status": status,
                "home": home, "away": away, "home_id": TEAM_ID[home], "away_id": TEAM_ID[away],
                "home_pts": _score(h.get("score")) if status > 1 else 0,
                "away_pts": _score(a.get("score")) if status > 1 else 0,
            }
    return pl.DataFrame(list(seen.values()), schema=SCHEDULE_SCHEMA).sort(["game_date", "game_id"])


def map_game_ids(espn: pl.DataFrame, ref: pl.DataFrame | None) -> pl.DataFrame:
    """Give ESPN games their NBA game_id from the committed ref map.

    1. same (date, home, away); 2. same date, home/away swapped (neutral-site games: NBA's orientation
    wins, scores swapped); 3. same (home, away), nearest unused ref date (rescheduled games).
    Anything left keeps its `espn:` id.
    """
    if ref is None or ref.height == 0 or espn.height == 0:
        return espn
    used: set[str] = set()
    by_key = {(r["game_date"], r["home"], r["away"]): r["game_id"] for r in ref.iter_rows(named=True)}
    rows, left = [], []
    for g in espn.iter_rows(named=True):
        gid = by_key.get((g["game_date"], g["home"], g["away"]))
        if gid is not None and gid not in used:
            used.add(gid)
            rows.append({**g, "game_id": gid})
            continue
        gid = by_key.get((g["game_date"], g["away"], g["home"]))
        if gid is not None and gid not in used:
            used.add(gid)
            rows.append({**g, "game_id": gid, "home": g["away"], "away": g["home"], "home_id": g["away_id"],
                         "away_id": g["home_id"], "home_pts": g["away_pts"], "away_pts": g["home_pts"]})
            continue
        left.append(g)
    for g in left:
        cands = [r for r in ref.iter_rows(named=True)
                 if r["home"] == g["home"] and r["away"] == g["away"] and r["game_id"] not in used]
        if cands:
            best = min(cands, key=lambda r: abs((r["game_date"] - g["game_date"]).days))
            used.add(best["game_id"])
            g = {**g, "game_id": best["game_id"]}
        rows.append(g)
    return pl.DataFrame(rows, schema=SCHEDULE_SCHEMA).sort(["game_date", "game_id"])


def ref_path():
    return paths.ref_dir() / "schedule_ids.parquet"


def load_ref() -> pl.DataFrame | None:
    p = ref_path()
    return pl.read_parquet(p) if p.exists() else None


def save_ref(games: pl.DataFrame) -> bool:
    """Write the game-id map when it changed (returns True if written). Keeps the committed file stable."""
    new = games.select(REF_COLS).sort("game_id")
    old = load_ref()
    if old is not None and old.select(REF_COLS).sort("game_id").equals(new):
        return False
    p = ref_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    new.write_parquet(p)
    return True


class NbaLiveSource:
    name = "nba_live"
    cloud_safe = True

    def __init__(self, fetcher: Fetcher | None = None, espn_fetcher: Fetcher | None = None) -> None:
        self.f = fetcher or Fetcher(self.name)
        self._espn = espn_fetcher
        self.schedule_source = ""

    @property
    def espn(self) -> Fetcher:
        if self._espn is None:
            self._espn = Fetcher("espn_schedule", offline=self.f.offline)
        return self._espn

    def _espn_schedule(self, cache_day: dt.date) -> pl.DataFrame:
        payloads = []
        for tid in ESPN_TEAM_IDS:
            url = ESPN_TEAM_SCHEDULE_URL.format(tid=tid)
            payloads.append(self.espn.cached("team_schedule", {"url": url, "seasontype": 2}, cache_day,
                                             lambda url=url: self.espn.get(url, params={"seasontype": 2}).json(),
                                             kind="json"))
        return map_game_ids(parse_espn_schedule(payloads), load_ref())

    def fetch(self, run_date: dt.date, date_to: dt.date | None = None) -> dict[str, pl.DataFrame]:
        cache_day = dt.date.today() if date_to is not None else run_date
        try:
            payload = self.f.cached("schedule", {"url": SCHEDULE_URL}, cache_day,
                                    lambda: self.f.get(SCHEDULE_URL, headers=HEADERS).json(), kind="json")
            games = parse_schedule(payload)
            self.schedule_source = "cdn"
            try:
                if save_ref(games):
                    log.info("schedule id map updated: %s", ref_path())
            except OSError as exc:   # never fail a run over the map
                log.warning("could not write %s: %s", ref_path(), exc)
        except Exception as exc:
            log.warning("cdn.nba.com schedule failed (%s); using ESPN team schedules", exc)
            games = self._espn_schedule(cache_day)
            self.schedule_source = "espn"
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
