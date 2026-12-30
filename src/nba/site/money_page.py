"""Moneyball page (money.html, owner plan 2026-12-30): three tabs, one worth number.

  Player values   what every player is paid, what the market pays for his numbers, what his play is worth, and what his
                  whole contract is worth (model/front_office.py); then why, stat by stat (model/player_formula.py)
  Tools           replace a star, value to his own team, who adds and costs wins, team cap sheets
  The story       the most underpaid player in steps (site/money_story.py), what wins games, what the market pays for

Worth is `value_usd` from model/money.py on every page. The box-score formula only explains it: its lines plus "what the
box score misses" add up to the impact rating. The interactive parts read docs/data/money.js (static/moneyball.js).
Pieces fail one at a time: no contracts file drops the contract numbers, no box store the formula and the story."""

from __future__ import annotations

import html

import plotly.graph_objects as go
import polars as pl

from nba.config import load_season
from nba.model.ensemble import REPLACEMENT
from nba.model.player_formula import FEATURES, LABELS, player_drivers, replace_star, stat_wins, team_wins_check
from nba.site import brand, capsheet, theme
from nba.site.components import chart, fmt, section, table

STARTER_MPG = 30  # "what +1 of a stat is worth" is shown for a player on 30 minutes a night
PIECES = LABELS | {"defense": "Defense (on-court results)", "rest": "What the box score misses"}
FROM_CONTRACTS = ["contract_total", "contract_lo", "contract_hi", "years_left", "war_next", "market_usd", "rtg_lost",
                  "wins_lost", "playoff_lost", "title_lost", "title_with", "playoff_with", "sv_deal"]


def _r(v, n=2):
    return None if v is None or v != v else round(float(v), n)


def prepare(D) -> tuple[pl.DataFrame, dict]:
    """(every player with the money, contract and formula columns that could be built, info). info: money = D["money"]
    or None, value = current_value's info or None, rate = the price of a win."""
    from nba.model.wins_data import current_value
    M, p, info = D.get("money"), D["players"], {"money": D.get("money"), "value": None}
    cfg = load_season()
    try:
        p, _, v = current_value(D["date"], players=D["players"], teams=D["teams"])
        if "formula" in v and "usd_per_war" in v:
            info["value"] = v
            p = player_drivers(stat_wins(p, cfg.moneyball.war_per_vorp, REPLACEMENT, "impact_ensemble", "total_min"))
    except Exception as e:  # box store or frozen fits missing: the page keeps its other parts
        print(f"  money: formula and story skipped ({type(e).__name__}: {e})")
        p = D["players"]
    if M:
        have = [c for c in FROM_CONTRACTS if c in M["players"].columns]
        p = p.with_columns(pl.col("player_id").cast(pl.Int64)).drop(have, strict=False).join(
            M["players"].select("player_id", *have), on="player_id", how="left")
    p = p.with_columns(pl.lit(None, pl.Utf8 if c == "sv_deal" else pl.Float64).alias(c)
                       for c in FROM_CONTRACTS if c not in p.columns)
    info["rate"] = M["info"]["usd_per_war"] if M else (info["value"] or {}).get("usd_per_war")
    return p, info


# ---- Player values -------------------------------------------------------------------------------------------------

def _seasons_left(n) -> str:
    return f"{n:.0f} season{'' if n == 1 else 's'}"


