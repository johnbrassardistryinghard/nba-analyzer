"""Server-rendered pages built from section lists: Dashboard, Roles, Awards, Money, Team Ratings, Outlook, Charts,
Methodology, Standings, plus the shared model notes."""

from __future__ import annotations

import html

import plotly.graph_objects as go
import polars as pl
import yaml

from nba import paths
from nba.config import load_rapm, load_season, load_shrinkage, load_weights
from nba.site import brand, theme
from nba.site.charts.catalog import player_charts, team_charts
from nba.site.charts.quadrant import quadrant
from nba.site.components import avatar, chart, fmt, leaderboard, note, section, table


def rating_note() -> str:
    """One sentence on how team ratings are built, for Outlook and Methodology."""
    g = load_season().game_ratings
    if not g.enabled:
        return "Rating = season net rating regressed toward average by games played, plus 15% recent form."
    hl = "no recency weighting" if g.half_life_days is None else f"a game {g.half_life_days:g} days old counts half"
    results = (f"every game's margin adjusted for the opponent and home court ({hl}), starting from "
               f"{g.carryover:.0%} of last season's rating and pulled toward it by {g.lambda_games:g} games' worth of "
               "evidence")
    ts = load_season().team_strength
    if not ts.enabled:
        return (f"Rating = points per 100 possessions better than an average team, from {results}. Tuned on 2025-26 "
                "and tested on every 2026-27 game, it beat the net-rating formula (reports/game_ratings.md).")
    return (f"Rating = points per 100 possessions better than an average team: {ts.w_results:.2f} × a results "
            f"rating ({results}) + {ts.w_players:.2f} × a roster rating (each player's mRAPM times his expected "
            f"minutes, the mean of his last {ts.recent_games} games, for players seen in the last {ts.roster_days} "
            "days). The weights were fitted game by game on earlier games only; the blend beat the results rating "
            "alone on every 2026-27 game (reports/team_strength.md).")

def sim_note() -> str:
    """How the season sim treats the future (Outlook, Methodology)."""
    sc = load_season().sim
    parts = ["Each simulation also draws every team's true strength from its uncertainty"]
    if sc.drift > 0:
        parts.append(f"lets it wander week by week ({sc.drift:g} points per 100 per √day, so games further away are "
                     "less certain)")
    if sc.return_dates:
        parts.append("keeps players ruled out on ESPN's injury report out until ESPN's expected return date")
    tail = ", ".join(parts[1:])
    return (parts[0] + (f", {tail}" if tail else "") + ". Backtested on 2025-26 and on every 2026-27 date "
            "(reports/sim.md).")


def absence_note() -> str:
    """How a player ruled out moves his team's rating (Games page, Methodology)."""
    if load_season().team_strength.enabled:
        w = load_season().team_strength.w_players
        return ("his minutes go to his teammates in proportion to theirs, and the team's roster rating changes by "
                f"the difference (× {w:.2f}, the roster rating's weight). Losing a player better than his "
                "teammates costs points; sitting one who is worse can even help")
    return ("his team loses what he adds over a replacement-level player at his minutes (the trade machine's value), "
            "scaled by the share of games he has played, because the team's rating already includes the games he "
            "missed")

