"""Moneyball page v3 (owner plan 2026-12-16): players first. Each player's box stats run through the fitted player
formula (model/player_formula.py) into points per 100 possessions, wins and dollars, shown like the whiteboard in
the film; then where team wins come from, stat leaders in wins, the formula's own test against real records, and
the 'replace a star in the aggregate' search. The team four-factor model and the salary-market test follow as
background. Every number comes from config/win_drivers.yaml (`nba wins fit|skills|formula`), the snapshot and the
committed box-score store; any missing piece drops its section instead of breaking the page."""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
from pathlib import Path

import plotly.graph_objects as go
import polars as pl

from nba.model.player_formula import FEATURES, LABELS, player_drivers, replace_star, stat_wins, team_wins_check
from nba.site import brand, theme

UNITS = {"scoring": "pts", "volume": "att", "ast36": "ast", "tov36": "tov", "orb36": "reb", "fg3a36": "3pa"}
STARTER_MPG = 30  # "what +1 of a stat is worth" is shown for a player on 30 minutes a night


def _js(obj) -> str:
    return json.dumps(obj, separators=(",", ":")).replace("</", "<\\/")


def _r(v, n=2):
    return None if v is None or v != v else round(float(v), n)


def overview(p: pl.DataFrame, f: dict, fi: dict, cfg: dict, fmt) -> str:
    rate = fi["usd_per_win"]
    q = p.filter(pl.col("qualified") & pl.col("pf_surplus").is_not_null())
    bb = q.sort("pf_surplus", descending=True).row(0, named=True)
    w = f["weights"]
    sp = cfg.get("skill_prices") or {}
    sk = sorted([(k, v["usd_per_win"]) for k, v in sp.items() if isinstance(v, dict) and k != "minutes"],
                key=lambda x: x[1])
    from nba.model.factor_value import SKILL_LABELS

    def card(k, team, v, s):
        lg = brand.logo_url(team) if team else None
        img = f'<img src="{lg}" alt="" onerror="this.remove()">' if lg else ""
        return (f'<div class="card" style="--tc:{brand.team_color(team) if team else "var(--blue)"}">'
                f'<div class="k">{k}</div><div class="v">{img}{html.escape(v)}</div><div class="s">{s}</div></div>')
    cards = [card("Price of one win", None, fmt(rate, "usd"),
                  "what NBA teams pay, on average, for each win above a bench player"),
             card("The formula", None, f"Assist {w['ast36']:+.2f}",
                  f"points per 100 possessions per extra assist every 36 minutes; a turnover costs "
                  f"{w['tov36']:+.2f}")]
    if sk:
        cards.append(card("Most underpaid skill", None, SKILL_LABELS[sk[0][0]],
                          (f"teams pay {fmt(sk[0][1], 'usd')} per win it brings" if sk[0][1] > 0 else
                           "teams pay nothing extra for the wins it brings")
                          + f", against {fmt(sp['usd_per_win_league'], 'usd')} for a win in general"))
    cards.append(card("Best bargain", bb["team"], bb["name"],
                      f"worth {fmt(bb['pf_worth'], 'usd')} by the formula, paid {fmt(bb['salary'], 'usd')}"))
    return f'<div class="cards">{"".join(cards)}</div>'


HOW_TEXT = """
<div class="prose">
<p><b>The idea.</b> The 2002 Oakland A's found that teams paid a lot for some skills and very little for others
that won just as many games, so they bought wins cheaply. This page does the same for the NBA.</p>
<p><b>How a player is scored.</b> Each stat he produces per 36 minutes is compared with the league average and
multiplied by its weight in the formula below, which gives points per 100 possessions he adds to his team on offense.
Defense comes from how his team defends with him on the court. Points become wins (about {wpp:.1f} wins per point
over a season, scaled by his minutes), and wins become dollars at {rate} per win.</p>
<p><b>How to read it.</b> Pick a player on the board to see his formula worked through. A player worth more than
his salary is a bargain. Wins are counted at a full-season pace, so early in the season they move a lot.</p>
</div>"""


