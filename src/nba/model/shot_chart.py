"""Shot charts from the per-shot store (data/shots_xy/, ESPN spots in whole feet; hoop at x 25, y 0).

Shots are binned into pointy-top hexagons of `hex_size` ft (center to corner) centred on the hoop. A player's hex
carries his attempts and makes there and the league's FG% in the same hex over the same games, so the chart can color
each hex by FG% above or below the league at that spot (static/shotchart.js draws it). Most hexes hold a handful of
a player's shots, so the color uses his FG% pulled toward the league's by `shrink_fga` attempts:
    diff = (made + k * lg_pct) / (att + k) - lg_pct = (made - att * lg_pct) / (att + k)
"""

from __future__ import annotations

import math

import numpy as np
import polars as pl

from nba.config import ShotChart

SQRT3 = math.sqrt(3.0)


def hex_bins(x: np.ndarray, y: np.ndarray, size: float) -> tuple[np.ndarray, np.ndarray]:
    """Axial (q, r) of the pointy-top hex of `size` containing each spot (x, y in ESPN feet; hex (0, 0) on the
    hoop), by cube rounding."""
    dx, dy = np.asarray(x, dtype=float) - 25.0, np.asarray(y, dtype=float)
    qf = (SQRT3 / 3.0 * dx - dy / 3.0) / size
    rf = (2.0 / 3.0 * dy) / size
    sf = -qf - rf
    q, r, s = np.round(qf), np.round(rf), np.round(sf)
    dq, dr, ds = np.abs(q - qf), np.abs(r - rf), np.abs(s - sf)
    fix_q = (dq > dr) & (dq > ds)
    fix_r = ~fix_q & (dr > ds)
    q = np.where(fix_q, -r - s, q)
    r = np.where(fix_r, -q - s, r)
    return q.astype(np.int64), r.astype(np.int64)


def hex_center(q: np.ndarray, r: np.ndarray, size: float) -> tuple[np.ndarray, np.ndarray]:
    """ESPN-feet center of axial hex (q, r)."""
    q, r = np.asarray(q, dtype=float), np.asarray(r, dtype=float)
    return 25.0 + size * SQRT3 * (q + r / 2.0), size * 1.5 * r


def _binned(xy: pl.DataFrame, cfg: ShotChart) -> pl.DataFrame:
    s = xy.filter(pl.col("y") <= cfg.show_y_max)
    q, r = hex_bins(s["x"].to_numpy(), s["y"].to_numpy(), cfg.hex_size)
    return s.with_columns(pl.Series("q", q), pl.Series("r", r))


def league_hexes(xy: pl.DataFrame, cfg: ShotChart) -> pl.DataFrame:
    """q, r, lg_att, lg_made: every located shot in the drawn area."""
    return _binned(xy, cfg).group_by("q", "r").agg(pl.len().alias("lg_att"), pl.col("made").sum().alias("lg_made"))


def player_hexes(xy: pl.DataFrame, cfg: ShotChart) -> pl.DataFrame:
    """player_id, q, r, cx, cy, att, made, pct, lg_pct, diff (shrunk, see the module doc) for players with at least
    `min_fga` located attempts in the drawn area (league = every shot in the same store rows, so the same games)."""
    b = _binned(xy, cfg)
    lg = b.group_by("q", "r").agg(pl.len().alias("lg_att"), pl.col("made").sum().alias("lg_made"))
    p = b.filter(pl.col("player_id").is_not_null())
    keep = p.group_by("player_id").len().filter(pl.col("len") >= cfg.min_fga)["player_id"]
    out = p.filter(pl.col("player_id").is_in(keep.to_list())).group_by("player_id", "q", "r").agg(
        pl.len().alias("att"), pl.col("made").sum().alias("made"))
    out = out.join(lg, on=["q", "r"], how="left")
    cx, cy = hex_center(out["q"].to_numpy(), out["r"].to_numpy(), cfg.hex_size)
    return out.with_columns(
        pl.Series("cx", cx), pl.Series("cy", cy),
        (pl.col("made") / pl.col("att")).alias("pct"),
        (pl.col("lg_made") / pl.col("lg_att")).alias("lg_pct"),
    ).with_columns(((pl.col("made") - pl.col("att") * pl.col("lg_pct")) / (pl.col("att") + cfg.shrink_fga))
                   .alias("diff")).select(
        "player_id", "q", "r", "cx", "cy", "att", "made", "pct", "lg_pct", "diff").sort("player_id", "q", "r")


def payload(hexes: pl.DataFrame, cfg: ShotChart) -> dict:
    """Compact page payload for one player: {size, clip, ymax, att, made, rows: [[cx, cy, att, made, lg_pct, diff]]}."""
    return {"size": cfg.hex_size, "clip": cfg.diff_clip, "ymax": cfg.show_y_max,
            "att": int(hexes["att"].sum()), "made": int(hexes["made"].sum()),
            "rows": [[round(cx, 2), round(cy, 2), int(a), int(m), round(lp, 3), round(d, 3)]
                     for cx, cy, a, m, lp, d in hexes.select("cx", "cy", "att", "made", "lg_pct", "diff").iter_rows()]}