def cards(p: pl.DataFrame, info: dict) -> str:
    """Price of a win, best and worst contract, biggest gap between the market's price and what he is worth."""
    cfg = load_season()
    q = p.filter(pl.col("qualified"))

    def card(k, r, v, s):
        lg = brand.logo_url(r["team"]) if r else None
        img = f'<img src="{lg}" alt="" onerror="this.remove()">' if lg else ""
        return (f'<div class="card" style="--tc:{brand.team_color(r["team"]) if r else "var(--blue)"}">'
                f'<div class="k">{k}</div><div class="v">{img}{html.escape(v)}</div><div class="s">{s}</div></div>')
    out = [card("Price of one win", None, fmt(info["rate"], "usd"),
                "what teams pay, on average, for each win above a bench player")]
    deals = p.filter(pl.col("contract_total").is_not_null()).sort("contract_total", descending=True)
    if deals.height:
        vets = deals.filter(pl.col("sv_deal") == "veteran")
        rookies = deals.filter(pl.col("sv_deal") == "rookie")
        best, worst = vets.row(0, named=True), deals.row(-1, named=True)
        few = "" if worst["qualified"] else f". He has played only {worst['gp']:.0f} games this season"
        aside = ""
        if rookies.height and rookies["contract_total"][0] > best["contract_total"]:
            r = rookies.row(0, named=True)
            aside = f" Rookie deals aside: {html.escape(r['name'])}'s is {fmt(r['contract_total'], 'usd_signed')}."
        out += [card("Best contract", best, best["name"], f"his play is worth {fmt(best['contract_total'], 'usd')} "
                     f"more than he will be paid over {_seasons_left(best['years_left'])}.{aside}"),
                card("Worst contract", worst, worst["name"], f"he will be paid {fmt(-worst['contract_total'], 'usd')} "
                     f"more than his play is worth over {_seasons_left(worst['years_left'])}{few}.")]
    else:
        s = q.filter(pl.col("surplus").is_not_null()).sort("surplus", descending=True)
        b, w = s.row(0, named=True), s.row(-1, named=True)
        out += [card(k, r, r["name"], f"worth {fmt(r['value_usd'], 'usd')}, paid {fmt(r['salary'], 'usd')}")
                for k, r in (("Best bargain", b), ("Biggest overpay", w))]
    if cfg.contract_value is not None:
        # a price held down by the maximum salary, or by the rookie scale, says nothing about what the market thinks
        lowest_max = min(cfg.contract_value.max_share.values()) * cfg.contract_value.cap_lines[cfg.bbref_year].cap
        gap = q.filter((pl.col("market_usd") < 0.99 * lowest_max) & pl.col("value_usd").is_not_null()
                       & (pl.col("sv_deal") == "veteran")).sort(pl.col("value_usd") - pl.col("market_usd"),
                                                                descending=True)
        if gap.height:
            g = gap.row(0, named=True)
            out.append(card("What the market misses", g, g["name"],
                            f"players with his numbers get {fmt(g['market_usd'], 'usd')}; his play is worth "
                            f"{fmt(g['value_usd'], 'usd')}"))
    return f'<div class="cards">{"".join(out)}</div>'


BOARD_HTML = """<div id="mb-board"></div>
<div class="controls mbx"><label>Player <select id="mbp" aria-label="Player"></select></label></div>
<div id="mbcard"></div>"""


def how_values(info: dict) -> str:
    s = (f"Worth: the minimum salary plus his wins above a bench player at a full-season pace, times the price of a "
         f"win ({fmt(info['rate'], 'usd')}, set so that all players together are worth what all of them are paid). "
         "Wins come from the site's impact rating, a blend of lineup results and box-score measures, and it is the "
         "same number on every page.")
    M = info["money"]
    if not M:
        return s
    f = M["fit"]
    y4 = f["test"][3]
    s += (f" Contract value: worth minus salary for every season left, in today's dollars (later salaries are divided "
          f"by the salary cap's growth). Future wins come from {f['rows']:,} past player seasons: on seasons the model "
          f"had not seen, it missed by {y4['rmse']:.1f} wins four years out, against {y4['rmse_naive']:.1f} for "
          f"assuming he repeats this season. A player leaves a cheap option year and a team drops a bad one. The "
          f"likely range held {f['total']['cover']:.0%} of the time in that test. The projection was tested on BPM, "
          "because the impact blend has no history to test on.")
    mk = M["market"]
    if mk:
        s += (f" Market price: what teams pay a veteran with his box score and age, learned from {mk['n']} salaries. "
              f"It explains {mk['cv_r2']:.0%} of pay and typically misses by {fmt(mk['cv_mae_usd'], 'usd')}, so read "
              "it as an estimate.")
    return s


