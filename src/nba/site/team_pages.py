"""Team tab ("My Team"): one page per team at teams/<ABBR>.html, plus the team.html picker.

Every insight the league-wide pages offer, scoped to one team: hero with record and odds, a
four-factor identity profile vs the league, roster leaderboards, quadrants with the team's
players lit up against the league, season trends, seed odds and award candidates.
"""

from __future__ import annotations

import html
from pathlib import Path

import plotly.graph_objects as go
import polars as pl

from nba.site import brand, capsheet, theme
from nba.site.charts.catalog import player_frame
from nba.site.charts.quadrant import _positions, quadrant
from nba.site.components import avatar, chart, fmt, leaderboard, section, table

ROOT = "../"
LEAGUE_DOT = "#33415f"
# (column, label, direction, format): direction +1 = higher is better, -1 = lower is better,
# 0 = style (no good/bad), ranked from the highest value.
IDENTITY = [
    ("ortg", "Offensive rating", 1, "1"),
    ("drtg", "Defensive rating", -1, "1"),
    ("net_rtg", "Net rating", 1, "signed"),
    ("efg_pct", "Effective FG%", 1, "pct"),
    ("xefg", "Shot quality (exp. eFG)", 1, "pct"),
    ("shot_making", "Shot making", 1, "pp"),
    ("tov_pct", "Turnover rate", -1, "pct"),
    ("orb_pct", "Offensive rebound %", 1, "pct"),
    ("ftr", "Free-throw rate", 1, "3"),
    ("opp_efg_pct", "Opponent eFG%", -1, "pct"),
    ("opp_xefg", "Shot quality allowed", -1, "pct"),
    ("opp_shot_making", "Opponent shot making", -1, "pp"),
    ("opp_tov_pct", "Forced turnover rate", 1, "pct"),
    ("drb_pct", "Defensive rebound %", 1, "pct"),
    ("pace", "Pace (style)", 0, "1"),
    ("sos", "Schedule faced (style)", 0, "signed"),
]


def ordinal(n: int) -> str:
    suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def league_rank(t: pl.DataFrame, col: str, direction: int) -> dict[str, int]:
    """1 = best (or highest, for style metrics) among the teams that have the stat."""
    x = t.filter(pl.col(col).is_not_null())
    desc = direction >= 0
    return {tm: i + 1 for i, tm in enumerate(x.sort(col, descending=desc)["team"].to_list())}


# ---------------------------------------------------------------- charts
def identity_chart(t: pl.DataFrame, team: str) -> go.Figure | None:
    labels, pcts, texts, hovers, colors = [], [], [], [], []
    row = t.filter(pl.col("team") == team).row(0, named=True)
    for col, lab, d, f in IDENTITY:
        if col not in t.columns or row.get(col) is None:
            continue
        ranks = league_rank(t, col, d)
        n = len(ranks)
        rk = ranks.get(team)
        if rk is None or n < 2:
            continue
        labels.append(lab)
        pcts.append(100 * (n - rk) / (n - 1))
        texts.append(f"{fmt(row[col], f)} · {ordinal(rk)}")
        hovers.append(f"{lab}: {fmt(row[col], f)} ({ordinal(rk)} of {n})")
        colors.append(theme.BLUE if d else "#5c6f93")
    if not labels:
        return None
    fig = go.Figure(go.Bar(x=pcts, y=labels, orientation="h", marker=dict(color=colors, cornerradius=4),
                           text=texts, textposition="outside", textfont=dict(color=theme.TEXT2), cliponaxis=False,
                           hovertext=hovers, hovertemplate="%{hovertext}<extra></extra>"))
    fig.add_vline(x=50, line=dict(color=theme.AXIS, width=1.2))
    fig.update_xaxes(range=[0, 100], title="League percentile (100 = best)",
                     tickvals=[0, 25, 50, 75, 100])
    fig.update_yaxes(autorange="reversed", automargin=True)
    fig.update_layout(bargap=0.35, margin=dict(l=150, r=96))
    return theme.apply(fig, max(470, 110 + 30 * len(labels)))


