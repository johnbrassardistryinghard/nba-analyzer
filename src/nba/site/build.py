"""Static site → docs/ (GitHub Pages). Jinja2 + Plotly (CDN) + vanilla JS; no server.

Data for interactive pages ships as docs/data/*.js (window globals), so docs/index.html also
works when opened straight from disk.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
from pathlib import Path

import polars as pl
from jinja2 import Environment, FileSystemLoader, select_autoescape

from nba import paths
from nba.config import load_season
from nba.site.components import NAV, cloud_banner
from nba.site.data import load, remaining_schedule
from nba.site.pages import (
    _standings,
    absence_note,
    page_awards,
    page_dashboard,
    page_methodology,
    page_money,
    page_outlook,
    page_quadrants,
    page_roles,
    page_teams,
    page_value,
)
from nba.site.payloads import players_js, search_js, studio_js, trade_payload
from nba.site.player_pages import player_pages

HERE = Path(__file__).parent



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
    # same for scripts: site.js and the page_*.js files that use its helpers always come from one build
    env.globals["js_ver"] = hashlib.sha1(b"".join(f.read_bytes() for f in sorted((HERE / "static").glob("*.js")))
                                         ).hexdigest()[:8]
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
    write_box_files(out, D["box_p"], D["box_t"], key_map(D["players"]), D.get("shots_xy"))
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
