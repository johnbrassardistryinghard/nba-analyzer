"""Moneyball page, win-drivers half: what wins (team four-factor model), how its prices moved, where each team's
margin comes from, what the salary market pays for, and a shortlist of players whose wins come from the skills it
underpays. Everything reads the frozen config/win_drivers.yaml (`nba wins fit` / `nba wins skills`) and the
committed box-score store; any missing piece drops its section instead of breaking the page."""

from __future__ import annotations

import datetime as dt

import plotly.graph_objects as go
import polars as pl
import yaml

from nba import paths
from nba.site import theme

LABELS = {"efg_pct": "Shooting (eFG%)", "tov_pct": "Turnovers (TOV%)", "orb_pct": "Offensive rebounds (ORB%)",
          "ftr": "Free throws (FT/FGA)", "opp_efg_pct": "Opponent shooting", "opp_tov_pct": "Forced turnovers",
          "drb_pct": "Defensive rebounds (DRB%)", "opp_ftr": "Opponent free throws"}
OFFENSE = ["efg_pct", "tov_pct", "orb_pct", "ftr"]
DEFENSE = ["opp_efg_pct", "opp_tov_pct", "drb_pct", "opp_ftr"]


def load_cfg() -> dict | None:
    p = paths.root() / "config" / "win_drivers.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else None


def season_label(y: int) -> str:
    return f"{y - 1}-{str(y)[2:]}"


def prices_chart(cfg: dict) -> go.Figure:
    """Points of net rating per one-SD-better team, offense and defense side by side (good direction = right)."""
    pr, sh = cfg["prices"], cfg.get("shapley", {})
    rows = [(f, abs(pr[f]["per_sd"]), sh.get(f, 0.0)) for f in OFFENSE + DEFENSE]
    rows.sort(key=lambda r: r[1])
    fig = go.Figure(go.Bar(
        x=[r[1] for r in rows], y=[LABELS[r[0]] for r in rows], orientation="h",
        marker=dict(color=[theme.BLUE if r[0] in OFFENSE else theme.ORANGE for r in rows]),
        text=[f"{r[1]:.1f}" for r in rows], textposition="outside", cliponaxis=False,
        customdata=[[100 * r[2]] for r in rows],
        hovertemplate="%{y}: +%{x:.2f} net rating per 1 SD better<br>%{customdata[0]:.0f}% of the spread "
                      "in team net ratings<extra></extra>"))
    fig.update_layout(xaxis_title="Net rating points per 1 SD better than average", showlegend=False,
                      margin=dict(l=190, r=40))
    return theme.apply(fig, 420)


def era_chart(cfg: dict) -> go.Figure:
    era = cfg.get("era") or []
    fig = go.Figure()
    for i, f in enumerate([*OFFENSE, "opp_efg_pct"]):
        fig.add_trace(go.Scatter(
            x=[season_label(e["season_end"]) for e in era], y=[abs(e[f]) for e in era], mode="lines",
            name=LABELS[f], line=dict(width=2.5, color=theme.CATEGORICAL[i]),
            hovertemplate=f"{LABELS[f]}, 5 seasons to %{{x}}: %{{y:.2f}}<extra></extra>"))
    fig.update_layout(yaxis_title="Net rating per 1 SD (5-season window)", legend=dict(orientation="h", y=-0.2))
    return theme.apply(fig, 440)


def contributions_chart(contrib: pl.DataFrame) -> go.Figure:
    from nba.model.factor_value import AREAS
    c = contrib.sort("predicted")
    fig = go.Figure()
    for i, area in enumerate(AREAS):
        fig.add_trace(go.Bar(x=c[area], y=c["team"], orientation="h", name=area,
                             marker=dict(color=theme.CATEGORICAL[i]),
                             hovertemplate=f"%{{y}} {area.lower()}: %{{x:+.1f}}<extra></extra>"))
    fig.add_trace(go.Scatter(x=c["predicted"], y=c["team"], mode="markers", name="Total",
                             marker=dict(symbol="line-ns-open", size=14, color=theme.TEXT, line=dict(width=2.5)),
                             hovertemplate="%{y} total: %{x:+.1f}<extra></extra>"))
    fig.update_layout(barmode="relative", xaxis_title="Net rating points vs an average team",
                      legend=dict(orientation="h", y=1.04, x=0), margin=dict(l=50))
    return theme.apply(fig, 820)


