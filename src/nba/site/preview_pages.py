"""Game previews (docs/games/<game_id>.html), the Games page report card, and docs/feed.xml.

A preview is built for every game with a prediction stored on its own day (snapshots/<day>/games.parquet, frozen
before tip-off) and for today's slate. Everything on it comes from that day's frozen files (games, injuries, props,
teams) plus the ESPN box store for form, season series and, once final, the result and the actual prop lines.
So a past game's page shows what we said that morning, graded. Cloud-safe: no network.
"""

from __future__ import annotations

import datetime as dt
import html
import math
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import polars as pl

from nba.model import report_card as rc
from nba.site import brand
from nba.site.components import avatar, section, team_cell

ROOT = "../"
STATS = [("pts", "PTS"), ("reb", "REB"), ("ast", "AST"), ("fg3m", "3PM"), ("pra", "PRA")]
DISCLAIMER = "Analysis for fun, not betting advice."


def _e(v) -> str:
    return html.escape(str(v)) if v is not None else ""


def _ok(v) -> bool:
    return v is not None and not (isinstance(v, float) and math.isnan(v))


def pct(p: float) -> str:
    return f"{round(100 * p)}%"


def fav_line(h: str, a: str, margin: float) -> str:
    """'BOS −6.5' from a home-relative margin (+ = home favoured)."""
    if abs(margin) < 0.05:
        return "Pick'em"
    return f"{h} −{margin:.1f}" if margin > 0 else f"{a} −{-margin:.1f}"


def market_note(g: dict) -> str:
    """One sentence comparing the model's line with the market's (empty without a market line)."""
    if not _ok(g.get("mkt_spread")):
        return ""
    m, mm = -g["spread"], -g["mkt_spread"]
    edge = m - mm
    h, a = g["home"], g["away"]
    if abs(edge) < rc.ATS_MIN_EDGE:
        return f"Model and market agree within half a point ({fav_line(h, a, m)} vs {fav_line(h, a, mm)})."
    side = h if edge > 0 else a
    return (f"The model likes {side} by {abs(edge):.1f} points more than the market "
            f"({fav_line(h, a, m)} vs {fav_line(h, a, mm)}).")


def tip_time(start) -> str:
    """'7:30 PM ET' from the stored UTC start (None when unknown)."""
    if not start:
        return ""
    try:
        t = dt.datetime.fromisoformat(str(start).replace("Z", "+00:00"))
    except ValueError:
        return ""
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.UTC)
    try:
        from zoneinfo import ZoneInfo
        et = t.astimezone(ZoneInfo("America/New_York"))
    except Exception:   # no tz database: show UTC
        return f"{t:%H:%M} UTC"
    return f"{et:%I:%M %p}".lstrip("0") + " ET"


# ---------------------------------------------------------------- data

def preview_data(D) -> dict:
    """Everything the previews need, read once: own-day stored games through the snapshot date, that day's
    injuries / props / teams, graded picks and props."""
    from nba.clean.snapshot import read_history
    d = D["date"]
    games = rc.own_day(read_history("games", d))
    inj, props, teams = (read_history(k, d) for k in ("injuries", "props", "teams"))
    days = set(games["game_date"].to_list()) if games.height else set()
    if teams.height:
        teams = teams.filter(pl.col("snapshot_date").is_in(list(days)))
    picks = rc.grade_picks(games, D["box_t"]) if games.height else pl.DataFrame()
    prows = rc.prop_rows(props, D["box_p"], D["box_t"]) if props.height else pl.DataFrame()
    return {"games": games, "inj": inj, "props": props, "teams": teams, "picks": picks, "prop_rows": prows,
            "finals": rc.finals(D["box_t"])}


def _day(df: pl.DataFrame, d: dt.date) -> pl.DataFrame:
    return df.filter(pl.col("snapshot_date") == d) if df.height and "snapshot_date" in df.columns else df.head(0)


# ---------------------------------------------------------------- page parts