def shown() -> pl.Expr:
    """The players in the table and the picker: everyone past the minutes bar or with a contract value."""
    return pl.col("qualified").fill_null(False) | pl.col("contract_total").is_not_null()


def values_table(p: pl.DataFrame) -> str:
    label = {"veteran": "Veteran", "rookie": "Rookie", "minimum": "Minimum"}
    q = p.filter(shown() & pl.col("value_usd").is_not_null()).with_columns(
        deal=pl.col("sv_deal").replace_strict(label, default=None, return_dtype=pl.Utf8))
    cols = [("name", "Player", ""), ("team", "Team", ""), ("age", "Age", "int"),
            ("contract_total", "Contract value", "usd_signed"), ("years_left", "Seasons left", "int"),
            ("salary", "Paid", "usd"), ("market_usd", "Market price", "usd"), ("value_usd", "Worth", "usd"),
            ("surplus", "Worth − paid", "usd_signed"), ("war_pace", "Wins", "signed"), ("deal", "Deal", "")]
    cols = [c for c in cols if q[c[0]].drop_nulls().len()]
    by = "contract_total" if q["contract_total"].drop_nulls().len() else "surplus"
    return table(q.sort(by, descending=True, nulls_last=True), cols, link=True, root="")


def formula_table(f: dict, league: dict, rate: float) -> str:
    k = load_season().moneyball.war_per_vorp * STARTER_MPG / 48
    rows = []
    for c in FEATURES:
        wt, se = f["weights"][c], f["se"][c]
        avg = "0 (average)" if c == "scoring" else f"{league[c]:.1f}"
        rows.append(f"<tr><td class='l'>{LABELS[c]}</td><td data-v='{wt}'>{wt:+.2f}</td><td>± {se:.2f}</td>"
                    f"<td>{avg}</td><td data-v='{k * wt}'>{k * wt:+.2f}</td>"
                    f"<td data-v='{k * wt * rate}'>{fmt(k * wt * rate, 'usd_signed')}</td></tr>")
    rows.append(f"<tr><td class='l'>{PIECES['defense']}</td><td>+1.00</td><td>—</td><td>0 (average)</td>"
                f"<td>{k:+.2f}</td><td>{fmt(k * rate, 'usd_signed')}</td></tr>")
    head = ("<tr><th>Stat, per 36 minutes</th><th>Weight</th><th>Uncertainty</th><th>League average</th>"
            "<th>Wins per season from +1</th><th>Dollars per season from +1</th></tr>")
    return f'<div class="tablewrap"><table class="data sortable"><thead>{head}</thead><tbody>{"".join(rows)}' \
           "</tbody></table></div>"


