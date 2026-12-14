"""Stints from ESPN play-by-play (site.api.espn.com game summary). Cloud-safe stand-in for stats.nba.com
GameRotation + PlayByPlayV3, so GitHub Actions runs can refit RAPM (and build lineups) every day.

Per final game: the scoreboard for its date gives the ESPN event id (matched on home/away teams), the summary
gives the box score (starters, names, team totals) and every play in order (substitutions "X enters the game
for Y" with [in, out] athlete ids, shots, free throws, rebounds, turnovers, running score).

Output has the same columns as `stints.build_stints` (+ source="espn"):
- period 1 starters from the box score; later periods: a player who is subbed out, or appears in a play, before
  being subbed in started the period; gaps are filled from the previous period's closing five;
- a new stint starts at the first non-substitution play after the lineup changed (play order, not clock);
- points = changes in the running score; possessions per side = FGA - OREB + TOV + 0.44*FTA, OREB only a player
  rebound after a live miss (team rebounds excluded, as in the box score and the stats.nba.com builder).
Players map to NBA ids by name (+ team) through clean/ids.py::crosswalk (source "espn", id_overrides.csv);
an unmatched player keeps -espn_id so the fit stays right (he just never joins the players table).
A game whose stints don't add up to the final score is skipped (retried next run), never half-written.
Only the plays, box-score players (with stat lines)/teams and header teams (with line scores) are cached: ESPN news
text is never stored. The same summary feeds the box-score store (ingest/boxscores.py).
"""

from __future__ import annotations

import datetime as dt
import logging
import re

import numpy as np
import polars as pl

from nba.clean.ids import crosswalk
from nba.ingest.base import HealthResult, timed_health
from nba.ingest.espn import SCOREBOARD_URL, nba_code
from nba.ingest.http import Fetcher
from nba.ingest.stints import IMMUTABLE_DAY, add_to_store, store_games

log = logging.getLogger(__name__)
SUMMARY_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary"
_FT = re.compile(r"(\d) of (\d)")
_SKIP_FOR_STARTERS = ("technical", "ejection", "delay of game", "timeout", "end period", "end game")


def clock_tenths(period: int, clock: str) -> int:
    """ESPN clock ('11:37', '45.3', '0.0') -> tenths of a second from tip-off (OT periods are 5 minutes)."""
    s = (clock or "0").strip()
    if ":" in s:
        m, sec = s.split(":", 1)
        remaining = int(m) * 60 + float(sec)
    else:
        remaining = float(s or 0)
    length = 7200 if period <= 4 else 3000
    start = (period - 1) * 7200 if period <= 4 else 28800 + (period - 5) * 3000
    return round(start + length - remaining * 10)


def period_start(period: int) -> int:
    return (period - 1) * 7200 if period <= 4 else 28800 + (period - 5) * 3000


def period_end(period: int) -> int:
    return period_start(period) + (7200 if period <= 4 else 3000)


def trim_summary(payload: dict) -> dict:
    """Keep only what stints and box scores need (no news, articles, videos, odds)."""
    comp = payload["header"]["competitions"][0]
    return {
        "competitors": [{"id": c["id"], "homeAway": c["homeAway"], "abbr": c["team"]["abbreviation"],
                         "score": c.get("score"), "q": [q.get("displayValue") for q in c.get("linescores") or []]}
                        for c in comp["competitors"]],
        "completed": bool(comp.get("status", {}).get("type", {}).get("completed")),
        "players": [{"team_id": t["team"]["id"], "abbr": t["team"]["abbreviation"],
                     "keys": t["statistics"][0].get("keys", []) if t.get("statistics") else [],
                     "athletes": [{"id": a["athlete"]["id"], "name": a["athlete"]["displayName"],
                                   "starter": bool(a.get("starter")), "dnp": bool(a.get("didNotPlay")),
                                   "reason": a.get("reason") if a.get("didNotPlay") else None,
                                   "stats": a.get("stats") or []}
                                  for a in (t["statistics"][0]["athletes"] if t.get("statistics") else [])]}
                    for t in payload["boxscore"].get("players", [])],
        "teams": [{"team_id": t["team"]["id"],
                   **{s["name"]: s.get("displayValue") for s in t.get("statistics", [])
                      if s["name"] in ("fieldGoalsMade-fieldGoalsAttempted", "freeThrowsMade-freeThrowsAttempted",
                                       "totalTurnovers", "offensiveRebounds")}}
                  for t in payload["boxscore"].get("teams", [])],
        "plays": [{"type": p.get("type", {}).get("text") or "", "text": p.get("text") or "",
                   "period": p.get("period", {}).get("number"), "clock": p.get("clock", {}).get("displayValue"),
                   "team": (p.get("team") or {}).get("id"), "home": p.get("homeScore"), "away": p.get("awayScore"),
                   "shooting": bool(p.get("shootingPlay")), "scoring": bool(p.get("scoringPlay")),
                   "ids": [a["athlete"]["id"] for a in p.get("participants", []) if a.get("athlete")],
                   **_shot_fields(p)}
                  for p in payload.get("plays", [])],
    }


