"""Stints (stretches with the same 10 players on court) from stats.nba.com
GameRotation + PlayByPlayV3. NOT cloud-safe.

Times are tenths of a second from tip-off (regulation 0..28800, each OT +3000).
Possessions per team per stint are estimated as FGA - OREB + TOV + 0.44*FTA.
Event convention: an event at time t belongs to the stint with start < t <= end
(an action at the exact moment of a substitution counts for the outgoing unit).
"""

from __future__ import annotations

import datetime as dt
import logging
import re

import numpy as np
import polars as pl
from nba_api.stats.endpoints import gamerotation, playbyplayv3

from nba import paths
from nba.ingest.http import Fetcher

log = logging.getLogger(__name__)
IMMUTABLE_DAY = dt.date(2000, 1, 1)  # final games never change: one permanent cache slot
_CLOCK = re.compile(r"PT(\d+)M([\d.]+)S")


def stints_path() -> object:
    return paths.warehouse_dir() / "stints.parquet"


def clock_to_elapsed(period: int, clock: str) -> int:
    m = _CLOCK.match(clock or "")
    remaining = 0 if not m else round((int(m.group(1)) * 60 + float(m.group(2))) * 10)
    if period <= 4:
        return (period - 1) * 7200 + (7200 - remaining)
    return 28800 + (period - 5) * 3000 + (3000 - remaining)