def leaders_table(p: pl.DataFrame, n: int = 5) -> str:
    q = p.filter(pl.col("qualified"))
    rows = []
    for c in [*FEATURES, "defense", "rest"]:
        col = f"w_{c}"
        top = q.drop_nulls(col).sort(col, descending=True).head(n)
        cells = "".join(f"<td class='l'>{html.escape(r['name'])} <span class='muted'>{r['team']}</span> "
                        f"<span class='pos'>{r[col]:+.1f}</span></td>" for r in top.iter_rows(named=True))
        rows.append(f"<tr><td class='l'><b>{PIECES[c]}</b></td>{cells}</tr>")
    places = ("1st", "2nd", "3rd", "4th", "5th")[:n]
    head = "<tr><th>Stat</th>" + "".join(f"<th class='l'>{i}</th>" for i in places) + "</tr>"
    return (f'<div class="tablewrap"><table class="data"><thead>{head}</thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def values_tab(p: pl.DataFrame, info: dict) -> list[dict]:
    secs = [section("", cards(p, info), wide=True, bare=True),
            section("What is he worth?", BOARD_HTML, "Pick any player. Later salaries are in this season's dollars.",
                    how=how_values(info), wide=True),
            section("Every player", values_table(p), "Click a column to sort. Contract value adds up worth minus "
                    "salary over every season left; above zero, the team is ahead.",
                    how="Everyone with enough minutes to be ranked, plus everyone under contract whose future can be "
                    "projected. A player on pace for under "
                    f"{load_season().contract_value.min_minutes:.0f} minutes this season has no contract value: the "
                    "projection never learned from seasons that short." if info["money"] else "", wide=True,
                    cls="narrow-age")]
    v = info["value"]
    if v:
        f = v["formula"]["fit"]
        secs.append(section("Stat leaders in wins", leaders_table(p),
                            "Who adds the most wins through each stat, against an average player at the same minutes.",
                            wide=True))
        secs.append(section("What each stat is worth", formula_table(f, v["formula"]["league"], info["rate"]),
                            "What one more of each stat adds, learned from last season's results.",
                            how="This is the formula behind the stat-by-stat lines above. Its weights come from "
                            f"regressing last season's on-court offense (RAPM) of {f['n']} players on their box-score "
                            f"stats per 36 minutes, and every weight is more than twice its error. It tracks last "
                            f"season's on-court offense with r = {f['cv_r']:.2f} on players it had not seen, so it "
                            "explains a player's worth rather than setting it: whatever the impact rating sees and the "
                            f"formula does not is shown as its own line.{_half_test(v)} The last two columns show a "
                            f"season of +1 for a player on {STARTER_MPG} minutes a night.", wide=True))
    return secs


def _half_test(v: dict) -> str:
    from nba.model.wins_data import backtest_half
    try:
        bt = backtest_half(v["date"])
    except Exception:
        return ""
    if not bt or bt.get("formula") is None:
        return ""
    return (" Rating players on the first half of this season and predicting each team's second-half margin, the "
            f"impact rating scored r = {bt['impact']:.2f} and the formula {bt['formula']:.2f} (the teams' own "
            f"first-half margins: {bt['margin']:.2f}).")


# ---- Tools ---------------------------------------------------------------------------------------------------------

REPLACE_HTML = """<div id="mb-replace"></div>
<div class="controls mbx"><label>Star <select id="mbs" aria-label="Star"></select></label></div>
<div id="mbrep"></div>"""
TEAM_HTML = """<div id="mb-team"></div>
<div class="controls mbx"><label>Team <select id="mbt" aria-label="Team"></select></label></div>
<div id="mbteam"></div>"""
CAP_HTML = """<div id="mb-cap"></div>
<div class="controls mbx"><label>Team <select id="mbc" aria-label="Team"></select></label></div>
<div id="mbcap">%s</div>"""


def to_team_table(p: pl.DataFrame, n: int = 30) -> str:
    q = p.filter(pl.col("wins_lost").is_not_null()).sort("title_lost", "wins_lost", descending=True).head(n) \
        .with_columns(after=pl.col("title_with") - pl.col("title_lost"))
    return table(q, [("name", "Player", ""), ("team", "Team", ""), ("wins_lost", "Wins he adds", "1"),
                     ("playoff_lost", "Playoff odds he adds (pts)", "1"),
                     ("title_lost", "Title odds he adds (pts)", "1"), ("title_with", "Title odds with him", "odds"),
                     ("after", "Without him", "odds")], link=True, root="")


def team_build_chart(p: pl.DataFrame, slots: int = 8) -> go.Figure:
    q = p.drop_nulls(["war_pace", "team"]).sort("war_pace", descending=True).with_columns(
        pl.col("war_pace").rank("ordinal", descending=True).over("team").alias("_rk"))
    order = q.group_by("team").agg(pl.col("war_pace").sum().alias("tot")).sort("tot")["team"].to_list()
    fig = go.Figure()
    shades = ["#86b6ef", "#5c9be9", "#3987e5", "#2d73c8", "#2463ae", "#1c5cab", "#174a8a", "#123b6e"]
    for k in range(1, slots + 2):
        s = q.filter(pl.col("_rk") == k) if k <= slots else q.filter(pl.col("_rk") > slots).group_by("team").agg(
            pl.col("war_pace").sum(), pl.len().alias("n"))
        if s.is_empty():
            continue
        m = {r["team"]: r for r in s.iter_rows(named=True)}
        x = [m[t]["war_pace"] if t in m else 0 for t in order]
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
                                hovertemplate="%{text}: players' ratings say %{x:.0f} wins, real pace %{y:.0f}"
                                              "<extra></extra>", showlegend=False)])
    fig.update_layout(xaxis_title="Wins expected from the team's players (82-game pace)",
                      yaxis_title="Real win pace (82 games)")
    return theme.apply(fig, 560)


