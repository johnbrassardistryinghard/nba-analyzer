"""Static site → docs/ (GitHub Pages). Jinja2 + Plotly (CDN) + vanilla JS; no server.

Data for interactive pages ships as docs/data/*.js (window globals), so docs/index.html also
works when opened straight from disk.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import shutil
from pathlib import Path

import numpy as np
import plotly.graph_objects as go
import polars as pl
import yaml
from jinja2 import Environment, FileSystemLoader, Undefined, select_autoescape

from nba import paths
from nba.clean.snapshot import read_history, read_joined, read_snapshot, snapshot_dates
from nba.config import load_rapm, load_season, load_shrinkage, load_weights
from nba.model.comps import H2H, PROFILE, cosine, profile_matrix
from nba.site import brand, theme
from nba.site.charts.catalog import player_charts, team_charts
from nba.site.charts.quadrant import quadrant

HERE = Path(__file__).parent
NAV = [("index.html", "Dashboard"), ("thisweek.html", "This Week"), ("games.html", "Games"), ("standings.html", "Standings"), ("team.html", "My Team"), ("players.html", "Players"), ("weights.html", "Weights"), ("value.html", "Value"), ("money.html", "Money"),
       ("roles.html", "Roles"), ("awards.html", "Awards"), ("teams.html", "Teams"),
       ("outlook.html", "Outlook"), ("trade.html", "Trade"), ("quadrants.html", "Quadrants"), ("explore.html", "Explore"),
       ("h2h.html", "Compare"), ("methodology.html", "Methodology")]
TIER_CLASS = {"MVP Tier": "t1", "All-NBA": "t2", "All-Star": "t3", "Starter": "t4", "Quality Starter": "t5",
              "Rotation": "t6", "Bench/Developing": "t7"}
EXPLORE_FIELDS = {
    "best_player": "Best Player", "offense_score": "Offense", "defense_score": "Defense", "impact_score": "Impact",
    "two_way_score": "Two-Way", "workload_score": "Workload", "most_valuable": "Most Valuable",
    "pts_pg": "PTS/G", "reb_pg": "REB/G", "ast_pg": "AST/G", "stl_pg": "STL/G", "blk_pg": "BLK/G", "mpg": "MPG",
    "ts_pct": "TS%", "usg_pct": "USG%", "tov_pct": "TOV%", "bpm": "BPM", "obpm": "OBPM", "dbpm": "DBPM",
    "per": "PER", "ws_per_48": "WS/48", "vorp": "VORP", "rapm": "RAPM", "rapm_o": "O-RAPM", "rapm_d": "D-RAPM",
    "xrapm": "xRAPM", "mrapm": "mRAPM (2-season)", "on_off": "On-off", "impact_ensemble": "Impact ensemble", "darko_dpm": "DARKO DPM",
    "impact_disagreement": "Model disagreement", "age": "Age", "total_min": "Minutes", "team_load": "Team load",
    "xefg": "Expected eFG%", "shot_selection": "Shot selection", "shot_making": "Shot making",
}
SHOT_FIELDS = ("xefg", "shot_selection", "shot_making")  # sent to JS in eFG percentage points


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


# ---------------------------------------------------------------- helpers
def chip(v: float | None, text: str) -> str:
    """0-100 score as a one-hue (blue) tinted chip; 90+ is marked elite (gold)."""
    if v is None or v != v:
        return text
    v = float(v)
    if v >= 90:
        return f'<span class="sc top">{text}</span>'
    a = max(0.0, min(1.0, (v - 35) / 55)) * 0.55
    return f'<span class="sc" style="--a:{a:.2f}">{text}</span>'


def initials(name: str | None) -> str:
    parts = [w for w in str(name or "").replace(".", "").split() if w[:1].isalpha()]
    return "".join(w[0] for w in parts[:2]).upper()


def avatar(pid, team: str | None, name: str | None = None, cls: str = "sm", size: str = "260x190") -> str:
    url = brand.headshot_url(pid, size)
    img = f'<img src="{url}" alt="" loading="lazy" onerror="this.remove()">' if url else ""
    return (f'<span class="av {cls}" style="--tc:{brand.team_color(team)}"><span class="ini">'
            f'{html.escape(initials(name))}</span>{img}</span>')


def team_cell(team: str | None, root: str | None = None) -> str:
    """Logo + abbreviation; with `root` (relative path to the site root) it links to the team page."""
    if not team:
        return ""
    url = brand.logo_url(team)
    img = f'<img src="{url}" alt="" loading="lazy" onerror="this.remove()">' if url else \
        f'<i class="tdot" style="--tc:{brand.team_color(team)}"></i>'
    if root is not None and team in brand.TEAM_ID:
        return f'<a class="tm" href="{root}teams/{team}.html">{img}{html.escape(team)}</a>'
    return f'<span class="tm">{img}{html.escape(team)}</span>'


def leaderboard(df: pl.DataFrame, value: str, *, kind: str = "player", n: int = 10, vfmt: str = "1",
                vmax: float | None = 100.0, sub=None, root: str = "") -> str:
    """Top-n list: rank, avatar/logo, name + team line, score bar, value."""
    rows = df.filter(pl.col(value).is_not_null()).sort(value, descending=True).head(n)
    if rows.height == 0:
        return '<p class="muted">No data.</p>'
    top = vmax or float(rows[value].max() or 1)
    lo = 0.0 if vmax else min(0.0, float(rows[value].min()))
    items = []
    for i, r in enumerate(rows.iter_rows(named=True), 1):
        v = r[value]
        w = max(2.0, min(100.0, 100 * (v - lo) / ((top - lo) or 1)))
        if kind == "team":
            lg = brand.logo_url(r["team"])
            pic = (f'<span class="lgw"><img src="{lg}" alt="" loading="lazy" onerror="this.remove()"></span>' if lg
                   else '<span class="lgw"></span>')
            who = f'<a href="{root}teams/{r["team"]}.html">{html.escape(r.get("name") or r["team"])}</a>'
            line = sub(r) if sub else ""
        else:
            pic = avatar(r.get("player_id"), r.get("team"), r.get("name"), cls="")
            who = (f'<a href="{root}players/{r["player_key"]}.html">{html.escape(r["name"])}</a>' if r.get("player_key")
                   else f'<span class="nm">{html.escape(r["name"])}</span>')
            line = (f'<i class="tdot" style="--tc:{brand.team_color(r.get("team"))}"></i>{html.escape(r.get("team") or "")}'
                    + (f" · {sub(r)}" if sub else ""))
        items.append(f'<li><span class="rk">{i}</span>{pic}<span class="who">{who}<small>{line}</small></span>'
                     f'<span class="bar"><i style="width:{w:.1f}%"></i></span><span class="val">{fmt(v, vfmt)}</span></li>')
    return f'<ul class="lb">{"".join(items)}</ul>'


def fmt(v, kind: str = "1") -> str:
    if v is None or isinstance(v, Undefined) or (isinstance(v, float) and v != v):
        return "—"
    if kind != "1" and not isinstance(v, int | float):
        return html.escape(str(v))
    if kind == "pct":
        return f"{100 * v:.1f}%"
    if kind == "signed":
        return "0.0" if round(v, 1) == 0 else f"{v:+.1f}"
    if kind == "pp":         # fraction -> signed percentage points, +2.1
        return f"{100 * v:+.1f}"
    if kind == "int":
        return f"{v:.0f}"
    if kind == "3":
        return f"{v:.3f}"
    if kind == "odds":
        return f"{v:.0f}%" if v >= 1 else "<1%"
    if kind == "usd":        # dollars -> $12.3M
        return f"${v / 1e6:.1f}M"
    if kind == "usd_signed":
        return f"{'+' if v > 0 else '−' if v < 0 else ''}${abs(v) / 1e6:.1f}M"
    return f"{v:.1f}" if isinstance(v, float) else html.escape(str(v))


def table(df: pl.DataFrame, cols: list[tuple[str, str, str]], *, heat_cols: set[str] = frozenset(),
          link: bool = False, row_attr: str | None = None, root: str = "") -> str:
    """cols: (column, header, format). Server-rendered sortable table."""
    th = "".join(f"<th>{h}</th>" for _, h, _ in cols)
    body = []
    for r in df.iter_rows(named=True):
        tds = []
        for c, _, f in cols:
            v = r.get(c)
            text = fmt(v, f)
            cls = ""
            if c == "name":
                nm = (f'<a href="{root}players/{r["player_key"]}.html">{html.escape(str(v))}</a>'
                      if link and r.get("player_key") else html.escape(str(v)))
                text = f'<span class="pl">{avatar(r.get("player_id"), r.get("team"), v)}{nm}</span>'
                cls = ' class="l"'
            elif c == "team" and v:
                text, cls = team_cell(v, root), ' class="l"'
            elif c == "tier" and v:
                text = f'<span class="tier {TIER_CLASS.get(v, "")}">{html.escape(v)}</span>'
            elif c in heat_cols and isinstance(v, int | float):
                text = chip(v, text)
            elif f in ("signed", "usd_signed", "pp") and isinstance(v, int | float) and v == v:
                text = f'<span class="{"pos" if v > 0 else "neg" if v < 0 else ""}">{text}</span>'
            if (f == "int" and c.endswith("rank")) or c == "rank":
                cls = ' class="rkc"'
            sort = f' data-v="{v}"' if isinstance(v, int | float) else ""
            tds.append(f"<td{cls}{sort}>{text}</td>")
        attr = f' data-filter="{html.escape(str(r.get(row_attr) or ""))}"' if row_attr else ""
        body.append(f"<tr{attr}>{''.join(tds)}</tr>")
    return f'<div class="tablewrap"><table class="data sortable"><thead><tr>{th}</tr></thead>' \
           f'<tbody>{"".join(body)}</tbody></table></div>'


def section(title: str, body: str, caption: str = "", wide: bool = False, bare: bool = False) -> dict:
    return {"title": title, "body": body, "caption": caption, "wide": wide, "bare": bare}


def chart(fig: go.Figure, keep_title: bool = False) -> str:
    """Panels carry the chart title in their header, so the in-chart title is dropped (no duplicate)."""
    if not keep_title and fig.layout.title.text:
        fig.update_layout(title_text="", margin=dict(t=24))
    return theme.to_div(fig)


def _num(v):
    if v is None:
        return None
    if isinstance(v, float) and (v != v or np.isinf(v)):
        return None
    return round(v, 4) if isinstance(v, float) else v


# ---------------------------------------------------------------- data
def load(date: dt.date | None = None) -> dict:
    from nba.pipeline import model
    d = date or snapshot_dates()[-1]
    pj, tj = read_joined(d)
    players, teams = model(pj, tj)
    _, _, meta = read_snapshot(d)
    snap = paths.snapshots_dir() / d.isoformat()
    hist_p = pl.concat([pl.read_parquet(p) for p in sorted(paths.snapshots_dir().glob("*/players.parquet"))],
                       how="diagonal_relaxed")
    hist_t = pl.concat([pl.read_parquet(p) for p in sorted(paths.snapshots_dir().glob("*/teams.parquet"))],
                       how="diagonal_relaxed")
    aw_files = sorted(paths.snapshots_dir().glob("*/awards.parquet"))
    aw_hist = pl.concat([pl.read_parquet(f).with_columns(pl.lit(dt.date.fromisoformat(f.parent.name))
                                                          .alias("snapshot_date")) for f in aw_files],
                        how="diagonal_relaxed") if aw_files else pl.DataFrame()
    hist_dir = paths.warehouse_dir() / "history"
    history = pl.concat([pl.read_parquet(f) for f in sorted(hist_dir.glob("*/players.parquet"))],
                        how="diagonal_relaxed") if hist_dir.exists() else pl.DataFrame()
    runs = pl.read_parquet(paths.data_dir() / "runs.parquet") if (paths.data_dir() / "runs.parquet").exists() \
        else pl.DataFrame()
    # lineups need stints (stats.nba.com or ESPN): if a snapshot has none, use the latest one on/before d that does
    lu_files = [f for f in sorted(paths.snapshots_dir().glob("*/lineups.parquet")) if f.parent.name <= d.isoformat()]
    # past games: ESPN box scores through the snapshot's last game day (data/boxscores/)
    from nba.ingest.boxscores import load_box
    from nba.model.gamelog import team_box_stats, team_game_log
    from nba.site.boxscore_pages import predictions
    try:
        through = dt.date.fromisoformat(str(meta.get("stats_through"))[:10])
    except ValueError:
        through = d - dt.timedelta(days=1)
    box_p, box_t = load_box(through)
    bcfg = load_season().boxscores
    last_n = bcfg.recent_games[-1] if bcfg else 10
    team_log = team_game_log(box_t)
    return {
        "box_p": box_p, "box_t": box_t, "team_log": team_log, "team_box": team_box_stats(team_log, last_n),
        "box_last_n": last_n, "recent_games": bcfg.recent_games if bcfg else [5, 10], "preds": predictions(d),
        "lineups": pl.read_parquet(lu_files[-1]) if lu_files else pl.DataFrame(),
        "date": d, "meta": meta, "players": players, "teams": teams, "hist_p": hist_p, "hist_t": hist_t,
        "sim": pl.read_parquet(snap / "sim.parquet") if (snap / "sim.parquet").exists() else pl.DataFrame(),
        "seeds": pl.read_parquet(snap / "seeds.parquet") if (snap / "seeds.parquet").exists() else pl.DataFrame(),
        "awards": pl.read_parquet(snap / "awards.parquet") if (snap / "awards.parquet").exists() else pl.DataFrame(),
        "aw_hist": aw_hist, "history": history, "runs": runs, "pj": pj, "tj": tj,
        "sim_hist": read_history("sim", d),
    }


# ---------------------------------------------------------------- pages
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


def page_value(D) -> list[dict]:
    q = D["players"].filter(pl.col("qualified") & pl.col("mv_rank").is_not_null()).sort("mv_rank").head(30)
    return [section("Most Valuable to his team", table(q, [
        ("mv_rank", "#", "int"), ("name", "Player", ""), ("team", "Tm", ""), ("most_valuable", "Most Valuable", "1"),
        ("best_player", "Best Player", "1"), ("vorp", "VORP", "1"), ("ws", "WS", "1"), ("on_off", "On-off", "signed"),
        ("team_load", "Team load", "pct"), ("team_win_pct", "Team W%", "pct"), ("availability", "Avail.", "pct")],
        heat_cols={"most_valuable", "best_player"}, link=True),
        "VORP 25%, Win Shares 20%, on-off 15%, share of team minutes/points/assists 25%, team win % 5%, "
        "availability 10% — percentiles among qualified players.", wide=True)]


def page_roles(D) -> list[dict]:
    r = D["players"].filter(pl.col("role_eligible").fill_null(False)).sort("role_rank")
    if r.height == 0:
        return [section("Role players", "<p>No role-player clustering for this snapshot.</p>")]
    opts = "".join(f'<option value="{html.escape(a)}">{html.escape(a)} ({n})</option>' for a, n in
                   r.group_by("archetype").len().sort("len", descending=True).iter_rows())
    sel = f'<label>Archetype <select class="rowfilter"><option value="">All</option>{opts}</select></label>'
    return [section("Role players", sel + table(r, [
        ("role_rank", "#", "int"), ("name", "Player", ""), ("team", "Tm", ""), ("archetype", "Archetype", ""),
        ("role_traits", "Defining traits", ""), ("role_score", "Role score", "1"), ("impact_score", "Impact", "1"),
        ("defense_score", "Def", "1"), ("mpg", "MPG", "1"), ("usg_pct", "USG", "pct")],
        heat_cols={"role_score", "impact_score", "defense_score"}, link=True, row_attr="archetype"),
        f"Players with usage ≤ 20% outside the top 30, clustered (Gaussian mixture, k = "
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
                    '<p class="cap">Win probability from a voter model fit to real MVP ballots (2017-18 to 2025-26): '
                    'points per game, conference seed, team record, BPM, VORP and our scores. It picked 7 of 9 '
                    'past winners out of sample. Team records use the projected final standings from the simulation.</p></div>'
                    f'<div class="tabpane" hidden>{leaderboard(d, "score", sub=sub)}'
                    '<p class="cap">Our analytical view: 70% Best Player + 30% Most Valuable. It rates who is best, '
                    'which is not always who wins the vote: see Methodology → MVP voter model.</p></div>')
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
                if s.height:
                    fig.add_annotation(x=s["snapshot_date"][-1], y=s["score"][-1], text=n.split()[-1], showarrow=False,
                                       xanchor="left", xshift=6, font=dict(size=11, color=theme.TEXT2))
            fig.update_layout(title=f"{award} race over the season", hovermode="x unified",
                              yaxis_title="Win probability (%)" if award == "MVP" else "Award score",
                              margin=dict(r=110))
            secs.append(section(f"{award} race over time", chart(theme.apply(fig, 380)),
                                "Each line is a current top-6 candidate's award score in every daily snapshot "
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
        return (f'<div class="card" style="--tc:{brand.team_color(team) if team else "var(--accent)"}">'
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
                                          heat_cols={"best_player"}, link=True), cap, wide=True))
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
            "Value produced = the worth of this season's contracted players at full-season pace. Payroll includes "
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
        heat_cols={"playoff_pct"}, root=""), rating_note() + " Each simulation also draws every team's true strength "
        "from its uncertainty.", wide=True)]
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


def page_quadrants(D) -> list[dict]:
    th = D["hist_t"].filter(pl.col("ortg").is_not_null())
    charts = team_charts(D["teams"], th) + player_charts(D["players"])
    return [section(c.title, chart(c.fig), c.caption, wide=True) for c in charts]


def page_methodology(D) -> list[dict]:
    w = load_weights()
    secs = []
    for name, metrics in w.blocks.items():
        rows = "".join(f"<tr><td>{m.metric}</td><td>{m.weight:.1%}</td><td>{'+1' if m.direction > 0 else '−1'}</td>"
                       f"<td>{html.escape(m.note)}</td></tr>" for m in metrics)
        secs.append(section(name.replace("_", " ").title(), '<div class="tablewrap"><table class="data">'
                            "<thead><tr><th>metric</th><th>weight</th><th>direction</th><th>note</th></tr></thead>"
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
    rows = "".join(f"<tr><td>{k}</td><td>{m.type}</td><td>{m.method}</td><td>{fmt(m.k, 'int')}</td>"
                   f"<td>{fmt(m.reliability_half, '3')}</td></tr>" for k, m in sk.metrics.items())
    secs.append(section("Shrinkage k (minutes)", '<div class="tablewrap"><table class="data"><thead><tr><th>metric'
                        "</th><th>type</th><th>method</th><th>k</th><th>reliability</th></tr></thead>"
                        f"<tbody>{rows}</tbody></table></div>"))
    secs.append(section("RAPM settings", f"<pre>{html.escape(yaml.safe_dump(load_rapm().model_dump(by_alias=True)))}</pre>"))
    reports = sorted((paths.root() / "reports").glob("backtest_*.md"))
    if reports:
        secs.append(section("Backtest (latest)", f"<pre>{html.escape(reports[-1].read_text(encoding='utf-8'))}</pre>",
                            wide=True))
    return secs


# ---------------------------------------------------------------- data for JS
def players_js(D) -> str:
    p = D["players"].with_columns(pl.col("team").replace_strict(
        dict(zip(D["teams"]["team"], D["teams"]["conference"], strict=True)), default=None).alias("conference"))
    sq = load_season().shot_quality
    if sq is not None and "zone_fga" in p.columns:  # small samples left blank so they don't top a sort
        few = pl.col("zone_fga").fill_null(0) < sq.min_fga
        p = p.with_columns(pl.when(few).then(None).otherwise(pl.col(c) * 100).alias(c)
                           for c in SHOT_FIELDS if c in p.columns)
    cols = [c for c in EXPLORE_FIELDS if c in p.columns]
    h2h_cols = [(c, lab, d) for c, lab, d, _ in H2H if c in p.columns]
    P = profile_matrix(p, h2h_cols)
    recs = []
    for i, r in enumerate(p.iter_rows(named=True)):
        rec = {k: r.get(k) for k in ("player_key", "player_id", "name", "team", "conference", "pos_group", "tier",
                                     "status", "qualified", "rank", "pos_rank", "gp", "archetype")}
        rec.update({c: _num(r.get(c)) for c in cols})
        rec["pct"] = {c: _num(float(P[i, j])) for j, (c, _, _) in enumerate(h2h_cols)}
        recs.append(rec)
    meta = {"fields": {c: EXPLORE_FIELDS[c] for c in cols},
            "teams": {tm: [brand.team_color(tm), brand.logo_url(tm)] for tm in brand.TEAM_ID},
            "h2h": [{"col": c, "label": lab, "dir": d, "fmt": f} for c, lab, d, f in H2H if c in p.columns]}
    return f"window.PLAYERS={json.dumps(recs, separators=(',', ':'))};window.META={json.dumps(meta)};"


def _standings(D) -> list[dict]:
    from nba.site.standings_page import page_standings
    return page_standings(D)


def search_js(D) -> str:
    """data/search.js: players, teams and pages for the header search (loaded on first focus)."""
    t = D["teams"]
    items = [{"k": "t", "n": r.get("name") or r["team"], "a": r["team"], "u": f'teams/{r["team"]}.html'}
             for r in t.sort("team").iter_rows(named=True)]
    p = D["players"].sort("best_player", descending=True, nulls_last=True)
    items += [{"k": "p", "n": r["name"], "a": r.get("team") or "", "u": f'players/{r["player_key"]}.html',
               "i": r.get("player_id"), "s": r.get("tier") or ""}
              for r in p.iter_rows(named=True) if r.get("player_key") and r.get("name")]
    items += [{"k": "g", "n": label, "a": "", "u": href} for href, label in NAV]
    for it in items:   # drop empty fields: the file is fetched on every first search
        for k in [k for k, v in it.items() if v in ("", None)]:
            del it[k]
    colors = {tm: [brand.team_color(tm), brand.logo_url(tm)] for tm in brand.TEAM_ID}
    return f"window.SEARCH={json.dumps({'items': items, 'teams': colors}, separators=(',', ':'), ensure_ascii=False)};"


def remaining_schedule(D) -> pl.DataFrame | None:
    """Unplayed games as of this snapshot (cdn.nba.com schedule: cloud-safe, cached for the day)."""
    from nba.ingest.http import Fetcher
    from nba.ingest.nba_live import NbaLiveSource
    try:
        through = dt.date.fromisoformat(str(D["meta"].get("stats_through"))[:10])
        sched = NbaLiveSource(Fetcher("nba_live")).fetch(dt.date.today(), date_to=through)["schedule"]
        return sched.filter(pl.col("status") != 3)
    except Exception as exc:  # the trade page degrades to a notice; never block the site
        print(f"trade machine: no schedule ({exc})")
        return None


def trade_payload(D) -> dict | None:
    """Everything trade.html needs: sim inputs (ratings, records, remaining games) + tradeable players."""
    season, tw = load_season(), load_weights().team_outlook
    cfg = season.trade
    sim = D["sim"]
    if cfg is None or sim.height == 0 or "sim_rating" not in sim.columns:
        return None
    sched = D["remaining"] if "remaining" in D else remaining_schedule(D)
    if sched is None:
        return None
    t = sim.select("team", "conference", "sim_rating", "sim_rating_sd").join(
        D["teams"].select("team", "w", "l"), on="team").sort("team")
    idx = {tm: i for i, tm in enumerate(t["team"].to_list())}
    games = [[idx[h], idx[a]] for h, a in zip(sched["home"].to_list(), sched["away"].to_list(), strict=True)
             if h in idx and a in idx]
    p = D["players"].filter(pl.col("team").is_in(list(idx)) & (pl.col("mpg").fill_null(0) > 0))
    players = [{"k": r["player_key"], "id": r.get("player_id"), "n": r["name"], "t": r["team"],
                "pos": r.get("pos_group"), "mpg": _num(r.get("mpg")), "x": _num(r.get(cfg.impact_col)),
                "salary": _num(r.get("salary")), "bp": _num(r.get("best_player"))}
               for r in p.sort("mpg", descending=True).iter_rows(named=True)]
    return {
        "teams": [{"team": r["team"], "conf": r["conference"], "w": int(r["w"] or 0), "l": int(r["l"] or 0),
                   "rating": float(r["sim_rating"]), "sd": float(r["sim_rating_sd"])} for r in t.iter_rows(named=True)],
        "sched": games, "cfg": {"coef": tw.win_pct_per_srs_point, "hca": tw.home_court_points, "seed": tw.seed,
                                # Phi(margin / sd) like the Games page while game_ratings is on (sim.py)
                                **({"sd": season.game_ratings.margin_sd} if season.game_ratings.enabled else {})},
        "players": players, "sims": cfg.browser_sims,
        "C": {"repl": cfg.replacement_impact, "slope": cfg.net_per_impact, "pct": cfg.salary_match_pct,
              "cushion": cfg.salary_match_cushion},
        "logos": {tm: brand.logo_url(tm) for tm in idx}, "colors": {tm: brand.team_color(tm) for tm in idx},
        "names": {r["team"]: r.get("name") for r in D["teams"].iter_rows(named=True)},
    }


def studio_js(D) -> str:
    from nba.model.studio import studio_data
    S = studio_data(D["pj"], D["tj"], D["players"], load_weights(), load_season())
    return f"window.STUDIO={json.dumps(S, separators=(',', ':'))};"


# ---------------------------------------------------------------- shot quality
def league_diet(p: pl.DataFrame) -> dict[str, float] | None:
    """League shot shares by zone (attempt-weighted over every player)."""
    from nba.model.shots import ZONES
    if not all(f"{z}_freq" in p.columns for z in ZONES):
        return None
    s = p.select([(pl.col(f"{z}_freq") * pl.col("zone_fga")).sum().alias(z) for z in ZONES]).row(0, named=True)
    tot = sum(s.values()) or 1.0
    return {z: s[z] / tot for z in ZONES}


def diet_bar(shares: dict[str, float], label: str) -> str:
    from nba.model.shots import ZONE_LABEL
    segs = "".join(
        f'<i class="z-{z}" style="width:{100 * v:.1f}%" title="{ZONE_LABEL[z]} {100 * v:.0f}%">'
        f'{f"{100 * v:.0f}%" if v >= 0.09 else ""}</i>' for z, v in shares.items())
    return f'<div class="drow"><span class="dl">{html.escape(label)}</span><span class="stack">{segs}</span></div>'


def shot_band(r: dict, lg: dict[str, float] | None, min_fga: float, tc: str = "") -> str:
    """Player page: expected vs actual eFG on zone shots, selection / making, and the shot diet vs league."""
    from nba.model.shots import ZONE_LABEL, ZONES
    if lg is None or not r.get("zone_fga"):
        return ""

    def pp(v) -> str:
        if v is None:
            return "—"
        return f'<b class="{"pos" if v > 0 else "neg" if v < 0 else ""}">{100 * v:+.1f}</b>'

    mine = {z: r.get(f"{z}_freq") or 0.0 for z in ZONES}
    note = (f' <small>small sample ({r["zone_fga"]:.0f} shots): read with care</small>'
            if r["zone_fga"] < min_fga else f' <small>{r["zone_fga"]:.0f} shots</small>')
    legend = "".join(f'<span><i class="z-{z}"></i>{ZONE_LABEL[z]}</span>' for z in ZONES)
    return (
        f'<div class="shotq" style="--tc:{tc}"><div class="sqhead"><span class="ck">Shot quality</span>'
        f'<span>Expected eFG <b>{fmt(r.get("xefg"), "pct")}</b></span>'
        f'<span>Actual <b>{fmt(r.get("efg_zones"), "pct")}</b></span>'
        f'<span>Selection {pp(r.get("shot_selection"))}</span>'
        f'<span>Making {pp(r.get("shot_making"))}</span>{note}</div>'
        f'<div class="diet">{diet_bar(mine, "Shots")}{diet_bar(lg, "League")}'
        f'<div class="dleg">{legend}</div></div>'
        '<p class="muted">Selection = how good the looks are (expected eFG from where the shots come, vs league). '
        'Making = how much better than the league rate they go in, shrunk toward 0 for small samples. '
        'Both in eFG% points.</p></div>')


# ---------------------------------------------------------------- player pages
def player_pages(D, env, out: Path, footer: str, updated: str = "") -> int:
    p = D["players"]
    lg = league_diet(p)
    sq = load_season().shot_quality
    min_fga = sq.min_fga if sq else 100.0
    tmpl = env.get_template("player.html")
    P = profile_matrix(p, PROFILE)
    q = p["qualified"].to_numpy()
    hist = D["history"]
    hist_mats = [(h, profile_matrix(h)) for _, h in hist.group_by("season")] if hist.height else []
    trend = D["hist_p"].select("player_key", "snapshot_date", "best_player")
    pdir = out / "players"
    pdir.mkdir(parents=True, exist_ok=True)
    from nba.site.boxscore_pages import player_log_html
    bp = D.get("box_p", pl.DataFrame())
    logs = {k[0]: g for k, g in bp.filter(pl.col("player_id").is_not_null()).group_by("player_id")}         if bp.height else {}
    n = 0
    for i, r in enumerate(p.iter_rows(named=True)):
        v = P[i]
        ok = np.isfinite(v)
        bars = go.Figure(go.Bar(x=v[ok], y=[PROFILE[j][1] for j in np.where(ok)[0]], orientation="h",
                                marker=dict(color=theme.BLUE, cornerradius=4), text=[f"{x:.0f}" for x in v[ok]],
                                textposition="outside", textfont=dict(color=theme.TEXT2),
                                hovertemplate="%{y}: %{x:.0f}th percentile<extra></extra>"))
        bars.add_vline(x=50, line=dict(color=theme.AXIS, width=1.2))
        bars.update_xaxes(range=[0, 116], title="League percentile (qualified players) · line = average")
        bars.update_yaxes(autorange="reversed")
        bars.update_layout(title="Skill profile", bargap=0.35, margin=dict(l=130))
        bars.update_yaxes(automargin=True)
        tr = trend.filter(pl.col("player_key") == r["player_key"]).sort("snapshot_date")
        spark = go.Figure(go.Scatter(x=tr["snapshot_date"], y=tr["best_player"], mode="lines",
                                     line=dict(color=theme.BLUE, width=2.5), fill="tozeroy",
                                     fillcolor="rgba(57,135,229,0.12)",
                                     hovertemplate="%{x|%b %d}: %{y:.1f}<extra></extra>"))
        if tr.height:
            lo = float(tr["best_player"].min() or 0)
            spark.update_yaxes(range=[max(0.0, lo - 8), 100])
        spark.update_layout(title="Best Player score by day", margin=dict(l=40, r=10, t=44, b=30))
        sims = cosine(v, P)
        sims[i] = np.nan
        sims[~q] = np.nan
        cur = [(p["name"][int(j)], p["team"][int(j)], p["player_key"][int(j)], sims[j], p["player_id"][int(j)])
               for j in np.argsort(-np.nan_to_num(sims, nan=-9))[:5] if np.isfinite(sims[j])]
        hc = []
        for h, H in hist_mats:
            s = cosine(v, H)
            s[~h["qualified"].to_numpy()] = np.nan
            if r.get("player_id") is not None:
                s[(h["player_id"] == r["player_id"]).fill_null(False).to_numpy()] = np.nan
            for j in np.argsort(-np.nan_to_num(s, nan=-9))[:5]:
                if np.isfinite(s[j]):
                    hc.append((h["name"][int(j)], h["team"][int(j)], h["season"][int(j)], s[j],
                               h["player_id"][int(j)] if "player_id" in h.columns else None))
        hc = sorted(hc, key=lambda x: -x[3])[:5]
        (pdir / f"{r['player_key']}.html").write_text(tmpl.render(
            root="../", nav=NAV, r=r, fmt=fmt, tier_class=TIER_CLASS.get(r.get("tier") or "", ""),
            bars=chart(theme.apply(bars, 480)), spark=chart(theme.apply(spark, 250)), comps=cur, hcomps=hc,
            footer=footer, title=r["name"], updated=updated, avatar=avatar, team_cell=team_cell, chip=chip,
            tc=brand.team_color(r.get("team")), logo=brand.logo_url(r.get("team")),
            shot=brand.headshot_url(r.get("player_id"), "1040x760"),
            shotq=shot_band(r, lg, min_fga, brand.team_color(r.get("team"))),
            glog=player_log_html(logs[r["player_id"]], D["box_t"], D["recent_games"])
            if r.get("player_id") in logs else ""), encoding="utf-8")
        n += 1
    return n


# ---------------------------------------------------------------- main
CARRY_GROUPS = (("position", ("position", "height", "draft_year", "draft_number", "is_rookie")),
                ("RAPM", ("rapm", "rapm_o", "rapm_d", "rapm_se", "xrapm", "mrapm")),
                ("clutch", ("clutch_min", "clutch_pts", "clutch_pm")),
                ("shot quality", ("xefg", "shot_selection", "shot_making", "team.xefg")))


def cloud_banner(meta: dict) -> str:
    """Partial-day banner naming only what really was carried forward from the last full run."""
    cf = meta.get("carried_forward") or {}
    cols = set(cf.get("columns") or [])
    if not cf.get("from"):
        return "Cloud refresh: clutch and position update only on full (local) runs."
    groups = [g for g, cs in CARRY_GROUPS if cols & set(cs)]
    if not groups:
        return "Cloud refresh: every stat is current."
    names = groups[0] if len(groups) == 1 else ", ".join(groups[:-1]) + " and " + groups[-1]
    return f"Cloud refresh: box scores are current; {names} as of {cf['from']}."


def build(out: Path | None = None, date: dt.date | None = None, partial: bool = False) -> Path:
    out = out or paths.root() / "docs"
    D = load(date)
    from nba.model.weekly import persistence
    from nba.site.posts import season_logs
    from nba.site.thisweek import build_posts, page_thisweek, week_report
    D["logs"] = season_logs(allow_network=not partial)  # exact week lines; never fetched on a cloud build
    D["week"] = week_report(D)
    wcfg = load_season().weekly
    persist_r = persistence(D["hist_p"], D["hist_t"], wcfg.window_days, wcfg.pool_rank)["r_players"] \
        if wcfg and D["week"] else None
    env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=select_autoescape(["html"]))
    # a changed stylesheet gets a new URL, so a phone never mixes a cached old site.css with a new page
    env.globals["css_ver"] = hashlib.sha1((HERE / "static" / "site.css").read_bytes()).hexdigest()[:8]
    if out.exists():
        shutil.rmtree(out)
    (out / "data").mkdir(parents=True)
    for f in (HERE / "static").iterdir():
        shutil.copy(f, out / f.name)
    (out / ".nojekyll").write_text("", encoding="utf-8")
    (out / "data" / "players.js").write_text(players_js(D), encoding="utf-8")
    (out / "data" / "studio.js").write_text(studio_js(D), encoding="utf-8")
    (out / "data" / "search.js").write_text(search_js(D), encoding="utf-8")
    D["remaining"] = remaining_schedule(D)   # one fetch: trade machine, standings and team pages
    trade = trade_payload(D)
    (out / "data" / "trade.js").write_text(
        f"window.TRADE={json.dumps(trade, separators=(',', ':')) if trade else 'null'};", encoding="utf-8")
    from nba.site.games_page import games_payload
    gp = games_payload(D)
    from nba.site.boxscore_pages import key_map, results_index, write_box_files
    from nba.site.preview_pages import build_previews, card_html, preview_data, write_feed
    P = preview_data(D)
    preview_ids = set(P["games"]["game_id"].to_list()) if P["games"].height else set()
    if gp is not None:
        gp["results"] = results_index(D["box_t"], D["preds"])
        gp["previews"] = sorted(preview_ids)
    write_box_files(out, D["box_p"], D["box_t"], key_map(D["players"]))
    (out / "data" / "games.js").write_text(
        f"window.GAMES_DATA={json.dumps(gp, separators=(',', ':'), default=str) if gp else 'null'};", encoding="utf-8")

    runs = D["runs"]
    added = ""
    if runs.height >= 2 and "games_total" in runs.columns:
        g = runs.filter(pl.col("mode") != "backfill")["games_total"].drop_nulls()
        if g.len() >= 2:
            added = f" · {int(g[-1] - g[-2])} games added"
    coverage = D["meta"].get("coverage", "")
    footer = f"Updated {dt.datetime.now():%b %d, %Y %H:%M} · stats through {D['meta'].get('stats_through', '?')}" \
             f"{added} · coverage: {coverage}"
    through = D["meta"].get("stats_through")
    try:
        through_s = f"{dt.date.fromisoformat(str(through)[:10]):%b} {dt.date.fromisoformat(str(through)[:10]).day}"
    except ValueError:
        through_s = str(through)
    updated = f"Thru {through_s}"
    kickers = {"index.html": f"Stats through {through_s} · 2026-27 season",
               "thisweek.html": f"Games {D['week']['span']}" if D["week"] else "Week over week",
"value.html": "Who carries his team", "money.html": "What wins, and what the market pays for it",
               "roles.html": "The glue guys, clustered", "awards.html": f"Races as of {through_s}",
               "teams.html": "All 30 teams", "outlook.html": "10,000 simulated seasons",
               "quadrants.html": "Two stats, four stories", "methodology.html": "How every number is built",
               "players.html": "Every player, ranked", "explore.html": "Build your own chart",
               "h2h.html": "Pick any two players", "weights.html": "Build your own ranking",
               "trade.html": "Make a deal, re-simulate the season",
               "games.html": "Odds, spreads and player props",
               "standings.html": "Conference tables, magic numbers, tiebreakers"}
    banner = cloud_banner(D["meta"]) if partial or coverage == "partial" else ""

    pages = {"index.html": ("Dashboard", page_dashboard),
             "thisweek.html": ("This Week", lambda D: page_thisweek(D, D["week"], persist_r)),
"value.html": ("Most Valuable", page_value), "money.html": ("Moneyball", page_money),
             "roles.html": ("Role Players", page_roles), "awards.html": ("Award Races", page_awards),
             "teams.html": ("Teams", page_teams), "outlook.html": ("Team Outlook", page_outlook),
             "standings.html": ("Standings", lambda D: _standings(D)),
             "quadrants.html": ("Quadrants", page_quadrants), "methodology.html": ("Methodology", page_methodology)}
    for fname, (title, fn) in pages.items():
        (out / fname).write_text(env.get_template("page.html").render(
            root="", nav=NAV, active=fname, title=title, sections=fn(D), footer=footer, banner=banner,
            updated=updated, kicker=kickers.get(fname, "")), encoding="utf-8")
    from nba.model.report_card import summarize_props
    card = card_html(P["picks"], summarize_props(P["prop_rows"], load_season().games.dispersion)
                     if P["prop_rows"].height else None, preview_ids)
    previews = build_previews(D, env, out, footer, updated, banner, NAV, P)
    write_feed(out, previews, D["date"])
    for fname, title in (("players.html", "Player Rankings"), ("explore.html", "Explore"),
                         ("h2h.html", "Head-to-Head"), ("weights.html", "Weights Studio"),
                         ("trade.html", "Trade Machine"), ("games.html", "Games")):
        (out / fname).write_text(env.get_template(fname).render(
            root="", nav=NAV, active=fname, title=title, footer=footer, banner=banner, updated=updated,
            kicker=kickers.get(fname, ""), absence_note=absence_note(), card=card), encoding="utf-8")
    player_pages(D, env, out, footer, updated)
    build_posts(env, out, footer, updated, banner, NAV)
    from nba.site.team_pages import build_team_pages
    build_team_pages(D, env, out, footer, updated, banner)
    return out
