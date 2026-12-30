"""The 'most underpaid player' story on money.html (owner plan 2026-12-16; on the impact rating since 2026-12-30): one
idea per scene, from a bench player's zero to the reveal, then the checks. Numbers come from model/surplus.py through
model/wins_data.current_value (info["surplus"]); wording is our own. Any missing piece drops the story, not the page."""

from __future__ import annotations

import html

import plotly.graph_objects as go
import polars as pl

from nba.model.surplus import robustness, value
from nba.site import brand, theme


def _m(v) -> str:
    """$ in millions, one decimal: $36.1M (sign kept)."""
    return "—" if v is None or v != v else f"{'-' if v < 0 else ''}${abs(v) / 1e6:.1f}M"


def _scene(step: str, head: str, body: str, visual: str = "", sid: str = "") -> str:
    i = f' id="{sid}"' if sid else ""
    return (f'<div class="mbs"{i}><div class="kicker">{step}</div><h3 class="mbs-h">{head}</h3>'
            f'<div class="mbs-b">{body}</div>{visual}</div>')


def shrink_chart(p: pl.DataFrame, base: dict) -> go.Figure:
    """Each player's two-season rating with no pull (k = 0) against the rating we use: small samples sit flat."""
    raw = value(p, base | {"k": 0.0, "curve": None}).select("player_id", pl.col("sv_talent").alias("raw"))
    q = p.join(raw, on="player_id").filter(pl.col("raw").is_not_null() & pl.col("sv_talent").is_not_null()
                                           & (pl.col("min").fill_null(0) > 0))
    mins = (q["min"].fill_null(0) + q["min_prev"].fill_null(0)).to_list()
    lo, hi = -8.0, 8.0
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=[lo, hi], y=[lo, hi], mode="lines", line=dict(color=theme.AXIS, dash="dot"),
                             hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scatter(
        x=q["raw"].clip(lo, hi).to_list(), y=q["sv_talent"].to_list(), mode="markers",
        marker=dict(size=7, color=mins, colorscale=theme.SEQ_BLUE, cmin=0, cmax=3500, opacity=0.85,
                    colorbar=dict(title=dict(text="Minutes,<br>2 seasons"), thickness=10)),
        text=[f"{n} ({t})<br>{m:,.0f} minutes" for n, t, m in zip(q["name"], q["team"], mins, strict=True)],
        hovertemplate="%{text}<br>Before: %{x:+.1f}<br>Used: %{y:+.1f}<extra></extra>", showlegend=False))
    fig.add_hline(y=base["r0"], line=dict(color=theme.TEXT2, width=1),
                  annotation=dict(text="typical player", font=dict(color=theme.TEXT2), xanchor="left"),
                  annotation_position="top left")
    theme.apply(fig, height=380)
    fig.update_layout(xaxis_title="Rating from the raw numbers (per 100)",
                      yaxis_title="Rating we use", xaxis_range=[lo, hi], yaxis_range=[-4, 7])
    return fig


def age_chart(curve: dict) -> go.Figure:
    c0, c1, c2 = curve["coef"]
    lo, hi = curve["range"]
    ages = list(range(19, 39))
    y = [c0 + c1 * (min(max(a, lo), hi) - 27) + c2 * (min(max(a, lo), hi) - 27) ** 2 for a in ages]
    fig = go.Figure(go.Bar(x=ages, y=y, marker_color=[theme.GOOD if v >= 0 else theme.BAD for v in y],
                           hovertemplate="Turning %{x}: %{y:+.2f} points<extra></extra>"))
    theme.apply(fig, height=300)
    fig.update_layout(xaxis_title="Age next season", yaxis_title="Average change (points per 100)")
    return fig