def payroll_vs_wins(t: pl.DataFrame) -> list[dict]:
    from nba.site.charts.quadrant import quadrant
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


def tools_tab(D, p: pl.DataFrame, info: dict, payload: dict) -> list[dict]:
    cfg, secs = load_season(), []
    M, v = info["money"], info["value"]
    q = p.filter(pl.col("qualified") & pl.col("salary").is_not_null() & pl.col("war_pace").is_not_null())
    stars = q.filter(pl.col("war_pace") > 0).sort("salary", descending=True).head(cfg.win_drivers.formula_replace_stars)
    payload["stars"] = [{"id": r["player_id"], "combos": [c | {"wins": _r(c["wins"])} for c in
                                                          replace_star(q, r["player_id"], n=3)]}
                        for r in stars.iter_rows(named=True)]
    secs.append(section("Replace a star cheaply", REPLACE_HTML,
                        "The cheapest one or two players on other teams whose wins add up to the star's.",
                        how="The film's 'replace him in the aggregate' idea. Wins over bench players add up, so this "
                        "works if their minutes come from the bench, not from each other. It ignores fit, position and "
                        "whether the trade is possible. Tap a name to see that player's numbers.", wide=True))
    if p["wins_lost"].drop_nulls().len():
        cv = cfg.contract_value
        secs.append(section("Worth most to his own team", to_team_table(p),
                            "The same player moves a contender's title odds far more than a losing team's.",
                            how=f"The rest of the season simulated {cv.to_team_sims:,} times with him and again with "
                            f"his minutes going to a bench player, for the {cv.to_team_top} players whose teams would "
                            "miss them most. Both runs use the same random draws, so the difference is the player, not "
                            "luck. A player who is out only counts from his expected return.", wide=True,
                            cls="narrow-team"))
    if v:
        tw, r = team_wins_check(p, D["teams"], v["model"].wins_per_point, v["model"].wins_intercept)
        names = {x["team"]: x for x in D["teams"].select("team", "name", "w", "l").iter_rows(named=True)}
        payload["teams"] = {x["team"]: {"name": names[x["team"]]["name"] or x["team"], "w": names[x["team"]]["w"],
                                        "l": names[x["team"]]["l"], "pred": _r(x["pred_wins"], 1),
                                        "actual": _r(x["actual_wins"], 1)} for x in tw.iter_rows(named=True)}
        if tw.height > 2:
            secs.append(section("Who adds wins and who costs them", TEAM_HTML,
                                "Pick a team. Green bars add wins against a bench player; red bars cost them.",
                                how="Each bar is a player's wins at full-season pace against a bench player on the "
                                "same minutes: green adds wins, red costs them. Under each name: what helps him most "
                                "and what hurts most. Players with few minutes are faded, because "
                                "their numbers are mostly noise.",
                                wide=True))
    if M:
        sheet = M["sheet"]
        first = sorted(sheet["team"].unique().to_list())[0]
        payload["cap"] = {t: capsheet.bars(g) for (t,), g in sheet.group_by("team")}
        rows = capsheet.league_rows(sheet, p, cfg.bbref_year)
        this, nxt = (capsheet.season_label(cfg.bbref_year + i) for i in (0, 1))
        tbl = table(rows, [("team", "Team", ""), ("committed", this, "usd"),
                           ("tax_room", "Under the tax", "usd_signed"),
                           ("apron2_room", "Under the 2nd apron", "usd_signed"), ("committed_next", nxt, "usd"),
                           ("signed_next", "Players signed", "int"), ("tax_room_next", "Under the tax", "usd_signed"),
                           ("best", "Best contract", ""), ("worst", "Worst contract", "")], root="")
        secs.append(section("Team cap sheets", CAP_HTML % chart(capsheet.cap_figure(sheet, first)) + tbl,
                            "Red = over the line. Each team's page lists every contract by season.",
                            how=capsheet.LINES_NOTE + " Books include players a team waived and still pays. They leave "
                            "out empty roster spots, unsigned draft picks and incentives, so real tax bills differ. "
                            "Dark bars are seasons where the player or the team still decides.", wide=True))
    if "war_pace" in p.columns:
        secs.append(section("Team wins built from players", chart(team_build_chart(p)),
                            "Each team's wins over bench players, split by player. Even stripes mean depth.",
                            how="Each bar is a team's wins added over bench players, split by player, biggest first "
                            "(the name is the top contributor; hover for the rest). Long bars with one big piece lean "
                            "on a star; even stripes mean depth.", wide=True))
    if v and tw.height > 2:
        secs.append(section("Team wins: players' ratings vs actual", chart(team_check_chart(tw)),
                            "Teams above the dashed line win more than their players' numbers suggest.",
                            how=f"Each team's expected wins from adding up its players' impact ratings (weighted by "
                            f"minutes), against its real win pace: r = {r:.2f}. Teams above the dashed line win more "
                            "than their players' numbers suggest (close games, luck); teams below win less. The "
                            "ratings are measured on these same games, so this check flatters them; the first-half "
                            "test under 'What each stat is worth' is the fair one.", wide=True))
    return secs + payroll_vs_wins(D["teams"])