def page_dashboard(D) -> list[dict]:
    p, t = D["players"], D["teams"]
    q = p.filter(pl.col("qualified"))
    ranked = q.sort("best_player", descending=True)
    top, second = ranked.row(0, named=True), ranked.row(1, named=True)
    tp = t.sort("power_score", descending=True).row(0, named=True)
    to = t.sort("offense_score", descending=True).row(0, named=True)
    td = t.sort("defense_score", descending=True).row(0, named=True)

    tc = brand.team_color(top["team"])
    lead = top["best_player"] - second["best_player"]
    tier = f'<span class="tier t1">{html.escape(top["tier"])}</span>' if top.get("tier") else ""
    hero = (
        f'<div class="hero" style="--tc:{tc}">'
        f'<img class="watermark" src="{brand.logo_url(top["team"])}" alt="" onerror="this.remove()">'
        f'<div class="info"><div class="eyebrow"><img src="{brand.logo_url(top["team"])}" alt="" '
        f'onerror="this.remove()">#1 Player · {html.escape(top["team"])}</div>'
        f'<div class="name">{html.escape(top["name"])}<small>{lead:+.1f} clear of {html.escape(second["name"])}'
        f'</small></div><div class="stats">'
        f'<div class="big"><small>Best Player</small>{top["best_player"]:.1f}</div>'
        f'<div class="mini"><small>PTS</small>{fmt(top.get("pts_pg"))}</div>'
        f'<div class="mini"><small>REB</small>{fmt(top.get("reb_pg"))}</div>'
        f'<div class="mini"><small>AST</small>{fmt(top.get("ast_pg"))}</div>'
        f'<div class="mini"><small>RAPM</small>{fmt(top.get("rapm"), "signed")}</div>'
        f'{tier}'
        f'</div></div><div class="shot"><img src="{brand.headshot_url(top.get("player_id"), "1040x760")}" alt="" '
        f'onerror="this.remove()"></div></div>')

    def card(k, team, v, s):
        lg = brand.logo_url(team)
        img = f'<img src="{lg}" alt="" onerror="this.remove()">' if lg else ""
        return (f'<div class="card" style="--tc:{brand.team_color(team)}"><div class="k">{k}</div>'
                f'<div class="v">{img}{html.escape(v)}</div><div class="s">{s}</div></div>')
    cards = [card("#1 team · power", tp["team"], tp["team"], f'{tp["w"]}-{tp["l"]} · net rating {tp["net_rtg"]:+.1f}')]
    sim = D["sim"]
    if sim.height and "title_pct" in sim.columns:
        fav = sim.sort("title_pct", descending=True).row(0, named=True)
        cards.append(card("Title favorite", fav["team"], fav["team"],
                          f'{fav["title_pct"]:.0f}% to win it all · {fav["proj_w"]:.0f} projected wins'))
    cards.append(card("Best offense", to["team"], to["team"], f'{to["ortg"]:.1f} points per 100'))
    cards.append(card("Best defense", td["team"], td["team"], f'{td["drtg"]:.1f} allowed per 100'))
    secs = [section("", f'<div class="dash-top">{hero}<div class="cards">{"".join(cards)}</div></div>',
                    wide=True, bare=True)]
    secs.append(section("Top 10 players", leaderboard(q, "best_player", sub=lambda r: r.get("tier") or "")))
    from nba.site.thisweek import dashboard_teaser
    if (teaser := dashboard_teaser(D.get("week"))) is not None:
        secs.append(teaser)
    secs.append(section("Top 10 offense", leaderboard(q, "offense_score")))
    secs.append(section("Top 10 defense", leaderboard(q, "defense_score")))
    secs.append(section("Most valuable to his team", leaderboard(
        q, "most_valuable", sub=lambda r: f'{fmt(r.get("team_load"), "pct")} of team load')))
    names = {r["team"]: r.get("name") for r in t.iter_rows(named=True)}
    secs.append(section("Power rankings", leaderboard(
        t.with_columns(pl.col("team").replace_strict(names, default=None).alias("name")) if "name" not in t.columns
        else t, "power_score", kind="team",
        sub=lambda r: f'{r["w"]}-{r["l"]} · net {r["net_rtg"]:+.1f}')))

    a = D["awards"]
    if a.height:
        items = []
        for award in ("MVP", "DPOY", "ROY", "6MOY", "MIP", "Clutch"):
            x = a.filter((pl.col("award") == award) & (pl.col("rank") == 1))
            if x.height:
                r = x.row(0, named=True)
                pid = p.filter(pl.col("name") == r["name"])["player_id"]
                key = p.filter(pl.col("name") == r["name"])["player_key"]
                nm = (f'<a href="players/{key[0]}.html">{html.escape(r["name"])}</a>' if key.len()
                      else f'<span class="nm">{html.escape(r["name"])}</span>')
                items.append(f'<li><span class="rk" style="font-size:13px">{award}</span>'
                             f'{avatar(pid[0] if pid.len() else None, r["team"], r["name"], cls="")}'
                             f'<span class="who">{nm}<small><i class="tdot" style="--tc:{brand.team_color(r["team"])}">'
                             f'</i>{html.escape(r["team"])} · {html.escape(str(r.get("record") or ""))}</small></span>'
                             f'<span class="bar"><i style="width:{max(2, min(100, r["score"])):.0f}%"></i></span>'
                             f'<span class="val">{fmt(r["score"], "odds" if award == "MVP" else "1")}</span></li>')
        secs.append(section("Award race leaders", '<ul class="lb aw">' + "".join(items) + "</ul>"
                            '<p class="cap"><a href="awards.html">All award races →</a></p>'))
    eff = next((c for c in team_charts(t) if c.key == "efficiency"), None)
    if eff:
        secs.append(section("Efficiency map", chart(eff.fig), eff.caption, wide=True))
    return secs

def value_note() -> str:
    """What goes into Most Valuable, for the Player Rankings page (weights from config/weights.yaml)."""
    parts = ", ".join(f"{m.note if any(ch.isupper() for ch in m.note[1:]) else m.note.lower()} ({m.weight:.0%})"
                      for m in load_weights().blocks["most_valuable"])
    return f"Most Valuable is how much his team leans on him: {parts}, each as a percentile among qualified players."