def hero(g: dict, names: dict[str, str], graded: dict | None) -> str:
    h, a = g["home"], g["away"]
    d = g["game_date"]
    final = graded is not None
    ph = g["p_home"]

    def side(t, p, val, b2b, win=None):
        cls = " win" if win else ""
        return (f'<div class="gside{cls}"><span class="glogo">{team_cell(t, ROOT)}</span><span class="gp">'
                f'{val}</span><span class="gs">{pct(p)} to win</span>'
                + ('<span class="tag">2nd night</span>' if b2b else "") + "</div>")

    if final:
        sa, sh = graded["away_pts"], graded["home_pts"]
        top = side(a, 1 - ph, sa, g.get("b2b_away"), sa > sh) + \
            '<div class="gmid"><span class="at">@</span><span class="muted">Final</span></div>' + \
            side(h, ph, sh, g.get("b2b_home"), sh > sa)
    else:
        top = side(a, 1 - ph, f'{g["pts_away"]:.0f}', g.get("b2b_away")) + \
            f'<div class="gmid"><span class="at">@</span><span class="muted">{_e(tip_time(g.get("start")))}' \
            '</span><span class="muted">projected</span></div>' + side(h, ph, f'{g["pts_home"]:.0f}', g.get("b2b_home"))
    lines = [f'<div class="gl"><span class="k">Model</span><span><b>{_e(fav_line(h, a, -g["spread"]))}</b></span>'
             f'<span>Total <b>{g["total"]:.1f}</b></span><span>{_e(h)} {pct(ph)}</span></div>']
    if _ok(g.get("mkt_spread")) or _ok(g.get("mkt_total")):
        mk = fav_line(h, a, -g["mkt_spread"]) if _ok(g.get("mkt_spread")) else "—"
        lines.append(f'<div class="gl"><span class="k">Market{" · " + _e(g["provider"]) if g.get("provider") else ""}'
                     f'</span><span>{_e(mk)}</span><span>O/U {g["mkt_total"] if _ok(g.get("mkt_total")) else "—"}'
                     f'</span><span>{_e(h) + " " + pct(g["mkt_p_home"]) if _ok(g.get("mkt_p_home")) else ""}'
                     '</span></div>')
    note = market_note(g)
    if note:
        lines.append(f'<p class="pnote">{_e(note)}</p>')
    if final:
        ok = graded["pick_ok"]
        ats = {"W": "the model's side beat the market line", "L": "the market line won",
               "P": "a push against the market line"}.get(graded.get("ats") or "", "")
        lines.append(
            f'<div class="gl presult"><span class="k">Result</span><span class="{"pos" if ok else "neg"}">'
            f'{"✓ picked" if ok else "✗ missed"} the winner ({_e(graded["fav"])} {pct(max(ph, 1 - ph))})</span>'
            f'<span>margin off by {graded["margin_err"]:.1f}</span><span>total off by {graded["total_err"]:.0f}</span>'
            + (f'<span class="muted">{_e(ats)}</span>' if ats else "") + "</div>")
    links = f'<a class="wbtn" href="{ROOT}games.html#g={_e(g["game_id"])}">Box score</a>' if final else \
        f'<a class="wbtn" href="{ROOT}games.html#m={_e(a)}%40{_e(h)}">Matchup tool</a>'
    title = f'{_e(names.get(a) or a)} <small>at</small> {_e(names.get(h) or h)}'
    kick = f'Game preview · {d:%A}, {d:%b} {d.day}' + (" · final" if final else "")
    return (f'<div class="pagehead"><h1 class="ptitle">{title}</h1><p class="subtitle">{kick}</p></div>'
            f'<div class="card gc phero" style="--th:{brand.team_color(h)};--ta:{brand.team_color(a)}">'
            f'<div class="gtop">{top}</div><div class="pbar">'
            f'<i style="width:{100 * (1 - ph):.1f}%;background:var(--ta)">'
            f'</i><i style="width:{100 * ph:.1f}%;background:var(--th)"></i></div>{"".join(lines)}'
            f'<div class="gbtn">{links}<a class="wbtn" href="{ROOT}games.html">All games</a></div></div>')


