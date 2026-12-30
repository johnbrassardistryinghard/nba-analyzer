"""standings.html: conference tables (games back, play-in line, records, magic numbers, sim odds), today's
tiebreaks and the strength of every team's remaining schedule (model/standings.py)."""

from __future__ import annotations

import html

import plotly.graph_objects as go
import polars as pl

from nba.config import load_weights
from nba.model.standings import head_to_head, rank_conference, records, remaining_sos
from nba.site import theme
from nba.site.components import chart, chip, fmt, section, team_cell

BADGE_TITLE = {"x": "clinched a top-6 seed", "pi": "clinched at least the play-in", "e": "eliminated from the play-in"}


def standings_data(D) -> dict | None:
    """Both conferences' standings + tie notes + remaining schedule strength; cached in D["standings"]."""
    if "standings" in D:
        return D["standings"]
    box, teams = D["box_t"], D["teams"]
    if box.height == 0 or "division" not in teams.columns:
        D["standings"] = None
        return None
    games = load_weights().team_outlook.games
    rec = records(box, teams)
    h2h = head_to_head(box)
    confs, notes = {}, {}
    sim, seeds = D["sim"], D["seeds"]
    for c in ("East", "West"):
        t, n = rank_conference(rec, h2h, c, games)
        if sim.height:
            t = t.join(sim.select("team", "sim_rating", "top6_pct", "playin_pct", "playoff_pct"), on="team",
                       how="left")
        if seeds.height:
            t = t.join(seeds.filter(pl.col("seed") == 1).select("team", pl.col("pct").alias("seed1_pct")),
                       on="team", how="left")
        confs[c], notes[c] = t.sort("seed"), n
    sos = None
    sched = D.get("remaining")
    if sched is not None and sim.height and "sim_rating" in sim.columns:
        sos = remaining_sos(sched, dict(zip(sim["team"], sim["sim_rating"], strict=True)))
    D["standings"] = {"conf": confs, "notes": notes, "sos": sos, "games": games}
    return D["standings"]


def _pct(v: float) -> str:
    s = f"{v:.3f}"
    return s[1:] if s.startswith("0") else s


def _wl(r: dict, a: str) -> str:
    return f'{r[a + "_w"]}-{r[a + "_l"]}'