def page_roles(D) -> list[dict]:
    r = D["players"].filter(pl.col("role_eligible").fill_null(False)).sort("role_rank")
    if r.height == 0:
        return [section("Role players", "<p>No role-player clustering for this snapshot.</p>")]
    opts = "".join(f'<option value="{html.escape(a)}">{html.escape(a)} ({n})</option>' for a, n in
                   r.group_by("archetype").len().sort("len", descending=True).iter_rows())
    sel = (f'<div class="controls"><label>Archetype <select class="rowfilter"><option value="">All</option>{opts}'
           '</select></label></div>')
    return [section("Ranked by role score", sel + table(r, [
        ("role_rank", "#", "int"), ("name", "Player", ""), ("team", "Tm", ""), ("archetype", "Archetype", ""),
        ("role_traits", "Defining traits", ""), ("role_score", "Role score", "1"), ("impact_score", "Impact", "1"),
        ("defense_score", "Def", "1"), ("mpg", "MPG", "1"), ("usg_pct", "USG", "pct")],
        heat_cols={"role_score", "impact_score", "defense_score"}, link=True, row_attr="archetype"),
        "Complementary players, grouped by how they play and ranked within the league.",
        how=f"Players with usage ≤ 20% outside the top 30, clustered (Gaussian mixture, k = "
        f"{r['role_k'][0] if 'role_k' in r.columns else '?'} by BIC) on shot diet, playmaking, rebounding, defense, "
        "hustle and size. Archetype names come from matching each cluster to templates.", wide=True)]

def page_awards(D) -> list[dict]:
    a = D["awards"]
    secs = []
    ids = D["players"].select("name", "player_id", "player_key").unique("name")

    def sub(r):
        return f'{html.escape(str(r.get("record") or ""))} · {html.escape(str(r.get("reason") or ""))}'
    for award in a["award"].unique(maintain_order=True).to_list() if a.height else []:
        if award == "MVP Deserves":
            continue
        x = a.filter(pl.col("award") == award).join(ids, on="name", how="left")
        if award == "MVP":
            d = a.filter(pl.col("award") == "MVP Deserves").join(ids, on="name", how="left")
            body = ('<div class="tabs"><button class="on" data-tab="0">Likely winner</button>'
                    '<button data-tab="1">Who deserves it</button></div>'
                    f'<div class="tabpane">{leaderboard(x, "score", vfmt="odds", vmax=None, sub=sub)}'
                    + note("Chance to win the vote, from a model fit to real MVP ballots.",
                           "The voter model is fit to the ballots of 2017-18 to 2025-26: points per game, conference "
                           "seed, team record, BPM, VORP and our scores. It picked 7 of 9 past winners out of sample. "
                           "Team records use the projected final standings from the simulation.") + '</div>'
                    f'<div class="tabpane" hidden>{leaderboard(d, "score", sub=sub)}'
                    + note("Our view of who is best: 70% Best Player + 30% Most Valuable.",
                           "It rates who is best, which is not always who wins the vote: see Methodology → MVP voter "
                           "model.") + '</div>')
            secs.append(section("MVP", body))
            continue
        secs.append(section(award, leaderboard(x, "score", sub=sub)))
    h = D["aw_hist"]
    for award in ("MVP", "DPOY", "ROY"):
        if h.height == 0:
            break
        cur = a.filter(pl.col("award") == award).head(6)["name"].to_list()
        x = h.filter((pl.col("award") == award) & pl.col("name").is_in(cur)).sort("snapshot_date")
        if x.height:
            fig = go.Figure()
            for k, n in enumerate(cur):
                s = x.filter(pl.col("name") == n)
                fig.add_trace(go.Scatter(x=s["snapshot_date"], y=s["score"], mode="lines", name=n,
                                         line=dict(width=3 if k == 0 else 1.8, color=theme.CATEGORICAL[k]),
                                         hovertemplate=f"{n}: %{{y:.1f}}<extra></extra>"))
                if s.height and k == 0:   # the legend names the rest: their end labels would overlap
                    fig.add_annotation(x=s["snapshot_date"][-1], y=s["score"][-1], text=n.split()[-1], showarrow=False,
                                       xanchor="left", xshift=6, font=dict(size=11, color=theme.TEXT2))
            fig.update_layout(title=f"{award} race over the season", hovermode="x unified",
                              yaxis_title="Win probability (%)" if award == "MVP" else "Award score",
                              margin=dict(r=110))
            secs.append(section(f"{award} race over time", chart(theme.apply(fig, 380)),
                                "Each line is one of today's top six candidates, day by day.",
                                how="Each line is a current top-6 candidate's award score in every daily snapshot "
                                "(a candidate disappears on days he was not top 10 or not yet eligible)."
                                + (" MVP: win probability; days rebuilt from the opening-night backfill lack BPM and "
                                   "VORP, so their odds are flatter." if award == "MVP" else ""), wide=True))
    return secs