# ---- The story -----------------------------------------------------------------------------------------------------

def story_tab(p: pl.DataFrame, info: dict) -> list[dict]:
    from nba.site.money_story import story
    from nba.site.money_wins import MONEYBALL_TEXT, load_cfg, prices_chart, season_label, skill_price_chart
    cfg, secs = load_cfg() or {}, []
    try:
        st = story(p, info["value"], chart) if info["value"] else None
    except Exception as e:  # the story is optional: the background below still builds
        print(f"  money: story skipped ({type(e).__name__}: {e})")
        st = None
    if st:
        secs.append(section("", st, wide=True, bare=True))
    if "prices" in cfg:
        s0, s1 = cfg["seasons"]
        secs.append(section("Background: what wins NBA games", chart(prices_chart(cfg)),
                            "What each of the four factors is worth to a team. Blue = offense, orange = defense.",
                            how=f"{cfg['n_team_seasons']} team-seasons ({season_label(s0)} to {season_label(s1)}), net "
                            f"rating regressed on Dean Oliver's four factors at both ends: R² {cfg['r2']:.3f}, "
                            f"{cfg['wins_per_point']:.2f} wins per point of net rating.", wide=True))
    sp = cfg.get("skill_prices")
    if sp:
        from nba.model.factor_value import SKILL_LABELS
        secs.append(section("Background: what the salary market pays for", chart(skill_price_chart(sp, SKILL_LABELS)),
                            "Green = skills paid well under half the price of a win.",
                            how=f"{sp['n']} veterans' salaries regressed on the wins each skill added in "
                            f"{sp['season']} (the Hakes-Sauer test from the Moneyball research). Green = paid well "
                            "under half the price of a win: the skills a Moneyball team would buy.", wide=True))
    return [*secs, section("How Moneyball really worked", MONEYBALL_TEXT, wide=True)]


# ---- The data behind the pickers -----------------------------------------------------------------------------------

