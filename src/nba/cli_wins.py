"""`nba wins ...`: the win-drivers model and Moneyball v2 (plans/win_drivers_moneyball.md)."""

from __future__ import annotations

import datetime as dt

import polars as pl
import typer
import yaml
from rich.console import Console

from nba import paths

wins_app = typer.Typer(help="Win drivers: which team stats win, and what players supply them.")
console = Console()


def team_seasons_path():
    return paths.root() / "data" / "ref" / "team_seasons.parquet"


def prev_players_path():
    return paths.root() / "data" / "ref" / "players_prev_season.parquet"


def win_drivers_cfg_path():
    return paths.root() / "config" / "win_drivers.yaml"


@wins_app.command("pull")
def wins_pull(first: int = typer.Option(None, help="First season (year it ends; default season.yaml)."),
              last: int = typer.Option(None, help="Last completed season (default: the one before this).")) -> None:
    """Team-season history + last season's player per-game table from Basketball-Reference (cloud-safe, cached
    forever, ~17 requests/minute) -> data/ref/team_seasons.parquet, data/ref/players_prev_season.parquet."""
    from nba.config import load_season
    from nba.ingest.team_history import pull, validate_team_seasons
    cfg = load_season()
    wd = cfg.win_drivers
    first = first or (wd.first_season if wd else 1997)
    last = last or cfg.bbref_year - 1
    teams, players = pull(first, last)
    probs = validate_team_seasons(teams)
    for p in probs:
        console.print(f"[red]{p}[/red]")
    if probs:
        raise typer.Exit(1)
    team_seasons_path().parent.mkdir(parents=True, exist_ok=True)
    teams.write_parquet(team_seasons_path())
    players.write_parquet(prev_players_path())
    console.print(f"{teams['season'].n_unique()} seasons, {teams.height} team-seasons -> {team_seasons_path()}")
    console.print(f"{players.height} players ({last}) -> {prev_players_path()}")


def player_seasons_path():
    return paths.root() / "data" / "ref" / "player_seasons.parquet"


@wins_app.command("pull-aging")
def wins_pull_aging(first: int = typer.Option(None, help="First season (default season.yaml aging_first_season)."),
                    last: int = typer.Option(None, help="Last completed season (default: last season).")) -> None:
    """Player seasons (age, minutes, BPM) from BBRef advanced pages, cached forever -> data/ref/player_seasons.parquet
    (feeds the age curve of `nba wins surplus`). Run on a PC or Codespace: BBRef blocks some proxies."""
    from nba.config import load_season
    from nba.ingest.team_history import pull_aging
    cfg = load_season()
    d = pull_aging(first or cfg.win_drivers.aging_first_season, last or cfg.bbref_year - 1)
    if d.height < 1000:
        console.print(f"[red]only {d.height} player seasons: not written[/red]")
        raise typer.Exit(1)
    player_seasons_path().parent.mkdir(parents=True, exist_ok=True)
    d.write_parquet(player_seasons_path())
    console.print(f"{d['season'].n_unique()} seasons, {d.height} player seasons -> {player_seasons_path()}")


def load_history() -> pl.DataFrame:
    from nba.model.win_drivers import league_relative, team_factors
    return league_relative(team_factors(pl.read_parquet(team_seasons_path())))


def today() -> dt.date:
    return dt.date.today()


def _pp(v: float) -> str:
    return f"{v:+.2f}"