MONEY_COLS = [("name", "Player", ""), ("team", "Tm", ""), ("surplus", "Surplus", "usd_signed"),
              ("value_usd", "Worth", "usd"), ("salary", "Salary", "usd"), ("war_pace", "WAR pace", "1"),
              ("best_player", "Best", "1"), ("age", "Age", "int"), ("contract_years", "Yrs left", "int")]

def page_money(D) -> list[dict]:
    from nba.model.money import market_rate, war_pace
    p, t = D["players"], D["teams"]
    cfg = load_season().moneyball
    if cfg is None or "surplus" not in p.columns or p["salary"].drop_nulls().len() == 0:
        return [section("Moneyball", "<p>No contract data in this snapshot yet.</p>", wide=True)]
    _, pace = war_pace(p, cfg)
    rate = market_rate(p["salary"].cast(pl.Float64).fill_null(float("nan")).to_numpy(), pace, cfg)
    q = p.filter(pl.col("qualified") & pl.col("surplus").is_not_null())
    games = int(t["games"].median()) if "games" in t.columns else 0
    bb, op = q.sort("surplus", descending=True).row(0, named=True), q.sort("surplus").row(0, named=True)

    def card(k, team, v, s):
        lg = brand.logo_url(team) if team else None
        img = f'<img src="{lg}" alt="" onerror="this.remove()">' if lg else ""
        return (f'<div class="card" style="--tc:{brand.team_color(team) if team else "var(--blue)"}">'
                f'<div class="k">{k}</div><div class="v">{img}{html.escape(v)}</div><div class="s">{s}</div></div>')
    cards = [card("Market price of a win", None, f"{fmt(rate, 'usd')} per WAR",
                  f"league money above the minimum ÷ wins above replacement ({games} games in)"),
             card("Best bargain", bb["team"], bb["name"],
                  f'worth {fmt(bb["value_usd"], "usd")}, paid {fmt(bb["salary"], "usd")}'),
             card("Biggest overpay", op["team"], op["name"],
                  f'worth {fmt(op["value_usd"], "usd")}, paid {fmt(op["salary"], "usd")}')]
    if "team_surplus" in t.columns and t["team_surplus"].drop_nulls().len():
        te = t.sort("team_surplus", descending=True, nulls_last=True).row(0, named=True)
        cards.append(card("Most efficient payroll", te["team"], te["team"],
                          f'{fmt(te["team_surplus"], "usd_signed")} of value over a {fmt(te["payroll"], "usd")} payroll'))
    from nba.site import money_page, money_wins
    v3 = money_page.sections(D, section, chart, table, fmt)
    if v3:  # players-first page (player formula); payroll vs wins kept at the end
        return v3[:-1] + payroll_vs_wins(t, section) + v3[-1:]
    secs = [section("", f'<div class="cards">{"".join(cards)}</div>', wide=True, bare=True)]
    secs += money_wins.sections(D, section, chart, table, fmt)
    cap = (f"Worth = the minimum salary plus wins above replacement at full-season pace × {fmt(rate, 'usd')} per win "
           "(WAR = our impact-ensemble VORP × 2.7). Salaries: Basketball-Reference, 2026-27. Qualified players only; "
           f"after {games} games the pace is still noisy.")
    secs.append(section("Bargains", table(q.sort("surplus", descending=True).head(20), MONEY_COLS,
                                          heat_cols={"best_player"}, link=True),
                        "Paid less than their play is worth at the market price of a win.", how=cap, wide=True))
    secs.append(section("Overpays", table(q.sort("surplus").head(20), MONEY_COLS, heat_cols={"best_player"},
                                          link=True), "Same scale. Long injuries show up here: a max salary with "
                                                      "few games played is worth little so far.", wide=True))
    if "team_surplus" in t.columns:
        secs += payroll_vs_wins(t, section)
        secs.append(section("Team payroll efficiency", table(t.sort("team_surplus", descending=True, nulls_last=True), [
            ("surplus_rank", "#", "int"), ("team", "Team", ""), ("w", "W", "int"), ("l", "L", "int"),
            ("payroll", "Payroll", "usd"), ("team_value", "Value produced", "usd"),
            ("team_surplus", "Surplus", "usd_signed"), ("payroll_per_win", "Payroll per win", "usd"),
            ("payroll_rank", "Payroll rank", "int")]),
            "What each team's contracted players are worth against what they are paid.",
            how="Value produced = the worth of this season's contracted players at full-season pace. Payroll includes "
            "players who have not played, so injured salary counts against the team. Payroll per win = payroll "
            "spent so far ÷ wins. Traded players count for their current team.", wide=True))
    return secs