def players_payload(p: pl.DataFrame, info: dict) -> list[dict]:
    """One row per player for moneyball.js. Money in dollars, wins at full-season pace, points per 100 possessions."""
    M = info["money"]
    seasons = M["seasons"] if M else {}
    dead, both = {}, set()
    if M:
        both = set(M["contracts"].filter(pl.col("two_teams"))["player_id"].drop_nulls())
        for r in M["contracts"].filter(pl.col("dead") & pl.col("player_id").is_not_null()
                                       & pl.col("y1").is_not_null()).iter_rows(named=True):
            dead[r["player_id"]] = [r["team"], r["y1"]]
    out = []
    q = p.filter(pl.col("value_usd").is_not_null()) if "value_usd" in p.columns else p.head(0)
    for r in q.iter_rows(named=True):
        pid = r["player_id"]
        d = {"id": pid, "n": r["name"], "t": r["team"], "k": r.get("player_key"), "age": _r(r["age"], 0),
             "mpg": _r(r.get("mpg"), 1), "min": _r(r["total_min"], 0),
             "q": bool(r.get("qualified")) or r["contract_total"] is not None,
             "sal": r["salary"], "mkt": _r(r["market_usd"], 0), "worth": _r(r["value_usd"], 0),
             "sur": _r(r["surplus"], 0), "wins": _r(r["war_pace"]), "rt": _r(r["impact_ensemble"]),
             "deal": r["sv_deal"]}
        if r["contract_total"] is not None:
            d |= {"tot": [_r(r["contract_total"], 0), _r(r["contract_lo"], 0), _r(r["contract_hi"], 0)],
                  "next": _r(r["war_next"], 1),
                  "s": [[_r(s["worth"], 0), _r(s["cost"], 0), s["salary"], s["option"], _r(s["keep"]), _r(s["war"], 1)]
                        for s in seasons.get(pid, [])]}
        if r["wins_lost"] is not None:
            d["lost"] = [_r(r["wins_lost"], 1), _r(r["playoff_with"], 1), _r(r["playoff_with"] - r["playoff_lost"], 1),
                         _r(r["title_with"], 1), _r(r["title_with"] - r["title_lost"], 1)]
        if pid in dead:
            d["dead"] = dead[pid]
        elif pid in both:   # the two teams' pages were not available: his salary is the sum of both
            d["both"] = True
        if info["value"] and r.get("pf_base") is not None:
            d |= {"x": [_r(r[c]) for c in FEATURES], "c": [_r(r[f"pf_{c}"]) for c in FEATURES],
                  "w": [_r(r[f"w_{c}"]) for c in [*FEATURES, "defense", "rest", "minutes"]],
                  "base": _r(r["pf_base"]), "def": _r(r["pf_def"]), "rest": _r(r["pf_rest"]),
                  "bp": r["best_piece"], "wp": r["worst_piece"]}
        out.append(d)
    return out


def build(D) -> tuple[list[dict], dict | None]:
    """(tabs: {key, title, sections}, the data for docs/data/money.js or None when there is no contract data)."""
    pl0 = D["players"]
    if load_season().moneyball is None or "surplus" not in pl0.columns or pl0["salary"].drop_nulls().len() == 0:
        return [{"key": "players", "title": "Player values", "sections": [
            section("Moneyball", "<p>No contract data in this snapshot yet.</p>", wide=True)]}], None
    cfg = load_season()
    p, info = prepare(D)
    v = info["value"]
    payload = {"players": players_payload(p, info), "stars": [], "teams": {}, "cap": {},
               "meta": {"feats": FEATURES, "labels": PIECES, "rate": info["rate"], "minsal": cfg.moneyball.min_salary,
                        "repl": REPLACEMENT, "projects": info["money"] is not None, "season": cfg.bbref_year,
                        "small": cfg.win_drivers.formula_small_minutes,
                        "w": [v["formula"]["fit"]["weights"][c] for c in FEATURES] if v else None,
                        "league": [v["formula"]["league"][c] for c in FEATURES] if v else None}}
    M = info["money"]
    if M and M["contracts_day"] != D["date"]:
        payload["meta"]["contracts_day"] = f"{M['contracts_day']:%B} {M['contracts_day'].day}"
    tabs = [{"key": "players", "title": "Player values", "sections": values_tab(p, info)},
            {"key": "tools", "title": "Tools", "sections": tools_tab(D, p, info, payload)},
            {"key": "story", "title": "The story", "sections": story_tab(p, info)}]
    return tabs, payload