def focus_quadrant(q: pl.DataFrame, team: str, x: str, y: str, *, hover_cols: list[str] | None = None,
                   **kw) -> go.Figure | None:
    """The league-wide quadrant with every other player greyed out and this team's players lit up."""
    if x not in q.columns or y not in q.columns:
        return None
    q = q.filter(pl.col(x).is_not_null() & pl.col(y).is_not_null())
    mine = q.filter(pl.col("team") == team)
    if q.height < 10 or mine.height == 0:
        return None
    fig = quadrant(q, x, y, annotate_top=0, hover=hover_cols, **kw)
    fig.data[0].marker.color = LEAGUE_DOT
    fig.data[0].marker.size = 8
    fig.data[0].marker.opacity = 0.75
    fig.data[0].name = "Rest of league"
    xv = mine[x].cast(pl.Float64).to_numpy()
    yv = mine[y].cast(pl.Float64).to_numpy()
    names = mine["name"].to_list()
    short = [n.split()[-1] if len(n.split()) > 1 else n for n in names]
    fig.add_trace(go.Scatter(
        x=xv, y=yv, mode="markers+text", text=short, name=team, customdata=names,
        textposition=_positions(xv, yv, list(range(len(names)))), textfont=dict(size=12, color=theme.TEXT),
        marker=dict(size=13, color=brand.team_color(team), line=dict(width=2, color=theme.PANEL)),
        hovertemplate=f"<b>%{{customdata}}</b><br>{kw.get('x_title', x)}: %{{x:.2f}}<br>"
                      f"{kw.get('y_title', y)}: %{{y:.2f}}<extra></extra>"))
    fig.update_layout(showlegend=False)
    return fig


def trend_charts(th: pl.DataFrame, team: str) -> list[tuple[str, go.Figure, str]]:
    s = th.filter(pl.col("team") == team).sort("snapshot_date") if th.height else th
    if s.height < 2:
        return []
    out = []
    if "power_rank" in s.columns:
        fig = go.Figure(go.Scatter(x=s["snapshot_date"], y=s["power_rank"], mode="lines+markers",
                                   line=dict(color=theme.BLUE, width=2.5), marker=dict(size=5),
                                   hovertemplate="%{x|%b %d}: #%{y}<extra></extra>"))
        fig.update_yaxes(range=[30.5, 0.5], title="Power rank", dtick=5)
        fig.update_layout(margin=dict(l=56, r=16, t=24, b=40))
        out.append(("Power rank over the season", theme.apply(fig, 250), "Power rank: up is better."))
    if "net_rtg" in s.columns:
        fig = go.Figure(go.Scatter(x=s["snapshot_date"], y=s["net_rtg"], mode="lines+markers",
                                   line=dict(color=theme.BLUE, width=2.5), marker=dict(size=5),
                                   hovertemplate="%{x|%b %d}: %{y:+.1f}<extra></extra>"))
        fig.add_hline(y=0, line=dict(color=theme.AXIS, width=1.2))
        fig.update_yaxes(title="Net rating (season to date)")
        fig.update_layout(margin=dict(l=56, r=16, t=24, b=40))
        out.append(("Net rating over the season", theme.apply(fig, 250),
                    "Points per 100 possessions better (or worse) than opponents; the line is break-even."))
    return out


def seed_chart(seeds: pl.DataFrame, team: str) -> go.Figure | None:
    s = seeds.filter(pl.col("team") == team) if seeds.height else seeds
    if s.height == 0:
        return None
    pct = {int(k): float(v) for k, v in s.select("seed", "pct").iter_rows()}
    fig = go.Figure()
    zones = [("Playoffs (1-6)", range(1, 7), theme.BLUE), ("Play-in (7-10)", range(7, 11), "#c98500"),
             ("Lottery (11-15)", range(11, 16), "#5c6f93")]
    for name, rng, col in zones:
        xs = list(rng)
        fig.add_trace(go.Bar(x=xs, y=[pct.get(k, 0.0) for k in xs], name=name, marker=dict(color=col, cornerradius=4),
                             hovertemplate="Seed %{x}: %{y:.1f}%<extra></extra>"))
    fig.update_xaxes(title="Final conference seed", dtick=1)
    fig.update_yaxes(title="% of simulations")
    fig.update_layout(bargap=0.2, legend=dict(orientation="h", y=1.12, x=0), margin=dict(t=40))
    return theme.apply(fig, 320)