def payroll_vs_wins(t: pl.DataFrame, section) -> list[dict]:
    if "payroll" not in t.columns or t["payroll"].drop_nulls().len() == 0:
        return []
    tm = t.with_columns((pl.col("payroll") / 1e6).alias("payroll_m"))
    logos = {x: brand.logo_url(x) for x in tm["team"].to_list() if brand.logo_url(x)}
    fig = quadrant(tm, "payroll_m", "win_pct", label="team", annotate_top=30, hover=["w", "l"], logos=logos,
                   height=600, x_title="Payroll ($M)", y_title="Win %",
                   quadrant_labels=("Paying and winning", "Paying, losing", "Winning on a budget",
                                    "Cheap and losing"))
    return [section("Payroll vs wins", chart(fig), "Lines are league medians. Top-left teams win without spending; "
                    "bottom-right teams spend without winning.", wide=True)]

def page_teams(D) -> list[dict]:
    t = D["teams"].sort("power_rank")
    secs = [section("Team rankings", table(t, [
        ("power_rank", "#", "int"), ("team", "Team", ""), ("conference", "Conf", ""), ("w", "W", "int"), ("l", "L", "int"),
        ("win_pct", "Win%", "pct"), ("mov", "MOV", "signed"), ("srs", "SRS", "signed"), ("ortg", "ORtg", "1"),
        ("drtg", "DRtg", "1"), ("net_rtg", "NRtg", "signed"), ("pace", "Pace", "1"), ("power_score", "Power", "1"),
        ("offense_score", "Off", "1"), ("defense_score", "Def", "1")],
        heat_cols={"power_score", "offense_score", "defense_score"}, root=""),
        "Click a team for its own page: roster, identity, trends and odds.", wide=True)]
    th = D["hist_t"].filter(pl.col("power_rank").is_not_null())
    for c in team_charts(D["teams"], th):
        if c.key in ("efficiency", "efficiency_season"):
            secs.append(section(c.title, chart(c.fig), c.caption, wide=True))
    if th.height:
        fig = go.Figure()
        top5 = t.head(5)["team"].to_list()
        order = [tm for tm in th["team"].unique().sort().to_list() if tm not in top5] + top5
        for team in order:
            s = th.filter(pl.col("team") == team).sort("snapshot_date")
            hi = team in top5
            fig.add_trace(go.Scatter(x=s["snapshot_date"], y=s["power_rank"], mode="lines", name=team,
                                     line=dict(width=3 if hi else 1.2,
                                               color=theme.CATEGORICAL[top5.index(team)] if hi else "#2b3858"),
                                     hovertemplate=f"{team}: #%{{y}}<extra></extra>"))
            if hi and s.height:
                fig.add_annotation(x=s["snapshot_date"][-1], y=s["power_rank"][-1], text=team, showarrow=False,
                                   xanchor="left", xshift=6, font=dict(size=11, color=theme.TEXT))
        fig.update_yaxes(autorange="reversed", title="Power rank", dtick=5)
        fig.update_layout(title="Power-ranking bump chart", margin=dict(r=70))
        secs.append(section("Power rank over the season", chart(theme.apply(fig, 560)),
                            "Today's top five are highlighted; click any team in the legend to isolate it.", wide=True))
    return secs

