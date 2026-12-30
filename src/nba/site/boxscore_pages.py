"""Past games on the site, from the box-score store (data/boxscores/):
- Games page: a results index in data/games.js plus one data/box/<date>.js per game day (loaded on demand)
- team pages: "Team stats" (per game, both ends, league ranks) and "Game log"
- player pages: season / last-N averages and every game's box line

Pre-game picks shown next to results are the predictions frozen in snapshots/<date>/games.parquet before tip-off.
"""

from __future__ import annotations

import datetime as dt
import html
import json
from pathlib import Path

import polars as pl

from nba.site.components import fmt, team_cell

# box-score row layout sent to the browser (data/box/<date>.js)
BOX_COLS = ["min", "pts", "reb", "ast", "stl", "blk", "tov", "fgm", "fga", "fg3m", "fg3a", "ftm", "fta", "oreb",
            "dreb", "pf", "pm"]
TEAM_COLS = ["pts", "reb", "ast", "stl", "blk", "tov", "fgm", "fga", "fg3m", "fg3a", "ftm", "fta", "oreb", "dreb",
             "pf"]
# team stats table: (label, column, direction for the team's own row, format); opponent rows use -direction
TEAM_STAT_ROWS = [
    ("Points", "pts", 1, "1"), ("Field goals made", "fgm", 1, "1"), ("Field goals attempted", "fga", 0, "1"),
    ("FG%", "fg_pct", 1, "pct"), ("3-pointers made", "fg3m", 1, "1"), ("3-pointers attempted", "fg3a", 0, "1"),
    ("3P%", "fg3_pct", 1, "pct"), ("Free throws made", "ftm", 1, "1"), ("Free throws attempted", "fta", 1, "1"),
    ("FT%", "ft_pct", 1, "pct"), ("Offensive rebounds", "oreb", 1, "1"), ("Defensive rebounds", "dreb", 1, "1"),
    ("Rebounds", "reb", 1, "1"), ("Assists", "ast", 1, "1"), ("Steals", "stl", 1, "1"), ("Blocks", "blk", 1, "1"),
    ("Turnovers", "tov", -1, "1"), ("Fouls", "pf", -1, "1"),
]


def _n(v, nd: int = 3):
    if v is None or (isinstance(v, float) and v != v):
        return None
    return round(float(v), nd) if isinstance(v, float) else v


def predictions(d: dt.date) -> dict[str, dict]:
    """game_id -> the pre-game prediction stored on the game's own day (snapshots/<day>/games.parquet)."""
    from nba.clean.snapshot import read_history
    g = read_history("games", d)
    if g.height == 0:
        return {}
    g = g.filter(pl.col("snapshot_date") == pl.col("game_date"))
    return {r["game_id"]: r for r in g.iter_rows(named=True)}


def key_map(players: pl.DataFrame) -> dict[int, str]:
    return {r["player_id"]: r["player_key"] for r in players.select("player_id", "player_key").iter_rows(named=True)
            if r["player_id"] is not None}


def _pick(pred: dict | None, home: str, away: str, home_pts: int, away_pts: int) -> dict | None:
    """The model's pre-game pick and whether it was right (winner) / how far off the margin was."""
    if not pred:
        return None
    p = pred["p_home"]
    fav = home if p >= 0.5 else away
    margin = home_pts - away_pts
    return {"p": _n(p), "spread": _n(pred["spread"], 1), "total": _n(pred.get("total"), 1),
            "mkt": _n(pred.get("mkt_spread"), 1), "fav": fav, "ok": (margin > 0) == (p >= 0.5),
            "err": _n(abs(margin + pred["spread"]), 1)}


# ---------------------------------------------------------------- Games page
def results_index(teams_box: pl.DataFrame, preds: dict[str, dict]) -> list[dict]:
    """One entry per final game, newest first: teams, scores, quarter scores, the stored pre-game pick."""
    if teams_box.height == 0:
        return []
    h = teams_box.filter(pl.col("home"))
    a = teams_box.filter(~pl.col("home")).select("game_id", pl.col("team").alias("a"), pl.col("pts").alias("sa"),
                                                  pl.col("q").alias("qa"))
    g = h.select("game_id", "game_date", pl.col("team").alias("h"), pl.col("pts").alias("sh"),
                 pl.col("q").alias("qh")).join(a, on="game_id").sort(["game_date", "game_id"], descending=True)
    out = []
    for r in g.iter_rows(named=True):
        e = {"id": r["game_id"], "d": r["game_date"].isoformat(), "h": r["h"], "a": r["a"], "sh": r["sh"],
             "sa": r["sa"], "qh": r["qh"], "qa": r["qa"]}
        pk = _pick(preds.get(r["game_id"]), r["h"], r["a"], r["sh"], r["sa"])
        if pk:
            e["pick"] = pk
        out.append(e)
    return out


