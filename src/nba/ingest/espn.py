"""ESPN public site API (site.api.espn.com): today's injury statuses and today's betting line. Cloud-safe.

Two requests a day, cached by the Fetcher. Used only by the Games page:
- injuries: team, player name, status (Out / Doubtful / Questionable / Day-To-Day), date of the update and
  ESPN's expected return date (details.returnDate, a structured field; used by the season sim).
  ESPN's news text (shortComment / longComment) is never stored or shown.
- scoreboard (?dates=YYYYMMDD): each game's home/away teams and the sportsbook line ESPN shows (spread, total,
  moneyline; provider name). Links in the payload are dropped. Past dates carry no odds, so lines are stored
  each day in the snapshot (games.parquet) and the model-vs-market record builds from the first stored day.
Not required: a failure leaves the Games page without injuries / market lines.
"""

from __future__ import annotations

import datetime as dt

import polars as pl

from nba.ingest.base import HealthResult, timed_health
from nba.ingest.http import Fetcher

INJURIES_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"
SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
# ESPN abbreviations that differ from NBA tricodes
TEAM_MAP = {"GS": "GSW", "NY": "NYK", "SA": "SAS", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS", "PHO": "PHX",
            "BRK": "BKN", "CHO": "CHA", "NOR": "NOP"}

INJ_SCHEMA = {"team": pl.Utf8, "name": pl.Utf8, "status": pl.Utf8, "updated": pl.Utf8, "return_date": pl.Date}
LINE_SCHEMA = {"home": pl.Utf8, "away": pl.Utf8, "start": pl.Utf8, "provider": pl.Utf8,
               "mkt_spread": pl.Float64, "mkt_total": pl.Float64, "ml_home": pl.Int64, "ml_away": pl.Int64}


def nba_code(abbr: str | None) -> str | None:
    return TEAM_MAP.get(abbr, abbr) if abbr else None


def parse_injuries(payload: dict) -> pl.DataFrame:
    rows = []
    for team in payload.get("injuries", []):
        for i in team.get("injuries", []):
            a = i.get("athlete") or {}
            tm = nba_code((a.get("team") or {}).get("abbreviation"))
            if not tm or not a.get("displayName"):
                continue
            rows.append({"team": tm, "name": a["displayName"], "status": i.get("status"), "updated": i.get("date"),
                         "return_date": _date((i.get("details") or {}).get("returnDate"))})
    return pl.DataFrame(rows, schema=INJ_SCHEMA)


def _date(v: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat(v[:10]) if v else None
    except (TypeError, ValueError):
        return None


def _ml(v) -> int | None:
    try:
        s = str(v).replace("+", "").strip()
        return None if s in ("", "EVEN", "OFF") else int(s)
    except ValueError:
        return 100 if str(v).upper() == "EVEN" else None


def parse_scoreboard(payload: dict) -> pl.DataFrame:
    """One row per game; mkt_spread is the HOME line (negative = home favoured), like a home spread."""
    rows = []
    for ev in payload.get("events", []):
        comp = (ev.get("competitions") or [{}])[0]
        side = {c.get("homeAway"): nba_code((c.get("team") or {}).get("abbreviation"))
                for c in comp.get("competitors", [])}
        if not side.get("home") or not side.get("away"):
            continue
        row = {"home": side["home"], "away": side["away"], "start": ev.get("date"), "provider": None,
               "mkt_spread": None, "mkt_total": None, "ml_home": None, "ml_away": None}
        odds = (comp.get("odds") or [None])[0]
        if odds:
            row["provider"] = (odds.get("provider") or {}).get("name")
            ou = odds.get("overUnder")
            row["mkt_total"] = float(ou) if ou is not None else None
            sp = odds.get("spread")
            if sp is not None:
                fav_home = bool((odds.get("homeTeamOdds") or {}).get("favorite"))
                fav_away = bool((odds.get("awayTeamOdds") or {}).get("favorite"))
                mag = abs(float(sp))
                row["mkt_spread"] = -mag if fav_home else (mag if fav_away else float(sp))
            ml = odds.get("moneyline") or {}
            row["ml_home"] = _ml(((ml.get("home") or {}).get("close") or {}).get("odds"))
            row["ml_away"] = _ml(((ml.get("away") or {}).get("close") or {}).get("odds"))
        rows.append(row)
    return pl.DataFrame(rows, schema=LINE_SCHEMA)


def implied_home(ml_home: int | None, ml_away: int | None) -> float | None:
    """De-vigged home win probability from American moneylines."""
    def p(ml):
        return 100 / (ml + 100) if ml > 0 else -ml / (-ml + 100)
    if ml_home is None or ml_away is None:
        return None
    ph, pa = p(ml_home), p(ml_away)
    return ph / (ph + pa)


class EspnSource:
    name = "espn"
    cloud_safe = True

    def __init__(self, f: Fetcher | None = None) -> None:
        self.f = f or Fetcher(self.name)

    def fetch(self, run_date: dt.date, date_to: dt.date | None = None) -> dict[str, pl.DataFrame]:
        if date_to is not None:       # backfill: injuries and lines are only known on the day
            return {}
        inj = self.f.cached("injuries", {"url": INJURIES_URL}, run_date,
                            lambda: self.f.get(INJURIES_URL).json(), kind="json")
        day = run_date.strftime("%Y%m%d")
        sb = self.f.cached("scoreboard", {"url": SCOREBOARD_URL, "dates": day}, run_date,
                           lambda: self.f.get(SCOREBOARD_URL, params={"dates": day}).json(), kind="json")
        return {"espn_injuries": parse_injuries(inj), "espn_lines": parse_scoreboard(sb)}

    def health(self) -> HealthResult:
        def probe():
            j = self.f.get(INJURIES_URL).json()
            return f"injuries for {len(j.get('injuries', []))} teams"
        return timed_health(self.name, probe)


def cached_injuries(d: dt.date) -> pl.DataFrame | None:
    """ESPN's injury report as fetched on the morning of d, from the local raw cache (data/raw/espn/<d>/), or None.
    No network: used to replay a past morning (sim backtest, rescoring a day whose stored report predates
    return_date)."""
    import glob
    import json

    from nba import paths
    files = sorted(glob.glob(str(paths.data_dir() / "raw" / "espn" / d.isoformat() / "injuries__*.json")))
    if not files:
        return None
    with open(files[-1], encoding="utf-8") as fh:
        return parse_injuries(json.load(fh))