def fit_report(h: pl.DataFrame, cfg, in_season: dict | None) -> tuple[str, dict]:
    """reports/win_drivers.md + the frozen config dict."""
    from nba.model import win_drivers as wd
    m = wd.fit(h)
    d = h.drop_nulls([f"d_{f}" for f in wd.FACTORS] + ["net_rtg"])
    X, y = wd.matrix(d, wd.FACTORS), d["net_rtg"].to_numpy()
    shap = wd.shapley_r2(X, y)
    vifs = wd.vif(X)
    perm = wd.permutation_importance_loso(h)
    cv = wd.cross_validate(h, forward_min_train=cfg.forward_min_train)
    style_feats = wd.FACTORS + [s for s in wd.STYLE if h[f"d_{s}"].null_count() == 0]
    cv_style = wd.cross_validate(h, feats=style_feats, models=["ols"], forward_min_train=cfg.forward_min_train)
    era = wd.era_prices(h, cfg.era_window)
    b = m.wins_per_point
    off_sd = {f: abs(m.per_sd(f)) for f in wd.OFFENSE}
    tot_sd = sum(off_sd.values())
    perm_tot = sum(max(v, 0) for v in perm.values()) or 1.0
    lines = [
        f"# Win drivers ({today().isoformat()})", "",
        f"Which team stats produce wins, from **{m.n} team-seasons** ({wd_season(m.seasons[0])} to "
        f"{wd_season(m.seasons[1])}, Basketball-Reference league pages). Target: net rating (points per 100 "
        "possessions). Features: the four factors on both ends, each minus that season's league average. Points, "
        "ORtg, DRtg, MOV and SRS are left out because they are the target restated.", "",
        f"- The eight factors explain **R² = {m.r2:.3f}** of net rating (in sample). Out of sample (leave one season "
        f"out) the error is **{cv['ols']['loso_rmse']:.2f} points** of net rating, against "
        f"{cv['zero']['loso_rmse']:.2f} for guessing average.",
        f"- **{b:.2f} wins per point of net rating** over 82 games (wins = {m.wins_intercept:.1f} + {b:.2f} x net).",
        "", "## The price of each factor", "",
        "Per SD = net-rating points for a team one standard deviation better than average on that factor "
        "(how much the factor separates teams). Per +1 point = net-rating points for one percentage point.",
        "Share of R² = Shapley (dominance) share: how much of the team-to-team spread each factor explains. "
        "Boosting = permutation importance of a gradient-boosting model on held-out seasons (rise in MSE).", "",
        "| Factor | Per +1 point | 95% CI | Per SD | Wins per SD | Share of R² | Boosting | VIF |",
        "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for i, f in enumerate(wd.FACTORS):
        lo, hi = (m.coef[f] - 1.96 * m.se[f]) / 100, (m.coef[f] + 1.96 * m.se[f]) / 100
        lines.append(f"| {wd.LABELS[f]} | {_pp(m.coef[f] / 100)} | {lo:+.2f} to {hi:+.2f} | {_pp(m.per_sd(f))} | "
                     f"{m.per_sd(f) * b:+.1f} | {shap[i] / shap.sum():.0%} | "
                     f"{max(perm[f], 0) / perm_tot:.0%} | {vifs[i]:.2f} |")
    lines += ["", "**Against Dean Oliver's weights.** Offense only, share of the per-SD effect: " + ", ".join(
        f"{wd.LABELS[f].split(' (')[0].lower()} {off_sd[f] / tot_sd:.0%} (Oliver {abs(wd.OLIVER[f]):.0%})"
        for f in wd.OFFENSE) + ".", "",
        "## Out-of-sample error (net rating points, RMSE)", "",
        "Leave one season out: fit on every other season, score the held-out one. Forward: fit only on earlier "
        f"seasons (from the {cfg.forward_min_train + 1}th season on).", "",
        "| Model | Leave one season out | Forward | In wins (LOSO) |", "|---|---:|---:|---:|"]
    names = {"zero": "League average (no model)", "oliver": "Oliver's fixed weights, one fitted scale",
             "ols": "OLS on the eight factors (published)", "ridge": "Ridge", "lasso": "Lasso",
             "boost": "Gradient boosting"}
    for k, v in cv.items():
        lines.append(f"| {names[k]} | {v['loso_rmse']:.2f} | {v['forward_rmse']:.2f} | {v['loso_rmse'] * b:.1f} |")
    lines += ["", f"Adding style ({', '.join(wd.LABELS[s].lower() for s in style_feats[8:])}) to the eight "
              f"factors: LOSO RMSE {cv_style['ols']['loso_rmse']:.2f} vs {cv['ols']['loso_rmse']:.2f}. The gain "
              f"is small next to the factors' own ({cv['ols']['loso_rmse']:.2f} vs {cv['zero']['loso_rmse']:.2f} "
              "with no model) and mostly bookkeeping (free-throw attempts and pace refine the possession estimate), "
              "so the published prices use the eight factors only.", ""]
    lines += [f"## Has the price changed? (rolling {cfg.era_window}-season windows, points per SD)", "",
              "| Seasons ending | " + " | ".join(wd.LABELS[f].split(" (")[0] for f in wd.FACTORS) + " | R² |",
              "|---" * (len(wd.FACTORS) + 2) + "|"]
    for r in era.iter_rows(named=True):
        lines.append(f"| {r['season_end']} | " + " | ".join(f"{r[f]:+.2f}" for f in wd.FACTORS) +
                     f" | {r['r2']:.3f} |")
    if in_season:
        lines += ["", "## This season: factors vs record", "",
                  f"First-half factors priced by this model, first-half win% and first-half margin, each correlated "
                  f"with second-half margin per game ({int(in_season['teams'])} teams, split {in_season['split']}): "
                  f"factors r = {in_season['factors']:.2f}, record r = {in_season['record']:.2f}, margin r = "
                  f"{in_season['margin']:.2f}."]
    lines += ["", "**Honest limits.** The four factors are close to an accounting identity for points per "
              "possession, so a high R² is expected; the useful output is the relative price of each factor. "
              "Prices are averages over teams: they say what a factor has been worth, not what one more "
              "offensive rebound is worth to a team built around avoiding them.", ""]
    conf = wd.to_config(m)
    conf.update({
        "fit_date": today().isoformat(),
        "shapley": {f: round(float(shap[i] / shap.sum()), 4) for i, f in enumerate(wd.FACTORS)},
        "importance": {f: round(float(max(perm[f], 0) / perm_tot), 4) for f in wd.FACTORS},
        "cv": {k: {kk: round(vv, 3) for kk, vv in v.items()} for k, v in cv.items()},
        "era": [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()}
                for r in era.iter_rows(named=True)],
    })
    if in_season:
        conf["in_season"] = {k: (round(v, 3) if isinstance(v, float) else v) for k, v in in_season.items()}
    return "\n".join(lines), conf