def absences_html(g: dict, inj: pl.DataFrame) -> str:
    cols = []
    for t in (g["away"], g["home"]):
        rows = inj.filter(pl.col("team") == t) if inj.height else inj
        out = rows.filter(pl.col("is_out")).sort("cost", descending=True, nulls_last=True) if rows.height else rows
        listed = rows.filter(~pl.col("is_out")) if rows.height else rows
        items = []
        for r in out.iter_rows(named=True):
            c = r.get("cost")
            cs = f' <span class="{"neg" if c > 0 else "pos"}">{-c:+.1f}</span>' if _ok(c) and abs(c) >= 0.05 else \
                ' <span class="muted">±0</span>' if _ok(c) else \
                ' <span class="muted">already out</span>' if r.get("player_key") else ""
            items.append(f"<li>{_e(r['name'])}{cs}</li>")
        q = [f'<li class="muted">{_e(r["name"])} ({_e(r["status"])})</li>' for r in listed.iter_rows(named=True)]
        body = (f"<ul class='plist'>{''.join(items)}</ul>" if items else '<p class="muted">Nobody ruled out.</p>') + \
            (f"<ul class='plist'>{''.join(q)}</ul>" if q else "")
        cols.append(f'<div><div class="th">{team_cell(t, ROOT)}</div>{body}</div>')
    full = ""
    if _ok(g.get("p_home_healthy")) and abs(g["p_home_healthy"] - g["p_home"]) >= 0.005:
        full = (f'<p class="pnote">Full strength: {_e(g["home"])} {pct(g["p_home_healthy"])} → with these absences '
                f'{pct(g["p_home"])}.</p>')
    return f'<div class="pcols">{"".join(cols)}</div>{full}'


def form_html(box_t: pl.DataFrame, g: dict, n: int) -> str:
    cols = []
    for t in (g["away"], g["home"]):
        f = rc.team_form(box_t, t, g["game_date"], n)
        if not f["games"]:
            cols.append(f'<div><div class="th">{team_cell(t, ROOT)}</div><p class="muted">No games yet.</p></div>')
            continue
        strip = "".join(f'<i class="{"w" if x["win"] else "l"}" title="{x["date"]:%b} {x["date"].day} '
                        f'{"vs" if x["home"] else "@"} {x["opp"]} {x["pts"]}-{x["opp_pts"]}">'
                        f'{"W" if x["win"] else "L"}</i>' for x in reversed(f["games"]))
        rows = "".join(
            f'<tr><td class="l">{x["date"]:%b} {x["date"].day}</td><td class="l">{"vs" if x["home"] else "@"} '
            f'{team_cell(x["opp"], ROOT)}</td><td class="l"><b class="{"pos" if x["win"] else "neg"}">'
            f'{"W" if x["win"] else "L"}</b> {x["pts"]}-{x["opp_pts"]}</td></tr>' for x in f["games"][:5])
        cols.append(f'<div><div class="th">{team_cell(t, ROOT)}<span class="muted">{f["w"]}-{f["l"]} in last '
                    f'{len(f["games"])} · {f["margin"]:+.1f} per game</span></div><div class="wl">{strip}</div>'
                    f'<table class="data mini"><tbody>{rows}</tbody></table></div>')
    return f'<div class="pcols">{"".join(cols)}</div>'


def series_html(box_t: pl.DataFrame, g: dict) -> str:
    h, a = g["home"], g["away"]
    s = rc.season_series(box_t, h, a, g["game_date"])
    if not s:
        return '<p class="muted">First meeting this season.</p>'
    wh = sum(x["win"] for x in s)
    wa = len(s) - wh
    lead = f"{h} leads {wh}-{wa}" if wh > wa else f"{a} leads {wa}-{wh}" if wa > wh else f"Tied {wh}-{wa}"
    rows = []
    for x in s:
        here = " <span class='muted'>(this game)</span>" if x["game_id"] == g["game_id"] else ""
        winner, loser = (h, a) if x["win"] else (a, h)
        hi, lo = max(x["pts"], x["opp_pts"]), min(x["pts"], x["opp_pts"])
        rows.append(f'<tr><td class="l">{x["date"]:%b} {x["date"].day}</td><td class="l">at {_e(x["home_team"])}'
                    f'</td><td class="l"><b>{_e(winner)}</b> {hi}-{lo} over {_e(loser)}{here}</td></tr>')
    return f'<p><b>{_e(lead)}</b></p><table class="data mini"><tbody>{"".join(rows)}</tbody></table>'


