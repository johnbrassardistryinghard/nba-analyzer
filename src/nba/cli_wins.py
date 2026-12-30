"""`nba wins ...`: the win-drivers model and Moneyball v2 (plans/win_drivers_moneyball.md)."""

from __future__ import annotations

import datetime as dt

import polars as pl
import typer
import yaml
from rich.console import Console

from nba import paths
from nba.fmt import usd
from nba.model.wins_data import (
    backtest_half,
    current_value,
    formula_training,
    load_conf,
    load_history,
    load_season_cfg,
    player_seasons_path,
    prev_players_path,
    save_conf,
    skills_table,
    surplus_pairs,
    team_seasons_path,
    win_drivers_cfg_path,
)

wins_app = typer.Typer(help="Win drivers: which team stats win, and what players supply them.")
console = Console()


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
    old = load_conf()  # keep what the other `nba wins` commands froze
    save_conf(conf | {k: old[k] for k in ("skill_prices", "player_formula", "surplus", "projection", "market_price")
                      if k in old})
    console.print(md)
    console.print(f"→ {out}\n→ {win_drivers_cfg_path()}")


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


@wins_app.command("skills")
def wins_skills(date: str = typer.Option(None, help="Snapshot date for salaries (default latest).")) -> None:
    """Hakes and Sauer for the NBA: what the salary market pays per win of each skill -> reports/skill_prices.md."""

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


@wins_app.command("formula")
def wins_formula() -> None:
    """Fit the Moneyball player formula (box stats -> RAPM offense) -> config/win_drivers.yaml + reports/."""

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


@wins_app.command("surplus")
def wins_surplus() -> None:
    """Fit the two-season value's pull toward a typical player (k, r0) and the age curve -> config/win_drivers.yaml
    (surplus) + reports/surplus.md, with the most underpaid players and the robustness grid."""
    import numpy as np

    from nba.model.surplus import bpm_deltas, fit_aging, fit_shrink, pair_deltas, robustness
    from nba.model.wins_data import add_last_season
    cfg = load_season_cfg()
    wd = cfg.win_drivers
    p, _, info = current_value()
    p, _ = add_last_season(p, info["formula"]["fit"], cfg.bbref_year - 1, cfg.contract_value.min_minutes)
    pairs = surplus_pairs(p)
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
    save_conf(load_conf() | {"surplus": sv})
    p, _, info = current_value()
    base, coef = info["surplus"]["base"], info["surplus"]["map"]
    elig = pl.col("qualified") & pl.col("sv_story") & (pl.col("sv_deal") == "veteran")
    hero, grid = robustness(p, base, elig)

    g0 = next(g for g in sh["grid"] if g["k"] == sh["k"])
    lines = [f"# Most underpaid players: two seasons, age-adjusted ({info['date']})", "",
             "Owner choices 2026-12-16: this season and last (a minute this season counts "
             f"{base['w_cur']:g}x, last season {base['w_prev']:g}x), rookie-scale and minimum deals in their own list, "
             "age-adjusted. Since 2026-12-30 the rating is the site's impact rating; the blend has no history, so last "
             f"season's is rebuilt from its BPM and RAPM ({coef[0]:+.2f} {coef[1]:+.2f} BPM {coef[2]:+.2f} RAPM, the "
             "weights that best rebuild this season's blend). Dollars use the site's price of a win "
             f"({usd(base['usd_per_win'])}); model/surplus.py.", "",
             "## Pull toward a typical player", "",
             f"Last season's rating, shrunk toward r0 with k minutes, predicting this season's ({sh['n']} players, "
             f"weights = this season's minutes): best **k = {sh['k']:.0f} minutes**, **r0 = {sh['r0']:+.2f}**, "
             f"weighted MSE {g0['mse']:.3f} (no shrinkage, k = 100: {sh['grid'][0]['mse']:.3f}).", "",
             "## Age curve", "", f"Source: {curve['source']} ({curve['n']} pairs). "
             f"g(a) = {curve['coef'][0]:+.3f} {curve['coef'][1]:+.4f} (a - 27) {curve['coef'][2]:+.5f} (a - 27)^2, "
             f"flat outside {curve['range'][0]:g}-{curve['range'][1]:g}.", "", "| Age | Mean change | Curve |",
             "|---:|---:|---:|"]
    if base.get("curve"):
        share = base["curve"]["coef"][0] / curve["coef"][0]
        lines[-4] += f" The story uses {share:.2f} of it: the impact rating is less spread out than BPM."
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
    console.print(f"hero {hero} -> {out}\n-> {win_drivers_cfg_path()}")


