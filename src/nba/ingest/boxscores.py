"""Box scores from ESPN game summaries (cloud-safe), kept in a committed store like the stints:
data/boxscores/players/<game_date>.parquet  one row per player per game (DNPs included, stats null)
data/boxscores/teams/<game_date>.parquet    one row per team per game (player stats summed, quarter scores)

Games carry the schedule's game id (NBA id, or espn:<id> when the CDN id map lacks it). Players map to NBA ids
through the same name crosswalk as the ESPN stints (`espn_pbp.id_map`); an unmatched player keeps player_id null
and his ESPN id + name. A game whose player points don't add up to the final score is skipped (retried next run).
Minutes are whole minutes (ESPN's box score).
"""

from __future__ import annotations

import datetime as dt
import logging

import polars as pl

from nba import paths

log = logging.getLogger(__name__)

# ESPN box-score key -> our column(s); "made-attempted" keys split in two
STAT_KEYS = {
    "minutes": "min", "points": "pts",
    "fieldGoalsMade-fieldGoalsAttempted": ("fgm", "fga"),
    "threePointFieldGoalsMade-threePointFieldGoalsAttempted": ("fg3m", "fg3a"),
    "freeThrowsMade-freeThrowsAttempted": ("ftm", "fta"),
    "offensiveRebounds": "oreb", "defensiveRebounds": "dreb", "rebounds": "reb", "assists": "ast",
    "steals": "stl", "blocks": "blk", "turnovers": "tov", "fouls": "pf", "plusMinus": "pm",
}
COUNTS = ["pts", "fgm", "fga", "fg3m", "fg3a", "ftm", "fta", "oreb", "dreb", "reb", "ast", "stl", "blk", "tov", "pf"]
PLAYER_SCHEMA = {
    "game_id": pl.Utf8, "game_date": pl.Date, "team": pl.Utf8, "opp": pl.Utf8, "home": pl.Boolean,
    "player_id": pl.Int64, "espn_id": pl.Utf8, "name": pl.Utf8, "starter": pl.Boolean, "dnp": pl.Boolean,
    "reason": pl.Utf8, "min": pl.Float64, **{c: pl.Int64 for c in COUNTS}, "pm": pl.Int64,
}
TEAM_SCHEMA = {
    "game_id": pl.Utf8, "game_date": pl.Date, "team": pl.Utf8, "opp": pl.Utf8, "home": pl.Boolean,
    "opp_pts": pl.Int64, "win": pl.Boolean, "q": pl.List(pl.Int64), **{c: pl.Int64 for c in COUNTS},
}


def _int(v) -> int | None:
    s = str(v if v is not None else "").strip().lstrip("+")
    try:
        return int(float(s))
    except ValueError:
        return None


def stat_line(keys: list[str], stats: list[str]) -> dict[str, int | float | None]:
    """ESPN ['34', '16', '5-13', ...] under keys ['minutes', 'points', 'fieldGoalsMade-...', ...] -> our columns."""
    out: dict[str, int | float | None] = {}
    for k, v in zip(keys, stats, strict=False):
        col = STAT_KEYS.get(k)
        if col is None:
            continue
        if isinstance(col, tuple):
            m, _, a = str(v).partition("-")
            out[col[0]], out[col[1]] = _int(m), _int(a)
        elif col == "min":
            x = _int(v)
            out["min"] = float(x) if x is not None else None
        else:
            out[col] = _int(v)
    return out


def parse_box(summary: dict, game_id: str, game_date: dt.date, ids: dict[str, int]) -> tuple[pl.DataFrame,
                                                                                               pl.DataFrame]:
    """(player rows, team rows) for one final game from a trimmed ESPN summary (espn_pbp.trim_summary).
    ids: ESPN athlete id -> NBA player_id (negative = unmatched -> null)."""
    from nba.ingest.espn import nba_code
    comp = {c["id"]: c for c in summary["competitors"]}
    if len(comp) != 2:
        raise ValueError(f"{game_id}: expected two teams")
    code = {tid: nba_code(c["abbr"]) for tid, c in comp.items()}
    other = dict(zip(code, reversed(list(code)), strict=True))
    prows, trows = [], []
    for t in summary["players"]:
        tid = t["team_id"]
        if tid not in comp:
            continue
        team, opp, home = code[tid], code[other[tid]], comp[tid]["homeAway"] == "home"
        keys = t.get("keys") or []
        tot = dict.fromkeys(COUNTS, 0)
        for a in t["athletes"]:
            line = {} if a.get("dnp") or not a.get("stats") else stat_line(keys, a["stats"])
            pid = ids.get(a["id"])
            prows.append({"game_id": game_id, "game_date": game_date, "team": team, "opp": opp, "home": home,
                          "player_id": pid if pid is not None and pid > 0 else None, "espn_id": a["id"],
                          "name": a["name"], "starter": bool(a.get("starter")), "dnp": not line,
                          "reason": a.get("reason") if not line else None,
                          **{c: line.get(c) for c in ("min", *COUNTS, "pm")}})
            for c in COUNTS:
                tot[c] += line.get(c) or 0
        pts = _int(comp[tid].get("score"))
        if pts is None or tot["pts"] != pts:
            raise ValueError(f"{game_id}: {team} players add up to {tot['pts']} points, final score {pts}")
        trows.append({"game_id": game_id, "game_date": game_date, "team": team, "opp": opp, "home": home,
                      "opp_pts": _int(comp[other[tid]].get("score")),
                      "q": [_int(x) for x in comp[tid].get("q") or []], **tot})
    if len(trows) != 2:
        raise ValueError(f"{game_id}: box score for {len(trows)} team(s)")
    for r in trows:
        r["win"] = r["pts"] > r["opp_pts"]
    return pl.DataFrame(prows, schema=PLAYER_SCHEMA), pl.DataFrame(trows, schema=TEAM_SCHEMA)