TAPE = [("Record", None, 0), ("Team rating", "game_rtg", 1), ("Net rating", "net_rtg", 1),
        ("Offensive rating", "ortg", 1), ("Defensive rating", "drtg", -1), ("Pace", "pace", 0)]


def tape_html(teams_d: pl.DataFrame, g: dict) -> str:
    if teams_d.height == 0:
        return ""
    tr = {r["team"]: r for r in teams_d.iter_rows(named=True)}
    h, a = g["home"], g["away"]
    if h not in tr or a not in tr:
        return ""
    rows = []
    for label, col, direction in TAPE:
        if col is None:
            va, vh = f'{tr[a]["w"]}-{tr[a]["l"]}', f'{tr[h]["w"]}-{tr[h]["l"]}'
            rows.append(f'<tr><td>{va}</td><td class="c">{label}</td><td>{vh}</td></tr>')
            continue
        if col not in teams_d.columns or not _ok(tr[a].get(col)) or not _ok(tr[h].get(col)):
            continue
        ranks = teams_d.select("team", pl.col(col).rank("min", descending=direction >= 0).alias("r"))
        rk = dict(zip(ranks["team"], ranks["r"], strict=True))
        cls = {a: "", h: ""}
        if direction and tr[a][col] != tr[h][col]:
            better = a if (tr[a][col] - tr[h][col]) * direction > 0 else h
            cls[better] = "pos"
        sign = "+" if col in ("game_rtg", "net_rtg") else ""
        cells = {t: f'<td class="{cls[t]}">{tr[t][col]:{sign}.1f} <small class="muted">#{int(rk[t])}</small></td>'
                 for t in (a, h)}
        rows.append(f'<tr>{cells[a]}<td class="c">{label}</td>{cells[h]}</tr>')
    return (f'<table class="data tape"><thead><tr><th>{team_cell(a, ROOT)}</th><th></th><th>{team_cell(h, ROOT)}'
            f'</th></tr></thead><tbody>{"".join(rows)}</tbody></table>')


