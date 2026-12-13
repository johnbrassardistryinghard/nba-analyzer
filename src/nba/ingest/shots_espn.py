"""Shot zones from ESPN play-by-play coordinates (cloud-safe stand-in for stats.nba.com shot locations).

Every ESPN shooting play has x (0-50 ft across the court, hoop at 25), y (ft from the hoop toward half court) and
points attempted. Classified into the five stats.nba.com zones (config season.yaml `shot_quality.espn`):
  back   y > backcourt_y                                    heave from the backcourt (dropped, as stats.nba.com does)
  c3     3PA with y <= corner_y_max and x <= corner_x_max or x >= 50 - corner_x_max
  atb3   any other 3PA
  ra     2PA within ra_radius of the hoop
  paint  2PA with |x - 25| <= lane_half_width and y <= lane_depth (outside the restricted area)
  mid    any other 2PA
Kept in a committed store like the box scores: data/shots/<game_date>.parquet, one row per player per game with
<zone>_fgm / <zone>_fga, back_fga and nozone_fga (shots ESPN gave no spot). Per player the zoned attempts should
match the ESPN box score: 0 <= box FGA - zoned FGA <= backcourt + unlocated attempts (ESPN logs some buzzer heaves
that the box score does not count). About 1 game in 6 is off by an attempt or two (a shot logged twice, missing,
or credited to a teammate); up to `max_box_diff_fga` attempts per game are accepted, a worse game is skipped and
retried next run.
"""

from __future__ import annotations

import datetime as dt
import logging
import math

import polars as pl

from nba import paths
from nba.model.shots import ZONES

log = logging.getLogger(__name__)

SHOT_SCHEMA = {
    "game_id": pl.Utf8, "game_date": pl.Date, "team": pl.Utf8, "opp": pl.Utf8,
    "player_id": pl.Int64, "espn_id": pl.Utf8, "name": pl.Utf8,
    **{f"{z}_{k}": pl.Int64 for z in ZONES for k in ("fgm", "fga")}, "back_fga": pl.Int64, "nozone_fga": pl.Int64,
}


def shot_zone(x: float | None, y: float | None, pa: int, geo) -> str | None:
    """Zone of one field-goal attempt (pa 2 or 3); None when ESPN has no spot for it."""
    if x is None or y is None:
        return None
    if y > geo.backcourt_y:
        return "back"
    if pa == 3:
        corner = y <= geo.corner_y_max and (x <= geo.corner_x_max or x >= 50 - geo.corner_x_max)
        return "c3" if corner else "atb3"
    if math.hypot(x - 25, y) <= geo.ra_radius:
        return "ra"
    if abs(x - 25) <= geo.lane_half_width and y <= geo.lane_depth:
        return "paint"
    return "mid"


def _is_fga(p: dict) -> bool:
    return bool(p.get("shooting")) and p.get("pa") in (2, 3) and "free throw" not in (p.get("type") or "").lower()


def parse_shots(summary: dict, game_id: str, game_date: dt.date, ids: dict[str, int], geo) -> pl.DataFrame:
    """Per-player zone counts for one final game from a trimmed ESPN summary (espn_pbp.trim_summary, v3).
    ids: ESPN athlete id -> NBA player_id (negative = unmatched -> null). Raises when the game fails its checks."""
    from nba.ingest.boxscores import stat_line
    from nba.ingest.espn import nba_code
    comp = {c["id"]: c for c in summary["competitors"]}
    if len(comp) != 2:
        raise ValueError(f"{game_id}: expected two teams")
    code = {tid: nba_code(c["abbr"]) for tid, c in comp.items()}
    other = dict(zip(code, reversed(list(code)), strict=True))
    name, team_of, box_fga = {}, {}, {}
    for t in summary["players"]:
        for a in t["athletes"]:
            name[a["id"]], team_of[a["id"]] = a["name"], t["team_id"]
            line = stat_line(t.get("keys") or [], a.get("stats") or []) if not a.get("dnp") else {}
            box_fga[a["id"]] = line.get("fga") or 0
    cnt: dict[str, dict[str, int]] = {}
    shots = unlocated = 0
    for p in summary["plays"]:
        if not _is_fga(p) or not p.get("ids"):
            continue
        if "x" not in p:
            raise ValueError(f"{game_id}: cached summary has no shot coordinates (pre-v3)")
        sid = p["ids"][0]
        team_of.setdefault(sid, p.get("team"))
        z = shot_zone(p.get("x"), p.get("y"), p["pa"], geo)
        c = cnt.setdefault(sid, {})
        shots += 1
        if z is None:
            unlocated += 1
            c["nozone_fga"] = c.get("nozone_fga", 0) + 1
        elif z == "back":
            c["back_fga"] = c.get("back_fga", 0) + 1
        else:
            c[f"{z}_fga"] = c.get(f"{z}_fga", 0) + 1
            c[f"{z}_fgm"] = c.get(f"{z}_fgm", 0) + bool(p.get("scoring"))
    if shots == 0:
        raise ValueError(f"{game_id}: no shots in the play-by-play")
    if unlocated / shots > geo.max_unlocated_share:
        raise ValueError(f"{game_id}: {unlocated} of {shots} shots have no location")
    bad, off = [], 0
    for aid in set(cnt) | {a for a, v in box_fga.items() if v}:
        c = cnt.get(aid, {})
        zoned = sum(c.get(f"{z}_fga", 0) for z in ZONES)
        diff = box_fga.get(aid, 0) - zoned          # >= 0 and <= heaves + unlocated when the two agree
        miss = -diff if diff < 0 else max(0, diff - c.get("back_fga", 0) - c.get("nozone_fga", 0))
        if miss:
            off += miss
            bad.append(f"{name.get(aid, aid)} box {box_fga.get(aid, 0)} vs zoned {zoned}")
    if off > geo.max_box_diff_fga:
        raise ValueError(f"{game_id}: shots do not match the box score by {off} attempts ({'; '.join(bad[:3])})")
    if off:
        log.info("%s: shots off the box score by %d attempt(s): %s", game_id, off, "; ".join(bad))
    rows = []
    for aid, c in cnt.items():
        tid = team_of.get(aid)
        if tid not in code:
            raise ValueError(f"{game_id}: shooter {aid} has no team")
        pid = ids.get(aid)
        rows.append({"game_id": game_id, "game_date": game_date, "team": code[tid], "opp": code[other[tid]],
                     "player_id": pid if pid is not None and pid > 0 else None, "espn_id": aid,
                     "name": name.get(aid), **{k: c.get(k, 0) for k in SHOT_SCHEMA if k.endswith("_fga")
                                                 or k.endswith("_fgm")}})
    return pl.DataFrame(rows, schema=SHOT_SCHEMA).sort(["team", "espn_id"])