def _score(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return np.nan


def build_stints(game_id: str, game_date: dt.date, rotation: pl.DataFrame, pbp: pl.DataFrame) -> pl.DataFrame:
    """rotation: GameRotation rows for both teams (lower-case columns).
    pbp: PlayByPlayV3 rows (original camelCase columns)."""
    home_rows = pbp.filter(pl.col("location") == "h")
    if home_rows.height == 0:
        raise ValueError(f"{game_id}: cannot identify home team")
    home_id = int(home_rows["teamId"][0])

    rot = rotation.select(pl.col("team_id").cast(pl.Int64), pl.col("person_id").cast(pl.Int64),
                          pl.col("in_time_real").cast(pl.Float64), pl.col("out_time_real").cast(pl.Float64))
    bounds = np.unique(np.concatenate([rot["in_time_real"].to_numpy(), rot["out_time_real"].to_numpy()]))
    bounds = bounds[np.isfinite(bounds)]
    if bounds.size < 2:
        raise ValueError(f"{game_id}: empty rotation")
    starts, ends = bounds[:-1], bounds[1:]
    mids = (starts + ends) / 2

    team = rot["team_id"].to_numpy()
    pid = rot["person_id"].to_numpy()
    tin, tout = rot["in_time_real"].to_numpy(), rot["out_time_real"].to_numpy()
    n = starts.size
    home_ids: list[list[int]] = []
    away_ids: list[list[int]] = []
    for mid in mids:
        on = (tin < mid) & (tout > mid)
        home_ids.append(sorted(int(x) for x in pid[on & (team == home_id)]))
        away_ids.append(sorted(int(x) for x in pid[on & (team != home_id)]))

    # ---- events -> stint index
    ev = pbp.select("period", "clock", "teamId", "location", "actionType", "subType", "personId",
                    "scoreHome", "scoreAway").to_dicts()
    hp, ap = np.zeros(n), np.zeros(n)
    fga, fta, tov, oreb = (np.zeros((n, 2)) for _ in range(4))  # col 0 home, 1 away
    last_h, last_a = 0.0, 0.0
    last_miss_side: int | None = None
    last_miss_live = True
    for e in ev:
        t = clock_to_elapsed(int(e["period"]), e["clock"])
        i = int(np.clip(np.searchsorted(bounds, t, side="left") - 1, 0, n - 1))
        sh, sa = _score(e["scoreHome"]), _score(e["scoreAway"])
        if np.isfinite(sh) and np.isfinite(sa):
            hp[i] += max(0.0, sh - last_h)
            ap[i] += max(0.0, sa - last_a)
            last_h, last_a = max(last_h, sh), max(last_a, sa)
        if not e["teamId"]:
            continue
        side = 0 if int(e["teamId"]) == home_id else 1
        a, sub = e["actionType"] or "", e["subType"] or ""
        if a in ("Made Shot", "Missed Shot"):
            fga[i, side] += 1
            if a == "Missed Shot":
                last_miss_side, last_miss_live = side, True
        elif a == "Free Throw":
            fta[i, side] += 1
            m = re.search(r"(\d) of (\d)", sub)
            last_miss_side = side
            last_miss_live = bool(m and m.group(1) == m.group(2))  # only the final FT is a live miss
        elif a == "Turnover":
            tov[i, side] += 1
        elif a == "Rebound" and last_miss_side is not None:
            if side == last_miss_side and last_miss_live:
                oreb[i, side] += 1
            last_miss_side = None

    poss = fga - oreb + tov + 0.44 * fta
    out = pl.DataFrame({
        "game_id": [game_id] * n, "game_date": [game_date] * n,
        "start": starts, "end": ends, "seconds": (ends - starts) / 10,
        "home_ids": home_ids, "away_ids": away_ids,
        "home_pts": hp, "away_pts": ap, "home_poss": poss[:, 0], "away_poss": poss[:, 1],
    }, schema_overrides={"home_ids": pl.List(pl.Int64), "away_ids": pl.List(pl.Int64)})
    return out.with_columns(
        ((pl.col("home_poss") + pl.col("away_poss")) / 2).clip(lower_bound=0).alias("poss"),
        ((pl.col("home_ids").list.len() == 5) & (pl.col("away_ids").list.len() == 5)).alias("valid"),
    )


class StintSource:
    """Fetches GameRotation + PlayByPlayV3 per final game (cached permanently) and
    maintains data/warehouse/stints.parquet incrementally."""

    def __init__(self, fetcher: Fetcher | None = None) -> None:
        self.f = fetcher or Fetcher("nba_stats")

    def _rotation(self, gid: str) -> pl.DataFrame:
        def call():
            frames = gamerotation.GameRotation(game_id=gid, timeout=self.f.cfg.timeout_s).get_data_frames()
            df = pl.concat([pl.from_pandas(f) for f in frames if len(f)], how="diagonal_relaxed")
            return df.rename({c: c.lower() for c in df.columns})
        return self.f.cached("game_rotation", {"game_id": gid}, IMMUTABLE_DAY, call, immutable=True)

    def _pbp(self, gid: str) -> pl.DataFrame:
        def call():
            df = playbyplayv3.PlayByPlayV3(game_id=gid, timeout=self.f.cfg.timeout_s).get_data_frames()[0]
            return pl.from_pandas(df.astype({"scoreHome": str, "scoreAway": str}))
        return self.f.cached("pbp_v3", {"game_id": gid}, IMMUTABLE_DAY, call, immutable=True)

    def update(self, schedule: pl.DataFrame, through: dt.date, max_games: int | None = None) -> pl.DataFrame:
        """Add stints for every final game on/before `through` not yet stored. Returns all stints."""
        path = stints_path()
        have = pl.read_parquet(path) if path.exists() else None
        done = set(have["game_id"].unique().to_list()) if have is not None else set()
        todo = schedule.filter((pl.col("status") == 3) & (pl.col("game_date") <= through)
                               & ~pl.col("game_id").is_in(list(done))).sort("game_date")
        if max_games:
            todo = todo.head(max_games)
        new, failed = [], []
        for gid, gdate in todo.select("game_id", "game_date").iter_rows():
            try:
                new.append(build_stints(gid, gdate, self._rotation(gid), self._pbp(gid)))
            except Exception as exc:  # one bad game must not block the rest; retried next run
                failed.append(gid)
                log.warning("stints %s failed: %s", gid, exc)
        if new:
            add = pl.concat(new)
            have = add if have is None else pl.concat([have, add], how="diagonal_relaxed")
            path.parent.mkdir(parents=True, exist_ok=True)
            have.write_parquet(path)
        log.info("stints: %d new games, %d failed, %d games stored", len(new), len(failed),
                 0 if have is None else have["game_id"].n_unique())
        return have if have is not None else pl.DataFrame()