def skill_price_chart(sp: dict, skill_labels: dict) -> go.Figure:
    league = sp["usd_per_win_league"]
    rows = sorted([(k, v["usd_per_win"], v["se"]) for k, v in sp.items() if isinstance(v, dict)], key=lambda r: r[1])
    fig = go.Figure(go.Bar(
        x=[r[1] / 1e6 for r in rows], y=[skill_labels[r[0]] for r in rows], orientation="h",
        error_x=dict(type="data", array=[r[2] / 1e6 for r in rows], color=theme.AXIS, thickness=2, width=4),
        marker=dict(color=[theme.GOOD if r[1] + r[2] < 0.5 * league else theme.BLUE for r in rows]),
        hovertemplate="%{y}: $%{x:.1f}M per win<extra></extra>"))
    fig.add_vline(x=league / 1e6, line=dict(color=theme.GOLD, dash="dash", width=1.5),
                  annotation=dict(text=f"League price of a win ${league / 1e6:.1f}M", font=dict(color=theme.GOLD),
                                  yanchor="bottom"))
    fig.update_layout(xaxis_title="Salary paid per win of each skill ($M, ± 1 SE)", margin=dict(l=170))
    return theme.apply(fig, 380)


MONEYBALL_TEXT = """
<div class="prose">
<p><b>What the 2002 A's actually did.</b> Paul DePodesta worked backward: about 95 wins makes the playoffs, which
took a run differential near +135. He then regressed runs scored on team on-base percentage and slugging and found
a point of OBP was worth far more runs than its salary price suggested (Michael Lewis reports about three times a
point of slugging; later replications put it nearer 1.5 to 2 times). Players who walked a lot were cheap, so the
A's bought wins at a discount.</p>
<p><b>Did it work?</b> Economists Jorge Hakes and Raymond Sauer (2006) regressed salaries on OBP and slugging: from
1999 to 2003 the market paid little for OBP, and in 2004, the year after the book, the gap closed. That is the test
this page runs for the NBA below.</p>
<p><b>The NBA version.</b> Basketball's runs-to-wins chain is points per possession. Dean Oliver's four factors
(shooting, turnovers, rebounding, free throws, on both ends) explain almost all of a team's net rating, so we
regress net rating on them over 30 seasons, price each factor in wins, and then ask what the salary market pays
for each kind of win.</p>
</div>"""