def wd_season(bbref_year: int) -> str:
    return f"{bbref_year - 1}-{bbref_year % 100:02d}"


@wins_app.command("fit")
def wins_fit() -> None:
    """Fit the win-drivers model on the team-season history -> reports/win_drivers.md + config/win_drivers.yaml."""
    import yaml

    from nba.config import load_season
    from nba.ingest.boxscores import load_box
    from nba.model.win_drivers import fit, in_season_check
    cfg = load_season()
    h = load_history()
    _, tb = load_box()
    chk = None
    if tb.height:
        dates = sorted(tb["game_date"].unique().to_list())
        split = dates[len(dates) // 2]
        chk = in_season_check(tb, split, fit(h)) | {"split": str(split)}
    md, conf = fit_report(h, cfg.win_drivers, chk)
    out = paths.root() / "reports" / "win_drivers.md"
    out.write_text(md, encoding="utf-8")
    if win_drivers_cfg_path().exists():  # keep what `nba wins skills` / `nba wins formula` froze
        old = yaml.safe_load(win_drivers_cfg_path().read_text(encoding="utf-8")) or {}
        conf |= {k: old[k] for k in ("skill_prices", "player_formula") if k in old}
    win_drivers_cfg_path().write_text("# Frozen by `nba wins fit` (do not edit by hand); see reports/win_drivers.md\n"
                                      + yaml.safe_dump(conf, sort_keys=False), encoding="utf-8")
    console.print(md)
    console.print(f"→ {out}\n→ {win_drivers_cfg_path()}")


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
        raise typer.BadParameter("config/win_drivers.yaml missing: run `nba wins fit`")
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


@wins_app.command("value")
def wins_value(date: str = typer.Option(None, help="Snapshot date (default latest).")) -> None:
    """Players rated by the four factors (offense) + RAPM D, in wins and dollars -> reports/factor_wins.md."""
    import numpy as np

    from nba.model.factor_value import team_check
    p, tf, info = current_value(dt.date.fromisoformat(date) if date else None)
    m = info["model"]
    chk = team_check(p, tf, m)
    q = p.filter(pl.col("qualified") & pl.col("fwar_pace").is_not_null())

    def r(a: str, b: str) -> float:
        x = q.select(a, b).drop_nulls()
        return float(np.corrcoef(x[a].to_numpy(), x[b].to_numpy())[0, 1])
    bt = backtest_half(info["date"])

    def usd(v):
        return "—" if v is None else f"{'-' if v < 0 else ''}${abs(v) / 1e6:.1f}M"
    lines = [f"# Factor wins ({info['date']})", "",
             "Players rated by what they add to their team's four factors on offense (shooting efficiency, getting "
             "to the line, ball security, offensive rebounding), priced by config/win_drivers.yaml, plus RAPM D "
             "for defense. Ratings are net-rating points per 100 possessions on the floor.", "",
             f"- Replacement level: {info['replacement']:+.2f} (players outside each team's top "
             f"{load_season_cfg().win_drivers.replacement_rank} by minutes).",
             f"- Market price of a win on this scale: {usd(info.get('usd_per_win'))} (money above the minimum / "
             "factor wins above replacement).",
             f"- Team check: team sums of player offense ratings x on-court share vs the team's factor-predicted "
             f"offense: r = {chk['r']:.3f}, mean gap {chk['mean_abs_gap']:.2f} points ({chk['teams']} teams).",
             f"- Factor WAR pace vs impact-ensemble WAR pace, qualified players: r = {r('fwar_pace', 'war_pace'):.2f}.",
             ""]
    if bt:
        lines += ["## Out of sample: first-half ratings, second-half minutes -> second-half margin", "",
                  f"Ratings frozen at {bt['split']} (box scores through that day; RAPM D and the impact ensemble "
                  "from that day's snapshot). Team strength = sum of (rating - replacement) x second-half minutes "
                  f"share x 5. Correlation with second-half margin per game ({bt['teams']} teams):", "",
                  f"- factor ratings (four-factor offense + RAPM D): r = {bt['factor']:.2f}",
                  f"- impact ensemble (today's WAR basis): r = {bt['impact']:.2f}",
                  f"- first-half margin per game (no players): r = {bt['margin']:.2f}", ""]
    head = ["| Player | Team | Shooting | FT | Ball sec. | Off. reb. | Defense | Rating | fWAR pace | Worth | Salary |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]

    def rows(df):
        return [f"| {x['name']} | {x['team']} | {x['r_shooting']:+.1f} | {x['r_free_throws']:+.1f} | "
                f"{x['r_ball_security']:+.1f} | {x['r_off_rebounding']:+.1f} | {x['r_def']:+.1f} | "
                f"{x['r_factor']:+.1f} | {x['fwar_pace']:.1f} | {usd(x.get('factor_worth'))} | "
                f"{usd(x.get('salary'))} |" for x in df.iter_rows(named=True)]
    lines += ["## Top 15 by factor WAR pace", "", *head, *rows(q.sort("fwar_pace", descending=True).head(15)), ""]
    if "factor_surplus" in q.columns:
        lines += ["## Top 15 bargains (factor worth - salary)", "", *head,
                  *rows(q.filter(pl.col("factor_surplus").is_not_null()).sort("factor_surplus", descending=True)
                        .head(15)), ""]
    lines += ["**Honest limits.** Shot volume at league efficiency earns nothing here: the factors price "
              "efficiency, ball security and extra possessions, so high-usage creators are rated on what their "
              "shots return, not on the shots they create for others (assists are not in the four factors). "
              "Defense is RAPM D, which is shrunk toward zero; the offense side is not.", ""]
    out = paths.root() / "reports" / "factor_wins.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    console.print("\n".join(lines))
    console.print(f"→ {out}")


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


@wins_app.command("skills")
def wins_skills(date: str = typer.Option(None, help="Snapshot date for salaries (default latest).")) -> None:
    """Hakes and Sauer for the NBA: what the salary market pays per win of each skill -> reports/skill_prices.md."""
    import yaml

    from nba.model.factor_value import SKILL_LABELS
    _vet, prices, with_pts, info = skills_table(dt.date.fromisoformat(date) if date else None)
    avg = info["usd_per_win"]
    fit = prices["_fit"]

    def mm(v):
        return f"{'-' if v < 0 else ''}${abs(v) / 1e6:.1f}M"
    lines = [f"# What the market pays for each skill ({today().isoformat()})", "",
             f"The NBA version of the Moneyball test (Hakes and Sauer 2006): 2026-27 salaries of {int(fit['n'])} "
             f"veterans regressed on the wins each skill added in {wd_season(info['season'])} (contracts are signed "
             f"on past production), controlling for age. {info['rookies_left_out']} players on rookie-scale deals "
             "are left out (their pay is set by the draft slot). A win is a win, so in an efficient market every "
             "skill would cost the same per win.", "",
             f"- League price of a win (payroll above minimum ÷ wins above replacement): **{mm(avg)}**.",
             f"- All skills summed into one number explain little of pay (R² "
             f"{info['total']['_fit']['r2']:.2f}); priced one by one they explain more (R² {fit['r2']:.2f}), "
             "so the market pays very different prices for different kinds of wins.", "",
             "| Skill | $ per win | ± 1 SE | vs league price | Spread among players (wins, SD) |",
             "|---|---:|---:|---:|---:|"]
    order = sorted([k for k in prices if not k.startswith("_")], key=lambda k: prices[k]["usd_per_win"])
    for k in order:
        v = prices[k]
        lines.append(f"| {SKILL_LABELS[k]} | {mm(v['usd_per_win'])} | {mm(v['se'])} | "
                     f"{v['usd_per_win'] / avg:.2f}x | {v['sd_wins']:.2f} |")
    pts = with_pts
    cheap = [_lc(SKILL_LABELS[k]) for k in order if prices[k]["usd_per_win"] + prices[k]["se"] < 0.5 * avg]
    lines += ["", f"**Read.** Underpaid (well under half the league price of a win): {', '.join(cheap) or 'none'}.", ""]
    lines += [("**Scoring volume.** Adding points per game to the same regression (R² "
                 f"{pts['_fit']['r2']:.2f} vs {fit['r2']:.2f}) shows how much the market pays for scoring itself, "
                 "beyond the wins its efficiency produces. Skill prices with points per game held fixed: "
                 + ", ".join(f"{_lc(SKILL_LABELS[k])} {mm(pts[k]['usd_per_win'])}" for k in order) + "."), ""]
    lines += ["**Honest limits.** One salary year; contracts were signed in different summers and markets; max "
              "contracts are capped by rule, which flattens pay at the top; the box score cannot see shot "
              "creation, so part of what the market pays for scoring is real value this model misses. Read the "
              "ratios as where to look, not as proof of a mispricing.", ""]
    out = paths.root() / "reports" / "skill_prices.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    cfgp = win_drivers_cfg_path()
    conf = yaml.safe_load(cfgp.read_text(encoding="utf-8"))
    conf["skill_prices"] = {"season": wd_season(info["season"]), "n": int(fit["n"]), "r2": round(fit["r2"], 3),
                            "usd_per_win_league": round(avg), **{k: {"usd_per_win": round(prices[k]["usd_per_win"]),
                                                                  "se": round(prices[k]["se"])} for k in order}}
    cfgp.write_text("# Frozen by `nba wins fit` / `nba wins skills` (do not edit by hand); see reports/\n"
                    + yaml.safe_dump(conf, sort_keys=False), encoding="utf-8")
    console.print("\n".join(lines))
    console.print(f"→ {out}")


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


@wins_app.command("formula")
def wins_formula() -> None:
    """Fit the Moneyball player formula (box stats -> RAPM offense) -> config/win_drivers.yaml + reports/."""
    import yaml

    from nba.model.player_formula import FEATURES, LABELS, fit_formula
    cfg = load_season_cfg().win_drivers
    f = fit_formula(formula_training(), cfg.formula_lambda, cfg.formula_min_minutes, boot=cfg.formula_bootstrap)
    f["fit_date"] = today().isoformat()
    cfgp = win_drivers_cfg_path()
    conf = yaml.safe_load(cfgp.read_text(encoding="utf-8"))
    conf["player_formula"] = f
    cfgp.write_text("# Frozen by `nba wins fit` / `nba wins skills` / `nba wins formula` (do not edit by hand); "
                    "see reports/\n" + yaml.safe_dump(conf, sort_keys=False), encoding="utf-8")
    p, _, info = current_value()
    fi = info["formula"]
    bt = backtest_half(info["date"])

    def usd(v):
        return "—" if v is None else f"{'-' if v < 0 else ''}${abs(v) / 1e6:.1f}M"
    lg = fi["league"]
    lines = [f"# The Moneyball player formula ({info['date']})", "",
             f"Each stat's weight comes from regressing last season's RAPM offense on last season's box score "
             f"({f['n']} players with {f['min_minutes']:.0f}+ minutes, ridge penalty {f['lam']}). Weights are net "
             "points per 100 possessions per extra 1 of the stat per 36 minutes. Defense is RAPM D (on-court "
             "results; owner choice 2026-12-16).", "",
             f"- 10-fold cross-validated r with RAPM offense, last season: **{f['cv_r']:.2f}**.",
             f"- A player who is league average in every stat rates {lg['base']:+.2f} on offense this season.",
             f"- Replacement level: {fi['replacement']:+.2f}. Price of a win on this scale: "
             f"{usd(fi.get('usd_per_win'))}.", "",
             "| Stat (per 36 min) | Weight | ± 1 SE (bootstrap) | League average this season |",
             "|---|---:|---:|---:|"]
    for k in FEATURES:
        lines.append(f"| {LABELS[k]} | {f['weights'][k]:+.3f} | {f['se'][k]:.3f} | {lg[k]:.2f} |")
    lines.append("")
    if bt and bt.get("formula") is not None:
        lines += ["## Out of sample: first-half ratings, second-half minutes -> second-half margin", "",
                  f"Ratings frozen at {bt['split']}; correlation with second-half margin per game "
                  f"({bt['teams']} teams):", "",
                  f"- player formula (box-score offense + RAPM D): r = {bt['formula']:.2f}",
                  f"- impact ensemble (today's WAR basis): r = {bt['impact']:.2f}",
                  f"- four-factor ratings + RAPM D: r = {bt['factor']:.2f}",
                  f"- first-half margin per game (no players): r = {bt['margin']:.2f}", ""]
    q = p.filter(pl.col("qualified") & pl.col("pf_wins_pace").is_not_null())
    head = ["| Player | Team | Offense | Defense | Rating | Wins pace | Worth | Salary |",
            "|---|---|---:|---:|---:|---:|---:|---:|"]

    def rows(df):
        return [f"| {x['name']} | {x['team']} | {x['pf_off']:+.1f} | {x['pf_def']:+.1f} | {x['pf_rating']:+.1f} | "
                f"{x['pf_wins_pace']:.1f} | {usd(x.get('pf_worth'))} | {usd(x.get('salary'))} |"
                for x in df.iter_rows(named=True)]
    lines += ["## Top 15 by wins pace", "", *head, *rows(q.sort("pf_wins_pace", descending=True).head(15)), ""]
    if "pf_surplus" in q.columns:
        qs = q.filter(pl.col("pf_surplus").is_not_null())
        lines += ["## Top 10 bargains (worth - salary)", "", *head,
                  *rows(qs.sort("pf_surplus", descending=True).head(10)), "",
                  "## Top 10 overpays", "", *head, *rows(qs.sort("pf_surplus").head(10)), ""]
    lines += ["**Honest limits.** The box score cannot see screens, spacing or shots created without an assist, "
              "so the formula explains about a third of RAPM offense's spread; RAPM D is shrunk toward zero and "
              "noisy over a partial season. Wins are at full-season pace.", ""]
    out = paths.root() / "reports" / "player_formula.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    console.print("\n".join(lines))
    console.print(f"→ {out}\n→ {cfgp}")


def surplus_pairs(p: pl.DataFrame, prev: pl.DataFrame) -> pl.DataFrame:
    """Players with a rating both seasons: r_cur, m_cur, r_prev, m_prev, age (this season)."""
    return p.select(pl.col("player_id").cast(pl.Int64), pl.col("pf_rating").alias("r_cur"),
                    pl.col("min").alias("m_cur"), "age").join(
        prev.select("player_id", (pl.col("off_prev") + pl.col("def_prev")).alias("r_prev"),
                    pl.col("min_prev").alias("m_prev")), on="player_id").drop_nulls(
        ["r_cur", "m_cur", "r_prev", "m_prev"]).filter((pl.col("m_cur") > 0) & (pl.col("m_prev") > 0))


@wins_app.command("surplus")
def wins_surplus() -> None:
    """Fit the two-season value's pull toward a typical player (k, r0) and the age curve -> config/win_drivers.yaml
    (surplus) + reports/surplus.md, with the most underpaid players and the robustness grid."""
    import numpy as np

    from nba.model.surplus import bpm_deltas, fit_aging, fit_shrink, pair_deltas, robustness
    wd = load_season_cfg().win_drivers
    cfgp = win_drivers_cfg_path()
    conf = yaml.safe_load(cfgp.read_text(encoding="utf-8"))
    conf.pop("surplus", None)
    cfgp.write_text("# Frozen by `nba wins fit|skills|formula|surplus` (do not edit by hand); see reports/\n"
                    + yaml.safe_dump(conf, sort_keys=False), encoding="utf-8")
    p, _, info = current_value()
    f = info["formula"]["fit"]
    pairs = surplus_pairs(p, prev_season_table(f))
    sh = fit_shrink(pairs, [round(float(k)) for k in np.geomspace(100, 10000, 41)])
    if player_seasons_path().exists():
        seasons = pl.read_parquet(player_seasons_path())
        curve = fit_aging(bpm_deltas(seasons, wd.aging_min_minutes), tuple(wd.aging_age_range))
        curve["source"] = (f"BBRef BPM, back-to-back seasons {int(seasons['season'].min())}-"
                           f"{int(seasons['season'].max())}")
    else:  # one partial season against one full one cannot measure aging: report it, adjust nothing yet
        curve = fit_aging(pair_deltas(pairs, sh["k"], sh["r0"]), tuple(wd.aging_age_range))
        curve["source"] = ("NOT USED (no age adjustment yet): this season vs last only, mostly noise; run "
                           "`nba wins pull-aging` on a PC or Codespace, then `nba wins surplus`")
    sv = {"k": sh["k"], "r0": round(sh["r0"], 4), "mse": round(sh["mse"], 4), "n": sh["n"],
          "aging": curve if player_seasons_path().exists() else None, "fit_date": today().isoformat()}
    conf["surplus"] = sv
    cfgp.write_text("# Frozen by `nba wins fit|skills|formula|surplus` (do not edit by hand); see reports/\n"
                    + yaml.safe_dump(conf, sort_keys=False), encoding="utf-8")
    p, _, info = current_value()
    base = info["surplus"]["base"]
    elig = pl.col("qualified") & pl.col("sv_story") & (pl.col("sv_deal") == "veteran")
    hero, grid = robustness(p, base, elig)

    def usd(v):
        return "—" if v is None else f"{'-' if v < 0 else ''}${abs(v) / 1e6:.1f}M"
    g0 = next(g for g in sh["grid"] if g["k"] == sh["k"])
    lines = [f"# Most underpaid players: two seasons, age-adjusted ({info['date']})", "",
             "Owner choices 2026-12-16: this season and last (a minute this season counts "
             f"{base['w_cur']:g}x, last season {base['w_prev']:g}x), rookie-scale and minimum deals in their own list, "
             "age-adjusted. Ratings are the player formula's (net points per 100 possessions); model/surplus.py.", "",
             "## Pull toward a typical player", "",
             f"Last season's rating, shrunk toward r0 with k minutes, predicting this season's ({sh['n']} players, "
             f"weights = this season's minutes): best **k = {sh['k']:.0f} minutes**, **r0 = {sh['r0']:+.2f}**, "
             f"weighted MSE {g0['mse']:.3f} (no shrinkage, k = 100: {sh['grid'][0]['mse']:.3f}).", "",
             "## Age curve", "", f"Source: {curve['source']} ({curve['n']} pairs). "
             f"g(a) = {curve['coef'][0]:+.3f} {curve['coef'][1]:+.4f} (a - 27) {curve['coef'][2]:+.5f} (a - 27)^2, "
             f"flat outside {curve['range'][0]:g}-{curve['range'][1]:g}.", "", "| Age | Mean change | Curve |",
             "|---:|---:|---:|"]
    c0, c1, c2 = curve["coef"]
    for a, v in curve["by_age"].items():
        x = min(max(a, curve["range"][0]), curve["range"][1]) - 27
        lines.append(f"| {a} | {v:+.2f} | {c0 + c1 * x + c2 * x * x:+.2f} |")
    head = ["| Player | Team | Age | Talent | Age adj | Wins pace | Worth | Salary | Surplus |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|"]

    def rows(df):
        return [f"| {x['name']} | {x['team']} | {x['age']:.0f} | {x['sv_talent']:+.2f} | {x['sv_age_adj']:+.2f} | "
                f"{x['sv_wins']:.1f} | {usd(x['sv_worth'])} | {usd(x['salary'])} | {usd(x['sv_surplus'])} |"
                for x in df.iter_rows(named=True)]
    q = p.filter(pl.col("qualified") & pl.col("sv_story") & pl.col("sv_surplus").is_not_null())
    lines += ["", "## Most underpaid, veteran contracts", "", *head,
              *rows(q.filter(pl.col("sv_deal") == "veteran").sort("sv_surplus", descending=True).head(15)), "",
              "## Rookie-scale and minimum deals", "", *head,
              *rows(q.filter(pl.col("sv_deal") != "veteran").sort("sv_surplus", descending=True).head(15)), "",
              "## Robustness: change one choice at a time", "",
              "| Version | Our #1's rank | Our #1's surplus | Our top 10 still in top 10 |", "|---|---:|---:|---:|"]
    lines += [f"| {g['label']} | {g['hero_rank']} | {usd(g['hero_surplus'])} | {g['kept']} |" for g in grid]
    out = paths.root() / "reports" / "surplus.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    console.print("\n".join(lines))
    console.print(f"hero {hero} -> {out}\n-> {cfgp}")


def _lc(s: str) -> str:
    return s[:1].lower() + s[1:]
