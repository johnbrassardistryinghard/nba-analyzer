"""Player-based team strength (M2) and its blend with the game-results rating (M1, model/ratings.py).

For a game on date d (everything from before d):
    proj_min_i = mean minutes over player i's last `recent_games` available games (a coach's-decision DNP counts
                 as 0 minutes; games he missed injured or inactive do not count)
    S(team)    = 5 x sum_i x_i m_i / sum_i m_i      over the players who play (minutes scaled to 240)
                 x = impact per 100 on the floor (mRAPM: this season's ridge with last season's RAPM as prior)
                 unknown impact -> unknown_impact, unknown minutes -> default_min
    roster     = players whose latest team is the team and who appeared within `roster_days` (the healthy view)
The live team rating is a blend fitted walk-forward on this season's games:
    game_rtg   = w_results x M1 + w_players x (S_roster - league mean S_roster)
and on the Games page a player ruled out costs w_players x (S(roster without him) - S(roster)): his minutes go to
his teammates in proportion to theirs. static/games_core.js mirrors team_strength / absence_change.

`backtest_rows` rebuilds both for every final game of the season (mRAPM refit each day from the committed stints)
and `blend_walk_forward` fits the blend on earlier days only; `nba games strength` -> reports/team_strength.md.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Iterable

import numpy as np
import polars as pl

from nba.config import TeamStrength


def _ok(v) -> bool:
    return v is not None and not (isinstance(v, float) and math.isnan(v))


def available_rows(box_players: pl.DataFrame, cfg: TeamStrength) -> pl.DataFrame:
    """Box rows that count for projected minutes: played, or sat by the coach (0 minutes). NBA ids only."""
    return box_players.filter(pl.col("player_id").is_not_null()).with_columns(
        pl.col("min").fill_null(0).cast(pl.Float64)).filter(
        (pl.col("min") > 0) | pl.col("reason").is_in(cfg.zero_minute_reasons).fill_null(False))


def project_minutes(box_players: pl.DataFrame, as_of: dt.date, cfg: TeamStrength) -> pl.DataFrame:
    """player_id, team (latest), proj_min, last_date from box rows before `as_of`."""
    h = available_rows(box_players.filter(pl.col("game_date") < as_of), cfg).sort(["game_date", "game_id"])
    return h.group_by("player_id").agg(
        pl.col("team").last(), pl.col("min").tail(cfg.recent_games).mean().alias("proj_min"),
        pl.col("game_date").last().alias("last_date"))


def rosters(proj: pl.DataFrame, as_of: dt.date, cfg: TeamStrength) -> dict[str, list[int]]:
    """{team: player_ids} of players who appeared within roster_days before `as_of` (latest team)."""
    r = proj.filter(pl.col("last_date") >= as_of - dt.timedelta(days=cfg.roster_days))
    out: dict[str, list[int]] = {}
    for t, pid in zip(r["team"].to_list(), r["player_id"].to_list(), strict=True):
        out.setdefault(t, []).append(pid)
    return out


def team_strength(impact: Iterable, minutes: Iterable, cfg: TeamStrength) -> float:
    """5 x minutes-weighted mean impact (minutes scaled to 240 on the floor); 0 with no minutes at all."""
    sx = sm = 0.0
    for x, m in zip(impact, minutes, strict=True):
        m = float(m) if _ok(m) else cfg.default_min
        x = float(x) if _ok(x) else cfg.unknown_impact
        sx += x * m
        sm += m
    return 5.0 * sx / sm if sm > 0 else 0.0


def strength_of(ids: Iterable[int], impact: dict, minutes: dict, cfg: TeamStrength) -> float:
    ids = list(ids)
    return team_strength([impact.get(i) for i in ids], [minutes.get(i) for i in ids], cfg)


def absence_change(roster: list[dict], out: set, cfg: TeamStrength, w: float) -> float:
    """w x (S without the players in `out` - S with everyone). roster rows: {k, x, pm}."""
    if not roster:
        return 0.0
    full = team_strength([r.get("x") for r in roster], [r.get("pm") for r in roster], cfg)
    left = [r for r in roster if r["k"] not in out]
    rest = team_strength([r.get("x") for r in left], [r.get("pm") for r in left], cfg) if left else full
    return w * (rest - full)


def strength_absences(roster: pl.DataFrame, out_keys: list[str], cfg: TeamStrength
                      ) -> tuple[dict[str, float], dict[str, float]]:
    """({team: rating change}, {player_key: his cost alone}) for players ruled out (Games page, blend on).
    roster: live_strength's player frame (player_key, team, x, pm)."""
    adj: dict[str, float] = {}
    cost: dict[str, float] = {}
    out = set(out_keys)
    for (team,), grp in roster.group_by("team"):
        rows = [{"k": r["player_key"], "x": r["x"], "pm": r["pm"]} for r in grp.iter_rows(named=True)]
        mine = out & {r["k"] for r in rows}
        if not mine:
            continue
        adj[team] = absence_change(rows, mine, cfg, cfg.w_players)
        for k in mine:
            cost[k] = -absence_change(rows, {k}, cfg, cfg.w_players)
    return adj, cost