# ---------------------------------------------------------------- page pieces
def hero(t_row: dict, sim_row: dict | None, all_teams: list[tuple[str, str]]) -> str:
    team = t_row["team"]
    tc, lg = brand.team_color(team), brand.logo_url(team)
    proj = ""
    if sim_row:
        proj = f' · projected {sim_row["proj_w"]:.0f}-{sim_row["proj_l"]:.0f}'
    stats = [("Net rating", fmt(t_row.get("net_rtg"), "signed"), "big"),
             ("Offense", f'#{t_row["offense_rank"]}' if t_row.get("offense_rank") else "—", "mini"),
             ("Defense", f'#{t_row["defense_rank"]}' if t_row.get("defense_rank") else "—", "mini")]
    if sim_row:
        stats += [("Playoffs", fmt(sim_row.get("playoff_pct"), "odds"), "mini"),
                  ("Title", fmt(sim_row.get("title_pct"), "odds"), "mini"),
                  ("Avg seed", fmt(sim_row.get("avg_seed")), "mini")]
    st = "".join(f'<div class="{c}"><small>{k}</small>{v}</div>' for k, v, c in stats)
    opts = "".join(f'<option value="{a}"{" selected" if a == team else ""}>{html.escape(n)}</option>'
                   for a, n in all_teams)
    img = f'<img src="{lg}" alt="" onerror="this.remove()">' if lg else ""
    return (
        f'<div class="hero teamhero" style="--tc:{tc};margin-bottom:18px">'
        + (f'<img class="watermark" src="{lg}" alt="" onerror="this.remove()">' if lg else "")
        + f'<div class="info"><div class="eyebrow">{img}{html.escape(t_row.get("conference") or "")} · '
        f'{html.escape(t_row.get("division") or "")} · #{t_row.get("power_rank")} in power rankings</div>'
        f'<h1 class="name" style="margin:10px 0 12px">{html.escape(t_row.get("name") or team)}'
        f'<small>{t_row["w"]}-{t_row["l"]}{proj}</small></h1>'
        f'<div class="stats">{st}</div>'
        f'<div class="teamctl"><button class="myteam" data-team="{team}">☆ Make this my team</button>'
        f'<label>Jump to <select class="teamjump">{opts}</select></label>'
        f'<a class="tradelink" href="{ROOT}trade.html?team={team}">⇄ Trade machine</a></div></div>'
        f'<div class="shot logo">{img}</div></div>')


def award_list(a: pl.DataFrame, team: str, players: pl.DataFrame) -> str:
    if a.height == 0:
        return ""
    x = a.filter((pl.col("team") == team) & (pl.col("award") != "MVP Deserves")).sort("rank")
    if x.height == 0:
        return ""
    keys = dict(zip(players["name"], players["player_key"], strict=False))
    items = []
    for r in x.iter_rows(named=True):
        v = fmt(r["score"], "odds" if r["award"] == "MVP" else "1")
        nm = html.escape(r["name"])
        link = f'<a href="{ROOT}players/{keys[r["name"]]}.html">{nm}</a>' if r["name"] in keys else \
            f'<span class="nm">{nm}</span>'
        items.append(f'<li><span class="rk" style="font-size:13px">{html.escape(r["award"])}</span>'
                     f'<span class="lgw" style="font:700 17px/1 var(--display);color:var(--text-2)">#{r["rank"]}</span>'
                     f'<span class="who">{link}<small>{html.escape(str(r.get("reason") or ""))}</small></span>'
                     f'<span class="bar"><i style="width:{max(2, min(100, r["score"] or 0)):.0f}%"></i></span>'
                     f'<span class="val">{v}</span></li>')
    return '<ul class="lb aw">' + "".join(items) + "</ul>"


