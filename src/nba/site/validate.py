"""Is docs/ fit to publish? Checked by `nba site` / `nba build` before the gh-pages force-push.

A broken build used to go live anyway (gh-pages is replaced wholesale), so the cloud job and
publish_pages.ps1 publish only when this passes. Limits: season.yaml `site_check`.
"""

from __future__ import annotations

from pathlib import Path

from nba.config import SiteCheck


def check_docs(docs: Path, nav_pages: list[str], n_players: int, cfg: SiteCheck) -> list[str]:
    """Problems found in a built site (empty list = publishable)."""
    if not (docs / "index.html").exists():
        return [f"{docs}/index.html is missing"]
    problems = []
    for page in nav_pages:
        f = docs / page
        if not f.exists():
            problems.append(f"nav page {page} is missing")
        elif f.stat().st_size < cfg.min_page_bytes:
            problems.append(f"nav page {page} is only {f.stat().st_size} bytes")
    for rel in cfg.required_files:
        f = docs / rel
        if not f.exists() or f.stat().st_size == 0:
            problems.append(f"{rel} is missing or empty")
    feed = docs / "feed.xml"
    if feed.exists():
        import xml.etree.ElementTree as ET
        try:
            if ET.parse(feed).getroot().find("channel") is None:
                problems.append("feed.xml has no channel")
        except ET.ParseError as exc:
            problems.append(f"feed.xml does not parse ({exc})")
    teams = len(list((docs / "teams").glob("*.html")))
    if teams < cfg.min_team_pages:
        problems.append(f"{teams} team pages (need {cfg.min_team_pages})")
    players = len(list((docs / "players").glob("*.html")))
    if n_players and players < cfg.min_player_page_share * n_players:
        problems.append(f"{players} player pages for {n_players} players in the snapshot")
    mb = sum(f.stat().st_size for f in docs.rglob("*") if f.is_file()) / 1e6
    if mb < cfg.min_total_mb:
        problems.append(f"site is {mb:.1f} MB (floor {cfg.min_total_mb:g} MB)")
    return problems
