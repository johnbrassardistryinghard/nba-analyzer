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

Every located attempt is also kept one row per shot in data/shots_xy/<game_date>.parquet (period, clock, x, y, 2/3,
made) for the shot charts (model/shot_chart.py). That store keeps a game even when its zone counts are skipped: a shot
or two off the box score still draws fine.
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
XY_SCHEMA = {
    "game_id": pl.Utf8, "game_date": pl.Date, "team": pl.Utf8, "opp": pl.Utf8,
    "player_id": pl.Int64, "espn_id": pl.Utf8, "period": pl.Int8, "clock_s": pl.Int16,
    "x": pl.Int8, "y": pl.Int8, "pa": pl.Int8, "made": pl.Boolean,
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


def _clock_s(v: str | None) -> int | None:
    """ESPN game clock -> whole seconds left in the period ("11:32" -> 692, "45.3" -> 45)."""
    if not v:
        return None
    try:
        if ":" in v:
            m, sec = v.split(":", 1)
            return int(m) * 60 + int(float(sec))
        return int(float(v))
    except ValueError:
        return None


def _teams(summary: dict, game_id: str) -> tuple[dict[str, str], dict[str, str], dict[str, str], dict[str, str]]:
    """(ESPN team id -> NBA code, team id -> opponent's team id, athlete id -> name, athlete id -> team id)."""
    from nba.ingest.espn import nba_code
    comp = {c["id"]: c for c in summary["competitors"]}
    if len(comp) != 2:
        raise ValueError(f"{game_id}: expected two teams")
    code = {tid: nba_code(c["abbr"]) for tid, c in comp.items()}
    other = dict(zip(code, reversed(list(code)), strict=True))
    name, team_of = {}, {}
    for t in summary["players"]:
        for a in t["athletes"]:
            name[a["id"]], team_of[a["id"]] = a["name"], t["team_id"]
    return code, other, name, team_of


def parse_shot_xy(summary: dict, game_id: str, game_date: dt.date, ids: dict[str, int]) -> pl.DataFrame:
    """One row per located field-goal attempt of a final game (trimmed ESPN summary, v3): shooter, period, seconds
    left, x / y (ft; hoop at 25, 0), points attempted and made. ids: ESPN athlete id -> NBA player_id."""
    code, other, _, team_of = _teams(summary, game_id)
    rows, shots = [], 0
    for p in summary["plays"]:
        if not _is_fga(p) or not p.get("ids"):
            continue
        if "x" not in p:
            raise ValueError(f"{game_id}: cached summary has no shot coordinates (pre-v3)")
        shots += 1
        if p.get("x") is None or p.get("y") is None:
            continue
        sid = p["ids"][0]
        tid = team_of.get(sid) or p.get("team")
        if tid not in code:
            raise ValueError(f"{game_id}: shooter {sid} has no team")
        pid = ids.get(sid)
        rows.append({"game_id": game_id, "game_date": game_date, "team": code[tid], "opp": code[other[tid]],
                     "player_id": pid if pid is not None and pid > 0 else None, "espn_id": sid,
                     "period": p.get("period"), "clock_s": _clock_s(p.get("clock")), "x": round(p["x"]),
                     "y": round(p["y"]), "pa": p["pa"], "made": bool(p.get("scoring"))})
    if shots == 0:
        raise ValueError(f"{game_id}: no shots in the play-by-play")
    return pl.DataFrame(rows, schema=XY_SCHEMA)


def parse_shots(summary: dict, game_id: str, game_date: dt.date, ids: dict[str, int], geo) -> pl.DataFrame:
    """Per-player zone counts for one final game from a trimmed ESPN summary (espn_pbp.trim_summary, v3).
    ids: ESPN athlete id -> NBA player_id (negative = unmatched -> null). Raises when the game fails its checks."""
    from nba.ingest.boxscores import stat_line
    code, other, name, team_of = _teams(summary, game_id)
    box_fga = {}
    for t in summary["players"]:
        for a in t["athletes"]:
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


def shots_xy_dir():
    return paths.data_dir() / "shots_xy"


def _add_to_store(d, new: pl.DataFrame, sort: list[str]) -> int:
    """Merge into a store, one file per game day; a newer version of a game replaces the old one."""
    if new.height == 0:
        return 0
    d.mkdir(parents=True, exist_ok=True)
    written = 0
    for (day,), grp in new.group_by("game_date"):
        f = d / f"{day.isoformat()}.parquet"
        if f.exists():
            old = pl.read_parquet(f)
            grp = pl.concat([old.filter(~pl.col("game_id").is_in(grp["game_id"].unique().to_list())), grp],
                            how="vertical_relaxed")
        grp.sort(sort).write_parquet(f, compression="zstd", compression_level=19)
        written += 1
    return written


def _load_store(d, schema: dict, through: dt.date | None, since: dt.date | None) -> pl.DataFrame:
    files = [f for f in sorted(d.glob("*.parquet"))
             if (through is None or f.stem <= through.isoformat()) and (since is None or f.stem >= since.isoformat())
             ] if d.exists() else []
    if not files:
        return pl.DataFrame(schema=schema)
    return pl.concat([pl.read_parquet(f) for f in files], how="vertical_relaxed")


def add_to_shot_store(new: pl.DataFrame) -> int:
    """Zone counts (data/shots/)."""
    return _add_to_store(shots_dir(), new, ["game_id", "team", "espn_id"])


def add_to_xy_store(new: pl.DataFrame) -> int:
    """Per-shot rows (data/shots_xy/), in game order."""
    return _add_to_store(shots_xy_dir(), new, ["game_id", "period", "clock_s", "team", "espn_id"])


def load_shots(through: dt.date | None = None, since: dt.date | None = None) -> pl.DataFrame:
    """Every stored player-game zone row with game_date in [since, through]."""
    return _load_store(shots_dir(), SHOT_SCHEMA, through, since)


def load_shots_xy(through: dt.date | None = None, since: dt.date | None = None) -> pl.DataFrame:
    """Every stored shot with game_date in [since, through]."""
    return _load_store(shots_xy_dir(), XY_SCHEMA, through, since)


def shot_games() -> set[str]:
    s = load_shots()
    return set(s["game_id"].to_list()) if s.height else set()


def xy_games() -> set[str]:
    s = load_shots_xy()
    return set(s["game_id"].to_list()) if s.height else set()


def xy_zone_counts(xy: pl.DataFrame, geo) -> pl.DataFrame:
    """game_id, espn_id, <zone>_fga / <zone>_fgm rebuilt from per-shot rows (the consistency check with data/shots)."""
    z = xy.with_columns(pl.struct("x", "y", "pa").map_elements(
        lambda r: shot_zone(r["x"], r["y"], r["pa"], geo), return_dtype=pl.Utf8).alias("zone"))
    z = z.filter(pl.col("zone").is_in(list(ZONES)))
    return z.group_by("game_id", "espn_id").agg(
        *[(pl.col("zone") == zn).sum().cast(pl.Int64).alias(f"{zn}_fga") for zn in ZONES],
        *[((pl.col("zone") == zn) & pl.col("made")).sum().cast(pl.Int64).alias(f"{zn}_fgm") for zn in ZONES])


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

    def games(self, schedule: pl.DataFrame, ref: pl.DataFrame, overrides: pl.DataFrame | None = None,
              *, zones: bool = True) -> tuple[pl.DataFrame, pl.DataFrame, list[str]]:
        """(zone rows, per-shot rows, game ids whose zones failed). zones=False: per-shot rows only."""
        from nba.ingest.espn_pbp import athletes, id_map
        out, xy, failed = [], [], []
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
                    ids = id_map(athletes(sm), ref, overrides)
                    xy.append(parse_shot_xy(sm, gid, date, ids))
                    if zones:
                        out.append(parse_shots(sm, gid, date, ids, self.geo))
                except Exception as exc:  # one bad game must not block the rest; retried next run
                    failed.append(gid)
                    log.warning("shot zones %s failed: %s", gid, exc)
        return (pl.concat(out, how="vertical_relaxed") if out else pl.DataFrame(schema=SHOT_SCHEMA),
                pl.concat(xy, how="vertical_relaxed") if xy else pl.DataFrame(schema=XY_SCHEMA), failed)

    def update(self, schedule: pl.DataFrame, through: dt.date, ref: pl.DataFrame,
               overrides: pl.DataFrame | None = None) -> tuple[int, int]:
        """Add shot zones and per-shot rows for final games on/before `through` that either store lacks.
        Returns (zone games added, zone games failed)."""
        have, have_xy = shot_games(), xy_games()
        todo = schedule.filter((pl.col("status") == 3) & (pl.col("game_date") <= through)
                               & ~(pl.col("game_id").is_in(list(have)) & pl.col("game_id").is_in(list(have_xy))))
        if todo.height == 0:
            return 0, 0
        s, xy, failed = self.games(todo, ref, overrides)
        s = s.filter(~pl.col("game_id").is_in(list(have)))
        xy = xy.filter(~pl.col("game_id").is_in(list(have_xy)))
        add_to_shot_store(s)
        add_to_xy_store(xy)
        if xy.height:
            log.info("shot charts: +%d games", xy["game_id"].n_unique())
        return (s["game_id"].n_unique() if s.height else 0), len([g for g in failed if g not in have])


def backfill_xy(through: dt.date, ref: pl.DataFrame, overrides: pl.DataFrame | None = None,
                since: dt.date | None = None, *, offline: bool = False) -> tuple[int, list[str]]:
    """Per-shot rows for every final game in the box store missing from data/shots_xy/ (ESPN summaries: cached ones
    are read from the local cache; offline=True never touches the network). Returns (games added, game ids missing)."""
    from nba.ingest.boxscores import load_box
    from nba.ingest.espn_pbp import EspnStintSource
    from nba.ingest.http import Fetcher
    _, t = load_box(through)
    sched = t.filter(pl.col("home") & (since is None or pl.col("game_date") >= since)).select(
        "game_id", "game_date", pl.col("team").alias("home"), pl.col("opp").alias("away"), pl.lit(3).alias("status"))
    todo = sched.filter(~pl.col("game_id").is_in(list(xy_games())))
    if todo.height == 0:
        return 0, []
    src = ShotSource(espn=EspnStintSource(Fetcher("espn_pbp", offline=offline)))
    _, xy, _ = src.games(todo, ref, overrides, zones=False)
    add_to_xy_store(xy)
    got = set(xy["game_id"].to_list()) if xy.height else set()
    return len(got), [g for g in todo["game_id"].to_list() if g not in got]
