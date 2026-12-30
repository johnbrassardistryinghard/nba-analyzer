"""Moneyball "Player values" for one day: this season's worth (model/money.py), the whole contract
(model/contract_value.py on model/projection.py), the market price (model/market.py) and value to his team
(snapshots/<date>/to_team.parquet). Files in, one table out; the math lives in those modules.

Contracts: snapshots/<date>/contracts.parquet, one row per player and paying team (y1..y6, o1..o6). A day whose
contracts page failed uses the newest earlier file."""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl

from nba import paths
from nba.config import Season, load_season

CONTRACT_COLS = ["player_id", "bbref_id", "name", "team", "remain_gtd", "dead", "two_teams",
                 *[f"y{i}" for i in range(1, 7)], *[f"o{i}" for i in range(1, 7)]]


def _ref(name: str) -> pl.DataFrame:
    return pl.read_parquet(paths.root() / "data" / "ref" / name)


def crosswalk() -> pl.DataFrame:
    return _ref("crosswalk_bbref.parquet").select("bbref_id", pl.col("player_id").cast(pl.Int64)).unique("bbref_id")


def contracts_table(raw: pl.DataFrame, xw: pl.DataFrame, team_codes: pl.DataFrame) -> pl.DataFrame:
    """The contracts source table with our team codes and player ids, ready to store. team_codes: team, bbref."""
    return (raw.join(xw.select("bbref_id", pl.col("player_id").cast(pl.Int64)).drop_nulls().unique("bbref_id"),
                     on="bbref_id", how="left")
            .join(team_codes.select("team", pl.col("bbref").alias("team_bbref")), on="team_bbref", how="left")
            .select(CONTRACT_COLS))


def load_contracts(date: dt.date) -> tuple[pl.DataFrame, dt.date] | None:
    """The day's contracts, else the newest earlier day's, with the day they are from."""
    files = [f for f in sorted(paths.snapshots_dir().glob("*/contracts.parquet")) if f.parent.name <= date.isoformat()]
    return (pl.read_parquet(files[-1]), dt.date.fromisoformat(files[-1].parent.name)) if files else None


def history(cfg: Season) -> pl.DataFrame:
    """bbref_id, m1, r1, m2, r2 (the last two seasons' minutes and BPM, 82-game scale) and first (first season on
    file, 2005 or later)."""
    from nba.model.projection import season_rows
    rows = season_rows(_ref("player_seasons.parquet"), cfg.moneyball.war_per_vorp)
    out = rows.group_by("bbref_id").agg(pl.col("season").min().alias("first"))
    for j in (1, 2):
        out = out.join(rows.filter(pl.col("season") == cfg.bbref_year - j).select(
            "bbref_id", pl.col("m").alias(f"m{j}"), pl.col("bpm").alias(f"r{j}")), on="bbref_id", how="left")
    return out


def _np(p: pl.DataFrame, col: str) -> np.ndarray:
    return p[col].cast(pl.Float64).fill_null(np.nan).to_numpy().astype(float)


def projections(p: pl.DataFrame, fit: dict, cfg: Season) -> tuple[pl.DataFrame, np.ndarray, np.ndarray, dict]:
    """(players with an impact rating, projected WAR, its spread: players x horizons, info). This season's rating is
    the impact blend put on the BPM scale and the result is put back, so projected wins are in war_pace's units; its
    minutes count as played for the rating and at pace for the minutes. A player on pace for fewer minutes than any
    season the projection learned from (contract_value.min_minutes) gets none."""
    from nba.model.projection import predict_impact, spread, to_bpm_scale
    on_pace = pl.col("total_min") * cfg.regular_season_games / pl.col("team_games") >= cfg.contract_value.min_minutes
    p = p.filter(pl.col("impact_ensemble").is_not_null() & on_pace & pl.col("age").is_not_null())
    mins, imp = _np(p, "total_min"), _np(p, "impact_ensemble")
    a, b = to_bpm_scale(imp, _np(p, "bpm") if "bpm" in p.columns else np.full(p.height, np.nan), mins,
                        cfg.contract_value.min_minutes)
    pace = mins * cfg.regular_season_games / _np(p, "team_games")
    m = np.c_[pace, np.nan_to_num(_np(p, "m1")), np.nan_to_num(_np(p, "m2"))]
    r = np.c_[a + b * imp, np.nan_to_num(_np(p, "r1")), np.nan_to_num(_np(p, "r2"))]
    war = predict_impact(m, r, _np(p, "age"), fit | {"blend_m0": mins}, (a, b))
    return p, war, spread(war, fit), {"scale": (a, b)}


