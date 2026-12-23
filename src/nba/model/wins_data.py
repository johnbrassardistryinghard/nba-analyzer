"""Win-driver models: loading and assembly (file I/O). The math lives in win_drivers, factor_value, player_formula
and surplus; this module reads the committed ref files, the frozen config/win_drivers.yaml and snapshots, and puts
them together for the `nba wins` commands and the Money page."""

from __future__ import annotations

import datetime as dt

import polars as pl
import yaml

from nba import paths


def team_seasons_path():
    return paths.root() / "data" / "ref" / "team_seasons.parquet"

def prev_players_path():
    return paths.root() / "data" / "ref" / "players_prev_season.parquet"

def win_drivers_cfg_path():
    return paths.root() / "config" / "win_drivers.yaml"

def player_seasons_path():
    return paths.root() / "data" / "ref" / "player_seasons.parquet"

def load_history() -> pl.DataFrame:
    from nba.model.win_drivers import league_relative, team_factors
    return league_relative(team_factors(pl.read_parquet(team_seasons_path())))

def load_model():
    import yaml

    from nba.model.win_drivers import from_config
    p = win_drivers_cfg_path()
    return from_config(yaml.safe_load(p.read_text(encoding="utf-8"))) if p.exists() else None

def load_formula() -> dict | None:
    """The frozen player formula (config/win_drivers.yaml `player_formula`), or None before `nba wins formula`."""
    import yaml
    p = win_drivers_cfg_path()
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("player_formula") if p.exists() else None

def load_surplus() -> dict | None:
    p = win_drivers_cfg_path()
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("surplus") if p.exists() else None

def prev_season_table(f: dict) -> pl.DataFrame:
    """Last season's formula rating per player (model/surplus.py::prev_ratings) from the committed ref files."""
    from nba.model.surplus import prev_ratings, prev_totals
    ref = paths.root() / "data" / "ref"
    tot = prev_totals(pl.read_parquet(prev_players_path()), pl.read_parquet(ref / "crosswalk_bbref.parquet"))
    rp = pl.read_parquet(ref / "rapm_prior.parquet") if (ref / "rapm_prior.parquet").exists() else None
    return prev_ratings(tot, rp, f)

def surplus_base(fi: dict, m, sv: dict | None) -> dict:
    """Our model's parameters for model/surplus.py::value (season weights from season.yaml, k/r0/age curve frozen)."""
    from nba.config import load_season
    cfg = load_season()
    wd = cfg.win_drivers
    return {"w_cur": wd.surplus_season_weights[0], "w_prev": wd.surplus_season_weights[1],
            "k": sv["k"] if sv else 0.0, "r0": sv["r0"] if sv else 0.0, "curve": (sv or {}).get("aging"),
            "def_scale": 1.0, "wins_per_point": m.wins_per_point, "replacement": fi["replacement"],
            "min_salary": cfg.moneyball.min_salary, "usd_per_win": fi["usd_per_win"]}

def add_surplus(p: pl.DataFrame, f: dict, fi: dict, m, sv: dict) -> tuple[pl.DataFrame, dict]:
    """Snapshot players + last season's rating, two-season age-adjusted value, deal type, wins each season."""
    from nba.config import load_season
    from nba.model.surplus import contract_type, season_wins, value
    cfg = load_season()
    wd = cfg.win_drivers
    prev = prev_season_table(f)
    p = p.drop(["min_prev", "off_prev", "def_prev"], strict=False).join(
        prev, on="player_id", how="left") if "player_id" in p.columns else p
    p = p.with_columns(pl.col("player_id").cast(pl.Int64))
    base = surplus_base(fi, m, sv)
    p = value(p, base)
    p = season_wins(contract_type(p, cfg.bbref_year, wd.rookie_scale_seasons, wd.surplus_min_deal_max),
                    m.wins_per_point, fi["replacement"], cfg.regular_season_games)
    p = p.with_columns(sv_story=(pl.col("min").fill_null(0) + pl.col("min_prev").fill_null(0))
                       >= wd.surplus_story_min_minutes)
    return p, {"base": base, "fit": sv}

def _box_through(d: dt.date):
    from nba.ingest.boxscores import load_box
    return load_box(d)