# ---------------------------------------------------------------- committed store
def shots_dir():
    return paths.data_dir() / "shots"


def add_to_shot_store(new: pl.DataFrame) -> int:
    """Merge into the store, one file per game day; a newer version of a game replaces the old one."""
    if new.height == 0:
        return 0
    d = shots_dir()
    d.mkdir(parents=True, exist_ok=True)
    written = 0
    for (day,), grp in new.group_by("game_date"):
        f = d / f"{day.isoformat()}.parquet"
        if f.exists():
            old = pl.read_parquet(f)
            grp = pl.concat([old.filter(~pl.col("game_id").is_in(grp["game_id"].unique().to_list())), grp],
                            how="vertical_relaxed")
        grp.sort(["game_id", "team", "espn_id"]).write_parquet(f, compression="zstd", compression_level=19)
        written += 1
    return written


def load_shots(through: dt.date | None = None, since: dt.date | None = None) -> pl.DataFrame:
    """Every stored player-game row with game_date in [since, through]."""
    d = shots_dir()
    files = [f for f in sorted(d.glob("*.parquet"))
             if (through is None or f.stem <= through.isoformat()) and (since is None or f.stem >= since.isoformat())
             ] if d.exists() else []
    if not files:
        return pl.DataFrame(schema=SHOT_SCHEMA)
    return pl.concat([pl.read_parquet(f) for f in files], how="vertical_relaxed")


def shot_games() -> set[str]:
    s = load_shots()
    return set(s["game_id"].to_list()) if s.height else set()


class ShotSource:
    """Adds shot zones for final games missing from the committed store (ESPN summaries, cloud-safe)."""

    def __init__(self, espn=None, geo=None) -> None:
        from nba.config import load_season
        from nba.ingest.espn_pbp import EspnStintSource
        self.src = espn or EspnStintSource()
        if geo is None:
            sq = load_season().shot_quality
            if sq is None:
                raise ValueError("no shot_quality config")
            geo = sq.espn
        self.geo = geo

    def games(self, schedule: pl.DataFrame, ref: pl.DataFrame, overrides: pl.DataFrame | None = None
              ) -> tuple[pl.DataFrame, list[str]]:
        from nba.ingest.espn_pbp import athletes, id_map
        out, failed = [], []
        sched = schedule.filter(pl.col("status") == 3).sort("game_date")
        for (date,), grp in sched.group_by("game_date", maintain_order=True):
            try:
                ev = self.src.event_ids(date)
            except Exception as exc:
                log.warning("ESPN scoreboard %s failed: %s", date, exc)
                failed += grp["game_id"].to_list()
                continue
            for gid, home, away in grp.select("game_id", "home", "away").iter_rows():
                try:
                    eid = ev.get((home, away))
                    if eid is None:
                        raise ValueError("no ESPN event for this game")
                    sm = self.src.summary(eid)
                    if not sm.get("completed", True):
                        raise ValueError("ESPN game not final yet")
                    out.append(parse_shots(sm, gid, date, id_map(athletes(sm), ref, overrides), self.geo))
                except Exception as exc:  # one bad game must not block the rest; retried next run
                    failed.append(gid)
                    log.warning("shot zones %s failed: %s", gid, exc)
        return (pl.concat(out, how="vertical_relaxed") if out else pl.DataFrame(schema=SHOT_SCHEMA)), failed

    def update(self, schedule: pl.DataFrame, through: dt.date, ref: pl.DataFrame,
               overrides: pl.DataFrame | None = None) -> tuple[int, int]:
        """Add shot zones for final games on/before `through` that the store lacks. Returns (added, failed)."""
        have = shot_games()
        todo = schedule.filter((pl.col("status") == 3) & (pl.col("game_date") <= through)
                               & ~pl.col("game_id").is_in(list(have)))
        if todo.height == 0:
            return 0, 0
        s, failed = self.games(todo, ref, overrides)
        add_to_shot_store(s)
        return (s["game_id"].n_unique() if s.height else 0), len(failed)