def worth_blocks(r: dict, base: dict) -> str:
    """Minimum salary + one block per win, then worth against salary as two bars."""
    w = max(r["sv_wins"], 0.0)
    whole = int(w)
    blocks = ['<span class="mbs-min" title="Minimum salary">MIN</span>']
    blocks += ['<span class="mbs-win"></span>'] * whole
    if w - whole >= 0.05:
        blocks.append(f'<span class="mbs-win" style="width:{(w - whole) * 22:.0f}px"></span>')
    top = max(r["sv_worth"], r["salary"])

    def bar(v, cls, lab):
        return (f'<div class="mbs-bar"><span>{lab}</span><i class="{cls}" style="width:{100 * v / top:.1f}%"></i>'
                f'<b>{_m(v)}</b></div>')
    return (f'<div class="mbs-blocks">{"".join(blocks)}</div>'
            f'<p class="mbs-note">{_m(base["min_salary"])} minimum + {w:.1f} wins × {_m(base["usd_per_win"])}</p>'
            + bar(r["sv_worth"], "worth", "Worth") + bar(r["salary"], "salary", "Paid"))


def hero_card(r: dict) -> str:
    img = brand.headshot_url(r["player_id"])
    lg = brand.logo_url(r["team"])
    return (f'<div class="mbs-hero" style="--tc:{brand.team_color(r["team"])}">'
            f'<img class="hs" src="{img}" alt="" onerror="this.remove()">'
            f'<div><div class="eyebrow"><img src="{lg}" alt="" onerror="this.remove()">{html.escape(r["team"])}'
            f' · age {r["age"]:.0f}</div><div class="nm">{html.escape(r["name"])}</div>'
            f'<div class="mbs-big">{_m(r["sv_surplus"])}<small>a season more than the salary</small></div></div></div>')


def rank_list(q: pl.DataFrame, n: int, root: str = "") -> str:
    rows = []
    for i, r in enumerate(q.head(n).iter_rows(named=True), 1):
        nm = html.escape(r["name"])
        if r.get("player_key"):
            nm = f'<a href="{root}players/{r["player_key"]}.html">{nm}</a>'
        rows.append(f'<li><span class="rk">{i}</span><span class="who">{nm} <small>{html.escape(r["team"])}'
                    f'</small></span><span class="v">{_m(r["sv_surplus"])}</span>'
                    f'<span class="sub">paid {_m(r["salary"])}, worth {_m(r["sv_worth"])}</span></li>')
    return f'<ol class="mbs-list">{"".join(rows)}</ol>'


