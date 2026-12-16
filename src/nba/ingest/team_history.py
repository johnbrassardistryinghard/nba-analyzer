"""Team-season history for the win-drivers model (plans/win_drivers_moneyball.md, W1).

One Basketball-Reference league page per completed season (cloud-safe, cached forever) gives every team's box
totals and its opponents' totals, so the four factors on both ends are computed here from counts, the same way
for every season (and for this season from the ESPN box store, model/win_drivers.py::team_counts_from_box).
Also pulls last season's player per-game table for the salary-pricing study (W4).

Output (committed, small): data/ref/team_seasons.parquet, data/ref/players_prev_season.parquet
"""

from __future__ import annotations

import datetime as dt
import logging

import polars as pl
from lxml import html as lhtml

from nba.ingest.bbref import BASE, _num, _parse_player_table
from nba.ingest.http import Fetcher

log = logging.getLogger(__name__)
FOREVER = dt.date(2000, 1, 1)
COUNTS = ["g", "mp", "fg", "fga", "fg3", "fg3a", "ft", "fta", "orb", "drb", "ast", "stl", "blk", "tov", "pf", "pts"]
TEAM_SCHEMA = {"season": pl.Int64, "team_bbref": pl.Utf8, "w": pl.Float64, "l": pl.Float64,
               **{c: pl.Float64 for c in COUNTS}, **{f"opp_{c}": pl.Float64 for c in COUNTS if c != "g"}}

PREV_PLAYER = {"games": "g", "games_started": "gs", "mp_per_g": "mp_pg", "fg_per_g": "fg_pg",
               "fga_per_g": "fga_pg", "fg3_per_g": "fg3_pg", "fg3a_per_g": "fg3a_pg", "ft_per_g": "ft_pg",
               "fta_per_g": "fta_pg", "orb_per_g": "orb_pg", "drb_per_g": "drb_pg", "ast_per_g": "ast_pg",
               "stl_per_g": "stl_pg", "blk_per_g": "blk_pg", "tov_per_g": "tov_pg", "pts_per_g": "pts_pg",
               "age": "age"}


def _rows(doc, table_id: str) -> dict[str, dict[str, float | None]]:
    out = {}
    for tr in doc.xpath(f'//table[@id="{table_id}"]/tbody/tr[not(contains(@class,"thead"))]'):
        link = tr.xpath('.//*[@data-stat="team" or @data-stat="team_name"]//a/@href')
        if not link or "/teams/" not in link[0]:
            continue
        abbr = link[0].split("/teams/")[1].split("/")[0]
        out[abbr] = {c.get("data-stat"): _num(c.text_content().strip()) for c in tr.xpath("./td|./th")}
    return out


def _wins(doc) -> dict[str, tuple[float, float]]:
    """W/L per team: the advanced table, else any standings table on the page."""
    out: dict[str, tuple[float, float]] = {}
    for tid in ["advanced-team", *doc.xpath('//table[contains(@id,"standings")]/@id')]:
        for abbr, r in _rows(doc, tid).items():
            w = r.get("wins", r.get("w"))
            lo = r.get("losses", r.get("l"))
            if w is not None and lo is not None and abbr not in out:
                out[abbr] = (w, lo)
    return out


def parse_league_season(page: str, season: int) -> pl.DataFrame:
    """BBRef /leagues/NBA_<season>.html -> one row per team: W, L and season box totals for the team and its
    opponents (totals tables; per-game x games if a season page only has per-game tables)."""
    doc = lhtml.fromstring(page.replace("<!--", "").replace("-->", ""))
    tm, op = _rows(doc, "totals-team"), _rows(doc, "totals-opponent")
    scale = False
    if not tm:
        tm, op, scale = _rows(doc, "per_game-team"), _rows(doc, "per_game-opponent"), True
    wl = _wins(doc)
    recs = []
    for abbr, t in tm.items():
        o = op.get(abbr, {})
        g = t.get("g")
        k = g if scale and g else 1.0
        rec = {"season": season, "team_bbref": abbr, "w": wl.get(abbr, (None, None))[0],
               "l": wl.get(abbr, (None, None))[1], "g": g}
        for c in COUNTS:
            if c == "g":
                continue
            v, ov = t.get(c), o.get(f"opp_{c}")
            rec[c] = None if v is None else v * k
            rec[f"opp_{c}"] = None if ov is None else ov * k
        recs.append(rec)
    return pl.DataFrame(recs, schema=TEAM_SCHEMA)


def parse_prev_players(page: str, season: int) -> pl.DataFrame:
    """Last season's per-game table (one row per player, traded players: season total, last team)."""
    return _parse_player_table(page, "per_game_stats", PREV_PLAYER).with_columns(pl.lit(season).alias("season"))


def validate_team_seasons(df: pl.DataFrame, min_teams: int = 29) -> list[str]:
    """Problems that should stop the pull from being committed (empty list = fine)."""
    probs = []
    for (s,), g in df.group_by(["season"], maintain_order=True):
        if not min_teams <= g.height <= 30:
            probs.append(f"{s}: {g.height} teams")
        if g["w"].null_count() or g["fga"].null_count() or g["opp_fga"].null_count():
            probs.append(f"{s}: missing W/L or totals")
        elif abs(g["w"].sum() - g["l"].sum()) > 0.5:
            probs.append(f"{s}: wins {g['w'].sum()} != losses {g['l'].sum()}")
        elif abs(g["pts"].sum() - g["opp_pts"].sum()) > 1:
            probs.append(f"{s}: points {g['pts'].sum()} != opponent points {g['opp_pts'].sum()}")
    return probs


def pull(first: int, last: int, fetcher: Fetcher | None = None) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Team seasons first..last (BBRef season = the year it ends) + the player per-game table of `last`."""
    f = fetcher or Fetcher("bbref")
    frames = []
    for s in range(first, last + 1):
        url = f"{BASE}/leagues/NBA_{s}.html"
        page = f.cached("league", {"url": url}, FOREVER, lambda u=url: f.get(u).text, kind="text", immutable=True)
        df = parse_league_season(page, s)
        log.info("season %s: %d teams", s, df.height)
        frames.append(df)
    url = f"{BASE}/leagues/NBA_{last}_per_game.html"
    page = f.cached("per_game", {"url": url}, FOREVER, lambda: f.get(url).text, kind="text", immutable=True)
    return pl.concat(frames), parse_prev_players(page, last)


AGING_COLS = {"age": "age", "games": "g", "mp": "mp", "bpm": "bpm", "obpm": "obpm", "dbpm": "dbpm"}


def pull_aging(first: int, last: int, fetcher: Fetcher | None = None) -> pl.DataFrame:
    """Player seasons first..last from BBRef's advanced pages (cached forever): bbref_id, season, age, games,
    total minutes and BPM (total, offense, defense). Feeds the age curve (model/surplus.py::fit_aging).
    Traded players: the season-total row."""
    from nba.ingest.bbref import parse_advanced
    f = fetcher or Fetcher("bbref")
    frames = []
    for s in range(first, last + 1):
        url = f"{BASE}/leagues/NBA_{s}_advanced.html"
        page = f.cached("advanced", {"url": url}, FOREVER, lambda u=url: f.get(u).text, kind="text", immutable=True)
        df = parse_advanced(page).select("bbref_id", "name", *[pl.col(k).alias(v) for k, v in AGING_COLS.items()])
        log.info("aging season %s: %d players", s, df.height)
        frames.append(df.with_columns(season=pl.lit(s, pl.Int64)))
    return pl.concat(frames)
