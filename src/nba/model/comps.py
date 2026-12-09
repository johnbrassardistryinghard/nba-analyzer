"""Player comps and head-to-head (Phase 7).

Profile = percentile (0–100) of each PROFILE stat among that season's qualified players
(directions applied), so seasons/eras are comparable. Similarity = cosine of the centered
profiles ((pct − 50) / 50). Comps: 5 most similar current players + 5 most similar
player-seasons from history (other players only).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

from nba.clean.ids import normalize_name
from nba.model.scale import percentile_vs

# column, label, direction
PROFILE: list[tuple[str, str, int]] = [
    ("pts_pg", "Points", 1), ("reb_pg", "Rebounds", 1), ("ast_pg", "Assists", 1), ("stl_pg", "Steals", 1),
    ("blk_pg", "Blocks", 1), ("ts_pct", "True shooting", 1), ("usg_pct", "Usage", 1), ("tov_pct", "Turnover %", -1),
    ("fg3a_rate", "3PA rate", 1), ("ftr", "FT rate", 1), ("oreb_pct", "Off. reb %", 1), ("drb_pct", "Def. reb %", 1),
    ("obpm", "OBPM", 1), ("dbpm", "DBPM", 1), ("mpg", "Minutes", 1),
]
H2H: list[tuple[str, str, int, str]] = [  # column, label, direction, format
    ("pts_pg", "PTS/G", 1, "{:.1f}"), ("reb_pg", "REB/G", 1, "{:.1f}"), ("ast_pg", "AST/G", 1, "{:.1f}"),
    ("stl_pg", "STL/G", 1, "{:.1f}"), ("blk_pg", "BLK/G", 1, "{:.1f}"), ("ts_pct", "TS%", 1, "{:.1%}"),
    ("usg_pct", "USG%", 1, "{:.1%}"), ("tov_pct", "TOV%", -1, "{:.1f}"), ("per", "PER", 1, "{:.1f}"),
    ("bpm", "BPM", 1, "{:+.1f}"), ("obpm", "OBPM", 1, "{:+.1f}"), ("dbpm", "DBPM", 1, "{:+.1f}"),
    ("ws_per_48", "WS/48", 1, "{:.3f}"), ("vorp", "VORP", 1, "{:.1f}"), ("rapm", "RAPM", 1, "{:+.2f}"),
    ("offense_score", "Offense", 1, "{:.1f}"), ("defense_score", "Defense", 1, "{:.1f}"),
    ("impact_score", "Impact", 1, "{:.1f}"), ("two_way_score", "Two-Way", 1, "{:.1f}"),
    ("most_valuable", "Most Valuable", 1, "{:.1f}"), ("best_player", "Best Player", 1, "{:.1f}"),
]


def _derive(p: pl.DataFrame) -> pl.DataFrame:
    add = []
    if "fg3a_rate" not in p.columns and {"fg3a_pg", "fga_pg"} <= set(p.columns):
        add.append((pl.col("fg3a_pg") / pl.col("fga_pg")).alias("fg3a_rate"))
    if "ftr" not in p.columns and {"fta_pg", "fga_pg"} <= set(p.columns):
        add.append((pl.col("fta_pg") / pl.col("fga_pg")).alias("ftr"))
    return p.with_columns(add) if add else p


def profile_matrix(p: pl.DataFrame, cols: list[tuple[str, str, int]] = PROFILE) -> np.ndarray:
    """players × stats percentile matrix vs that frame's qualified players (NaN where missing)."""
    p = _derive(p)
    q = p["qualified"].to_numpy()
    out = np.full((p.height, len(cols)), np.nan)
    for j, (c, _, d) in enumerate(cols):
        if c in p.columns:
            x = p[c].cast(pl.Float64, strict=False).fill_nan(None).to_numpy().astype(float) * d
            out[:, j] = percentile_vs(x, x[q])
    return out


def cosine(a: np.ndarray, B: np.ndarray) -> np.ndarray:
    """Cosine similarity of centered profile `a` with each row of B over jointly available stats."""
    a = (a - 50) / 50
    B = (B - 50) / 50
    ok = np.isfinite(B) & np.isfinite(a)[None, :]
    A = np.where(ok, a[None, :], 0.0)
    Bz = np.where(ok, B, 0.0)
    num = (A * Bz).sum(axis=1)
    den = np.sqrt((A**2).sum(axis=1) * (Bz**2).sum(axis=1))
    with np.errstate(invalid="ignore", divide="ignore"):
        sim = num / den
    sim[ok.sum(axis=1) < len(a) * 0.6] = np.nan
    return sim