def _shot_fields(p: dict) -> dict:
    """Shot location on shooting plays: x 0-50 ft across the court (hoop at 25), y ft from the hoop toward half
    court, pa = points attempted (2 or 3; 1 = free throw). ESPN sends a huge negative x when it has no spot."""
    if not p.get("shootingPlay"):
        return {}
    c = p.get("coordinate") or {}
    x, y = c.get("x"), c.get("y")
    ok = isinstance(x, (int, float)) and isinstance(y, (int, float)) and 0 <= x <= 50 and -10 <= y <= 94
    return {"x": x if ok else None, "y": y if ok else None, "pa": p.get("pointsAttempted")}


def athletes(summary: dict) -> pl.DataFrame:
    """espn_id, name, team (NBA code), side ('h'/'a'), starter."""
    side = {c["id"]: ("h" if c["homeAway"] == "home" else "a") for c in summary["competitors"]}
    rows = [{"espn_id": a["id"], "name": a["name"], "team": nba_code(t["abbr"]), "side": side.get(t["team_id"]),
             "starter": a["starter"]} for t in summary["players"] for a in t["athletes"]]
    return pl.DataFrame(rows, schema={"espn_id": pl.Utf8, "name": pl.Utf8, "team": pl.Utf8, "side": pl.Utf8,
                                      "starter": pl.Boolean})


def id_map(ath: pl.DataFrame, ref: pl.DataFrame, overrides: pl.DataFrame | None = None) -> dict[str, int]:
    """ESPN athlete id -> NBA player_id (or -espn_id when the name can't be matched)."""
    if ath.height == 0:
        return {}
    m, _ = crosswalk(ath, ref.select("player_id", "name", "team"), source="espn", overrides=overrides,
                     team_col="team")
    return {r["espn_id"]: (int(r["player_id"]) if r["player_id"] is not None else -int(r["espn_id"]))
            for r in m.iter_rows(named=True)}


def _is_turnover(p: dict) -> bool:
    return "turnover" in (p["type"] + " " + p["text"]).lower()


def _starters(plays: list[dict], side_of: dict[str, str], prev: dict[str, list[str]]) -> dict[str, list[str]]:
    """Who started a period (p >= 2), from the plays of that period."""
    started: dict[str, list[str]] = {"h": [], "a": []}
    came_in: set[str] = set()
    for p in plays:
        if p["type"] == "Substitution" and len(p["ids"]) >= 2:
            pin, pout = p["ids"][0], p["ids"][1]
            s = side_of.get(pout)
            if s and pout not in came_in and pout not in started[s]:
                started[s].append(pout)
            came_in.add(pin)
            continue
        if any(k in p["type"].lower() for k in _SKIP_FOR_STARTERS):
            continue
        for a in p["ids"]:
            s = side_of.get(a)
            if s and a not in came_in and a not in started[s]:
                started[s].append(a)
    for s in ("h", "a"):
        for a in prev.get(s, []):
            if len(started[s]) >= 5:
                break
            if a not in started[s] and a not in came_in:
                started[s].append(a)
    return started


