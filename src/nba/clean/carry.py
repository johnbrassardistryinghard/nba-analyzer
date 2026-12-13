"""Carry slow-moving stats.nba.com-only columns forward on cloud runs.

GitHub Actions cannot reach stats.nba.com, so a `--cloud-safe-only` snapshot has no position, height, draft,
RAPM, clutch or shot-quality columns of its own. They change slowly, so the newest committed FULL snapshot's
values are used instead (players by player_id, teams by team), and meta.json records which columns had no fresh
value at all, and from which date. RAPM and shot quality are fresh when ESPN stints / shot coordinates are
available. Columns and keys come from config/season.yaml `cloud_carry_forward`. Fresh values always win: only
nulls and absent columns are filled.
"""

from __future__ import annotations

import datetime as dt
import json

import polars as pl

from nba import paths


def carry_forward(df: pl.DataFrame, prior: pl.DataFrame, cols: list[str], key: str) -> pl.DataFrame:
    """Fill `cols` in df from prior (joined on key): absent columns are added, existing ones only get their nulls
    filled. Rows without a prior match keep null."""
    cols = [c for c in cols if c in prior.columns and c != key]
    if not cols or key not in df.columns or key not in prior.columns:
        return df
    pr = prior.filter(pl.col(key).is_not_null()).unique(key, keep="first") \
        .select(pl.col(key).cast(df.schema[key]), *[pl.col(c).alias(f"_cf_{c}") for c in cols])
    out = df.join(pr, on=key, how="left")
    exprs = []
    for c in cols:
        if c in df.columns:
            exprs.append(pl.coalesce(pl.col(c), pl.col(f"_cf_{c}").cast(df.schema[c], strict=False)).alias(c))
        else:
            exprs.append(pl.col(f"_cf_{c}").alias(c))
    return out.with_columns(exprs).drop([f"_cf_{c}" for c in cols])


def latest_full(before: dt.date) -> dt.date | None:
    """Newest snapshot date < `before` whose meta.coverage is "full"."""
    root = paths.snapshots_dir()
    if not root.exists():
        return None
    best = None
    for d in root.iterdir():
        try:
            day = dt.date.fromisoformat(d.name)
        except ValueError:
            continue
        m = d / "meta.json"
        if day >= before or not (d / "players.parquet").exists() or not m.exists():
            continue
        if json.loads(m.read_text(encoding="utf-8")).get("coverage") == "full" and (best is None or day > best):
            best = day
    return best


def carry_from_full(players: pl.DataFrame, teams: pl.DataFrame, run_date: dt.date, cfg: dict
                    ) -> tuple[pl.DataFrame, pl.DataFrame, dict]:
    """Apply cfg ({"players": [...], "teams": [...]}) from the newest full snapshot before run_date."""
    src = latest_full(run_date)
    if src is None:
        return players, teams, {"from": None, "columns": []}
    d = paths.snapshots_dir() / src.isoformat()
    pp, pt = pl.read_parquet(d / "players.parquet"), pl.read_parquet(d / "teams.parquet")
    pcols = [c for c in cfg.get("players", []) if c in pp.columns]
    tcols = [c for c in cfg.get("teams", []) if c in pt.columns]

    def stale(df: pl.DataFrame, cols: list[str]) -> list[str]:   # no fresh value at all: fully carried
        return [c for c in cols if c not in df.columns or df[c].null_count() == df.height]
    carried = stale(players, pcols) + [f"team.{c}" for c in stale(teams, tcols)]
    players = carry_forward(players, pp, pcols, "player_id")
    teams = carry_forward(teams, pt, tcols, "team")
    return players, teams, {"from": src.isoformat(), "columns": carried}


def without_fresh_shots(cfg: dict, players: pl.DataFrame, teams: pl.DataFrame) -> dict:
    """Drop the shot-quality outputs from the carry lists when fresh zone counts exist (ESPN coordinates on cloud
    runs): the model recomputes them, so carrying would only mislabel them as stale."""
    from nba.model.shots import PLAYER_SHOT_COLS, TEAM_SHOT_COLS, has_zones
    out = dict(cfg)
    if has_zones(players):
        out["players"] = [c for c in cfg.get("players", []) if c not in PLAYER_SHOT_COLS]
    if has_zones(teams) and has_zones(teams, "opp_"):
        out["teams"] = [c for c in cfg.get("teams", []) if c not in TEAM_SHOT_COLS]
    return out