def sections(D, section, chart, table, fmt) -> list[dict]:
    cfg = load_cfg()
    if not cfg or "prices" not in cfg:
        return []
    s0, s1 = cfg["seasons"]
    secs = [section("How Moneyball really worked", MONEYBALL_TEXT, wide=True)]
    sh = cfg.get("shapley", {})
    off = sum(sh.get(f, 0) for f in OFFENSE)
    ols = cfg.get("cv", {}).get("ols", {}).get("loso_rmse")
    shoot = 100 * (sh.get("efg_pct", 0) + sh.get("opp_efg_pct", 0))
    secs.append(section("What wins NBA games", chart(prices_chart(cfg)),
                        "What each of the four factors is worth to a team. Blue = offense, orange = defense.",
                        how=f"{cfg['n_team_seasons']} team-seasons, {season_label(s0)} to {season_label(s1)}. Net "
                        f"rating regressed on the eight four-factor stats (league-relative): R² {cfg['r2']:.3f}, "
                        f"{'about ' + format(ols, '.1f') + ' points of error on a season left out, ' if ols else ''}"
                        f"{cfg['wins_per_point']:.2f} wins per point of net rating. Blue = offense, orange = defense. "
                        f"Shooting on both ends explains {shoot:.0f}% "
                        f"of the spread between teams; offense as a whole {100 * off:.0f}%.", wide=True))
    if cfg.get("era"):
        secs.append(section("How the price of each skill has changed", chart(era_chart(cfg)),
                            "Offensive rebounding got more valuable over the years; free throws lost value.",
                            how="Each point refits the model on the five seasons ending that year. Offensive "
                            "rebounding got more valuable as teams stopped chasing them (the rare ones matter more); "
                            "free throws lost value.", wide=True))
    try:
        from nba.model.factor_value import SKILL_LABELS, skill_wins_pace, team_contributions
        from nba.model.wins_data import current_value
        p, tf, info = current_value(D["date"] if isinstance(D.get("date"), dt.date) else None)
    except Exception as e:  # box store or snapshot missing: keep the rest of the page
        print(f"  money: win-driver sections skipped ({type(e).__name__}: {e})")
        return secs
    m = info["model"]
    contrib = team_contributions(tf, m)
    secs.append(section("Where each team's margin comes from", chart(contributions_chart(contrib)),
                        "Each team's margin split into the four factors. The tick is the total the model predicts.",
                        how="This season's four factors (both ends) × the prices above, in net rating points vs an "
                        "average team. The tick is the total the model predicts; teams far from their real net "
                        "rating are winning or losing close games, not the factor battle.", wide=True))
    sp = cfg.get("skill_prices")
    labels = {**SKILL_LABELS}
    if sp:
        league = sp["usd_per_win_league"]
        skills = [k for k, v in sp.items() if isinstance(v, dict)]
        cheap = [k for k in skills if sp[k]["usd_per_win"] + sp[k]["se"] < 0.5 * league and k != "minutes"]
        paid = [k for k in skills if sp[k]["usd_per_win"] - sp[k]["se"] > 0.5 * league]
        cap = (f"The Hakes-Sauer test: {sp['n']} veterans' current salaries regressed on the wins each skill added "
               f"in {sp['season']}, controlling for age (rookie-scale deals left out). Green = paid well under half "
               "the price of a win. ")
        if paid:
            cap += f"The market pays for {_names(paid, labels)}"
            cap += f" and very little for {_names(cheap, labels)}. " if cheap else ". "
        cap += ("Getting to the line tracks scoring volume and shot creation, which the box score cannot value. One "
                "salary year and max contracts capped by rule: read it as where to look, not proof.")
        secs.append(section("What the salary market pays for", chart(skill_price_chart(sp, labels)),
                            "Green = skills paid well under half the price of a win.", how=cap, wide=True))
        q = p.filter(pl.col("qualified") & pl.col("salary").is_not_null() & pl.col("r_off").is_not_null())
        by = "pos_group" if "pos_group" in q.columns else None
        if cheap and q.height:
            qs = skill_wins_pace(q, m, cheap, by=by)
            med = qs["salary"].median()
            short = qs.filter(pl.col("salary") <= med).sort("skills_wins", descending=True).head(20)
            cols = [("name", "Player", ""), ("team", "Tm", ""), ("salary", "Salary", "usd"),
                    ("skills_wins", "Wins from underpaid skills", "signed")]
            cols += [(f"w_{k}", labels[k], "signed") for k in cheap]
            cols += [("value_usd", "Worth", "usd"), ("surplus", "Surplus", "usd_signed")]
            names = _names(cheap, labels)
            secs.append(section("Moneyball shortlist", table(short, cols, link=True),
                                "Players at or under the median salary, ranked by wins from underpaid skills.",
                                how=f"Qualified players paid at or under the median salary ({fmt(med, 'usd')}), ranked "
                                f"by full-season-pace wins from the skills the market underpays ({names}), each "
                                "measured against players at the same position (guards, wings, bigs) so centers' "
                                "rebounds don't crowd the list. Worth and surplus are the impact-model numbers used "
                                "in the tables below.", wide=True))
        if q.height:
            prof = skill_wins_pace(q, m, [], by=by).sort("value_usd", descending=True, nulls_last=True).head(30)
            cols = [("name", "Player", ""), ("team", "Tm", ""), ("value_usd", "Worth", "usd")]
            cols += [(f"w_{k}", labels[k], "signed") for k in ("shooting", "free_throws", "ball_security",
                                                               "off_rebounding", "defense")]
            secs.append(section("Where the top players' value comes from", table(prof, cols, link=True),
                                "The 30 most valuable players, with the wins that come from each part of their game.",
                                how="The 30 most valuable players by worth, with full-season-pace wins from each part "
                                "of the four factors against players at the same position (offense from their own "
                                "box score, defense from RAPM). The box score cannot see shot creation, so "
                                "ball-dominant creators look worse here than they are. That is why worth itself "
                                "still comes from the impact model, which predicted the second half of this season "
                                "slightly better in our test (reports/factor_wins.md).", wide=True))
    return secs


def _names(keys: list[str], labels: dict) -> str:
    n = [("defense" if k == "defense" else labels[k][:1].lower() + labels[k][1:]) for k in keys]
    return n[0] if len(n) == 1 else ", ".join(n[:-1]) + " and " + n[-1]