SUFFIXES = {"jr.", "jr", "sr.", "sr", "ii", "iii", "iv"}


def last_name(name: str) -> str:
    parts = [w for w in str(name).split() if w.lower() not in SUFFIXES]
    return parts[-1] if parts else str(name)


def lineup_sections(lu: pl.DataFrame, players: pl.DataFrame, team: str) -> list[dict]:
    """Closing lineups (used + on paper), most-used five-man units, best pairs and trios."""
    if not lu.height or "team" not in lu.columns:
        return []
    t = lu.filter(pl.col("team") == team)
    if not t.height:
        return []
    who = {r["player_id"]: r for r in players.select("player_id", "player_key", "name").iter_rows(named=True)}

    def names(unit, sep=" · ") -> str:
        return sep.join(html.escape(last_name(who[i]["name"])) if i in who else "?" for i in unit)

    def roster(unit) -> str:
        items = []
        for i in unit:
            r = who.get(i, {"name": "?", "player_key": None})
            nm = html.escape(r["name"])
            link = f'<a href="{ROOT}players/{r["player_key"]}.html">{nm}</a>' if r.get("player_key") else nm
            items.append(f'<li><span class="pl">{avatar(i, team, r["name"])}{link}</span></li>')
        return f'<ul class="five">{"".join(items)}</ul>'

    def signed(v, digits=1) -> str:
        if v is None:
            return "—"
        cls = "pos" if v > 0 else "neg" if v < 0 else ""
        return f'<span class="{cls}">{v:+.{digits}f}</span>'

    secs: list[dict] = []
    five = t.filter(pl.col("size") == 5)
    tc = brand.team_color(team)
    cards = []
    used = five.filter(pl.col("closing_used"))
    if used.height:
        u = used.row(0, named=True)
        cards.append(f'<div class="card closer" style="--tc:{tc}"><div class="k">Closing five they use</div>'
                     f'{roster(u["unit"])}<div class="s">{u["clutch_minutes"]:.0f} closing minutes together · '
                     f'{signed(u["clutch_net"])} per 100 when it counts · {u["minutes"]:.0f} min overall</div></div>')
    paper = five.filter(pl.col("closing_paper"))
    if paper.height:
        p = paper.row(0, named=True)
        same = used.height and used.row(0, named=True)["unit"] == p["unit"]
        cards.append(f'<div class="card closer" style="--tc:{tc}"><div class="k">Best five on paper</div>'
                     f'{roster(p["unit"])}<div class="s">expected {signed(p["exp_net"])} per 100 from the players\' '
                     f'RAPM · actual {signed(p["net"])} in {p["minutes"]:.0f} min together'
                     + (" · <b>same five they close with</b>" if same else "") + "</div></div>")
    if cards:
        secs.append(section("Closing lineups", f'<div class="cards two-up">{"".join(cards)}</div>',
                            "The five they finish close games with, and the best five on paper.",
                            how="Closing = the last 5 minutes of the 4th quarter and overtime with the score within 5. "
                            "On paper = the best expected net among fives that have played at least 20 minutes "
                            "together. Expected net = the sum of the five players' RAPM.", wide=True))

    def unit_table(df: pl.DataFrame, head: str) -> str:
        rows = "".join(
            f'<tr><td class="l" title="{names(r["unit"], ", ")}">{names(r["unit"])}</td>'
            f'<td data-v="{r["minutes"]:.1f}">{r["minutes"]:.0f}</td>'
            f'<td data-v="{r["exp_net"] or 0:.2f}">{signed(r["exp_net"])}</td>'
            f'<td data-v="{r["net"] or 0:.2f}">{signed(r["net"])}</td>'
            f'<td data-v="{r["ortg"] or 0:.2f}">{fmt(r["ortg"])}</td>'
            f'<td data-v="{r["drtg"] or 0:.2f}">{fmt(r["drtg"])}</td></tr>'
            for r in df.iter_rows(named=True))
        return (f'<div class="tablewrap"><table class="data sortable"><thead><tr><th>{head}</th><th>MIN</th>'
                f'<th>Expected</th><th>Net</th><th>ORtg</th><th>DRtg</th></tr></thead><tbody>{rows}</tbody></table></div>')

    if five.height:
        secs.append(section("Most-used five-man units", unit_table(five.sort("minutes", descending=True).head(8),
                                                                   "Lineup"),
                            "Per 100 possessions. Expected = the five players' RAPM added up.",
                            how="Per 100 possessions. Expected = the five players' RAPM added up; in our out-of-sample "
                            "check it predicts a lineup's later results better than its own net rating so far "
                            "(reports/lineups.md).", wide=True))
    for size, title in ((2, "Best pairs"), (3, "Best trios")):
        g = t.filter((pl.col("size") == size) & pl.col("rated") & pl.col("exp_net").is_not_null())
        if g.height:
            secs.append(section(title, unit_table(g.sort("exp_net", descending=True).head(5),
                                                  "Pair" if size == 2 else "Trio"),
                                "Ranked by expected net (the RAPM of the five on court with them), among "
                                f"{'pairs' if size == 2 else 'trios'} with enough minutes together.", cls="half"))
    return secs


