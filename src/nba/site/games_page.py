"""Games page payload (docs/data/games.js): today's slate, injuries, player props, matchup-tool inputs, track record.

Everything here is read from the snapshot (games/injuries/props.parquet frozen before tip-off by the daily update)
or recomputed from the snapshot's team table, so a rebuild never changes a stored prediction.
"""

from __future__ import annotations

import datetime as dt
import json
import math

import polars as pl

from nba import paths
from nba.config import load_season, load_weights
from nba.site import brand


def _n(v, nd: int = 3):
    if v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v))):
        return None
    return round(float(v), nd) if isinstance(v, float) else v


def _read(d: dt.date, kind: str) -> pl.DataFrame | None:
    f = paths.snapshots_dir() / d.isoformat() / f"{kind}.parquet"
    return pl.read_parquet(f) if f.exists() else None


def track(d: dt.date) -> dict | None:
    """Stored pre-game predictions (every snapshot through d) scored against cdn.nba.com final scores."""
    from nba.clean.snapshot import read_history
    from nba.ingest.http import Fetcher
    from nba.ingest.nba_live import NbaLiveSource
    from nba.model.games import track_record
    stored = read_history("games", d)
    if stored.height == 0:
        return None
    try:
        sched = NbaLiveSource(Fetcher("nba_live")).fetch(dt.date.today())["schedule"]
    except Exception as exc:  # cloud or offline: no record today
        print(f"games: no schedule for the track record ({exc})")
        return None
    return track_record(stored, sched)


def backtest_summary() -> dict | None:
    f = paths.root() / "reports" / "games.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def _strength_roster(D) -> pl.DataFrame | None:
    """The healthy roster behind roster_rtg for this snapshot (None when team_strength is off or fails)."""
    from nba.pipeline import strength_roster
    through = dt.date.fromisoformat(str(D["meta"].get("stats_through", D["date"] - dt.timedelta(days=1)))[:10])
    try:
        return strength_roster(D["players"], through)
    except Exception as exc:  # never break the page: fall back to the value rule
        print(f"games: no strength roster ({exc})")
        return None


def games_payload(D) -> dict | None:
    from nba.model.games import team_inputs
    season = load_season()
    cfg, trade = season.live_games(), season.trade
    if cfg is None or trade is None:
        return None
    outlook = load_weights().team_outlook
    d = D["date"]
    T, lg = team_inputs(D["teams"], outlook, cfg)
    names = {r["team"]: r.get("name") for r in D["teams"].iter_rows(named=True)}
    teams = {t: {"rating": _n(v["rating"]), "k": _n(v["k"], 4), "ortg": _n(v["ortg"]), "drtg": _n(v["drtg"]),
                 "pace": _n(v["pace"]), "games": v["games"], "name": names.get(t)} for t, v in T.items()}
    sroster = _strength_roster(D)
    if sroster is not None:   # team_strength on: roster strength (projected minutes x player impact)
        info = D["players"].select("player_key", "player_id", "name", "gp")
        p = sroster.drop("player_id", "name", strict=False).join(info, on="player_key", how="left") \
            .filter(pl.col("team").is_in(list(T)))
        roster = [{"k": r["player_key"], "id": r.get("player_id"), "n": r.get("name") or r["player_key"],
                   "t": r["team"], "mpg": _n(r.get("pm"), 1), "gp": r.get("gp"), "x": _n(r.get("x"))}
                  for r in p.sort("pm", descending=True, nulls_last=True).iter_rows(named=True)]
    else:
        p = D["players"].filter(pl.col("team").is_in(list(T)) & (pl.col("mpg").fill_null(0) > 0))
        roster = [{"k": r["player_key"], "id": r.get("player_id"), "n": r["name"], "t": r["team"],
                   "mpg": _n(r.get("mpg"), 1), "gp": r.get("gp"), "x": _n(r.get(trade.impact_col))}
                  for r in p.sort("mpg", descending=True).iter_rows(named=True)]
    ts = season.team_strength
    strength_c = {"mode": "strength", "w": ts.w_players, "unk": ts.unknown_impact, "dmin": ts.default_min} \
        if sroster is not None else {"mode": "value"}

    games = _read(d, "games")
    inj = _read(d, "injuries")
    props = _read(d, "props")
    slate = []
    if games is not None:
        for g in games.iter_rows(named=True):
            slate.append({"id": g["game_id"], "h": g["home"], "a": g["away"], "start": g.get("start"),
                          "p": _n(g["p_home"]), "ph": _n(g.get("p_home_healthy")), "spread": _n(g["spread"], 1),
                          "total": _n(g["total"], 1), "sh": _n(g["pts_home"], 1), "sa": _n(g["pts_away"], 1),
                          "b2bh": g["b2b_home"], "b2ba": g["b2b_away"], "adjh": _n(g["adj_home"], 2),
                          "adja": _n(g["adj_away"], 2),
                          "mkt": None if g.get("mkt_spread") is None and g.get("mkt_total") is None else
                          {"spread": _n(g.get("mkt_spread"), 1), "total": _n(g.get("mkt_total"), 1),
                           "p": _n(g.get("mkt_p_home")), "src": g.get("provider")}})
    injuries = {}
    if inj is not None:
        for r in inj.sort("cost", descending=True, nulls_last=True).iter_rows(named=True):
            injuries.setdefault(r["team"], []).append({"n": r["name"], "s": r["status"], "out": r["is_out"],
                                                       "k": r.get("player_key"), "c": _n(r.get("cost"), 2)})
    prop_rows = []
    exact = True
    if props is not None:
        exact = bool(props["exact"].all()) if "exact" in props.columns else True
        for r in props.sort("pra", descending=True, nulls_last=True).iter_rows(named=True):
            row = {"id": r["player_id"], "k": r.get("player_key"), "n": r.get("name"), "t": r["team"],
                   "g": r.get("game_id"), "min": _n(r["min"], 1)}
            for s in ("pts", "reb", "ast", "fg3m", "pra"):
                row[s] = [_n(r.get(s), 2), r.get(f"{s}_lo"), r.get(f"{s}_hi"), _n(r.get(f"avg_{s}"), 1)]
            prop_rows.append(row)
    return {
        "date": d.isoformat(), "through": str(D["meta"].get("stats_through", ""))[:10], "slate": slate,
        "injuries": injuries, "props": prop_rows, "exact": exact, "teams": teams,
        "lg": {"ortg": _n(lg["ortg"]), "pace": _n(lg["pace"])}, "roster": roster,
        "C": {"sd": cfg.margin_sd, "hca": outlook.home_court_points, "b2b": cfg.b2b_points,
              "repl": trade.replacement_impact, "slope": trade.net_per_impact, "disp": cfg.dispersion,
              "interval": cfg.interval, "market": cfg.market, **strength_c},
        "logos": {t: brand.logo_url(t) for t in T}, "colors": {t: brand.team_color(t) for t in T},
        "record": track(d), "backtest": backtest_summary(),
    }
