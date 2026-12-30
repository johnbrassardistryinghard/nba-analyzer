"""Moneyball background charts: what wins (team four-factor model) and what the salary market pays for. Both read
the frozen config/win_drivers.yaml (`nba wins fit` / `nba wins skills`)."""

from __future__ import annotations

import plotly.graph_objects as go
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
this page runs for the NBA above.</p>
<p><b>The NBA version.</b> Basketball's runs-to-wins chain is points per possession. Dean Oliver's four factors
(shooting, turnovers, rebounding, free throws, on both ends) explain almost all of a team's net rating, so we
regress net rating on them over 30 seasons, price each factor in wins, and then ask what the salary market pays
for each kind of win.</p>
</div>"""