def box_sections(D, team: str) -> list[dict]:
    """Team stats (per game, both ends, league ranks) and the game log, from ESPN box scores."""
    from nba.site.boxscore_pages import key_map, team_log_html, team_stats_html, top_scorers
    stats = D.get("team_box", pl.DataFrame())
    if not stats.height:
        return []
    out = []
    ts = team_stats_html(stats, team, brand.team_color(team), D.get("box_last_n", 10))
    if ts:
        out.append(section("Team stats", ts,
                           "Per game, with the league rank out of 30 (green = top 10, red = bottom 10).",
                           how="Per game, from every box score this season. Rank = league rank out "
                           "of 30 (1st = best; green top 10, red bottom 10). The Opponents column is what this "
                           "team allows, ranked for the defense. Attempts are style, not ranked.", wide=True))
    if "top" not in D:
        D["top"] = top_scorers(D["box_p"], key_map(D["players"]))
    lg = team_log_html(D["team_log"], D["top"], team, D.get("preds", {}), ROOT)
    if lg:
        out.append(section("Game log", lg, "Newest first. Click a date for the box score.",
                            how="Newest first. Click a date for the box score. Our pick = the win "
                           "probability we gave this team before tip-off (shown from the day we started "
                           "storing predictions).", wide=True))
    return out


def rest_of_schedule(D, team: str) -> str:
    """Standing, games left, home share, remaining opponent strength (and rank), next five opponents."""
    from nba.model.standings import next_games
    from nba.site.standings_page import standings_data
    st = standings_data(D)
    sched = D.get("remaining")
    if st is None:
        return ""
    tc = brand.team_color(team)
    cards = []
    for conf, t in st["conf"].items():
        if team in t["team"]:
            r = t.filter(pl.col("team") == team).row(0, named=True)
            gb = "leads the conference" if r["gb"] == 0 else f'{fmt(r["gb"])} games back'
            cards.append(("Standing", f'{ordinal(r["seed"])} in the {conf}', gb))
    sos = st["sos"]
    if sos is not None and team in sos["team"]:
        s = sos.filter(pl.col("team") == team).row(0, named=True)
        cards += [("Games left", str(s["games_left"]),
                   f'{s["home_left"]} at home, {s["games_left"] - s["home_left"]} away'),
                  ("Opponent strength", fmt(s["opp_rtg"], "signed"), f'{ordinal(s["sos_rank"])} hardest of 30')]
    t_row = D["teams"].filter(pl.col("team") == team)
    if "sos" in t_row.columns and t_row["sos"][0] is not None:
        cards.append(("Schedule so far", fmt(t_row["sos"][0], "signed"), "opponents' SRS (Basketball-Reference)"))
    body = ('<div class="cards" style="margin-bottom:12px">' + "".join(
        f'<div class="card" style="--tc:{tc}"><div class="k">{k}</div><div class="n">{v}</div>'
        f'<div class="s">{s}</div></div>' for k, v, s in cards) + "</div>") if cards else ""
    if sched is not None:
        rating = dict(zip(D["sim"]["team"], D["sim"]["sim_rating"], strict=True)) if D["sim"].height else {}
        nxt = next_games(sched, team, 5)
        if nxt:
            items = "".join(
                f'<li><span class="d">{g["date"]:%a %b} {g["date"].day}</span>'
                f'<span class="o">{"vs" if g["home"] else "@"} <a class="tm" href="{g["opp"]}.html">'
                + (f'<img src="{brand.logo_url(g["opp"])}" alt="" loading="lazy" onerror="this.remove()">'
                   if brand.logo_url(g["opp"]) else "")
                + f'{html.escape(g["opp"])}</a></span>'
                f'<span class="r">{fmt(rating.get(g["opp"]), "signed")}</span></li>' for g in nxt)
            body += f'<h3 class="sub">Next {len(nxt)}</h3><ul class="nextg">{items}</ul>'
    return body