def _player_row(r: dict, keys: dict[int, str]) -> list:
    head = [keys.get(r["player_id"]), r["player_id"], r["name"], int(bool(r["starter"]))]
    if r["dnp"]:
        return [*head, "DNP" + (f" – {r['reason'].capitalize()}" if r.get("reason") else "")]
    return head + [_n(r[c], 1) if c == "min" else r[c] for c in BOX_COLS]


def write_box_files(out: Path, players_box: pl.DataFrame, teams_box: pl.DataFrame, keys: dict[int, str],
                    shots_xy: pl.DataFrame | None = None) -> int:
    """data/box/<date>.js per game day: window.BOX[date] = {cols, tcols, games: {id: {t: {team: totals},
    p: {team: [player rows]}, s: {team: [shots]}}}}. Player rows: [key, id, name, starter, *BOX_COLS] or
    [key, id, name, 0, "DNP – …"]. Shots (data/shots_xy/, game order): [row index in p[team] (-1 = not in the box
    score), x, y, made, pa, period, clock_s] for the shot charts (static/shotchart.js)."""
    if teams_box.height == 0:
        return 0
    bdir = out / "data" / "box"
    bdir.mkdir(parents=True, exist_ok=True)
    pb = players_box.with_columns(pl.col("dnp").cast(pl.Int8).alias("_dnp"), pl.col("min").fill_null(-1).alias("_m"))
    n = 0
    for (day,), tg in teams_box.group_by("game_date"):
        games: dict[str, dict] = {}
        for r in tg.iter_rows(named=True):
            g = games.setdefault(r["game_id"], {"t": {}, "p": {}})
            g["t"][r["team"]] = [r[c] for c in TEAM_COLS]
        day_p = pb.filter(pl.col("game_date") == day).sort(["game_id", "team", "_dnp", "starter", "_m"],
                                                          descending=[False, False, False, True, True])
        row_of: dict[tuple[str, str, str], int] = {}
        for r in day_p.iter_rows(named=True):
            if r["game_id"] in games:
                rows = games[r["game_id"]]["p"].setdefault(r["team"], [])
                row_of[(r["game_id"], r["team"], r["espn_id"])] = len(rows)
                rows.append(_player_row(r, keys))
        if shots_xy is not None and shots_xy.height:
            for s in shots_xy.filter(pl.col("game_date") == day).iter_rows(named=True):
                if s["game_id"] in games:
                    games[s["game_id"]].setdefault("s", {}).setdefault(s["team"], []).append(
                        [row_of.get((s["game_id"], s["team"], s["espn_id"]), -1), s["x"], s["y"], int(s["made"]),
                         s["pa"], s["period"], s["clock_s"]])
        payload = {"cols": BOX_COLS, "tcols": TEAM_COLS, "games": games}
        (bdir / f"{day.isoformat()}.js").write_text(
            f"(window.BOX=window.BOX||{{}})[{json.dumps(day.isoformat())}]="
            f"{json.dumps(payload, separators=(',', ':'))};", encoding="utf-8")
        n += 1
    return n


# ---------------------------------------------------------------- team pages
def _rank(stats: pl.DataFrame, col: str, direction: int) -> dict[str, int]:
    x = stats.filter(pl.col(col).is_not_null())
    return {t: i + 1 for i, t in enumerate(x.sort(col, descending=direction >= 0)["team"].to_list())}


def _ordinal(n: int) -> str:
    suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def team_stats_html(stats: pl.DataFrame, team: str, tc: str, last_n: int) -> str:
    if stats.height == 0 or team not in stats["team"].to_list():
        return ""
    r = stats.filter(pl.col("team") == team).row(0, named=True)
    n = stats.height
    cards = [("Record", f'{r["w"]}-{r["l"]}', f'{fmt(r["margin"], "signed")} per game'),
             ("Home", f'{r["home_w"]}-{r["home_l"]}', ""), ("Away", f'{r["away_w"]}-{r["away_l"]}', ""),
             (f"Last {last_n}", f'{r["last_w"]}-{r["last_l"]}', ""), ("Streak", r["streak"] or "—", "")]
    head = '<div class="cards" style="margin-bottom:12px">' + "".join(
        f'<div class="card" style="--tc:{tc}"><div class="k">{k}</div><div class="n">{html.escape(v)}</div>'
        + (f'<div class="s">{s}</div>' if s else "") + "</div>" for k, v, s in cards) + "</div>"

    def cell(col: str, d: int, f: str) -> str:
        v = r.get(col)
        if d == 0:
            return f'<td data-v="{v or 0}">{fmt(v, f)}</td><td class="muted">—</td>'
        rk = _rank(stats, col, d).get(team)
        cls = "pos" if rk and rk <= 10 else "neg" if rk and rk > n - 10 else ""
        return (f'<td data-v="{v or 0}">{fmt(v, f)}</td>'
                f'<td data-v="{rk or 99}" class="{cls}">{_ordinal(rk) if rk else "—"}</td>')

    rows = "".join(f'<tr><td class="l">{lab}</td>{cell(c, d, f)}{cell("opp_" + c, -d, f)}</tr>'
                   for lab, c, d, f in TEAM_STAT_ROWS if c in stats.columns)
    return (head + f'<div class="tablewrap"><table class="data tstats"><thead><tr><th>Per game</th>'
            f'<th>{html.escape(team)}</th><th>Rank</th><th>Opponents</th><th>Rank</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>')