def _prev_box() -> pl.DataFrame:
    """Last season's per-game box score with player ids, in model/market.py's column names."""
    return _ref("players_prev_season.parquet").join(crosswalk(), on="bbref_id").select(
        "player_id", "bbref_id", pl.col("pts_pg"), (pl.col("orb_pg") + pl.col("drb_pg")).alias("reb_pg"), "ast_pg",
        "blk_pg", "stl_pg", pl.col("mp_pg").alias("mpg"), pl.col("g").alias("games"), pl.col("age")).unique("player_id")


def market_training(date: dt.date, cfg: Season) -> pl.DataFrame:
    """Last season's box score and age, years in the league and this season's salary as a share of the cap, for
    players past their rookie-scale deal and paid by one team."""
    from nba.model.surplus import contract_type
    cv, wd = cfg.contract_value, cfg.win_drivers
    p = pl.read_parquet(paths.snapshots_dir() / date.isoformat() / "players.parquet").with_columns(
        pl.col("player_id").cast(pl.Int64))
    contracts, _ = load_contracts(date)
    one = contracts.filter(~pl.col("two_teams"))["player_id"].drop_nulls().to_list()
    p = contract_type(p, cfg.bbref_year, wd.rookie_scale_seasons, wd.surplus_min_deal_max).filter(
        pl.col("sv_deal").is_in(["veteran", "minimum"]) & pl.col("player_id").is_in(one))
    d = _prev_box().filter(pl.col("mpg") * pl.col("games") >= cv.market_min_minutes).join(
        p.select("player_id", "name", "salary", "draft_year"), on="player_id").join(
        history(cfg).select("bbref_id", "first"), on="bbref_id", how="left")
    return d.with_columns(share=pl.col("salary") / cv.cap_lines[cfg.bbref_year].cap, years=_years(cfg)).drop_nulls(
        ["share", "age"]).sort("player_id")


def _years(cfg: Season) -> pl.Expr:
    """Seasons in the league before this one: from his first season on file, or his draft year when that is earlier
    (the file starts in 2004-05)."""
    start = pl.min_horizontal(pl.col("first").cast(pl.Float64), pl.col("draft_year").cast(pl.Float64) + 1)
    return (cfg.bbref_year - start).fill_null(0)


def market_prices(p: pl.DataFrame, fit: dict, cfg: Season) -> pl.DataFrame:
    """player_id, market_usd: today's going rate from this season's and last season's box score."""
    from nba.model.market import BOX, blend_seasons, predict_market
    cv = cfg.contract_value
    cur = p.select("player_id", *[c for c in BOX if c != "games"], pl.col("gp").alias("games"), "team_games")
    b = blend_seasons(cur, _prev_box().drop("bbref_id", "age"), *cfg.win_drivers.surplus_season_weights,
                      cfg.regular_season_games).join(
        p.select("player_id", "age", "first", "draft_year").with_columns(years=_years(cfg)), on="player_id")
    cap = cv.cap_lines[cfg.bbref_year].cap
    x = predict_market(b, fit, cfg.moneyball.min_salary / cap, cv.max_share) * cap
    return b.select("player_id").with_columns(pl.Series("market_usd", x).fill_nan(None))


def anchor(to_team: pl.DataFrame, sim: pl.DataFrame) -> pl.DataFrame:
    """to_team (model/team_value.py) on the Season Outlook's own odds, so both pages show one number for a team: its
    odds with him are the Outlook's, and without him they fall by the same ratio as in the smaller simulation.
    Returns player_id, rtg_lost, wins_lost, title_with, title_lost, playoff_with, playoff_lost."""
    d = to_team.rename({"title_pct": "_t", "playoff_pct": "_p"}).join(
        sim.select("team", pl.col("title_pct").alias("title_with"), pl.col("playoff_pct").alias("playoff_with")),
        on="team")

    def lost(col: str, base: str, now: str) -> pl.Expr:
        return pl.when(pl.col(base) > 0).then(pl.col(now) * pl.col(col) / pl.col(base)).otherwise(0.0).alias(col)
    return d.select("player_id", "rtg_lost", "wins_lost", "title_with", lost("title_lost", "_t", "title_with"),
                    "playoff_with", lost("playoff_lost", "_p", "playoff_with"))