def team_sections(D, team: str) -> tuple[str, list[dict]]:
    t, p = D["teams"], D["players"]
    t_row = t.filter(pl.col("team") == team).row(0, named=True)
    sim = D["sim"]
    sim_row = sim.filter(pl.col("team") == team).row(0, named=True) if sim.height and team in sim["team"] else None
    all_teams = sorted(((r["team"], r.get("name") or r["team"]) for r in t.iter_rows(named=True)),
                       key=lambda x: x[1])
    head = hero(t_row, sim_row, all_teams)
    roster = p.filter(pl.col("team") == team)
    q = roster.filter(pl.col("qualified"))
    secs: list[dict] = []

    def tier_or_note(r):
        return r.get("tier") or ("limited sample" if not r.get("qualified") else "")
    secs.append(section("Best players", leaderboard(roster, "best_player", sub=tier_or_note, root=ROOT),
                        "Best Player score (0-100): how good, regardless of team. Players below the minutes bar "
                        "are shrunk toward average."))
    if q.height:
        secs.append(section("Who carries the load", leaderboard(
            q, "most_valuable", root=ROOT, sub=lambda r: f'{fmt(r.get("team_load"), "pct")} of team load'),
            "Most Valuable: how much this team leans on him (VORP, Win Shares, on-off, share of minutes and "
            "possessions)."))
    secs += box_sections(D, team)
    if t_row.get("payroll") and "surplus" in roster.columns:
        tc = brand.team_color(team)
        ranks = (("Payroll", fmt(t_row["payroll"], "usd"), f'{ordinal(t_row["payroll_rank"])} highest'),
                 ("Worth", fmt(t_row.get("team_value"), "usd"), "its players, at full-season pace"),
                 ("Worth − payroll", fmt(t_row.get("team_surplus"), "usd_signed"),
                  f'{ordinal(t_row["surplus_rank"])} of 30' if t_row.get("surplus_rank") else ""),
                 ("Payroll per win", fmt(t_row.get("payroll_per_win"), "usd"), "spent so far ÷ wins"))
        cards = ('<div class="cards" style="margin-bottom:12px">' + "".join(
            f'<div class="card" style="--tc:{tc}"><div class="k">{k}</div><div class="n">{v}</div>'
            f'<div class="s">{s}</div></div>' for k, v, s in ranks) + "</div>")
        paid = roster.filter(pl.col("salary").is_not_null() & pl.col("surplus").is_not_null()) \
            .sort("surplus", descending=True)
        secs.append(section("Payroll", cards + table(paid, [
            ("name", "Player", ""), ("surplus", "Worth − paid", "usd_signed"), ("value_usd", "Worth", "usd"),
            ("salary", "Paid", "usd"), ("contract_years", "Yrs left", "int")], link=True, root=ROOT)
            + f'<p class="cap"><a href="{ROOT}money.html#t={team}">Who adds wins and who costs them →</a></p>',
            "Worth = what his season is worth at the market price of a win (full-season pace). Payroll includes "
            "players who have not played."))
    M = D.get("money")
    if M and team in M["sheet"]["team"]:
        body = chart(capsheet.cap_figure(M["sheet"], team)) + capsheet.team_contracts(
            M["contracts"], M["players"], M["sheet"], team, ROOT)
        secs.append(section("Cap sheet", body, "PO = the player decides, TO = the team decides. Red = over the line.",
                            how=capsheet.LINES_NOTE + " Contract value = worth minus salary over every season left, in "
                            "today's dollars. Dark bars are option years.", wide=True))
    secs += lineup_sections(D.get("lineups", pl.DataFrame()), p, team)
    idf = identity_chart(t, team)
    if idf is not None:
        secs.append(section("Team identity vs the league", chart(idf),
                            "Each bar is a league percentile; the label is the value and its rank (1st = best).",
                            how="Each bar is a league percentile; the label is the value and its rank (1st = best). "
                            "Four factors and shot quality (how good the looks are, how well they go in; "
                            "eFG% points) on both ends, plus pace and schedule as style rows."))
    aw = award_list(D["awards"], team, p)
    if aw:
        more = f'<p class="cap"><a href="{ROOT}awards.html">All award races →</a></p>'
        secs.append(section("Award candidates", aw + more))
    s = seed_chart(D["seeds"], team)
    if s is not None and sim_row:
        odds = ('<div class="cards" style="margin-bottom:12px">'
                + "".join(f'<div class="card" style="--tc:{brand.team_color(team)}"><div class="k">{k}</div>'
                          f'<div class="n">{fmt(sim_row.get(c), "odds")}</div></div>'
                          for k, c in (("Playoffs", "playoff_pct"), ("Play-in", "playin_pct"),
                                       ("Finals", "finals_pct"), ("Title", "title_pct")))
                + "</div>")
        secs.append(section("Season outlook", odds + chart(s),
                            f'10,000 simulated seasons: {sim_row["proj_w"]:.1f} projected wins '
                            f'(80% range {sim_row["w_p10"]:.0f}-{sim_row["w_p90"]:.0f}).'))
    rest = rest_of_schedule(D, team)
    if rest:
        rest += f'<p class="cap"><a href="{ROOT}standings.html">Standings, magic numbers and tiebreakers →</a></p>'
        secs.append(section("Rest of the schedule", rest,
                            "Opponent strength = average Outlook rating (points per 100 vs an average team) of the "
                            "teams still to play; rank 1 = hardest remaining schedule."))
    trends = trend_charts(D["hist_t"].filter(pl.col("power_rank").is_not_null())
                          if D["hist_t"].height else D["hist_t"], team)
    if trends:
        body = "".join(f'<h3 class="sub">{title}</h3>{chart(fig)}' for title, fig, _ in trends)
        secs.append(section("Season trend", body, " ".join(cap for _, _, cap in trends)))

    pf = player_frame(p)
    hv = ["team", "tier", "mpg"]
    qa = [("Two-way", "offense_score", "defense_score",
           dict(x_title="Offense score", y_title="Defense score",
                quadrant_labels=("Two-way stars", "Offense-first", "Defense-first", "Developing")),
           "This team's qualified players against everyone else in the league (grey). Top-right is good on both ends."),
          ("Load vs efficiency", "usg_pct", "ts_vs_lg",
           dict(x_title="Usage rate", y_title="TS% minus league average",
                quadrant_labels=("Efficient stars", "Volume scorers", "Efficient role players", "Struggling")),
           "Who carries the scoring load, and how efficiently. Top-right is the rarest combination."),
          ("Box vs impact", "bpm", "rapm",
           dict(x_title="BPM (box score)", y_title="RAPM (lineup impact)",
                quadrant_labels=("Both agree: great", "Box-score merchant", "Underrated by the box",
                                 "Both: below avg")),
           "Top-left: lineups win with him more than his box score says.")]
    for title, x, y, kw, cap in qa:
        fig = focus_quadrant(pf, team, x, y, hover_cols=hv, height=520, **kw)
        if fig is not None:
            secs.append(section(title, chart(fig), cap))

    cols = [("rank", "Rk", "int"), ("name", "Player", ""), ("pos_group", "Pos", ""), ("age", "Age", "int"),
            ("gp", "GP", "int"), ("mpg", "MPG", "1"), ("pts_pg", "PTS", "1"), ("reb_pg", "REB", "1"),
            ("ast_pg", "AST", "1"), ("ts_pct", "TS%", "pct"), ("best_player", "Best", "1"),
            ("most_valuable", "Most Val.", "1"), ("offense_score", "Off", "1"), ("defense_score", "Def", "1"),
            ("rapm", "RAPM", "signed"), ("tier", "Tier", ""), ("archetype", "Role", "")]
    cols = [c for c in cols if c[0] in roster.columns]
    secs.append(section("Full roster", table(roster.sort("best_player", descending=True, nulls_last=True), cols,
                                             heat_cols={"best_player", "most_valuable", "offense_score",
                                                        "defense_score"}, link=True, root=ROOT),
                        "Rk = league-wide Best Player rank (qualified players only). Click a header to sort.",
                        wide=True))
    return head, secs