def build_stints_espn(game_id: str, game_date: dt.date, summary: dict, ids: dict[str, int], *,
                      score_tol: float = 0.0, max_invalid: float = 0.1) -> pl.DataFrame:
    ath = athletes(summary)
    side_of = dict(zip(ath["espn_id"].to_list(), ath["side"].to_list(), strict=True))
    team_side = {c["id"]: ("h" if c["homeAway"] == "home" else "a") for c in summary["competitors"]}
    plays = [p for p in summary["plays"] if p.get("period")]
    if not plays:
        raise ValueError(f"{game_id}: no plays")
    by_period: dict[int, list[dict]] = {}
    for p in plays:
        by_period.setdefault(int(p["period"]), []).append(p)

    on = {"h": [a for a, s, st in ath.select("espn_id", "side", "starter").iter_rows() if s == "h" and st],
          "a": [a for a, s, st in ath.select("espn_id", "side", "starter").iter_rows() if s == "a" and st]}
    stints: list[dict] = []
    last_h = last_a = 0.0

    def open_stint(t: int) -> dict:
        return {"start": t, "h": list(on["h"]), "a": list(on["a"]), "hp": 0.0, "ap": 0.0,
                "fga": [0, 0], "fta": [0, 0], "tov": [0, 0], "oreb": [0, 0]}

    for per in sorted(by_period):
        pp = by_period[per]
        if per >= 2 or len(on["h"]) != 5 or len(on["a"]) != 5:   # box score lacks starter flags: infer
            on = _starters(pp, side_of, on if per >= 2 else {})
        cur = open_stint(period_start(per))
        pending: int | None = None
        last_miss_side: int | None = None
        last_miss_live = True
        for p in pp:
            t = clock_tenths(per, p["clock"])
            if p["type"] == "Substitution" and len(p["ids"]) >= 2:
                pin, pout = p["ids"][0], p["ids"][1]
                s = side_of.get(pin) or side_of.get(pout) or team_side.get(p["team"])
                if s:
                    if pout in on[s]:
                        on[s].remove(pout)
                    if pin not in on[s]:
                        on[s].append(pin)
                    pending = t
                continue
            if p["type"] in ("End Period", "End Game"):
                continue
            if pending is not None:
                if sorted(on["h"]) != sorted(cur["h"]) or sorted(on["a"]) != sorted(cur["a"]):
                    cur["end"] = pending
                    stints.append(cur)
                    cur = open_stint(pending)
                pending = None
            h, a = p.get("home"), p.get("away")
            if h is not None and a is not None:   # signed: a basket taken off after review comes back off
                cur["hp"] += float(h) - last_h
                cur["ap"] += float(a) - last_a
                last_h, last_a = float(h), float(a)
            s = team_side.get(p["team"])
            if s is None:
                continue
            k = 0 if s == "h" else 1
            typ = p["type"]
            if typ.startswith("Free Throw"):
                cur["fta"][k] += 1
                m = _FT.search(typ)
                last_miss_side = k if not p["scoring"] else None
                last_miss_live = bool(m and m.group(1) == m.group(2))
            elif p["shooting"] and "heave" in typ.lower():
                pass   # end-of-period heaves: not FGA in the box score or stats.nba.com
            elif p["shooting"]:
                cur["fga"][k] += 1
                if not p["scoring"]:
                    last_miss_side, last_miss_live = k, True
            elif _is_turnover(p):
                cur["tov"][k] += 1
            elif "Rebound" in typ and last_miss_side is not None:
                # player rebounds only: ESPN also logs team rebounds, which the box score doesn't count
                if k == last_miss_side and last_miss_live and typ.startswith("Offensive") and p["ids"]:
                    cur["oreb"][k] += 1
                last_miss_side = None
        cur["end"] = period_end(per)
        stints.append(cur)

    stints = [s for s in stints if s["end"] > s["start"] or s["hp"] or s["ap"]]
    n = len(stints)
    arr = {k: np.array([s[k] for s in stints], dtype=float) for k in ("fga", "fta", "tov", "oreb")}
    poss = arr["fga"] - arr["oreb"] + arr["tov"] + 0.44 * arr["fta"]
    out = pl.DataFrame({
        "game_id": [game_id] * n, "game_date": [game_date] * n,
        "start": [float(s["start"]) for s in stints], "end": [float(s["end"]) for s in stints],
        "seconds": [(s["end"] - s["start"]) / 10 for s in stints],
        "home_ids": [sorted(ids.get(x, -int(x)) for x in s["h"]) for s in stints],
        "away_ids": [sorted(ids.get(x, -int(x)) for x in s["a"]) for s in stints],
        "home_pts": [s["hp"] for s in stints], "away_pts": [s["ap"] for s in stints],
        "home_poss": poss[:, 0], "away_poss": poss[:, 1],
    }, schema_overrides={"home_ids": pl.List(pl.Int64), "away_ids": pl.List(pl.Int64)})
    out = out.with_columns(
        ((pl.col("home_poss") + pl.col("away_poss")) / 2).clip(lower_bound=0).alias("poss"),
        ((pl.col("home_ids").list.len() == 5) & (pl.col("away_ids").list.len() == 5)).alias("valid"),
        pl.lit("espn").alias("source"),
    )
    check_game(out, summary, game_id, score_tol, max_invalid)
    return out