def current_value(date: dt.date | None = None):
    """(players with factor value + money columns, teams with factor columns, info) for a snapshot date."""
    import numpy as np

    from nba.clean.snapshot import snapshot_dates
    from nba.config import load_season
    from nba.model.factor_value import add_factor_value
    from nba.model.money import market_rate
    from nba.model.win_drivers import league_relative, team_counts_from_box, team_factors
    cfg = load_season()
    m = load_model()
    if m is None:
        raise FileNotFoundError("config/win_drivers.yaml missing: run `nba wins fit`")
    d = date or snapshot_dates()[-1]
    snap = paths.root() / "data" / "snapshots" / d.isoformat()
    players, teams = pl.read_parquet(snap / "players.parquet"), pl.read_parquet(snap / "teams.parquet")
    bp, bt = _box_through(d - dt.timedelta(days=1))
    counts = team_counts_from_box(bt, cfg.bbref_year)
    p, info = add_factor_value(players, bp, counts, m, cfg.win_drivers.replacement_rank,
                               cfg.regular_season_games, teams=teams)
    sal = p["salary"].cast(pl.Float64).fill_null(np.nan).to_numpy() if "salary" in p.columns else None
    if sal is not None and cfg.moneyball:
        pace = p["fwar_pace"].cast(pl.Float64).fill_null(np.nan).to_numpy()
        rate = market_rate(sal, pace, cfg.moneyball)
        worth = np.where(np.isnan(pace), np.nan, cfg.moneyball.min_salary + np.maximum(pace, 0) * rate)
        p = p.with_columns(pl.Series("factor_worth", worth).fill_nan(None),
                           pl.Series("factor_surplus", worth - sal).fill_nan(None))
        info["usd_per_win"] = rate
    f = load_formula()
    if f is not None:
        from nba.model.player_formula import add_formula_value, price_players
        p, finfo = add_formula_value(p, bp, f, m.wins_per_point, cfg.win_drivers.replacement_rank)
        info["formula"] = finfo | {"fit": f}
        if sal is not None and cfg.moneyball:
            pace = p["pf_wins_pace"].cast(pl.Float64).fill_null(np.nan).to_numpy()
            rate_f = market_rate(sal, pace, cfg.moneyball)
            p = price_players(p, cfg.moneyball.min_salary, rate_f)
            info["formula"]["usd_per_win"] = rate_f
            sv = load_surplus()
            if sv is not None:
                p, info["surplus"] = add_surplus(p, f, info["formula"], m, sv)
    tf = league_relative(team_factors(counts.with_columns(pl.lit(0).alias("season"))))
    return p, tf, info | {"model": m, "date": d}

def load_season_cfg():
    from nba.config import load_season
    return load_season()

