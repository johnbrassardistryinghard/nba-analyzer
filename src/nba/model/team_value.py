"""What a player is worth to HIS team: the season simulated again with his minutes going to bench players.

Rating lost = the trade machine's value of a player (model/trade.py: net_per_impact x (impact - replacement) x
minutes / 48), taken off his team from today, or from his expected return if he is out (the simulation already has him
missing until then). Both runs use the same random draws, so the differences are the player, not luck. The same star
moves a contender's title odds far more than a lottery team's: that is the point.
"""

from __future__ import annotations

import datetime as dt

import polars as pl

from nba.config import TeamOutlook, Trade
from nba.model.sim import simulate
from nba.model.trade import _value


def without(adj: pl.DataFrame | None, team: str, lost: float, start: dt.date) -> pl.DataFrame:
    """The simulation's rating-change rows (team, date, level: in force until the team's next row) with `lost` points
    taken off `team` from `start` on."""
    schema = {"team": pl.Utf8, "date": pl.Date, "level": pl.Float64}
    base = adj.select("team", "date", pl.col("level").cast(pl.Float64)) if adj is not None and adj.height \
        else pl.DataFrame(schema=schema)
    mine = base.filter(pl.col("team") == team).sort("date")
    before = mine.filter(pl.col("date") <= start)
    level = float(before["level"][-1]) if before.height else 0.0
    later = mine.filter(pl.col("date") > start).with_columns(pl.col("level") - lost)
    return pl.concat([base.filter(pl.col("team") != team), before.filter(pl.col("date") < start),
                      pl.DataFrame({"team": [team], "date": [start], "level": [level - lost]}, schema=schema), later])


def value_to_team(players: pl.DataFrame, teams: pl.DataFrame, schedule: pl.DataFrame, outlook: TeamOutlook,
                  trade: Trade, *, top: int, sims: int, start: dt.date, adj: pl.DataFrame | None = None,
                  back: dict[int, dt.date] | None = None, **sim_kw) -> pl.DataFrame:
    """player_id, player_key, name, team, rtg_lost, wins_lost, playoff_lost, title_lost (percentage points) for the
    `top` players by rating lost. back: player_id -> expected return date of players who are out."""
    rows = [r | {"_v": _value(r, trade)} for r in players.drop_nulls(["player_id", "team", trade.impact_col])
            .iter_rows(named=True)]
    rows = sorted((r for r in rows if r["_v"] > 0), key=lambda r: -r["_v"])[:top]

    def run(a):
        t = simulate(teams, schedule, outlook, sims=sims, adj=a, start=start, **sim_kw).teams
        return {r["team"]: r for r in t.iter_rows(named=True)}
    base, out = run(adj), []
    for r in rows:
        day = max((back or {}).get(int(r["player_id"]), start), start)
        b, x = base[r["team"]], run(without(adj, r["team"], r["_v"], day))[r["team"]]
        out.append({"player_id": int(r["player_id"]), "player_key": r["player_key"], "name": r["name"],
                    "team": r["team"], "rtg_lost": r["_v"], "wins_lost": b["proj_w"] - x["proj_w"],
                    "playoff_lost": b["playoff_pct"] - x["playoff_pct"], "title_lost": b["title_pct"] - x["title_pct"],
                    "title_pct": b["title_pct"], "playoff_pct": b["playoff_pct"]})
    schema = {"player_id": pl.Int64, "player_key": pl.Utf8, "name": pl.Utf8, "team": pl.Utf8,
              **dict.fromkeys(("rtg_lost", "wins_lost", "playoff_lost", "title_lost", "title_pct", "playoff_pct"),
                              pl.Float64)}
    return pl.DataFrame(out, schema=schema)
