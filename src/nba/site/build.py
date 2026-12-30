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
from nba.site.components import NAV_GROUPS, REDIRECTS, cloud_banner, fill_rows, nav_section, redirect_html
from nba.site.data import load, remaining_schedule
from nba.site.pages import (
    _standings,
    absence_note,
    chart_sections,
    page_awards,
    page_dashboard,
    page_methodology,
    page_outlook,
    page_roles,
    page_teams,
    value_note,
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
    env.globals.update(nav_groups=NAV_GROUPS, nav_section=nav_section)
    env.filters["fill_rows"] = fill_rows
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
    updated = f"Through {through_s}"
    kickers = {"index.html": f"2026-27 season, stats through {through_s}",
               "thisweek.html": f"Games {D['week']['span']}" if D["week"] else "Week over week",
               "money.html": "What every player is worth, and what he is paid",
               "roles.html": "Players outside the stars, grouped by the job they do",
               "awards.html": f"Races as of {through_s}",
               "teams.html": "All 30 teams by power score", "outlook.html": "From 10,000 simulated seasons",
               "charts.html": "Every team and player on two stats at a time",
               "methodology.html": "How every number is built",
               "players.html": "Every player, ranked", "h2h.html": "Any two players, side by side",
               "weights.html": "Build your own ranking",
               "trade.html": "Make a deal and re-simulate the season",
               "games.html": "Win odds, spreads and player props",
               "standings.html": "Conference tables, magic numbers and tiebreakers"}
    banner = cloud_banner(D["meta"]) if partial or coverage == "partial" else ""

    pages = {"index.html": ("Dashboard", page_dashboard),
             "thisweek.html": ("This Week", lambda D: page_thisweek(D, D["week"], persist_r)),
             "roles.html": ("Role Players", page_roles), "awards.html": ("Award Races", page_awards),
             "teams.html": ("Team Ratings", page_teams), "outlook.html": ("Season Outlook", page_outlook),
             "standings.html": ("Standings", lambda D: _standings(D)),
             "methodology.html": ("Methodology", page_methodology)}
    for fname, (title, fn) in pages.items():
        (out / fname).write_text(env.get_template("page.html").render(
            root="", active=fname, title=title, sections=fn(D), footer=footer, banner=banner,
            updated=updated, kicker=kickers.get(fname, "")), encoding="utf-8")
    from nba.site import money_page
    tabs, money = money_page.build(D)
    data = f"window.MONEY={json.dumps(money, separators=(',', ':'))};" if money else ""
    if data:
        (out / "data" / "money.js").write_text(data, encoding="utf-8")
    (out / "money.html").write_text(env.get_template("money.html").render(
        root="", active="money.html", title="Moneyball", footer=footer, banner=banner, updated=updated,
        kicker=kickers["money.html"], tabs=tabs, data_ver=hashlib.sha1(data.encode()).hexdigest()[:8] if data else ""),
        encoding="utf-8")
    from nba.model.report_card import summarize_props
    card = card_html(P["picks"], summarize_props(P["prop_rows"], load_season().games.dispersion)
                     if P["prop_rows"].height else None, preview_ids)
    previews = build_previews(D, env, out, footer, updated, banner, P)
    write_feed(out, previews, D["date"])
    team_c, player_c = chart_sections(D)
    for fname, title in (("players.html", "Player Rankings"), ("charts.html", "Charts"),
                         ("h2h.html", "Compare"), ("weights.html", "Weights Studio"),
                         ("trade.html", "Trade Machine"), ("games.html", "Games")):
        (out / fname).write_text(env.get_template(fname).render(
            root="", active=fname, title=title, footer=footer, banner=banner, updated=updated,
            kicker=kickers.get(fname, ""), absence_note=absence_note(), card=card, value_note=value_note(),
            team_sections=team_c, player_sections=player_c), encoding="utf-8")
    for old, new in REDIRECTS.items():
        (out / old).write_text(redirect_html(new), encoding="utf-8")
    player_pages(D, env, out, footer, updated)
    build_posts(env, out, footer, updated, banner)
    from nba.site.team_pages import build_team_pages
    build_team_pages(D, env, out, footer, updated, banner)
    return out