def backtest_half(through: dt.date) -> dict | None:
    """Freeze ratings at the season's midpoint, weight by second-half minutes, correlate with second-half margin."""
    import numpy as np

    from nba.clean.snapshot import snapshot_dates
    from nba.model.factor_value import add_factor_value, replacement_level
    from nba.model.win_drivers import team_counts_from_box
    cfg = load_season_cfg()
    m = load_model()
    bp, bt = _box_through(through - dt.timedelta(days=1))
    if bt.is_empty():
        return None
    dates = sorted(bt["game_date"].unique().to_list())
    split = dates[len(dates) // 2]
    snaps = [d for d in snapshot_dates() if d > split]
    if not snaps:
        return None
    snap = paths.root() / "data" / "snapshots" / snaps[0].isoformat()
    players, teams = pl.read_parquet(snap / "players.parquet"), pl.read_parquet(snap / "teams.parquet")
    bp1, bt1 = bp.filter(pl.col("game_date") <= split), bt.filter(pl.col("game_date") <= split)
    p1, info = add_factor_value(players, bp1, team_counts_from_box(bt1, 0), m, cfg.win_drivers.replacement_rank,
                                teams=teams)
    f = load_formula()
    if f is not None:
        from nba.model.player_formula import add_formula_value
        p1, finfo = add_formula_value(p1, bp1, f, m.wins_per_point, cfg.win_drivers.replacement_rank)
    else:
        p1, finfo = p1.with_columns(pf_rating=pl.lit(None, pl.Float64)), {"replacement": 0.0}
    rep_f = finfo["replacement"]
    rep_i = replacement_level(p1.with_columns(pl.col("min")), "impact_ensemble", cfg.win_drivers.replacement_rank)
    bp2 = bp.filter((pl.col("game_date") > split) & ~pl.col("dnp").fill_null(True) & pl.col("player_id").is_not_null())
    g2 = bt.filter(pl.col("game_date") > split).group_by("team").agg(
        pl.len().alias("g2"), (pl.col("pts") - pl.col("opp_pts")).mean().alias("m2"))
    g1 = bt1.group_by("team").agg((pl.col("pts") - pl.col("opp_pts")).mean().alias("m1"))
    min2 = bp2.group_by("player_id", "team").agg(pl.col("min").cast(pl.Float64).sum().alias("min2"))
    j = min2.join(p1.select("player_id", "r_factor", "impact_ensemble", "pf_rating"), on="player_id",
                  how="left").with_columns(pl.col("r_factor").fill_null(info["replacement"]),
                                           pl.col("impact_ensemble").fill_null(rep_i),
                                           pl.col("pf_rating").fill_null(rep_f))
    s = j.join(g2, on="team").group_by("team").agg(
        ((pl.col("r_factor") - info["replacement"]) * pl.col("min2") / (48 * pl.col("g2"))).sum().alias("s_f"),
        ((pl.col("impact_ensemble") - rep_i) * pl.col("min2") / (48 * pl.col("g2"))).sum().alias("s_i"),
        ((pl.col("pf_rating") - rep_f) * pl.col("min2") / (48 * pl.col("g2"))).sum().alias("s_p"))
    t = s.join(g2, on="team").join(g1, on="team")

    def r(a):
        return float(np.corrcoef(t[a].to_numpy(), t["m2"].to_numpy())[0, 1])
    return {"split": str(split), "teams": t.height, "factor": r("s_f"), "impact": r("s_i"), "margin": r("m1"),
            "formula": r("s_p") if f is not None else None}

def skills_table(date: dt.date | None = None) -> tuple[pl.DataFrame, dict, dict, dict]:
    """(player table, skill prices, prices with scoring volume, info). Salary = 2026-27 (latest snapshot);
    skills = last season's (BBRef per-game + last season's RAPM D)."""
    from nba.model.factor_value import SKILLS, prev_season_skill_wins, skill_prices
    from nba.model.win_drivers import team_factors
    cfg = load_season_cfg()
    p, _, info = current_value(date)
    m = info["model"]
    prev = pl.read_parquet(prev_players_path())
    xw = pl.read_parquet(paths.root() / "data" / "ref" / "crosswalk_bbref.parquet")
    prev = prev.join(xw, on="bbref_id", how="left")
    hist = team_factors(pl.read_parquet(team_seasons_path()))
    last = int(prev["season"].max())
    prior = paths.root() / "data" / "ref" / "rapm_prior.parquet"
    rp = pl.read_parquet(prior) if prior.exists() else None
    if rp is not None:
        rp = rp.with_columns(pl.col("player_id").cast(pl.Int64))
    w = prev_season_skill_wins(prev.with_columns(pl.col("player_id").cast(pl.Int64)),
                               hist.filter(pl.col("season") == last), rp, m, info["replacement"],
                               cfg.regular_season_games)
    cur = p.select(pl.col("player_id").cast(pl.Int64), "salary", "draft_year", "draft_number", "name", "team")
    d = w.drop("name").join(cur, on="player_id", how="inner").filter(
        pl.col("salary").is_not_null() & (pl.col("min") >= cfg.win_drivers.skills_min_minutes))
    rookie = (pl.col("draft_number").cast(pl.Float64) <= 30) & (
        pl.col("draft_year").cast(pl.Float64) >= cfg.bbref_year - cfg.win_drivers.rookie_scale_seasons)
    d = d.with_columns(rookie_scale=rookie.fill_null(False), age2=pl.col("age") ** 2,
                       w_total=pl.sum_horizontal([f"w_{s}" for s in [*SKILLS, "defense", "minutes"]]))
    vet = d.filter(~pl.col("rookie_scale"))
    skills = [*SKILLS, "defense", "minutes"]
    prices = skill_prices(vet, skills, ["age", "age2"])
    total = skill_prices(vet, ["total"], ["age", "age2"])
    with_pts = skill_prices(vet, skills, ["age", "age2", "pts_pg"])
    return vet, prices, with_pts, {"total": total, "season": last, "rookies_left_out": d.height - vet.height,
                                   **info}

def formula_training() -> pl.DataFrame:
    """Last season's totals (BBRef per-game x games) joined to last season's RAPM (o, poss) by NBA id."""
    def c(x):
        return pl.col(x).cast(pl.Float64)
    prev = pl.read_parquet(prev_players_path())
    xw = pl.read_parquet(paths.root() / "data" / "ref" / "crosswalk_bbref.parquet").select(
        "bbref_id", pl.col("player_id").cast(pl.Int64))
    rp = pl.read_parquet(paths.root() / "data" / "ref" / "rapm_prior.parquet").with_columns(
        pl.col("player_id").cast(pl.Int64))
    tot = prev.with_columns(min=c("mp_pg") * c("g"), fga=c("fga_pg") * c("g"), fta=c("fta_pg") * c("g"),
                            pts=c("pts_pg") * c("g"), ast=c("ast_pg") * c("g"), tov=c("tov_pg") * c("g"),
                            orb=c("orb_pg") * c("g"), fg3a=c("fg3a_pg") * c("g"))
    return tot.join(xw, on="bbref_id").join(rp.select("player_id", "o", "poss"), on="player_id")

def surplus_pairs(p: pl.DataFrame, prev: pl.DataFrame) -> pl.DataFrame:
    """Players with a rating both seasons: r_cur, m_cur, r_prev, m_prev, age (this season)."""
    return p.select(pl.col("player_id").cast(pl.Int64), pl.col("pf_rating").alias("r_cur"),
                    pl.col("min").alias("m_cur"), "age").join(
        prev.select("player_id", (pl.col("off_prev") + pl.col("def_prev")).alias("r_prev"),
                    pl.col("min_prev").alias("m_prev")), on="player_id").drop_nulls(
        ["r_cur", "m_cur", "r_prev", "m_prev"]).filter((pl.col("m_cur") > 0) & (pl.col("m_prev") > 0))