@wins_app.command("project")
def wins_project() -> None:
    """Fit projected wins 1-5 seasons ahead on BBRef player seasons and test it walk-forward -> config/win_drivers.yaml
    (projection) + reports/projection.md. It is only saved when it beats 'he repeats this season' at every horizon."""
    from nba.model.projection import backtest, choose_shrink, fit_projection, origins, season_rows
    cfg = load_season_cfg()
    cv = cfg.contract_value
    raw = pl.read_parquet(player_seasons_path())
    d = origins(season_rows(raw, cfg.moneyball.war_per_vorp), cv.horizons)
    kw = {"weights": cv.season_weights, "min_minutes": cv.min_minutes, "max_minutes": cv.max_minutes,
          "war_per_vorp": cfg.moneyball.war_per_vorp}
    k, r0 = choose_shrink(d, cv.first_test, cv.shrink_k, cv.shrink_r0, **kw)
    res, rows, total = backtest(d, cv.first_test, cv.horizons, k=k, r0=r0, **kw)
    wins = all(x["rmse"] < x["rmse_naive"] for x in res)
    fit = fit_projection(d, cv.horizons, k=k, r0=r0, **kw)
    s0, s1 = int(raw["season"].min()), int(raw["season"].max())
    star = rows.filter(pl.col("pred") >= 10)
    solid = rows.filter(pl.col("pred") >= 3)
    hurt = rows.join(d.select("season", "bbref_id", "m0", "m1"), on=["season", "bbref_id"]).filter(
        (pl.col("m0") < 900) & (pl.col("m1") >= 1800) & (pl.col("h") == 1))

    def cover(q: pl.DataFrame) -> float:
        a, p, s = (q[c].to_numpy() for c in ("actual", "pred", "sd"))
        return float(((a >= p - 1.2816 * s) & (a <= p + 1.2816 * s)).mean())
    lines = [f"# Projected wins for the seasons ahead ({today().isoformat()})", "",
             f"Fitted on {raw.height:,} player seasons ({s0} to {s1}, BBRef BPM and minutes; model/projection.py). "
             f"WAR = {cfg.moneyball.war_per_vorp:g} x VORP, the site's own scale. Players who left the league count "
             "as 0 wins, so injuries and decline are in the numbers.", "",
             "## Out of sample", "",
             f"Walk-forward: every origin season from {cv.first_test} is projected by a model that saw only earlier "
             f"results. The pull toward average (k = {k:g} minutes, r0 = {r0:+g}) was chosen on seasons before "
             f"{cv.first_test}. 'Repeat' = he does the same as this season.", "",
             "| Years ahead | Players | Typical miss (RMSE, wins) | Repeat | r | Repeat r | 80% range held |",
             "|---:|---:|---:|---:|---:|---:|---:|"]
    lines += [f"| {x['h']} | {x['n']:,} | **{x['rmse']:.2f}** | {x['rmse_naive']:.2f} | {x['r']:.2f} | "
              f"{x['r_naive']:.2f} | {x['cover']:.0%} |" for x in res]
    lines += ["", "The best 10% of players each season (the ones on big contracts):", "",
              "| Years ahead | Really added | Projected | Repeat | 80% range held |", "|---:|---:|---:|---:|---:|"]
    lines += [f"| {x['h']} | {x['top_actual']:.1f} | **{x['top_pred']:.1f}** | {x['top_naive']:.1f} | "
              f"{x['cover_top']:.0%} |" for x in res]
    lines += ["", f"Ranges: the 80% range held {cover(solid):.0%} of the time for players projected at 3 or more wins, "
              f"and {total['cover']:.0%} for the sum of the next {total['years']} seasons "
              f"({total['cover_top']:.0%} for the top 10%). For fringe players it holds more often, because a season "
              "can't be worth less than nothing.", "",
              "## Honest limits", "",
              "- Tested on BPM. The site's impact blend (mRAPM, DARKO, BPM) has no history, so for today's players the "
              "blend is put on the BPM scale first; that step cannot be tested yet.",
              "- Tested from full seasons. During a season the starting point is noisier than here.",
              "- Superstars run high: projections of 10 or more wins came in "
              f"{(star['pred'] - star['actual']).mean():.1f} wins lower ({star.height} projections, "
              f"{star['bbref_id'].n_unique()} players). Stars play fewer minutes "
              "than they used to.",
              f"- Regulars who missed most of a season (under 900 minutes after 1,800 or more, {hurt.height} cases): "
              f"projected {hurt['pred'].mean():.1f} wins for the next season, really added "
              f"{hurt['actual'].mean():.1f}. "
              "Slightly low for them; a separate term for missed time hardly changed the typical miss, so it was "
              "left out.",
              "- Age, minutes and past results only: no injury news, role changes or new teams.", ""]
    out = paths.root() / "reports" / "projection.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    console.print("\n".join(lines))
    if not wins:
        console.print("[red]does not beat 'repeat' at every horizon: not saved[/red]")
        raise typer.Exit(1)
    conf = load_conf()
    fit["horizons"] = [{a: ([round(v, 6) for v in b] if isinstance(b, list) else b) for a, b in h.items()}
                       for h in fit["horizons"]]
    fit["corr"] = [[round(v, 4) for v in r] for r in fit["corr"]]
    conf["projection"] = fit | {"seasons": [s0, s1], "rows": raw.height,
                                "total": {"years": total["years"], "cover": round(float(total["cover"]), 3)},
                                "test": [{a: round(b, 4) if isinstance(b, float) else b for a, b in x.items()}
                                         for x in res],
                                "fit_date": today().isoformat()}
    save_conf(conf)
    console.print(f"-> {out}\n-> {win_drivers_cfg_path()}")