def page_outlook(D) -> list[dict]:
    s = D["sim"]
    if s.height == 0:
        return [section("Season simulation", "<p>No simulation for this snapshot.</p>")]
    secs = [section("Projected standings (10,000 simulated seasons)", table(s, [
        ("team", "Team", ""), ("conference", "Conf", ""), ("sim_rating", "Rating", "signed"), ("proj_w", "Proj W", "1"),
        ("proj_l", "Proj L", "1"), ("w_p10", "W 10%", "int"), ("w_p90", "W 90%", "int"), ("playoff_pct", "Playoffs %", "1"),
        ("playin_pct", "Play-in %", "1"), ("finals_pct", "Finals %", "1"), ("title_pct", "Title %", "1")],
        heat_cols={"playoff_pct"}, root=""),
        "Every remaining game played 10,000 times. W 10% and W 90% are a bad and a good season for that team.",
        how=rating_note() + " " + sim_note(), wide=True)]
    ret = D.get("returns")
    if ret is not None and ret.height and "on_roster" in ret.columns:
        r = ret.filter(pl.col("on_roster")).sort("return_date", "delta").with_columns(
            pl.col("return_date").map_elements(lambda d: f"{d:%b} {d.day}, {d.year}", return_dtype=pl.Utf8)
            .alias("back"))
        secs.append(section("Expected returns", table(r, [
            ("name", "Player", ""), ("team", "Team", ""), ("back", "Back (ESPN)", ""),
            ("delta", "Team rating while out", "signed")], link=True, root=""),
            "Players ruled out this morning, with ESPN's return date and what the team's rating loses until then.",
            how="Players ruled out this morning. Until ESPN's expected return date each one comes off his team's roster "
            "rating in the simulations (his minutes go to his teammates); a date after the season means out for the "
            "season. Rating change in points per 100.", wide=True))
    fig = go.Figure()
    s2 = s.sort("proj_w")
    fig.add_trace(go.Scatter(x=s2["proj_w"], y=s2["team"], mode="markers", marker=dict(size=11, color=theme.BLUE,
                                                                               line=dict(width=1.5, color=theme.PANEL)),
                             error_x=dict(type="data", symmetric=False, array=(s2["w_p90"] - s2["proj_w"]).to_list(),
                                          arrayminus=(s2["proj_w"] - s2["w_p10"]).to_list(), color=theme.AXIS,
                                          thickness=3, width=0),
                             hovertemplate="%{y}: %{x:.1f} wins<extra></extra>"))
    fig.update_layout(title="Projected wins with 10th–90th percentile range", xaxis_title="Wins")
    secs.append(section("Win totals", chart(theme.apply(fig, 760))))
    sd = D["seeds"]
    if sd.height:
        for conf in ("East", "West"):
            teams_c = s.filter(pl.col("conference") == conf).sort("avg_seed")["team"].to_list()
            z = [[sd.filter((pl.col("team") == tm) & (pl.col("seed") == k))["pct"].sum() for k in range(1, 16)]
                 for tm in teams_c]
            fig = go.Figure(go.Heatmap(z=z, x=[str(k) for k in range(1, 16)], y=teams_c, colorscale=theme.SEQ_BLUE,
                                       xgap=2, ygap=2, colorbar=dict(outlinewidth=0, thickness=10),
                                       hovertemplate="%{y} seed %{x}: %{z:.1f}%<extra></extra>",
                                       text=[[f"{v:.0f}" if v >= 1 else "" for v in row] for row in z],
                                       texttemplate="%{text}", textfont=dict(color=theme.TEXT, size=11)))
            fig.update_yaxes(autorange="reversed")
            fig.update_layout(title=f"{conf}: seed distribution (%)", xaxis_title="Seed")
            secs.append(section(f"{conf} seeds", chart(theme.apply(fig, 520))))
    return secs

def chart_sections(D) -> tuple[list[dict], list[dict]]:
    """Charts page: (team charts, player charts), one panel each."""
    th = D["hist_t"].filter(pl.col("ortg").is_not_null())
    return tuple([section(c.title, chart(c.fig), c.caption, wide=True, how=c.how) for c in cs]
                 for cs in (team_charts(D["teams"], th), player_charts(D["players"])))