def find(p: pl.DataFrame, name: str) -> int:
    n = normalize_name(name)
    norms = [normalize_name(x) for x in p["name"].to_list()]
    hits = [i for i, x in enumerate(norms) if x == n] or [i for i, x in enumerate(norms) if n in x]
    if not hits:
        raise KeyError(f"no player matching {name!r}")
    if len(hits) > 1:  # prefer the one with most minutes
        mins = p["total_min"].fill_null(0).to_numpy()
        hits = sorted(hits, key=lambda i: -mins[i])
    return hits[0]


def comps(current: pl.DataFrame, name: str, history: pl.DataFrame | None = None, n: int = 5
          ) -> tuple[pl.DataFrame, pl.DataFrame]:
    i = find(current, name)
    P = profile_matrix(current)
    sims = cosine(P[i], P)
    sims[i] = np.nan
    pool = current["qualified"].to_numpy()
    sims[~pool] = np.nan
    order = np.argsort(-np.nan_to_num(sims, nan=-9))[:n]
    cur = current[order.tolist()].select("name", "team").with_columns(pl.Series("similarity", sims[order]))
    hist = pl.DataFrame()
    if history is not None and history.height:
        parts = []
        for _season, h in history.group_by("season"):
            H = profile_matrix(h)
            s = cosine(P[i], H)
            s[~h["qualified"].to_numpy()] = np.nan
            if "player_id" in h.columns and current["player_id"][i] is not None:
                s[(h["player_id"] == current["player_id"][i]).fill_null(False).to_numpy()] = np.nan
            parts.append(h.select("name", "team", "season").with_columns(pl.Series("similarity", s)))
        hist = pl.concat(parts).drop_nulls("similarity").filter(pl.col("similarity").is_not_nan()) \
            .sort("similarity", descending=True).head(n)
    return cur, hist


@dataclass
class HeadToHead:
    a: str
    b: str
    table: pl.DataFrame          # category, a, b, edge, a_pct, b_pct
    verdict: str
    strengths: dict[str, list[str]]
    weaknesses: dict[str, list[str]]
    warnings: list[str]


def head_to_head(p: pl.DataFrame, name_a: str, name_b: str) -> HeadToHead:
    p = _derive(p)
    ia, ib = find(p, name_a), find(p, name_b)
    cols = [(c, lab, d) for c, lab, d, _ in H2H if c in p.columns]
    P = profile_matrix(p, cols)
    rows, wins_a, wins_b = [], 0, 0
    for j, (c, lab, d, fmt) in enumerate([x for x in H2H if x[0] in p.columns]):
        va, vb = p[c][ia], p[c][ib]
        edge = ""
        if va is not None and vb is not None and va == va and vb == vb and va != vb:
            a_better = (va - vb) * d > 0
            edge = "◀" if a_better else "▶"
            wins_a += a_better
            wins_b += not a_better
        rows.append({"category": lab, "a": "—" if va is None else fmt.format(va),
                     "b": "—" if vb is None else fmt.format(vb), "edge": edge,
                     "a_pct": P[ia, j], "b_pct": P[ib, j]})
    table = pl.DataFrame(rows)
    na, nb = p["name"][ia], p["name"][ib]
    ba, bb = p["best_player"][ia] or 0.0, p["best_player"][ib] or 0.0
    total = wins_a + wins_b
    if ba >= bb:
        verdict = f"{na} is the better player (+{ba - bb:.1f}), wins {wins_a} of {total} categories"
    else:
        verdict = f"{nb} is the better player (+{bb - ba:.1f}), wins {wins_b} of {total} categories"
    prof_cols = [c for c in PROFILE if c[0] in _derive(p).columns]
    PP = profile_matrix(p, prof_cols)
    strengths, weaknesses = {}, {}
    for nm, i in ((na, ia), (nb, ib)):
        v = PP[i]
        ok = np.where(np.isfinite(v))[0]
        top, bot = ok[np.argsort(-v[ok])][:3], ok[np.argsort(v[ok])][:3]
        strengths[nm] = [f"{prof_cols[k][1]} ({v[k]:.0f}th pct)" for k in top]
        weaknesses[nm] = [f"{prof_cols[k][1]} ({v[k]:.0f}th pct)" for k in bot]
    warnings = [f"{p['name'][i]}: {p['status'][i]}" for i in (ia, ib)
                if "status" in p.columns and p["status"][i] not in (None, "OK")]
    return HeadToHead(na, nb, table, verdict, strengths, weaknesses, warnings)