@wins_app.command("market")
def wins_market() -> None:
    """Fit the market price (this season's veteran salaries on last season's box score and age) and test it on
    left-out players -> config/win_drivers.yaml (market_price) + reports/market_price.md. Only saved when it beats
    points and age alone."""
    from nba.clean.snapshot import snapshot_dates
    from nba.model.front_office import market_training
    from nba.model.market import cv as market_cv
    from nba.model.market import fit_market
    cfg = load_season_cfg()
    c = cfg.contract_value
    day = snapshot_dates()[-1]
    d = market_training(day, cfg)
    cap = c.cap_lines[cfg.bbref_year].cap
    lo = cfg.moneyball.min_salary / cap
    t = market_cv(d, c.market_lambda, lo, c.max_share)
    fit = fit_market(d, c.market_lambda)
    m = {k: (t[k]["r2"], t[k]["mae"] * cap / 1e6) for k in ("full", "points")}
    names = {"pts_pg": "Points", "reb_pg": "Rebounds", "ast_pg": "Assists", "blk_pg": "Blocks", "stl_pg": "Steals",
             "mpg": "Minutes a game", "games": "Games played"}
    lines = [f"# Market price ({day})", "",
             f"What teams pay a veteran with these numbers at this age: {cfg.season} salaries of {d.height} "
             "players not on rookie-scale deals, from their last season's box score (contracts are signed on past "
             "production). model/market.py.", "", "## On players left out of the fit", "",
             f"{t['repeats']} rounds of 10-fold cross-validation:", "",
             "| Model | Pay explained (R2) | Typical miss |", "|---|---:|---:|",
             f"| Box score and age | **{m['full'][0]:.2f}** | ${m['full'][1]:.1f}M |",
             f"| Points and age only | {m['points'][0]:.2f} | ${m['points'][1]:.1f}M |", "",
             f"The full model had the smaller error in {t['wins']} of {t['repeats']} rounds.", "",
             "## What moves pay", "", "One standard deviation more of each stat, others held equal:", "",
             "| Stat | Salary |", "|---|---:|",
             *[f"| {names[f]} | {'+' if b >= 0 else '-'}${abs(b) * cap / 1e6:.1f}M |"
               for f, b in sorted(zip(fit["features"], fit["coef"], strict=False), key=lambda x: -x[1])], "",
             "## Honest limits", "",
             "- It learns from deals already signed, some of them years ago under a lower cap, so it runs behind "
             "today's open market.",
             "- One salary year; no signing dates, so a new deal and an old one count the same.",
             "- Capped at the player's maximum (25, 30 or 35% of the cap by years in the league). Award-based "
             "exceptions are not modelled.", ""]
    out = paths.root() / "reports" / "market_price.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    console.print("\n".join(lines))
    if t["full"]["mae"] >= t["points"]["mae"] or t["full"]["r2"] <= t["points"]["r2"]:
        console.print("[red]does not beat points and age alone: not saved[/red]")
        raise typer.Exit(1)
    conf = load_conf()
    rnd = {k: [round(v, 6) for v in fit[k]] for k in ("mean", "sd", "coef")}
    conf["market_price"] = fit | rnd | {"intercept": round(fit["intercept"], 6), "cv_r2": round(t["full"]["r2"], 3),
                                        "cv_mae_usd": round(t["full"]["mae"] * cap), "fit_date": today().isoformat()}
    save_conf(conf)
    console.print(f"-> {out}\n-> {win_drivers_cfg_path()}")


def _lc(s: str) -> str:
    return s[:1].lower() + s[1:]