def team_log_html(log: pl.DataFrame, top: pl.DataFrame, team: str, preds: dict[str, dict], root: str) -> str:
    """Every game, newest first: result, record after it, top scorer, the stored pre-game pick, box line."""
    g = log.filter(pl.col("team") == team).sort(["game_date", "game_id"], descending=True)
    if g.height == 0:
        return ""
    best = {(r["game_id"], r["team"]): r for r in top.iter_rows(named=True)} if top.height else {}
    rows = []
    for r in g.iter_rows(named=True):
        res = f'<b class="{"pos" if r["win"] else "neg"}">{"W" if r["win"] else "L"}</b> {r["pts"]}-{r["opp_pts"]}'
        ot = len(r["q"] or []) - 4
        if ot > 0:
            res += f' <span class="muted">{"OT" if ot == 1 else f"{ot}OT"}</span>'
        b = best.get((r["game_id"], team))
        ts = "—"
        if b:
            nm = html.escape(b["name"])
            ts = (f'<a href="{root}players/{b["player_key"]}.html">{nm}</a>' if b.get("player_key") else nm) + \
                f' <span class="muted">{b["pts"]}</span>'
        pr = preds.get(r["game_id"])
        pick = "—"
        if pr:
            p_team = pr["p_home"] if r["home"] else 1 - pr["p_home"]
            right = (p_team >= 0.5) == r["win"]
            pick = f'<a href="{root}games/{html.escape(r["game_id"])}.html" title="Game preview">' \
                f'{100 * p_team:.0f}%</a> <span class="{"pos" if right else "neg"}">{"✓" if right else "✗"}</span>'
        d = r["game_date"]
        opp = ("vs " if r["home"] else "@ ") + team_cell(r["opp"], root)
        rows.append(
            f'<tr><td class="l" data-v="{d.toordinal()}"><a href="{root}games.html#g={html.escape(r["game_id"])}">'
            f'{d:%b} {d.day}</a></td><td class="l">{opp}</td><td class="l" data-v="{r["margin"]}">{res}</td>'
            f'<td data-v="{r["w_after"]}">{r["w_after"]}-{r["l_after"]}</td><td class="l">{ts}</td>'
            f'<td class="l">{pick}</td><td>{r["reb"]}</td><td>{r["ast"]}</td>'
            f'<td data-v="{r["fgm"] / r["fga"] if r["fga"] else 0:.3f}">{r["fgm"]}-{r["fga"]}</td>'
            f'<td>{r["fg3m"]}-{r["fg3a"]}</td><td>{r["ftm"]}-{r["fta"]}</td><td>{r["tov"]}</td></tr>')
    return ('<div class="tablewrap"><table class="data sortable glog"><thead><tr><th>Date</th><th class="l">Opp</th>'
            '<th class="l">Result</th><th>Record</th><th class="l">Top scorer</th><th class="l">Our pick</th>'
            + "".join(f"<th>{h}</th>" for h in ("REB", "AST", "FG", "3PT", "FT", "TOV"))
            + f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>')


def top_scorers(players_box: pl.DataFrame, keys: dict[int, str]) -> pl.DataFrame:
    """game_id, team, name, pts, player_key of each team's leading scorer in each game."""
    if players_box.height == 0:
        return pl.DataFrame()
    t = players_box.filter(~pl.col("dnp")).sort("pts", descending=True).unique(["game_id", "team"], keep="first")
    return t.select("game_id", "team", "name", "pts", "player_id").with_columns(
        pl.col("player_id").replace_strict(keys, default=None, return_dtype=pl.Utf8).alias("player_key"))


# ---------------------------------------------------------------- player pages
AVG_COLS = [("min", "MIN", "1"), ("pts", "PTS", "1"), ("reb", "REB", "1"), ("ast", "AST", "1"), ("stl", "STL", "1"),
            ("blk", "BLK", "1"), ("tov", "TOV", "1"), ("fg_pct", "FG%", "pct"), ("fg3_pct", "3P%", "pct"),
            ("ft_pct", "FT%", "pct"), ("pm", "+/-", "signed")]


def player_log_html(rows: pl.DataFrame, teams_box: pl.DataFrame, recent: list[int], root: str = "../") -> str:
    """Season and last-N averages, then every game newest first (DNPs listed with the reason)."""
    from nba.model.gamelog import player_averages
    if rows.height == 0:
        return ""
    rows = rows.sort(["game_date", "game_id"])
    played = rows.filter(~pl.col("dnp"))
    lines = [("Season", player_averages(rows))] + [(f"Last {k}", player_averages(played.tail(k)))
                                                    for k in recent if played.height > k]
    avg = "".join(f'<tr><td class="l">{lab}</td><td>{a["gp"]}</td>'
                  + "".join(f"<td>{fmt(a[c], f)}</td>" for c, _, f in AVG_COLS) + "</tr>"
                  for lab, a in lines if a)
    avg_t = ('<div class="tablewrap"><table class="data avg"><thead><tr><th></th><th>GP</th>'
             + "".join(f"<th>{h}</th>" for _, h, _ in AVG_COLS) + f"</tr></thead><tbody>{avg}</tbody></table></div>")
    score = {(r["game_id"], r["team"]): r for r in
             teams_box.filter(pl.col("game_id").is_in(rows["game_id"].unique().to_list()))
             .select("game_id", "team", "pts", "opp_pts", "win", "q").iter_rows(named=True)}
    multi = rows["team"].n_unique() > 1
    body = []
    for r in rows.reverse().iter_rows(named=True):
        s = score.get((r["game_id"], r["team"]))
        res = "—"
        if s:
            res = f'<b class="{"pos" if s["win"] else "neg"}">{"W" if s["win"] else "L"}</b> {s["pts"]}-{s["opp_pts"]}'
            ot = len(s["q"] or []) - 4
            res += f' <span class="muted">{"OT" if ot == 1 else f"{ot}OT"}</span>' if ot > 0 else ""
        d = r["game_date"]
        lead = (f'<tr><td class="l" data-v="{d.toordinal()}"><a href="{root}games.html#g={html.escape(r["game_id"])}">'
                f'{d:%b} {d.day}</a></td>' + (f'<td class="l">{team_cell(r["team"], root)}</td>' if multi else "")
                + f'<td class="l">{"vs " if r["home"] else "@ "}{team_cell(r["opp"], root)}</td>'
                f'<td class="l">{res}</td>')
        if r["dnp"]:
            why = html.escape((r.get("reason") or "").capitalize())
            body.append(lead + f'<td colspan="13" class="l muted">Did not play{" – " + why if why else ""}</td></tr>')
            continue

        def ma(m, a):
            return f'<td data-v="{m or 0}">{m}-{a}</td>'
        pm = r["pm"]
        body.append(lead + f'<td>{fmt(r["min"], "int")}{"<sup>*</sup>" if r["starter"] else ""}</td>'
                    f'<td><b>{r["pts"]}</b></td><td>{r["reb"]}</td><td>{r["ast"]}</td><td>{r["stl"]}</td>'
                    f'<td>{r["blk"]}</td><td>{r["tov"]}</td>{ma(r["fgm"], r["fga"])}{ma(r["fg3m"], r["fg3a"])}'
                    f'{ma(r["ftm"], r["fta"])}<td>{r["oreb"]}</td><td>{r["pf"]}</td>'
                    f'<td data-v="{pm or 0}" class="{"pos" if (pm or 0) > 0 else "neg" if (pm or 0) < 0 else ""}">'
                    f'{fmt(pm, "int") if pm is None or pm <= 0 else f"+{pm}"}</td></tr>')
    head = ("<th>Date</th>" + ('<th class="l">Team</th>' if multi else "")
            + '<th class="l">Opp</th><th class="l">Result</th>'
            + "".join(f"<th>{h}</th>" for h in ("MIN", "PTS", "REB", "AST", "STL", "BLK", "TOV", "FG", "3PT", "FT",
                                                "OREB", "PF", "+/-")))
    return (avg_t + f'<div class="tablewrap" style="margin-top:12px"><table class="data sortable glog"><thead><tr>'
            f'{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'
            '<p class="cap">* started. Click a date for the full box score. Box scores from ESPN.</p>')
