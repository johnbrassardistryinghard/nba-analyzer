"""Snapshot storage.

data/warehouse/<date>/{players,teams}_joined.parquet   wide, pre-model (local, gitignored)
data/snapshots/<date>/{players,teams}.parquet           slim, scored (committed to git)
data/snapshots/<date>/meta.json                         coverage + source status
data/runs.parquet                                       one row per run (committed)
data/warehouse.duckdb                                   views over all dates for ad-hoc SQL
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
from pathlib import Path

import duckdb
import polars as pl

from nba import paths

SLIM_PLAYERS = [
    "player_key", "player_id", "name", "team", "pos_group", "position", "age", "is_rookie", "draft_number",
    "gp", "gs", "mpg", "total_min", "availability", "pts_pg", "reb_pg", "ast_pg", "stl_pg", "blk_pg",
    "ts_pct", "usg_pct", "tov_pct", "net_rtg", "per", "bpm", "obpm", "dbpm", "vorp", "ws", "ws_per_48", "on_off",
    "rapm", "rapm_o", "rapm_d", "rapm_se", "rapm_off_poss", "xrapm", "xrapm_o", "xrapm_d",
    "mrapm", "mrapm_o", "mrapm_d",
    # lebron / epm deliberately absent: subscription data stays local (feeds the ensemble only)
    "darko_dpm", "impact_ensemble", "impact_disagreement", "impact_members", "ensemble_vorp",
    "offense_score", "defense_score", "impact_score", "workload_score", "two_way_score", "best_player",
    "rank", "pos_rank", "tier", "qualified", "limited_sample", "status",
    "most_valuable", "mv_rank", "team_load", "role_eligible", "role_score", "role_rank", "archetype", "role_traits",
    "height", "draft_year", "clutch_min", "clutch_pts", "clutch_pm",
    "salary", "dead_salary", "contract_years", "remain_gtd", "war", "war_pace", "value_usd", "surplus",
    "zone_fga", "xefg", "efg_zones", "shot_selection", "shot_making",
    "ra_freq", "paint_freq", "mid_freq", "c3_freq", "atb3_freq",
]
SLIM_TEAMS = [
    "team", "team_id", "name", "conference", "division", "games", "w", "l", "win_pct", "mov", "last10_mov",
    "srs", "sos", "ortg", "drtg", "net_rtg", "game_rtg", "results_rtg", "roster_rtg",
    "pace", "efg_pct", "tov_pct", "orb_pct", "ftr",
    "opp_efg_pct", "opp_tov_pct", "drb_pct", "ppg", "stl_pg", "blk_pg",
    "offense_score", "defense_score", "power_score", "offense_rank", "defense_rank", "power_rank",
    "payroll", "team_value", "team_surplus", "payroll_per_win", "payroll_rank", "surplus_rank",
    "xefg", "shot_selection", "shot_making", "opp_xefg", "opp_shot_selection", "opp_shot_making",
]


# shot-quality fractions: 4 decimals (0.01 eFG point) is far below their noise and keeps snapshots small
ROUND4 = {"xefg", "efg_zones", "shot_selection", "shot_making", "ra_freq", "paint_freq", "mid_freq", "c3_freq",
          "atb3_freq", "opp_xefg", "opp_shot_selection", "opp_shot_making"}


def _slim(df: pl.DataFrame, cols: list[str]) -> pl.DataFrame:
    out = df.select([c for c in cols if c in df.columns])
    return out.with_columns(pl.col(c).round(4).cast(pl.Float32) for c in ROUND4 if c in out.columns)


def read_history(kind: str, through: dt.date | None = None) -> pl.DataFrame:
    """Every snapshot's <kind>.parquet (players, teams, sim, awards, ...) stacked, with snapshot_date."""
    frames = []
    for f in sorted(paths.snapshots_dir().glob(f"*/{kind}.parquet")):
        d = dt.date.fromisoformat(f.parent.name)
        if through is None or d <= through:
            frames.append(pl.read_parquet(f).with_columns(pl.lit(d).alias("snapshot_date")))
    return pl.concat(frames, how="diagonal_relaxed") if frames else pl.DataFrame()