def formula_table(f: dict, fi: dict, wpp: float, fmt) -> str:
    rate = fi["usd_per_win"]
    lg = fi["league"]
    k = wpp * STARTER_MPG / 48
    rows = []
    for c in FEATURES:
        wt, se = f["weights"][c], f["se"][c]
        avg = "0 (average)" if c == "scoring" else f"{lg[c]:.1f}"
        rows.append(f"<tr><td class='l'>{LABELS[c]}</td><td data-v='{wt}'>{wt:+.2f}</td><td>± {se:.2f}</td>"
                    f"<td>{avg}</td><td data-v='{k * wt}'>{k * wt:+.2f}</td>"
                    f"<td data-v='{k * wt * rate}'>{fmt(k * wt * rate, 'usd_signed')}</td></tr>")
    rows.append(f"<tr><td class='l'>Defense (on-court results)</td><td>+1.00</td><td>—</td><td>0 (average)</td>"
                f"<td>{k:+.2f}</td><td>{fmt(k * rate, 'usd_signed')}</td></tr>")
    head = ("<tr><th>Stat, per 36 minutes</th><th>Weight</th><th>Uncertainty</th><th>League average</th>"
            "<th>Wins per season from +1</th><th>Dollars per season from +1</th></tr>")
    return f'<div class="tablewrap"><table class="data sortable"><thead>{head}</thead><tbody>{"".join(rows)}' \
           "</tbody></table></div>"


def board_data(p: pl.DataFrame) -> list[dict]:
    keep = ["player_id", "name", "team", "min", "gp", "team_games", "salary", "pf_base", "pf_off", "pf_def",
            "pf_rating", "pf_wins_pace", "pf_worth", "pf_surplus", "player_key", "w_minutes", "w_defense",
            "qualified", "best_piece", "worst_piece",
            *FEATURES, *[f"pf_{c}" for c in FEATURES], *[f"w_{c}" for c in FEATURES]]
    out = []
    for r in p.select([c for c in keep if c in p.columns]).iter_rows(named=True):
        out.append({"id": r["player_id"], "n": r["name"], "t": r["team"], "k": r.get("player_key"),
                    "mpg": _r(r["min"] / r["gp"], 1) if r.get("gp") else None, "sal": r.get("salary"),
                    "x": {c: _r(r[c]) for c in FEATURES}, "c": {c: _r(r[f"pf_{c}"]) for c in FEATURES},
                    "w": {c: _r(r[f"w_{c}"]) for c in [*FEATURES, "defense", "minutes"]},
                    "base": _r(r["pf_base"]), "off": _r(r["pf_off"]), "def": _r(r["pf_def"]),
                    "rt": _r(r["pf_rating"]), "wins": _r(r["pf_wins_pace"]), "worth": _r(r.get("pf_worth"), 0),
                    "sur": _r(r.get("pf_surplus"), 0), "q": bool(r.get("qualified")), "min": _r(r["min"], 0),
                    "bp": r.get("best_piece"), "wp": r.get("worst_piece")})
    return out


BOARD_HTML = """<div id="mb-board"></div>
<div class="controls mbx"><label>Player <select id="mbp"></select></label></div>
<div id="mbcard"></div>
<script src="moneyball.js?v=%(ver)s"></script>
<script>MB.init(%(data)s, %(meta)s); MB.board();</script>"""


def board_section(p: pl.DataFrame, f: dict, fi: dict, min_salary: float, small_minutes: float) -> str:
    """The data for every player goes out once here; the replace and team sections reuse it."""
    q = p.filter(pl.col("pf_wins_pace").is_not_null())
    meta = {"feats": FEATURES, "labels": LABELS, "w": f["weights"], "league": fi["league"],
            "repl": fi["replacement"], "rate": fi["usd_per_win"], "minsal": min_salary, "small": small_minutes}
    # versioned so a browser never runs a cached moneyball.js against newer page data
    ver = hashlib.sha1((Path(__file__).parent / "static" / "moneyball.js").read_bytes()).hexdigest()[:8]
    return BOARD_HTML % {"data": _js(board_data(q)), "meta": _js(meta), "ver": ver}