def impact_map(players: pl.DataFrame, cfg: TeamStrength) -> dict[int, float]:
    """player_id -> impact (cfg.impact_col, else cfg.fallback_col) from a snapshot's players."""
    cols = [c for c in (cfg.impact_col, cfg.fallback_col) if c in players.columns]
    if not cols:
        return {}
    p = players.filter(pl.col("player_id").is_not_null()).select(
        pl.col("player_id").cast(pl.Int64), pl.coalesce(cols).alias("x")).drop_nulls()
    return dict(zip(p["player_id"].to_list(), p["x"].to_list(), strict=True))


def live_strength(players: pl.DataFrame, box_players: pl.DataFrame, through: dt.date, teams: list[str],
                  cfg: TeamStrength) -> tuple[dict[str, float], pl.DataFrame]:
    """({team: roster rating, centred on the league mean}, roster players: player_id, player_key, name, team, x, pm)
    with stats through `through` (as of the next day)."""
    as_of = through + dt.timedelta(days=1)
    proj = project_minutes(box_players, as_of, cfg)
    ros = rosters(proj, as_of, cfg)
    x = impact_map(players, cfg)
    pm = dict(zip(proj["player_id"].to_list(), proj["proj_min"].to_list(), strict=True))
    raw = {t: strength_of(ros.get(t, []), x, pm, cfg) for t in teams}
    mean = float(np.mean(list(raw.values()))) if raw else 0.0
    keys = players.filter(pl.col("player_id").is_not_null()).select(
        pl.col("player_id").cast(pl.Int64), "player_key", "name")
    rows = [{"player_id": int(i), "team": t, "x": x.get(i), "pm": pm.get(i)} for t in teams for i in ros.get(t, [])]
    frame = pl.DataFrame(rows, schema={"player_id": pl.Int64, "team": pl.Utf8, "x": pl.Float64, "pm": pl.Float64})
    frame = frame.join(keys, on="player_id", how="left").with_columns(
        pl.coalesce("player_key", pl.format("id{}", "player_id")).alias("player_key"))
    return {t: v - mean for t, v in raw.items()}, frame.sort(["team", "pm"], descending=[False, True])