def player_values(players: pl.DataFrame, contracts: pl.DataFrame, conf: dict, cfg: Season | None = None,
                  to_team: pl.DataFrame | None = None) -> tuple[pl.DataFrame, dict[int, list[dict]], dict]:
    """(players + contract_total, contract_lo, contract_hi, years_left, market_usd, value to his team, sv_deal;
    player_id -> the contract season by season; info). conf = config/win_drivers.yaml with `projection` and
    `market_price`."""
    from nba.model.contract_value import cap_growth, draws, value_contract
    from nba.model.money import market_rate
    from nba.model.surplus import contract_type
    cfg = cfg or load_season()
    cv = cfg.contract_value
    p = players.with_columns(pl.col("player_id").cast(pl.Int64))
    p = p.drop("bbref_id", "first", "m1", "m2", "r1", "r2", strict=False).join(
        crosswalk().unique("player_id"), on="player_id", how="left").join(history(cfg), on="bbref_id", how="left")
    dead = np.nan_to_num(_np(p, "dead_salary")) if "dead_salary" in p.columns else 0.0
    rate = market_rate(_np(p, "salary") + dead, _np(p, "war_pace"), cfg.moneyball)
    fit = conf["projection"]
    q, war, sd, info = projections(p, fit, cfg)
    growth = cap_growth({y: v.cap for y, v in cv.cap_lines.items()}, cfg.bbref_year, 1 + fit_years(fit), cv.cap_growth)
    corr = np.array(fit["corr"])
    z = draws(cv.draws, corr, cv.seed)
    deals = {r["player_id"]: r for r in contracts.filter(~pl.col("dead") & pl.col("player_id").is_not_null()
                                                         & pl.col("y1").is_not_null()).iter_rows(named=True)}
    rows, seasons = [], {}
    for i, r in enumerate(q.iter_rows(named=True)):
        d = deals.get(r["player_id"])
        if d is None or r["war_pace"] is None or not r["team_games"]:
            continue
        sal, opt = [d[f"y{j}"] for j in range(1, 7)], [d[f"o{j}"] for j in range(1, 7)]
        v = value_contract(r["war_pace"], war[i], sd[i], sal, opt, growth, corr=corr, z=z, usd_per_war=rate,
                           left=max(1 - r["team_games"] / cfg.regular_season_games, 0.0),
                           min_salary=cfg.moneyball.min_salary)
        for s in v["seasons"]:
            s["war"] = r["war_pace"] if s["h"] == 0 else float(war[i, s["h"] - 1])
            s["salary"] = float(sal[s["h"]])
        seasons[r["player_id"]] = v["seasons"]
        rows.append({"player_id": r["player_id"], "contract_total": v["total"], "contract_lo": v["lo"],
                     "contract_hi": v["hi"], "years_left": len(v["seasons"]), "war_next": float(war[i, 0])})
    schema = {"player_id": pl.Int64, "contract_total": pl.Float64, "contract_lo": pl.Float64,
              "contract_hi": pl.Float64, "years_left": pl.Int64, "war_next": pl.Float64}
    p = p.join(pl.DataFrame(rows, schema=schema), on="player_id", how="left")
    if conf.get("market_price"):
        p = p.join(market_prices(p, conf["market_price"], cfg), on="player_id", how="left")
    else:
        p = p.with_columns(market_usd=pl.lit(None, pl.Float64))
    lost = ["rtg_lost", "wins_lost", "playoff_lost", "title_lost", "title_with", "playoff_with"]
    if to_team is not None and to_team.height:
        p = p.join(to_team.select("player_id", *lost), on="player_id", how="left")
    else:
        p = p.with_columns(pl.lit(None, pl.Float64).alias(c) for c in lost)
    if cfg.win_drivers is not None:
        p = contract_type(p, cfg.bbref_year, cfg.win_drivers.rookie_scale_seasons, cfg.win_drivers.surplus_min_deal_max)
    return p, seasons, info | {"usd_per_war": rate, "growth": growth, "seasons": [cfg.bbref_year + h for h in range(6)]}


def fit_years(fit: dict) -> int:
    return len(fit["horizons"])


def load_day(date: dt.date, players: pl.DataFrame) -> dict | None:
    """Everything the site shows for `date`, or None when the contracts or the fitted models are missing."""
    from nba.model.contract_value import cap_sheet
    from nba.model.wins_data import load_conf
    cfg, conf, got = load_season(), load_conf(), load_contracts(date)
    if cfg.contract_value is None or cfg.moneyball is None or got is None or "projection" not in conf:
        return None
    contracts, day = got
    snap = paths.snapshots_dir() / date.isoformat()
    to_team = None
    if (snap / "to_team.parquet").exists() and (snap / "sim.parquet").exists():
        to_team = anchor(pl.read_parquet(snap / "to_team.parquet"), pl.read_parquet(snap / "sim.parquet"))
    p, seasons, info = player_values(players, contracts, conf, cfg, to_team)
    lines = {y: v.model_dump() for y, v in cfg.contract_value.cap_lines.items()}
    sheet = cap_sheet(contracts.drop_nulls("team"), lines, cfg.bbref_year, cfg.contract_value.cap_growth)
    return {"players": p, "seasons": seasons, "contracts": contracts, "contracts_day": day, "sheet": sheet,
            "info": info, "fit": conf["projection"], "market": conf.get("market_price")}