def check_game(st: pl.DataFrame, summary: dict, game_id: str, score_tol: float = 0.0,
               max_invalid: float = 0.1) -> None:
    """Raise if the stints miss the final score by more than score_tol points (either team) or 5 v 5 is unknown
    for more than max_invalid of the game. A smaller miss (ESPN's running score off by a basket) is logged."""
    score = {c["homeAway"]: float(c["score"]) for c in summary["competitors"] if c.get("score") not in (None, "")}
    if score:
        hp, ap = float(st["home_pts"].sum()), float(st["away_pts"].sum())
        miss = max(abs(hp - score["home"]), abs(ap - score["away"]))
        if miss > 0.5:
            log.warning("%s: ESPN running score ends %.0f-%.0f, final %.0f-%.0f", game_id, hp, ap,
                        score["home"], score["away"])
        if miss > score_tol + 0.5:
            raise ValueError(f"{game_id}: stint points {hp:.0f}-{ap:.0f} != final "
                             f"{score['home']:.0f}-{score['away']:.0f}")
    if st.filter(~pl.col("valid"))["seconds"].sum() > max_invalid * max(1.0, float(st["seconds"].sum())):
        raise ValueError(f"{game_id}: more than {max_invalid:.0%} of the game without 5 v 5 on court")


class EspnStintSource:
    """Adds ESPN stints for final games missing from the committed store (data/stints/)."""

    def __init__(self, fetcher: Fetcher | None = None) -> None:
        from nba.config import load_rapm
        self.f = fetcher or Fetcher("espn_pbp")
        cfg = load_rapm()
        self.tol, self.max_invalid = cfg.espn_score_tolerance, cfg.espn_max_invalid_share

    def scoreboard(self, date: dt.date) -> dict:
        day = date.strftime("%Y%m%d")
        return self.f.cached("scoreboard", {"url": SCOREBOARD_URL, "dates": day}, IMMUTABLE_DAY,
                             lambda: self.f.get(SCOREBOARD_URL, params={"dates": day}).json(), kind="json",
                             immutable=True)

    def event_ids(self, date: dt.date) -> dict[tuple[str, str], str]:
        return parse_event_ids(self.scoreboard(date))

    def season_schedule(self, start: dt.date, end: dt.date) -> pl.DataFrame:
        """Completed regular-season games between two dates as a schedule frame (game_id = espn:<id>), for past
        seasons the CDN schedule no longer covers (multi-season RAPM prior)."""
        rows = []
        d = start
        while d <= end:
            try:
                rows += [{"game_id": f"espn:{eid}", "game_date": d, "home": h, "away": a, "status": 3}
                         for eid, h, a in regular_season_games(self.scoreboard(d))]
            except Exception as exc:
                log.warning("ESPN scoreboard %s failed: %s", d, exc)
            d += dt.timedelta(days=1)
        return pl.DataFrame(rows, schema={"game_id": pl.Utf8, "game_date": pl.Date, "home": pl.Utf8,
                                          "away": pl.Utf8, "status": pl.Int64})

    def summary(self, event_id: str) -> dict:
        # "summary_v2": box-score stat lines and line scores were added to the trimmed payload (2026-12-12)
        # "summary_v3": shot coordinates (x, y, points attempted) on shooting plays (2026-12-13)
        return self.f.cached("summary_v3", {"event": event_id}, IMMUTABLE_DAY,
                             lambda: trim_summary(self.f.get(SUMMARY_URL, params={"event": event_id}).json()),
                             kind="json", immutable=True)

    def game_stints(self, schedule: pl.DataFrame, ref: pl.DataFrame, overrides: pl.DataFrame | None = None,
                    games: list[str] | None = None) -> tuple[pl.DataFrame, list[str]]:
        """Stints for the given final games (all finals in `schedule` when games is None). Returns
        (stints, failed game ids)."""
        sched = schedule.filter(pl.col("status") == 3)
        if games is not None:
            sched = sched.filter(pl.col("game_id").is_in(games))
        new, failed = [], []
        for date, grp in sched.sort("game_date").group_by("game_date", maintain_order=True):
            date = date[0]
            try:
                ev = self.event_ids(date)
            except Exception as exc:
                log.warning("ESPN scoreboard %s failed: %s", date, exc)
                failed += grp["game_id"].to_list()
                continue
            for gid, home, away in grp.select("game_id", "home", "away").iter_rows():
                eid = ev.get((home, away))
                try:
                    if eid is None:
                        raise ValueError("no ESPN event for this game")
                    sm = self.summary(eid)
                    if not sm.get("completed", True):
                        raise ValueError("ESPN game not final yet")
                    new.append(build_stints_espn(gid, date, sm, id_map(athletes(sm), ref, overrides),
                                                 score_tol=self.tol, max_invalid=self.max_invalid))
                except Exception as exc:  # one bad game must not block the rest; retried next run
                    failed.append(gid)
                    log.warning("ESPN stints %s failed: %s", gid, exc)
        return (pl.concat(new, how="diagonal_relaxed") if new else pl.DataFrame()), failed

    def update(self, schedule: pl.DataFrame, through: dt.date, ref: pl.DataFrame,
               overrides: pl.DataFrame | None = None) -> tuple[int, int]:
        """Add stints for final games on/before `through` that the store lacks. Returns (added, failed)."""
        have = store_games(usable=True)
        todo = schedule.filter((pl.col("status") == 3) & (pl.col("game_date") <= through)
                               & ~pl.col("game_id").is_in(list(have)))
        if todo.height == 0:
            return 0, 0
        st, failed = self.game_stints(todo, ref, overrides)
        if st.height:
            add_to_store(st)
        added = 0 if st.height == 0 else st["game_id"].n_unique()
        log.info("ESPN stints: %d games added, %d failed", added, len(failed))
        return added, len(failed)

    def health(self) -> HealthResult:
        def probe():
            j = self.f.get(SCOREBOARD_URL).json()
            return f"scoreboard: {len(j.get('events', []))} games"
        return timed_health("espn_pbp", probe)


def regular_season_games(sb: dict) -> list[tuple[str, str, str]]:
    """(event id, home, away) for completed regular-season games (ESPN season type 2) on a scoreboard."""
    out = []
    for e in sb.get("events", []):
        if (e.get("season") or {}).get("type") != 2:
            continue
        comp = (e.get("competitions") or [{}])[0]
        if not ((comp.get("status") or e.get("status") or {}).get("type") or {}).get("completed"):
            continue
        teams = {c.get("homeAway"): nba_code((c.get("team") or {}).get("abbreviation"))
                 for c in comp.get("competitors", [])}
        if teams.get("home") and teams.get("away"):
            out.append((str(e["id"]), teams["home"], teams["away"]))
    return out


def parse_event_ids(sb: dict) -> dict[tuple[str, str], str]:
    out: dict[tuple[str, str], str] = {}
    for e in sb.get("events", []):
        comp = (e.get("competitions") or [{}])[0]
        teams = {c.get("homeAway"): nba_code((c.get("team") or {}).get("abbreviation"))
                 for c in comp.get("competitors", [])}
        if teams.get("home") and teams.get("away"):
            out[(teams["home"], teams["away"])] = str(e["id"])
    return out