def leaders_table(p: pl.DataFrame, n: int = 5) -> str:
    q = p.filter(pl.col("qualified"))
    rows = []
    for c in [*FEATURES, "defense"]:
        col = f"w_{c}"
        top = q.drop_nulls(col).sort(col, descending=True).head(n)
        cells = "".join(f"<td class='l'>{html.escape(r['name'])} <span class='muted'>{r['team']}</span> "
                        f"<span class='pos'>{r[col]:+.1f}</span></td>" for r in top.iter_rows(named=True))
        label = "Defense (on-court results)" if c == "defense" else LABELS[c]
        rows.append(f"<tr><td class='l'><b>{label}</b></td>{cells}</tr>")
    places = ("1st", "2nd", "3rd", "4th", "5th")[:n]
    head = "<tr><th>Stat</th>" + "".join(f"<th class='l'>{i}</th>" for i in places) + "</tr>"
    return (f'<div class="tablewrap"><table class="data"><thead>{head}</thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def team_build_chart(p: pl.DataFrame, slots: int = 8) -> go.Figure:
    q = p.drop_nulls(["pf_wins_pace", "team"]).sort("pf_wins_pace", descending=True).with_columns(
        pl.col("pf_wins_pace").rank("ordinal", descending=True).over("team").alias("_rk"))
    order = q.group_by("team").agg(pl.col("pf_wins_pace").sum().alias("tot")).sort("tot")["team"].to_list()
    fig = go.Figure()
    shades = ["#86b6ef", "#5c9be9", "#3987e5", "#2d73c8", "#2463ae", "#1c5cab", "#174a8a", "#123b6e"]
    for k in range(1, slots + 2):
        s = q.filter(pl.col("_rk") == k) if k <= slots else q.filter(pl.col("_rk") > slots).group_by("team").agg(
            pl.col("pf_wins_pace").sum(), pl.len().alias("n"))
        if s.is_empty():
            continue
        m = {r["team"]: r for r in s.iter_rows(named=True)}
        x = [m[t]["pf_wins_pace"] if t in m else 0 for t in order]
        names = [(m[t]["name"] if k <= slots else f"{m[t]['n']} others") if t in m else "" for t in order]
        text = [nm.split(" ")[-1] if k == 1 else "" for nm in names]
        fig.add_trace(go.Bar(
            x=x, y=order, orientation="h", name="Top player" if k == 1 else (f"#{k}" if k <= slots else "Rest"),
            marker=dict(color=shades[k - 1] if k <= slots else theme.AXIS, line=dict(width=0.5, color=theme.BG)),
            text=text, textposition="inside", insidetextanchor="start", textfont=dict(color=theme.BG, size=11),
            customdata=names, hovertemplate="%{y}: %{customdata} %{x:+.1f} wins<extra></extra>", showlegend=False))
    fig.update_layout(barmode="relative", xaxis_title="Wins added over bench players (full-season pace)",
                      margin=dict(l=50))
    return theme.apply(fig, 820)


def team_check_chart(t: pl.DataFrame) -> go.Figure:
    lo = min(t["pred_wins"].min(), t["actual_wins"].min()) - 3
    hi = max(t["pred_wins"].max(), t["actual_wins"].max()) + 3
    fig = go.Figure([go.Scatter(x=[lo, hi], y=[lo, hi], mode="lines", line=dict(color=theme.AXIS, dash="dash"),
                                hoverinfo="skip", showlegend=False),
                     go.Scatter(x=t["pred_wins"], y=t["actual_wins"], mode="markers+text", text=t["team"],
                                textposition="top center", textfont=dict(size=10, color=theme.TEXT2),
                                marker=dict(size=10, color=[brand.team_color(x) for x in t["team"]],
                                            line=dict(width=1, color=theme.TEXT)),
                                hovertemplate="%{text}: formula %{x:.0f} wins, real pace %{y:.0f}<extra></extra>",
                                showlegend=False)])
    fig.update_layout(xaxis_title="Wins the formula expects from the team's players (82-game pace)",
                      yaxis_title="Real win pace (82 games)")
    return theme.apply(fig, 560)


REPLACE_HTML = """<div id="mb-replace"></div>
<div class="controls mbx"><label>Star <select id="mbs"></select></label></div>
<div id="mbrep"></div>
<script>MB.replace(%(data)s);</script>"""


def replace_section(p: pl.DataFrame, n_stars: int) -> str:
    q = p.filter(pl.col("qualified") & pl.col("salary").is_not_null() & pl.col("pf_wins_pace").is_not_null())
    stars = q.filter(pl.col("pf_wins_pace") > 0).sort("salary", descending=True).head(n_stars)
    data = [{"id": r["player_id"], "n": r["name"], "t": r["team"], "sal": r["salary"], "wins": _r(r["pf_wins_pace"]),
             "combos": [c | {"wins": _r(c["wins"])} for c in replace_star(q, r["player_id"], n=3)]}
            for r in stars.iter_rows(named=True)]
    return REPLACE_HTML % {"data": _js(data)}


TEAM_HTML = """<div id="mb-team"></div>
<div class="controls mbx"><label>Team <select id="mbt"></select></label></div>
<div id="mbteam"></div>
<script>MB.team(%(data)s);</script>"""


def team_section(tw: pl.DataFrame, teams: pl.DataFrame) -> str:
    t = tw.join(teams.select("team", "name", "w", "l"), on="team", how="left")
    data = {r["team"]: {"name": r["name"] or r["team"], "w": r["w"], "l": r["l"], "pred": _r(r["pred_wins"], 1),
                        "actual": _r(r["actual_wins"], 1)} for r in t.iter_rows(named=True)}
    return TEAM_HTML % {"data": _js(data)}


JUMP = ('<p class="mbjumps">Jump to: <a href="#mb-list">Most underpaid</a> · <a href="#mb-board">Player board</a>'
        ' · <a href="#mb-replace">Replace a star</a> · <a href="#mb-team">Team evaluation</a></p>')


def sections(D, section, chart, table, fmt) -> list[dict]:
    from nba.config import load_season
    from nba.model.wins_data import backtest_half, current_value
    from nba.site.money_wins import MONEYBALL_TEXT, load_cfg, prices_chart, season_label, skill_price_chart
    cfg = load_cfg()
    if not cfg or "player_formula" not in cfg:
        return []
    mb = load_season().moneyball
    try:
        p, _tf, info = current_value(D["date"] if isinstance(D.get("date"), dt.date) else None)
    except Exception as e:  # box store or snapshot missing
        print(f"  money: player-formula sections skipped ({type(e).__name__}: {e})")
        return []
    fi = info.get("formula")
    if not fi or "usd_per_win" not in fi or "pf_surplus" not in p.columns:
        return []
    f, m = fi["fit"], info["model"]
    wpp = m.wins_per_point
    p = player_drivers(stat_wins(p, wpp, fi["replacement"]))
    wd = load_season().win_drivers
    from nba.site.money_story import story
    try:
        st = story(p, info, chart)
    except Exception as e:  # the story is optional: the tools below still build
        print(f"  money: story skipped ({type(e).__name__}: {e})")
        st = None
    if st:
        secs = [section("", st + JUMP, wide=True, bare=True)]
    else:
        secs = [section("", overview(p, f, fi, cfg, fmt) + JUMP, wide=True, bare=True),
                section("How this page works", HOW_TEXT.format(wpp=wpp, rate=fmt(fi["usd_per_win"], "usd")),
                        wide=True)]
    try:
        bt = backtest_half(info["date"])
    except Exception:
        bt = None
    test = (f" On a test where players were rated on the first half of this season and used to predict each team's "
            f"second-half margin, the formula scored r = {bt['formula']:.2f}, against {bt['impact']:.2f} for the "
            f"site's impact model and {bt['margin']:.2f} for the teams' own first-half margins."
            if bt and bt.get("formula") is not None else "")
    board = board_section(p, f, fi, mb.min_salary, wd.formula_small_minutes)
    secs.append(section("Player board: the formula, player by player", board,
                        "Choose a player to see each stat against the league average, the points it adds, and the "
                        "wins and dollars that follow. Players are ordered by wins added.", wide=True))
    secs.append(section("Replace a star cheaply", replace_section(p, wd.formula_replace_stars),
                        "The cheapest one or two players on other teams whose wins add up to the star's.",
                        how="The film's 'replace him in the aggregate' idea: the cheapest one or two players on other "
                        "teams whose wins add up to the star's. Wins over bench players add up, so this works if "
                        "their minutes come from the bench, not from each other. Ignores fit, position and "
                        "whether the trade is possible. Tap a name to see that player's formula.", wide=True))
    tw, r = team_wins_check(p, D["teams"], wpp, m.wins_intercept)
    if tw.height > 2:
        secs.append(section("Team evaluation: who adds wins and who costs them", team_section(tw, D["teams"]),
                            "Pick a team. Green bars add wins against a bench player; red bars cost them.",
                            how="Pick a team. Each bar is a player's wins at full-season pace against a bench player "
                            "playing the same minutes: green adds wins, red costs them (a bench-level player would do "
                            "better). Under each name: the stat that helps him most and the one that hurts most. "
                            "Players with few minutes are faded, because their numbers are mostly noise.", wide=True))
    secs.append(section("The player formula", formula_table(f, fi, wpp, fmt),
                        "What one more of each stat is worth, learned from last season's results.",
                        how=f"Weights come from regressing last season's on-court offense (RAPM) of {f['n']} players "
                        f"on their box-score stats per 36 minutes. A weight is the points per 100 possessions a player "
                        f"adds for each extra 1 of that stat every 36 minutes; the uncertainty is ± 1 standard error, "
                        f"and every weight is more than twice its error. The formula tracks last season's on-court "
                        f"offense with r = {f['cv_r']:.2f} on players it had not seen.{test} The last two columns show "
                        f"a season of +1 for a player on {STARTER_MPG} minutes a night.", wide=True))
    q = p.filter(pl.col("qualified") & pl.col("pf_wins_pace").is_not_null())
    cols = [("name", "Player", ""), ("team", "Tm", ""), ("pf_off", "Offense", "signed"),
            ("pf_def", "Defense", "signed"), ("pf_rating", "Rating", "signed"), ("pf_wins_pace", "Wins", "signed"),
            ("pf_worth", "Worth", "usd"), ("salary", "Salary", "usd"), ("pf_surplus", "Worth − salary", "usd_signed")]
    secs.append(section("Every player, sortable", table(q.sort("pf_wins_pace", descending=True), cols, link=True),
                        "Click a column to sort. Worth − salary above zero is a bargain.", wide=True))
    secs.append(section("Stat leaders in wins", leaders_table(p),
                        "The qualified players who add the most wins through each stat, at full-season pace, against "
                        "a league-average player at the same minutes.", wide=True))
    secs.append(section("Team wins built from players", chart(team_build_chart(p)),
                        "Each team's wins over bench players, split by player. Even stripes mean depth.",
                        how="Each bar is a team's wins added over bench players, split by player, biggest first (the "
                        "name is the top contributor; hover for the rest). Long bars with one big piece lean on a "
                        "star; even stripes mean depth.", wide=True))
    if tw.height > 2:
        secs.append(section("Team wins: formula vs actual", chart(team_check_chart(tw)),
                            "Teams above the dashed line win more than their players' numbers suggest.",
                            how=f"Each team's expected wins from adding up its players' ratings (weighted by minutes), "
                            f"against its real win pace: r = {r:.2f}. Teams above the dashed line win more than their "
                            "players' numbers suggest (close games, luck); teams below win less. Defense is measured "
                            "on these same games, so this check flatters the formula; the half-season test above is "
                            "the fair one.", wide=True))
    s0, s1 = cfg["seasons"]
    secs.append(section("Background: what wins NBA games", chart(prices_chart(cfg)),
                        "What each of the four factors is worth to a team. Blue = offense, orange = defense.",
                        how=f"The team-level version behind the formula: {cfg['n_team_seasons']} team-seasons "
                        f"({season_label(s0)} to {season_label(s1)}), net rating regressed on Dean Oliver's four "
                        f"factors at both ends: R² {cfg['r2']:.3f}, {wpp:.2f} wins per point of net rating. "
                        "Blue = offense, orange = defense.", wide=True))
    sp = cfg.get("skill_prices")
    if sp:
        from nba.model.factor_value import SKILL_LABELS
        secs.append(section("Background: what the salary market pays for", chart(skill_price_chart(sp, SKILL_LABELS)),
                            "Green = skills paid well under half the price of a win.",
                            how=f"{sp['n']} veterans' salaries regressed on the wins each skill added in "
                            f"{sp['season']} (the Hakes-Sauer test from the Moneyball research). Green = paid well "
                            "under half the price of a win: the skills a Moneyball team would buy.", wide=True))
    secs.append(section("How Moneyball really worked", MONEYBALL_TEXT, wide=True))
    return secs