def write_joined(date: dt.date, players: pl.DataFrame, teams: pl.DataFrame) -> Path:
    d = paths.warehouse_dir() / date.isoformat()
    d.mkdir(parents=True, exist_ok=True)
    players.write_parquet(d / "players_joined.parquet")
    teams.write_parquet(d / "teams_joined.parquet")
    return d


def read_joined(date: dt.date) -> tuple[pl.DataFrame, pl.DataFrame]:
    d = paths.warehouse_dir() / date.isoformat()
    return pl.read_parquet(d / "players_joined.parquet"), pl.read_parquet(d / "teams_joined.parquet")


class SnapshotDowngrade(RuntimeError):
    """A run with less than full coverage tried to replace a full snapshot (the 2026-12-13 accident)."""


def existing_coverage(date: dt.date) -> str | None:
    """meta.coverage of the snapshot already stored for `date` (None when there is none)."""
    f = paths.snapshots_dir() / date.isoformat() / "meta.json"
    if not f.exists():
        return None
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("coverage")
    except (ValueError, OSError):
        return None


def guard_downgrade(date: dt.date, coverage: str, *, allow: bool = False) -> None:
    """Refuse to replace a full snapshot (and its warehouse tables) with a partial or backfill one."""
    if allow or coverage == "full":
        return
    if existing_coverage(date) == "full":
        raise SnapshotDowngrade(
            f"{date} already has a full snapshot; a {coverage} run would replace it "
            "(pass --allow-downgrade to do it anyway)")


def write_snapshot(date: dt.date, players: pl.DataFrame, teams: pl.DataFrame, meta: dict, *,
                   allow_downgrade: bool = False) -> Path:
    guard_downgrade(date, str(meta.get("coverage", "")), allow=allow_downgrade)
    d = paths.snapshots_dir() / date.isoformat()
    d.mkdir(parents=True, exist_ok=True)
    _slim(players, SLIM_PLAYERS).with_columns(pl.lit(date).alias("snapshot_date")) \
        .write_parquet(d / "players.parquet", compression="zstd")
    _slim(teams, SLIM_TEAMS).with_columns(pl.lit(date).alias("snapshot_date")) \
        .write_parquet(d / "teams.parquet", compression="zstd")
    (d / "meta.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    return d


def snapshot_dates() -> list[dt.date]:
    root = paths.snapshots_dir()
    if not root.exists():
        return []
    out = []
    for p in root.iterdir():
        if p.is_dir() and (p / "players.parquet").exists():
            with contextlib.suppress(ValueError):
                out.append(dt.date.fromisoformat(p.name))
    return sorted(out)


def read_snapshot(date: dt.date | None = None) -> tuple[pl.DataFrame, pl.DataFrame, dict]:
    dates = snapshot_dates()
    if not dates:
        raise FileNotFoundError("no snapshots yet; run `nba update`")
    date = date or dates[-1]
    d = paths.snapshots_dir() / date.isoformat()
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8")) if (d / "meta.json").exists() else {}
    return pl.read_parquet(d / "players.parquet"), pl.read_parquet(d / "teams.parquet"), meta


def append_run(row: dict) -> None:
    p = paths.data_dir() / "runs.parquet"
    new = pl.DataFrame([row])
    if p.exists():
        new = pl.concat([pl.read_parquet(p), new], how="diagonal_relaxed")
    new.write_parquet(p)


def refresh_duckdb() -> None:
    """(Re)create views so `duckdb data/warehouse.duckdb` can query all history."""
    db = paths.data_dir() / "warehouse.duckdb"
    snap = (paths.snapshots_dir() / "*" / "players.parquet").as_posix()
    snap_t = (paths.snapshots_dir() / "*" / "teams.parquet").as_posix()
    if not paths.snapshots_dir().exists() or not any(paths.snapshots_dir().glob("*/players.parquet")):
        return
    with duckdb.connect(str(db)) as con:
        con.execute(f"CREATE OR REPLACE VIEW players AS SELECT * FROM read_parquet('{snap}', union_by_name=true)")
        con.execute(f"CREATE OR REPLACE VIEW teams AS SELECT * FROM read_parquet('{snap_t}', union_by_name=true)")