def conference_table(t: pl.DataFrame, root: str = "") -> str:
    has_sim = "playoff_pct" in t.columns
    head = ["", "Team", "W", "L", "Pct", "GB", "Conf", "Div", "Home", "Away", "L10", "Strk", "Diff"]
    if has_sim:
        head += ["Top 6", "Play-in", "Playoffs"] + (["#1 seed"] if "seed1_pct" in t.columns else [])
    head += ["Magic", "Elim"]
    body = []
    for r in t.iter_rows(named=True):
        badge = (f' <sup class="bdg {r["badge"]}" title="{BADGE_TITLE[r["badge"]]}">{r["badge"]}</sup>'
                 if r["badge"] else "")
        tip = f' title="{html.escape(r["tiebreak"])}"' if r["tiebreak"] else ""
        tie = '<sup class="tie">*</sup>' if r["tiebreak"] else ""
        lead = '<sup class="dl" title="division leader">d</sup>' if r["div_leader"] else ""
        diff = r["diff_pg"]
        sign = "pos" if diff > 0 else "neg" if diff < 0 else ""
        cells = [f'<td class="rkc">{r["seed"]}</td>',
                 f'<td class="l"{tip}>{team_cell(r["team"], root)}{badge}{lead}{tie}</td>',
                 f'<td>{r["w"]}</td>', f'<td>{r["l"]}</td>', f'<td>{_pct(r["pct"])}</td>',
                 f'<td>{"—" if r["gb"] == 0 else fmt(r["gb"])}</td>', f'<td>{_wl(r, "conf")}</td>',
                 f'<td>{_wl(r, "div")}</td>', f'<td>{_wl(r, "home")}</td>', f'<td>{_wl(r, "away")}</td>',
                 f'<td>{_wl(r, "l10")}</td>',
                 f'<td class="{"pos" if r["streak"].startswith("W") else "neg"}">{r["streak"]}</td>',
                 f'<td><span class="{sign}">{fmt(diff, "signed")}</span></td>']
        if has_sim:
            for c in ("top6_pct", "playin_pct", "playoff_pct") + (("seed1_pct",) if "seed1_pct" in t.columns else ()):
                v = r.get(c)
                cells.append(f'<td>{chip(v, fmt(v, "odds")) if v is not None else "—"}</td>')
        for c in ("clinch_6", "elim_10"):
            v = r[c]
            cells.append(f'<td>{"✓" if c == "clinch_6" and v <= 0 else "out" if v is not None and v <= 0 else v}</td>')
        cls = ' class="cut6"' if r["seed"] == 6 else ' class="cut10"' if r["seed"] == 10 else ""
        body.append(f"<tr{cls}>{''.join(cells)}</tr>")
    th = "".join('<th class="l">Team</th>' if h == "Team" else f"<th>{h}</th>" for h in head)
    return (f'<div class="tablewrap"><table class="data standings"><thead><tr>{th}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def matchups(t: pl.DataFrame) -> str:
    s = t["team"].to_list()
    if len(s) < 10:
        return ""
    return (f"If the season ended today: play-in {s[6]} vs {s[7]} (7 v 8) and {s[8]} vs {s[9]} (9 v 10); "
            f"first round {s[0]} vs the 8th seed, {s[3]} vs {s[4]}, {s[1]} vs the 7th seed, {s[2]} vs {s[5]}.")


def sos_chart(sos: pl.DataFrame) -> go.Figure:
    s = sos.sort("opp_rtg", descending=True)
    fig = go.Figure(go.Bar(
        x=s["team"], y=s["opp_rtg"], marker=dict(color=theme.BLUE),
        customdata=list(zip(s["games_left"], s["home_left"], s["sos_rank"], strict=True)),
        hovertemplate="%{x}: opponents %{y:+.2f} per 100 · %{customdata[0]} games left, %{customdata[1]} at home"
                      " · %{customdata[2]} of 30 hardest<extra></extra>"))
    fig.update_layout(title="Remaining opponents' average rating", yaxis_title="Points per 100",
                      bargap=0.25)
    return fig


def page_standings(D) -> list[dict]:
    st = standings_data(D)
    if st is None:
        return [section("Standings", "<p>No box scores for this snapshot.</p>")]
    secs = []
    for c in ("East", "West"):
        secs.append(section(f"{c}ern Conference", conference_table(st["conf"][c]),
                            matchups(st["conf"][c]), wide=True))
    notes = [n for c in ("East", "West") for n in st["notes"][c]]
    items = "".join(f'<li><b>{" ahead of ".join(n["teams"])}</b> at {n["record"]}: {html.escape(n["rule"])} '
                    f'<span class="muted">({html.escape(n["detail"])})</span></li>' for n in notes)
    secs.append(section("How ties break today", f'<ul class="ties">{items}</ul>' if items else
                        '<p class="muted">No two teams in the same conference have the same record today.</p>',
                        "Head-to-head first, then division and conference record.",
                        how="NBA rules, in order. Two teams: head-to-head, division leader, division record (same "
                        "division), conference record, point differential. Three or more: division leader first, then "
                        "head-to-head among all of them, and so on; once a rule separates some, the rest start over. "
                        "Not modelled: record against playoff teams (the official steps 5-6), so a late-season tie "
                        "can differ."))
    g = st["games"]
    secs.append(section("Reading the table", (
        "<p><b>GB</b> = games behind the conference leader. Lines under 6th (straight into the playoffs) and 10th (the "
        "play-in: 7 v 8 for the 7th seed, the loser against the winner of 9 v 10 for the 8th). <b>Magic</b> = wins by "
        "this team plus losses by the chasing pack that lock up a top-6 seed: "
        f"{g + 1} − its wins − the losses of the team with the 6th-most possible wins behind it. <b>Elim</b> = the "
        "same "
        "count for falling out of the top 10 (its losses plus wins by the 10th team ahead of it). Both ignore "
        "tiebreakers, so a tie counts against the team. Badges: <b>x</b> clinched a top-6 seed, <b>pi</b> clinched at "
        "least the play-in, <b>e</b> eliminated, <b>d</b> division leader, <b>*</b> placed by a tiebreaker (hover the "
        "team). Odds columns come from the 10,000 simulated seasons on the Outlook page.</p>")))
    if st["sos"] is not None:
        secs.append(section("Remaining schedule", chart(theme.apply(sos_chart(st["sos"]), 340)),
                            "Average rating of every opponent left. Higher bar = harder road.",
                            how="Average rating (the Outlook rating, points per 100 vs an average team) of every "
                                "opponent left on the schedule; higher bar = harder road. Hover for games and "
                                "home games left.", wide=True))
    return secs