def picker(D) -> list[dict]:
    t = D["teams"]
    sim = D["sim"]
    proj = dict(zip(sim["team"], sim["proj_w"], strict=True)) if sim.height else {}
    cols = []
    for conf in ("East", "West"):
        blocks = []
        c = t.filter(pl.col("conference") == conf)
        for div in sorted(c["division"].unique().to_list()):
            tiles = []
            for r in c.filter(pl.col("division") == div).sort("win_pct", descending=True).iter_rows(named=True):
                lg = brand.logo_url(r["team"])
                pw = f' · proj {proj[r["team"]]:.0f} W' if r["team"] in proj else ""
                tiles.append(f'<a class="tpick" data-team="{r["team"]}" href="teams/{r["team"]}.html" '
                             f'style="--tc:{brand.team_color(r["team"])}">'
                             + (f'<img src="{lg}" alt="" loading="lazy" onerror="this.remove()">' if lg else "")
                             + f'<b>{html.escape(r.get("name") or r["team"])}</b>'
                             f'<small>{r["w"]}-{r["l"]} · #{r["power_rank"]} power{pw}</small></a>')
            blocks.append(f'<div class="div"><h3>{html.escape(div)}</h3>'
                          f'<div class="tiles">{"".join(tiles)}</div></div>')
        cols.append(section(f"{conf}ern Conference", f'<div class="divs">{"".join(blocks)}</div>', wide=True))
    intro = section("", '<p class="lead" id="mypick">Pick your team. We remember it on this device, so the '
                    '<b>My Team</b> tab goes straight to it next time.</p>', wide=True, bare=True)
    return [intro, *cols]


def build_team_pages(D, env, out: Path, footer: str, updated: str, banner: str = "") -> int:
    tdir = out / "teams"
    tdir.mkdir(parents=True, exist_ok=True)
    tmpl = env.get_template("teampage.html")
    n = 0
    for team in D["teams"]["team"].to_list():
        head, secs = team_sections(D, team)
        (tdir / f"{team}.html").write_text(tmpl.render(
            root=ROOT, active="team.html", title=D["teams"].filter(pl.col("team") == team)["name"][0] or team,
            hero=head, sections=secs, footer=footer, banner=banner, updated=updated), encoding="utf-8")
        n += 1
    (out / "team.html").write_text(env.get_template("page.html").render(
        root="", active="team.html", title="My Team", sections=picker(D), footer=footer, banner=banner,
        updated=updated, kicker="All 30 teams, one page each"), encoding="utf-8")
    return n