def page_methodology(D) -> list[dict]:
    w = load_weights()
    secs = []
    for name, metrics in w.blocks.items():
        rows = "".join(f"<tr><td>{m.metric}</td><td>{m.weight:.1%}</td><td>{'+1' if m.direction > 0 else '−1'}</td>"
                       f'<td class="l wrap">{html.escape(m.note)}</td></tr>' for m in metrics)
        title = name.upper() if name in ("roy", "mip", "dpoy", "mvp") else name.replace("_", " ").title()
        secs.append(section(title, '<div class="tablewrap"><table class="data">'
                            "<thead><tr><th>metric</th><th>weight</th><th>direction</th><th class=\"l\">note</th></tr></thead>"
                            f"<tbody>{rows}</tbody></table></div>"))
    rel = w.reliability.model_dump()
    secs.insert(0, section("How scores work", (
        "<p>Every score is a 0–100 composite: each metric is converted to a percentile among <b>qualified</b> "
        f"players (≥ {w.reliability.min_games} games and ≥ {w.reliability.min_mpg:g} MPG, pro-rated early in the "
        "season), multiplied by its weight, and averaged. Direction −1 means lower is better. Defense is "
        "percentiled within position (G/F/C).</p>"
        f"<p>Small samples: <b>{rel['small_sample_method']}</b>. Each rate stat is shrunk toward its position "
        "group's average by w = minutes / (minutes + k), with k estimated from split-half reliability "
        "(or a method-of-moments fit). Values of k below.</p>"
        "<p>RAPM is our own ridge regression on lineup stints from play-by-play (stats.nba.com rotations on local "
        "runs, ESPN play-by-play on cloud runs: the two agree at r = 0.996, see reports/rapm_espn.md); xRAPM uses a "
        "BPM prior and is labelled separately. <b>mRAPM</b> (multi-season) is the same ridge with last season's RAPM "
        f"(from ESPN play-by-play) as the prior, scaled by {load_rapm().prev_season_scale:g}, so early-season values "
        "lean on what a player did last year until this season's possessions outweigh it (reports/rapm_prior.md). "
        "Since 2026-12-17 rankings use mRAPM (owner decision): it is the RAPM member of the impact ensemble and the "
        "RAPM-defense part of DPOY; pure RAPM stands in on days without last season's prior. All weights live in "
        "config/weights.yaml — this page is generated from it.</p>"),
        wide=True))
    from nba.model.mvp import LABELS, load_model
    mm = load_model()
    if mm:
        rows = "".join(f"<tr><td>{html.escape(LABELS.get(f, f))}</td><td>{b:+.2f}</td></tr>"
                       for f, b in sorted(mm["coefficients"].items(), key=lambda x: -abs(x[1])))
        cv = mm["cv"]
        secs.append(section("MVP voter model", (
            f"<p>Fit to real MVP ballots ({mm['seasons'][0]} to {mm['seasons'][-1]}). Out of sample it picked "
            f"<b>{cv['winner_hits']} of {cv['seasons']}</b> winners (our 'who deserves it' ranking: "
            f"{cv['baseline_winner_hits']} of {cv['seasons']}); top-5 overlap {cv['top5_overlap']:.2f} vs "
            f"{cv['baseline_top5_overlap']:.2f}. Voters reward scoring volume, team seed and record on top of "
            "impact. Our percentile scores also compress the elite tier, so they under-sell historic seasons "
            "(huge VORP/BPM).</p><p>Weights on within-season z-scores:</p>"
            f'<div class="tablewrap"><table class="data"><tbody>{rows}</tbody></table></div>'), wide=False))
    from nba.model.studio import load_presets
    fo = next((p for p in load_presets([]) if p["key"] == "front_office"), None)
    fo_txt = (f" <b>Front Office</b> is fit to winning: the block weights that best predict a roster's net rating the "
              f"next season. Tested on seasons the fit never saw, it scores r = {fo['cv']['r_front_office']:.3f} vs "
              f"{fo['cv']['r_default']:.3f} for our default, a near tie, so the default stays (reports/front_office.md)."
              if fo and fo.get("cv") else "")
    lc = load_season().lineups
    if lc is not None:
        secs.append(section("Lineups", (
            "<p>Built from our play-by-play stints (the same ones RAPM uses). Net rating = points scored minus allowed "
            "per 100 possessions with that unit on the floor. <b>Expected</b> = the sum of the five players' RAPM "
            "(for pairs and trios: the five who were actually out there with them). Fitting RAPM on the first half "
            "of the season and predicting the second, Expected beats a unit's own earlier net rating for both "
            "five-man units and pairs (reports/lineups.md), so team pages rank by it. Closing = the last "
            f"{lc.clutch_seconds / 60:g} minutes of the 4th quarter and overtime with the score within "
            f"{lc.clutch_margin:g}.</p>"), wide=False))
    tc = load_season().trade
    if tc is not None:
        secs.append(section("Trade machine", (
            "<p>A team's minutes-weighted sum of player impact (our impact ensemble, points per 100) tracks its net "
            f"rating closely, at about {tc.net_per_impact:.2f} points of net rating per point of summed impact. So a "
            f"player is worth {tc.net_per_impact:.2f} × (impact − replacement level {tc.replacement_impact:+.2f}) × "
            "minutes per game ÷ 48 to his team's rating; a trade moves those values, with replacement-level players "
            "covering the minutes in between. The season is then re-simulated in your browser with the same random "
            "draws before and after (the browser simulation matches the published one within about 0.2 wins). Tested "
            "out of sample on real changes in who played (injuries, rotations): between the two halves of the season "
            "so far it predicts the change in each team's margin with r ≈ 0.49 (reports/trade.md). Salaries: a "
            "simplified 125% + $250k matching check, shown as a warning only.</p>"), wide=False))
    gc = load_season().live_games()
    if gc is not None:
        secs.append(section("Games: odds and props", (
            f"<p>Each game's margin comes from the two teams' ratings (the season simulation's). {rating_note()} "
            "The rating gap is scaled by the expected pace, plus home court, minus "
            f"{gc.b2b_points:g} points for a team on the second night of a back-to-back. Win probability = Φ(margin ÷ "
            f"{gc.margin_sd:g}). The total uses each offense against the other defense, both regressed toward the "
            "league average. For a player ruled out on ESPN's injury report (Out, Doubtful), "
            f"{absence_note()}. The prediction is frozen each morning "
            "with the sportsbook line ESPN shows, so the live record compares both against final scores. Player "
            "props = recent minutes (recency-weighted) × season per-minute production × the game's pace, with a "
            "negative-binomial spread fitted to this season's games, from the stored box score of every game "
            "(identical props to the stats.nba.com game log: reports/props_box.md). Tested walk-forward (reports/games.md): the "
            "game model beats 'better record wins' and 'home team' on Brier score; the props are about as accurate as "
            "a season average, because minutes and news, not box scores, are where the real edge is.</p>"),
            wide=False))
    wk = load_season().weekly
    if wk is not None:
        secs.append(section("This Week", (
            f"<p>Every snapshot is kept, so This Week compares today's with the latest one at least {wk.window_days} "
            f"days older. Risers and fallers = change in Best Player score, among players ranked in the top "
            f"{wk.pool_rank} at either date (deep-bench swings are mostly noise). A score can move without the player "
            "playing: percentiles shift when others play, and RAPM is refit every day. Week lines (PTS / REB / AST) "
            "come from the box score of every game (ESPN; identical to the stats.nba.com game log, "
            "reports/weekly_lines.md). A Monday post freezes each week in posts/ as published. Across the season so "
            "far, one week's change predicts the next week's slightly in reverse (reports/weekly.md), so a rise is "
            "news, not a forecast.</p>"), wide=False))
    sq = load_season().shot_quality
    if sq is not None:
        secs.append(section("Shot quality", (
            "<p>From stats.nba.com shot locations in five zones (rim, paint, mid-range, corner 3, above-the-break 3; "
            "backcourt heaves left out); on cloud days the same zones come from ESPN's shot coordinates, which agree "
            "at r = 0.997 for shot selection (reports/shot_quality_espn.md). <b>Expected eFG</b> = the eFG% a league-average shooter would post on the "
            "same shots (league FG% in each zone). <b>Shot selection</b> = expected eFG minus the league's; "
            "<b>shot making</b> = actual eFG on those shots minus expected, multiplied by FGA ÷ (FGA + "
            f"{sq.making_k_fga:g}). Split by date, selection is very stable (half-season r ≈ 0.85) while making "
            "barely carries over (≈ 0.13), which sets that shrinkage; first-half expected eFG predicts second-half "
            "eFG better than first-half eFG itself (reports/shot_quality.md). Teams get the same for their offense "
            "and for the shots they allow. Both are in eFG% points.</p>"), wide=False))
    sc = load_season().moneyball
    if sc is not None:
        secs.append(section("Moneyball", (
            f"<p>WAR = our impact-ensemble VORP × {sc.war_per_vorp:g} (Basketball-Reference's VORP-to-wins "
            "convention), at full-season pace. The market price of a win = league salary above the minimum ÷ "
            "wins above replacement, over players who have played. Worth = the minimum "
            f"(${sc.min_salary / 1e6:.2f}M) + WAR × that price, so total worth equals total salary. Salaries come "
            "from Basketball-Reference's contracts page. This is a valuation, not a prediction: nothing here is "
            "tested out of sample (reports/moneyball.md).</p>"), wide=False))
    secs.append(section("Weights Studio", (
        "<p>The <a href=\"weights.html\">Weights Studio</a> rebuilds every Best Player score in your browser from the "
        "same 0–100 metric inputs the published rankings use, with your own block and metric weights. At the "
        "default weights it reproduces the published scores (a test checks this to within 0.05). Presets live in "
        "config/presets.yaml and never change config/weights.yaml." + fo_txt + "</p>"), wide=False))
    secs.insert(1, section("Impact data sources", (
        "<p><b>DARKO</b> (Kostya Medvedovsky, <a href=\"https://www.darko.app\">darko.app</a>) is pulled "
        "automatically every day and shown on player pages.</p>"
        "<p><b>LEBRON</b> (BBall Index) is subscription data and is never published here. The owner exports it "
        "from BBall Index's LEBRON database (or Fanspo's LEBRON tool) and saves the CSV to their Downloads "
        "folder; the daily update imports it and uses it only inside the impact ensemble. Without it the "
        "ensemble re-weights its other members (DARKO, our mRAPM, BPM).</p>"), wide=True))
    sk = load_shrinkage()
    rows = "".join(f'<tr><td>{k}</td><td class="l">{m.type}</td><td class="l">{m.method}</td><td>{fmt(m.k, "int")}</td>'
                   f"<td>{fmt(m.reliability_half, '3')}</td></tr>" for k, m in sk.metrics.items())
    secs.append(section("Shrinkage k (minutes)", '<div class="tablewrap"><table class="data"><thead><tr><th>metric'
                        '</th><th class="l">type</th><th class="l">method</th><th>k</th><th>reliability</th></tr></thead>'
                        f"<tbody>{rows}</tbody></table></div>"))
    secs.append(section("RAPM settings", f"<pre>{html.escape(yaml.safe_dump(load_rapm().model_dump(by_alias=True)))}</pre>"))
    reports = sorted((paths.root() / "reports").glob("backtest_*.md"))
    if reports:
        secs.append(section("Backtest (latest)", f"<pre>{html.escape(reports[-1].read_text(encoding='utf-8'))}</pre>",
                            wide=True))
    return secs

def _standings(D) -> list[dict]:
    from nba.site.standings_page import page_standings
    return page_standings(D)