def props_html(props_g: pl.DataFrame, graded: pl.DataFrame | None, final: bool) -> str:
    if props_g.height == 0:
        return ""
    act = {}
    if graded is not None and graded.height:
        act = {r["player_id"]: r for r in graded.iter_rows(named=True)}
    rows = []
    for r in props_g.sort("pra", descending=True, nulls_last=True).iter_rows(named=True):
        who = (f'<td class="l"><span class="pl">{avatar(r["player_id"], r["team"], r.get("name"))}'
               f'<a href="{ROOT}players/{_e(r["player_key"])}.html">{_e(r.get("name"))}</a></span> '
               f'<span class="muted">{_e(r["team"])}</span></td>') if r.get("player_key") else \
            f'<td class="l">{_e(r.get("name"))} <span class="muted">{_e(r["team"])}</span></td>'
        a = act.get(r["player_id"])
        if final and a is not None and not a.get("played"):
            rows.append(f'<tr class="dnp">{who}<td>{r["min"]:.0f}</td><td colspan="{len(STATS)}" class="l muted">'
                        'did not play</td></tr>')
            continue
        cells = []
        for s, _ in STATS:
            if not _ok(r.get(s)):
                cells.append("<td>—</td>")
                continue
            c = f'<b>{r[s]:.1f}</b><small>{r.get(f"{s}_lo")}–{r.get(f"{s}_hi")}</small>'
            if final and a is not None and _ok(a.get(f"act_{s}")):
                y = a[f"act_{s}"]
                inside = r.get(f"{s}_lo") is not None and r[f"{s}_lo"] <= y <= r[f"{s}_hi"]
                cls = "pos" if y > r[s] else "neg" if y < r[s] else ""
                c += f'<span class="act {cls}">{int(y)}{" ✓" if inside else ""}</span>'
            cells.append(f'<td class="pc">{c}</td>')
        rows.append(f'<tr>{who}<td>{r["min"]:.0f}</td>{"".join(cells)}</tr>')
    return ('<div class="tablewrap"><table class="data props"><thead><tr><th>Player</th><th>MIN</th>'
            + "".join(f"<th>{lbl}</th>" for _, lbl in STATS)
            + f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>')


def preview_page(g: dict, P: dict, box_t: pl.DataFrame, names: dict[str, str], n_form: int
                 ) -> tuple[str, list[dict]]:
    d = g["game_date"]
    picks = P["picks"]
    gr = picks.filter(pl.col("game_id") == g["game_id"]).row(0, named=True) \
        if picks.height and g["game_id"] in set(picks["game_id"].to_list()) else None
    final = gr is not None
    inj_d = _day(P["inj"], d).filter(pl.col("team").is_in([g["home"], g["away"]])) if P["inj"].height else P["inj"]
    props_g = _day(P["props"], d).filter(pl.col("game_id") == g["game_id"]) if P["props"].height else P["props"]
    graded = P["prop_rows"].filter(pl.col("game_id") == g["game_id"]) if P["prop_rows"].height else None
    secs = [section("Who's out", absences_html(g, inj_d),
                    "ESPN's injury report that morning. The number is how the team's rating changes with him out.",
                    how="ESPN's injury report the morning of the game. The number is the change in the team's rating "
                    "(points per 100 possessions) with him out: his projected minutes go to his teammates, so a "
                    "player who rates below them can cost nothing or even help. \"Already out\" = no game in the "
                    "last 21 days, so the rating already plays without him. Listed players are assumed to play."),
            section("Season series", series_html(box_t, g)),
            section("Tale of the tape", tape_html(_day(P["teams"], d), g),
                    "From the morning snapshot. Team rating = the blend the odds use (results + roster); # = league "
                    "rank. Green = the better side."),
            section("Form", form_html(box_t, g, n_form),
                    f"Last {n_form} results before this game, oldest to newest left to right (hover a box for the "
                    "score); the table shows the five most recent.", wide=True)]
    ph = props_html(props_g, graded, final)
    if ph:
        secs.append(section("Player props", ph,
                            f"Projection and 80% range, frozen the morning of the game. {DISCLAIMER}",
                            how="Under each projection: the actual line, green above the projection, red below; "
                                "✓ = inside the range." if final else "Price any line on the Games page.",
                            wide=True))
    return hero(g, names, gr), secs


def summary(g: dict, graded: dict | None) -> str:
    h, a = g["home"], g["away"]
    s = (f"Model: {fav_line(h, a, -g['spread'])}, {h} {pct(g['p_home'])} to win, total {g['total']:.1f}."
         + (f" Market: {fav_line(h, a, -g['mkt_spread'])}." if _ok(g.get("mkt_spread")) else ""))
    if graded:
        s += (f" Final: {a} {graded['away_pts']}, {h} {graded['home_pts']}"
              f" ({'picked the winner' if graded['pick_ok'] else 'missed'}).")
    return s


def build_previews(D, env, out: Path, footer: str, updated: str, banner: str, P: dict | None = None
                   ) -> list[dict]:
    """Write docs/games/<id>.html for every stored own-day prediction; returns one meta dict per page."""
    from nba.config import load_season
    P = P if P is not None else preview_data(D)
    games = P["games"]
    if games.height == 0:
        return []
    names = {r["team"]: r.get("name") for r in D["teams"].iter_rows(named=True)}
    n_form = load_season().feed.form_games
    gdir = out / "games"
    gdir.mkdir(parents=True, exist_ok=True)
    tmpl = env.get_template("teampage.html")
    picks = {r["game_id"]: r for r in P["picks"].iter_rows(named=True)} if P["picks"].height else {}
    meta = []
    for g in games.sort(["game_date", "game_id"], descending=True).iter_rows(named=True):
        head, secs = preview_page(g, P, D["box_t"], names, n_form)
        title = f"{g['away']} at {g['home']}"
        (gdir / f"{g['game_id']}.html").write_text(tmpl.render(
            root=ROOT, active="games.html", title=title, hero=head, sections=secs, footer=footer,
            banner=banner, updated=updated), encoding="utf-8")
        meta.append({"id": g["game_id"], "date": g["game_date"], "home": g["home"], "away": g["away"],
                     "title": f"{names.get(g['away']) or g['away']} at {names.get(g['home']) or g['home']}",
                     "final": g["game_id"] in picks, "summary": summary(g, picks.get(g["game_id"])),
                     "url": f"games/{g['game_id']}.html"})
    return meta


# ---------------------------------------------------------------- Games page report card

def card_html(picks_rows: pl.DataFrame, props_sum: dict | None, previews: set[str], days: int = 3) -> str:
    S = rc.summarize_picks(picks_rows) if picks_rows is not None and picks_rows.height else None
    if not S:
        return ('<p class="muted">The report card starts once a stored pick has a final score: games are graded the '
                'morning after, against the ESPN box score.</p>')
    M = S.get("market")
    cards = [("Graded since " + f"{S['first']:%b} {S['first'].day}", f"{S['n']}", "games with a stored pick"),
             ("Picks right", pct(S["accuracy"]), f"Brier {S['brier']:.3f} · log loss {S['logloss']:.3f}"),
             ("Margin error", f"{S['margin_mae']:.1f}",
              "points per game" + (f" · market {M['margin_mae_mkt']:.1f}" if M else ""))]
    if M:
        a = M["ats"]
        cards.append(("Side vs the market line", f"{a['w']}-{a['l']}" + (f"-{a['p']}" if a["p"] else ""),
                      f"where the model and market differ by ≥ {rc.ATS_MIN_EDGE}; closer on the margin "
                      f"{M['closer']}-{M['mkt_closer']}"))
        if "n_ml" in M:
            cards.append(("Win probability", f"{M['brier']:.3f}", f"Brier vs the market's {M['brier_mkt']:.3f} "
                          f"({M['n_ml']} games)"))
    out = '<div class="cards">' + "".join(
        f'<div class="card"><div class="k">{_e(k)}</div><div class="v">{_e(v)}</div><div class="s">{_e(s)}</div></div>'
        for k, v, s in cards) + "</div>"
    cal = "".join(f'<tr><td class="l">{c["bin"]}</td><td>{c["n"]}</td>'
                  f'<td>{pct(c["pred"]) if c["pred"] is not None else "—"}</td>'
                  f'<td>{pct(c["won"]) if c["won"] is not None else "—"}</td></tr>' for c in S["calibration"])
    out += ('<div class="pcols"><div><h3>Calibration</h3><table class="data mini"><thead><tr><th class="l">Favourite '
            f'given</th><th>Games</th><th>Predicted</th><th>Won</th></tr></thead><tbody>{cal}</tbody></table></div>')
    if props_sum and props_sum.get("stats"):
        pr = "".join(
            f'<tr><td class="l">{lbl}</td><td>{v["mae"]:.2f}</td><td>{v["mae_avg"]:.2f}</td>'
            f'<td>{pct(v["coverage"]) if "coverage" in v else "—"}</td>'
            f'<td>{v["brier"]:.3f}</td></tr>'
            for s, lbl in STATS if (v := props_sum["stats"].get(s)) and "mae_avg" in v)
        out += (f'<div><h3>Props ({props_sum["n"]:,} player-games)</h3><table class="data mini"><thead><tr>'
                '<th class="l">Stat</th><th>MAE</th><th>Season avg</th><th>In 80% range</th><th>Brier P(over)</th>'
                f'</tr></thead><tbody>{pr}</tbody></table></div>')
    out += "</div>"
    recent = picks_rows.filter(pl.col("game_date") >= picks_rows["game_date"].max() - dt.timedelta(days=days - 1)) \
        .sort(["game_date", "game_id"], descending=True)
    rows = []
    for r in recent.iter_rows(named=True):
        link = f'<a href="games/{_e(r["game_id"])}.html">{_e(r["away"])} @ {_e(r["home"])}</a>' \
            if r["game_id"] in previews else f'{_e(r["away"])} @ {_e(r["home"])}'
        ats = {"W": '<span class="pos">W</span>', "L": '<span class="neg">L</span>', "P": "P"}.get(r["ats"] or "", "—")
        rows.append(f'<tr><td class="l">{r["game_date"]:%b} {r["game_date"].day}</td><td class="l">{link}</td>'
                    f'<td class="l">{_e(r["fav"])} {pct(max(r["p_home"], 1 - r["p_home"]))}</td>'
                    f'<td class="l">{_e(r["away"])} {r["away_pts"]}, {_e(r["home"])} {r["home_pts"]}</td>'
                    f'<td class="{"pos" if r["pick_ok"] else "neg"}">{"✓" if r["pick_ok"] else "✗"}</td>'
                    f'<td>{r["margin_err"]:.1f}</td><td>{ats}</td></tr>')
    out += (f'<h3>Last {days} days</h3><div class="tablewrap"><table class="data sortable"><thead><tr><th>Date</th>'
            '<th class="l">Game</th><th class="l">Our pick</th><th class="l">Final</th><th>Winner</th>'
            f'<th>Margin off</th><th>vs market</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')
    return out


# ---------------------------------------------------------------- RSS

def feed_items(posts: list[tuple[dt.date, str]], previews: list[dict], today: dt.date, preview_days: int
               ) -> list[dict]:
    """posts: [(date, title)]; previews: build_previews meta. Newest first."""
    items = [{"title": t, "url": f"posts/{d.isoformat()}.html", "date": d, "desc": f"Week in review: {t}",
              "guid": f"post-{d.isoformat()}"} for d, t in posts]
    cut = today - dt.timedelta(days=max(preview_days - 1, 0))
    for m in previews:
        if m["date"] >= cut:
            items.append({"title": f"{'Final' if m['final'] else 'Preview'}: {m['title']} ({m['date']:%b} "
                                   f"{m['date'].day})", "url": m["url"], "date": m["date"], "desc": m["summary"],
                          "guid": f"game-{m['id']}-{'final' if m['final'] else 'preview'}"})
    return sorted(items, key=lambda x: (x["date"], x["guid"]), reverse=True)


def feed_xml(items: list[dict], url: str, title: str, built: dt.datetime, max_items: int) -> str:
    base = url if url.endswith("/") else url + "/"

    def pub(d: dt.date) -> str:
        return format_datetime(dt.datetime(d.year, d.month, d.day, 12, 0, tzinfo=dt.UTC))

    body = "".join(
        f"<item><title>{xml_escape(i['title'])}</title><link>{xml_escape(base + i['url'])}</link>"
        f"<guid isPermaLink=\"false\">{xml_escape(i['guid'])}</guid><pubDate>{pub(i['date'])}</pubDate>"
        f"<description>{xml_escape(i['desc'])}</description></item>" for i in items[:max_items])
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>'
            f"<title>{xml_escape(title)}</title><link>{xml_escape(base)}</link>"
            "<description>Weekly posts and game previews from the NBA Season Analyzer. "
            f"{xml_escape(DISCLAIMER)}</description><language>en</language>"
            f"<lastBuildDate>{format_datetime(built)}</lastBuildDate>{body}</channel></rss>\n")


def write_feed(out: Path, previews: list[dict], today: dt.date) -> int:
    from nba.config import load_season
    from nba.site.posts import post_dates, posts_dir
    cfg = load_season().feed
    posts = []
    for d in post_dates():
        first = (posts_dir() / f"{d.isoformat()}.md").read_text(encoding="utf-8").splitlines()[:1]
        posts.append((d, first[0].lstrip("# ").strip() if first else f"Week of {d}"))
    items = feed_items(posts, previews, today, cfg.preview_days)
    (out / "feed.xml").write_text(feed_xml(items, cfg.url, cfg.title, dt.datetime.now(dt.UTC), cfg.max_items),
                                  encoding="utf-8")
    return min(len(items), cfg.max_items)