def story(p: pl.DataFrame, info: dict, chart) -> str | None:
    sv = info.get("surplus")
    if not sv or "sv_surplus" not in p.columns:
        return None
    base, fit = sv["base"], sv["fit"]
    elig = pl.col("qualified") & pl.col("sv_story") & (pl.col("sv_deal") == "veteran")
    hero_id, grid = robustness(p, base, elig)
    if hero_id is None:
        return None
    r = p.filter(pl.col("player_id") == hero_id).row(0, named=True)
    q = p.filter(pl.col("qualified") & pl.col("sv_story") & pl.col("sv_surplus").is_not_null())
    main = q.filter(pl.col("sv_deal") == "veteran").sort("sv_surplus", descending=True)
    cheap = q.filter(pl.col("sv_deal").is_in(["rookie", "minimum"])).sort("sv_surplus", descending=True)
    wpp, repl, price = base["wins_per_point"], base["replacement"], base["usd_per_win"]
    rc, rp = r["r_now"], r.get("r_last")
    k = base["k"]
    ratio = base["w_cur"] / base["w_prev"] if base["w_prev"] else None
    times = "twice" if ratio == 2 else f"{ratio:g} times" if ratio else "all the weight compared with"
    scenes = [
        _scene("The question", "Who is the NBA's most underpaid player?",
               "<p>Every player's wins, priced in dollars and set against the salary. Six steps get there, and "
               "then we try to knock the answer down. This is the two-season view, so its dollars differ a little "
               "from this season's worth on the Player values tab.</p>"),
        _scene("Step 1", "Start from a bench player",
               f"<p>A team can always sign someone off the end of a bench for the minimum. That player is the zero "
               f"line: a rating of {repl:+.1f} points per 100 possessions. Every player is measured by the wins "
               f"they add over that, about {wpp:.1f} wins for each point over a full season of minutes.</p>"),
        _scene("Step 2", "Two seasons, not one hot month",
               f"<p>This season and last both count, and a minute this season counts {times} a minute "
               f"last season. {html.escape(r['name'])}: {rc:+.1f} this season over {r['min']:,.0f} minutes"
               + (f", {rp:+.1f} last season over {r['min_prev']:,.0f}." if rp is not None else ", no last season.")
               + "</p><p>The rating is the site's impact rating. It has no history, so last season's is rebuilt from "
               "last season's BPM and RAPM.</p>"),
        _scene("Step 3", "Barely played? Pulled toward typical",
               f"<p>Every player gets {k:,.0f} minutes of a typical player ({base['r0']:+.1f}) added in. A regular "
               f"hardly moves; someone with 200 minutes stays close to typical until the minutes prove otherwise. "
               f"The {k:,.0f} is fitted: it is the pull that best predicted this season from last season for "
               f"{fit['n']} players.</p>", chart(shrink_chart(p, base))),
    ]
    curve = base.get("curve")
    if curve:
        scenes.append(_scene("Step 4", "Adjust for age",
                             "<p>Each rating gets the average change players see in the year ahead: young players "
                             f"gain, older ones lose. {html.escape(r['name'])}, {r['age']:.0f}: "
                             f"{r['sv_age_adj']:+.2f} points.</p>", chart(age_chart(curve))))
    else:
        scenes.append(_scene("Step 4", "Adjust for age",
                             "<p>The age adjustment is built but switched off for now. One season against part of "
                             "another can't tell aging from luck; it switches on once 20 seasons of player history "
                             "are loaded.</p>"))
    scenes += [
        _scene("Step 5", "What does a win cost?",
               f"<p>Across the league, teams pay about <b>{_m(price)}</b> above the minimum for each win a player "
               "adds over a bench player. That is the going price of a win.</p>"),
        _scene("Step 6", "Worth = minimum + wins × price",
               f"<p>Worth minus salary is the bargain. {html.escape(r['name'])} adds {r['sv_wins']:.1f} wins at "
               "this season's pace:</p>", worth_blocks(r, base)),
        _scene("Left out on purpose", "Rookie deals and minimum contracts get their own list",
               "<p>League rules cap what these players can be paid, so they look like bargains almost by "
               "definition. Ranked on their own:</p>", rank_list(cheap, 5)),
        _scene("The answer", "The most underpaid player", hero_card(r), sid="mb-hero"),
    ]
    if rp is not None:
        wp = r.get("sv_wins_prev")
        rows = [("Last season", rp, r["min_prev"], wp), ("This season (pace)", rc, r["min"], r.get("war_pace"))]
        trs = "".join(f"<tr><td>{s}</td><td>{x:+.1f}</td><td>{m:,.0f}</td><td>{w:.1f}</td>"
                      f"<td>{_m(base['min_salary'] + max(w, 0) * price)}</td></tr>"
                      for s, x, m, w in rows if w is not None)
        scenes.append(_scene("Check 1", "Not one hot year",
                             f"<p>Each season on its own, at today's price of a win (salary {_m(r['salary'])}):</p>",
                             f'<div class="tablewrap"><table class="data"><thead><tr><th>Season</th><th>Rating</th>'
                             f'<th>Minutes</th><th>Wins</th><th>Worth</th></tr></thead><tbody>{trs}</tbody></table>'
                             f'</div>'))
    top1 = sum(g["hero_rank"] == 1 for g in grid)
    top5 = sum(g["hero_rank"] is not None and g["hero_rank"] <= 5 for g in grid)
    trs = "".join(f'<tr><td>{html.escape(g["label"])}</td><td class="{"good" if g["hero_rank"] == 1 else ""}">'
                  f'{"#" + str(g["hero_rank"]) if g["hero_rank"] else "—"}</td><td>{_m(g["hero_surplus"])}</td>'
                  f'<td>{g["kept"]}/10</td></tr>'
                  for g in grid)
    scenes.append(_scene("Check 2", "We tried to break it",
                         f"<p>Change one choice at a time and rank again. {html.escape(r['name'])} is #1 in {top1} "
                         f"of {len(grid)} versions and top 5 in {top5}.</p>",
                         '<div class="tablewrap"><table class="data"><thead><tr><th>Version</th><th>Rank</th>'
                         f'<th>Surplus</th><th>Top 10 kept</th></tr></thead><tbody>{trs}</tbody></table></div>'))
    scenes.append(_scene("The list", "Most underpaid, veteran contracts", rank_list(main, 10), sid="mb-list"))
    return f'<div class="mbs-story">{"".join(scenes)}</div>'