# ---------------------------------------------------------------- committed store
def box_dir(kind: str):
    return paths.data_dir() / "boxscores" / kind


def add_to_box_store(players: pl.DataFrame, teams: pl.DataFrame) -> int:
    """Merge into the store, one file per game day and kind; a newer version of a game replaces the old one.
    Returns the number of day files written."""
    written = 0
    for kind, new in (("players", players), ("teams", teams)):
        if new.height == 0:
            continue
        d = box_dir(kind)
        d.mkdir(parents=True, exist_ok=True)
        for (day,), grp in new.group_by("game_date"):
            f = d / f"{day.isoformat()}.parquet"
            if f.exists():
                old = pl.read_parquet(f)
                grp = pl.concat([old.filter(~pl.col("game_id").is_in(grp["game_id"].unique().to_list())), grp],
                                how="diagonal_relaxed")
            grp.sort(["game_id", "team"]).write_parquet(f, compression="zstd", compression_level=19)
            written += 1
    return written


def _read(kind: str, through: dt.date | None = None) -> pl.DataFrame:
    d = box_dir(kind)
    files = [f for f in sorted(d.glob("*.parquet")) if through is None or f.stem <= through.isoformat()] \
        if d.exists() else []
    if not files:
        return pl.DataFrame(schema=PLAYER_SCHEMA if kind == "players" else TEAM_SCHEMA)
    return pl.concat([pl.read_parquet(f) for f in files], how="diagonal_relaxed")


def load_box(through: dt.date | None = None) -> tuple[pl.DataFrame, pl.DataFrame]:
    """(player rows, team rows) for every stored game on/before `through`."""
    return _read("players", through), _read("teams", through)


def gamelog(players: pl.DataFrame | None = None, through: dt.date | None = None) -> pl.DataFrame:
    """Player game log from the box store in the stats.nba.com LeagueGameLog layout (props.player_form /
    backtest_props read it): player_id, game_date, min, pts, reb, ast, fg3m, team_abbreviation, matchup
    ("ATL vs. BOS" at home, "ATL @ BOS" away). Every game a player with an NBA id took the floor: not DNP, minutes
    present (ESPN lists a few blank-minute rows stats.nba.com omits). Cloud-safe; matches the stats.nba.com game
    log (reports/weekly_lines.md)."""
    p = players if players is not None else _read("players", through)
    return (p.filter(~pl.col("dnp").fill_null(True) & pl.col("min").is_not_null() & pl.col("player_id").is_not_null())
            .select("player_id", "game_date", "min", "pts", "reb", "ast", "fg3m",
                    pl.col("team").alias("team_abbreviation"),
                    pl.when(pl.col("home")).then(pl.col("team") + " vs. " + pl.col("opp"))
                    .otherwise(pl.col("team") + " @ " + pl.col("opp")).alias("matchup"))
            .sort("game_date", "player_id"))


def player_logs(players: pl.DataFrame | None = None, through: dt.date | None = None) -> pl.DataFrame:
    """Week-line subset of gamelog(): player_id, game_date, pts, reb, ast."""
    return gamelog(players, through).select("player_id", "game_date", "pts", "reb", "ast")


def box_games() -> set[str]:
    t = _read("teams")
    return set(t["game_id"].to_list()) if t.height else set()


class BoxScoreSource:
    """Adds box scores for final games missing from the committed store (ESPN summaries, cloud-safe)."""

    def __init__(self, espn=None) -> None:
        from nba.ingest.espn_pbp import EspnStintSource
        self.src = espn or EspnStintSource()

    def games(self, schedule: pl.DataFrame, ref: pl.DataFrame, overrides: pl.DataFrame | None = None
              ) -> tuple[pl.DataFrame, pl.DataFrame, list[str]]:
        from nba.ingest.espn_pbp import athletes, id_map
        P, T, failed = [], [], []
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
                    p, t = parse_box(sm, gid, date, id_map(athletes(sm), ref, overrides))
                    P.append(p)
                    T.append(t)
                except Exception as exc:  # one bad game must not block the rest; retried next run
                    failed.append(gid)
                    log.warning("box score %s failed: %s", gid, exc)
        cat = lambda xs, sch: pl.concat(xs, how="vertical_relaxed") if xs else pl.DataFrame(schema=sch)  # noqa: E731
        return cat(P, PLAYER_SCHEMA), cat(T, TEAM_SCHEMA), failed

    def update(self, schedule: pl.DataFrame, through: dt.date, ref: pl.DataFrame,
               overrides: pl.DataFrame | None = None) -> tuple[int, int]:
        """Add box scores for final games on/before `through` that the store lacks. Returns (added, failed)."""
        have = box_games()
        todo = schedule.filter((pl.col("status") == 3) & (pl.col("game_date") <= through)
                               & ~pl.col("game_id").is_in(list(have)))
        if todo.height == 0:
            return 0, 0
        p, t, failed = self.games(todo, ref, overrides)
        add_to_box_store(p, t)
        added = t["game_id"].n_unique() if t.height else 0
        log.info("box scores: %d games added, %d failed", added, len(failed))
        return added, len(failed)