def return_schedule(rosters_now: dict[str, list[int]], injuries: pl.DataFrame, minutes: dict[int, float],
                    impact: dict[int, float], as_of: dt.date, season_end: dt.date, cfg: TeamStrength,
                    out_statuses: Iterable[str], *, outs: bool = True, returns: bool = True
                    ) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Roster strength through the rest of the season from ESPN's expected return dates (season sim v2).

    injuries: team, player_id, status, return_date (one row per listed player). With R = the healthy roster
    (`rosters`), a player listed out (status in out_statuses, return date known):
      - on R: out until his return date (a date already past counts as back tomorrow);
      - not on R (absent longer than roster_days) with minutes on record: joins on his return date (a past date is
        ignored: no sign he is coming back).
    Return dates after season_end never come. outs / returns switch either half off (backtest diagnostics). Returns
      adj      team, date, level  = w_players x (S(players available that day) - S(R)), one row per change date
               (the sim's `adj`; teams with nothing listed have no rows)
      players  player_id, team, return_date, delta = w_players x his own effect (out: S(R - him) - S(R) < 0 while out;
               returning: S(R + him) - S(R))"""
    inj = injuries.filter(pl.col("player_id").is_not_null() & pl.col("status").is_in(list(out_statuses))
                          & pl.col("return_date").is_not_null())
    on_team = {pid: t for t, ids in rosters_now.items() for pid in ids}
    tomorrow = as_of + dt.timedelta(days=1)
    events: dict[str, list[tuple[int, dt.date, bool]]] = {}       # team -> (player, return date, on roster now)
    for t_inj, pid, rd in inj.select("team", "player_id", "return_date").iter_rows():
        pid = int(pid)
        if pid in on_team:
            if outs:
                events.setdefault(on_team[pid], []).append((pid, max(rd, tomorrow), True))
        elif returns and minutes.get(pid) is not None and as_of < rd <= season_end:
            events.setdefault(t_inj, []).append((pid, rd, False))
    w = cfg.w_players
    adj_rows, player_rows = [], []
    for team, ev in sorted(events.items()):
        base_ids = list(rosters_now.get(team, []))
        base = strength_of(base_ids, impact, minutes, cfg)
        dates = sorted({as_of} | {rd for _, rd, _ in ev if rd <= season_end})
        for c in dates:
            gone = {p for p, rd, now in ev if now and rd > c}
            back = [p for p, rd, now in ev if not now and rd <= c]
            ids = [i for i in base_ids if i not in gone] + back
            lvl = w * (strength_of(ids, impact, minutes, cfg) - base) if ids else 0.0
            adj_rows.append({"team": team, "date": c, "level": lvl})
        for p_id, rd, now in ev:
            ids = [i for i in base_ids if i != p_id] if now else [*base_ids, p_id]
            d = w * (strength_of(ids, impact, minutes, cfg) - base) if ids else 0.0
            player_rows.append({"player_id": p_id, "team": team, "return_date": rd, "on_roster": now, "delta": d})
    adj = pl.DataFrame(adj_rows, schema={"team": pl.Utf8, "date": pl.Date, "level": pl.Float64})
    players = pl.DataFrame(player_rows, schema={"player_id": pl.Int64, "team": pl.Utf8, "return_date": pl.Date,
                                                "on_roster": pl.Boolean, "delta": pl.Float64})
    return adj, players


# ---------------------------------------------------------------- backtest (nba games strength)

def blend_walk_forward(X: np.ndarray, y: np.ndarray, dates: list, prior: tuple[float, ...], k: float
                       ) -> tuple[np.ndarray, np.ndarray]:
    """Predict each row from a ridge fitted on rows of earlier dates only, shrunk toward `prior` by k rows' worth:
        s = mean(X_train^2),  b = (X'X + k s I)^-1 (X'y + k s prior)
    Rows on the first date use the prior. Returns (predictions, weights fitted on every row)."""
    b0 = np.asarray(prior, dtype=float)
    dates = list(dates)

    def fit(sel: np.ndarray) -> np.ndarray:
        if not sel.any():
            return b0
        Xt, yt = X[sel], y[sel]
        s = float(np.mean(Xt ** 2)) or 1.0
        return np.linalg.solve(Xt.T @ Xt + k * s * np.eye(X.shape[1]), Xt.T @ yt + k * s * b0)
    pred = np.zeros(len(y))
    d_arr = np.array(dates)
    for d in sorted(set(dates)):
        rows = d_arr == d
        pred[rows] = X[rows] @ fit(d_arr < d)
    return pred, fit(np.ones(len(y), dtype=bool))


def backtest_rows(games: pl.DataFrame, box_players: pl.DataFrame, rate, impact_on, cfg: TeamStrength,
                  days: list[dt.date] | None = None) -> pl.DataFrame:
    """One row per final game (from the second game day): M1 rating gap, roster-strength gaps (players who took the
    floor = 'avail', healthy roster = 'roster'), league pace, back-to-back difference, margin.
    rate(d) -> ratings.Fit (M1 before d); impact_on(d) -> {player_id: impact} from data before d."""
    played = box_players.filter(pl.col("player_id").is_not_null() & (pl.col("min").fill_null(0) > 0))
    by_game: dict[tuple[str, str], list[int]] = {}
    for gid, t, pid in played.select("game_id", "team", "player_id").iter_rows():
        by_game.setdefault((gid, t), []).append(pid)
    days = days or sorted(games["game_date"].unique().to_list())[1:]
    rows = []
    for d in days:
        f1 = rate(d)
        x = impact_on(d)
        proj = project_minutes(box_players, d, cfg)
        pm = dict(zip(proj["player_id"].to_list(), proj["proj_min"].to_list(), strict=True))
        ros = rosters(proj, d, cfg)
        for g in games.filter(pl.col("game_date") == d).iter_rows(named=True):
            h, a = g["home"], g["away"]
            av = {s: strength_of(by_game.get((g["game_id"], s), []), x, pm, cfg) for s in (h, a)}
            ro = {s: strength_of(ros.get(s, []), x, pm, cfg) for s in (h, a)}
            rows.append({"game_id": g["game_id"], "game_date": d, "home": h, "away": a, "margin": g["margin"],
                         "pace": f1.pace, "b2b_diff": float(g["b2b_home"]) - float(g["b2b_away"]),
                         "m1": f1.ratings[h] - f1.ratings[a], "s_avail": av[h] - av[a], "s_roster": ro[h] - ro[a]})
    return pl.DataFrame(rows)
