"""Monday posts: posts/<YYYY-MM-DD>.md (committed) and their HTML for the site archive.

The markdown is written by nba.model.weekly.to_markdown, so the converter below only needs that subset:
# / ## headings, paragraphs, "- " bullets, pipe tables, **bold** and *italic*. All text is HTML-escaped first.
"""

from __future__ import annotations

import datetime as dt
import html
import logging
import os
import re
from pathlib import Path

from nba import paths

log = logging.getLogger(__name__)
MONDAY = 0


def posts_dir() -> Path:
    return paths.root() / "posts"


def post_dates() -> list[dt.date]:
    d = posts_dir()
    return sorted(dt.date.fromisoformat(f.stem) for f in d.glob("*.md")) if d.exists() else []


def season_logs(allow_network: bool = True):
    """This season's player game log for exact week lines: the committed ESPN box store (cloud-safe, identical to
    the stats.nba.com game log on 99.9% of player-games: reports/weekly_lines.md). Only if the store is empty, the
    stats.nba.com game log (one call, cached for the day; never on GitHub Actions or when not allowed).
    None when neither is available: week lines then fall back to snapshot differences (marked ≈)."""
    from nba.ingest.boxscores import player_logs
    try:
        logs = player_logs()
        if logs.height:
            return logs
    except Exception as exc:
        log.warning("box store unreadable: %s", exc)
    if not allow_network or os.environ.get("GITHUB_ACTIONS"):
        return None
    try:
        from nba.ingest.nba_stats import NbaStatsSource
        return NbaStatsSource().player_gamelogs(dt.date.today()).select("player_id", "game_date", "pts", "reb", "ast")
    except Exception as exc:
        log.warning("player game log unavailable (week lines will be approximate): %s", exc)
        return None


def write_post(date: dt.date, *, force: bool = False, allow_network: bool = True) -> str:
    """Write posts/<date>.md from the snapshots through `date`. Returns a short status."""
    from nba.clean.snapshot import read_history
    from nba.config import load_season
    from nba.model.weekly import to_markdown, weekly_report
    cfg = load_season().weekly
    if cfg is None:
        return "skipped (no weekly config)"
    out = posts_dir() / f"{date.isoformat()}.md"
    if out.exists() and not force:
        return "exists"
    rep = weekly_report(read_history("players", date), read_history("teams", date), read_history("sim", date),
                        read_history("awards", date), date, cfg.window_days, cfg.pool_rank,
                        season_logs(allow_network))
    if rep is None:
        return "skipped (no snapshot a week earlier)"
    out.parent.mkdir(exist_ok=True)
    out.write_text(to_markdown(rep, cfg.list_n), encoding="utf-8")
    return f"ok ({out.name})"


def monday_post(date: dt.date, allow_network: bool = True) -> str | None:
    """Pipeline hook: on a Monday snapshot, write that week's post if it is missing."""
    if date.weekday() != MONDAY:
        return None
    try:
        return write_post(date, allow_network=allow_network)
    except Exception as exc:  # additive; never block a snapshot
        return f"FAILED: {exc}"[:200]


def _inline(s: str) -> str:
    s = html.escape(s, quote=False)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    return re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", s)


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def md_to_html(md: str) -> str:
    out: list[str] = []
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
        elif line.startswith("## "):
            out.append(f"<h2>{_inline(line[3:])}</h2>")
            i += 1
        elif line.startswith("# "):
            out.append(f"<h1>{_inline(line[2:])}</h1>")
            i += 1
        elif line.startswith("- "):
            items = []
            while i < len(lines) and lines[i].startswith("- "):
                items.append(f"<li>{_inline(lines[i][2:])}</li>")
                i += 1
            out.append(f"<ul>{''.join(items)}</ul>")
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append(lines[i])
                i += 1
            head, body = _cells(rows[0]), [r for r in rows[1:] if not re.fullmatch(r"[|\-\s:]+", r)]
            cells = [_cells(r) for r in body]
            left = [j > 0 and any(re.match(r"[*\[]*[A-Za-z]", r[j]) for r in cells if j < len(r))
                    for j in range(len(head))]   # text columns; the first is always left-aligned
            cl = [' class="l"' if x else "" for x in left] + [""] * 20
            th = "".join(f"<th{cl[j]}>{_inline(c)}</th>" for j, c in enumerate(head))
            tb = "".join("<tr>" + "".join(f"<td{cl[j]}>{_inline(c)}</td>" for j, c in enumerate(r)) + "</tr>"
                         for r in cells)
            out.append(f'<div class="tablewrap"><table class="data"><thead><tr>{th}</tr></thead>'
                       f"<tbody>{tb}</tbody></table></div>")
        else:
            para = []
            while i < len(lines) and lines[i].strip() and not lines[i].startswith(("#", "- ", "|")):
                para.append(lines[i].strip())
                i += 1
            out.append(f"<p>{_inline(' '.join(para))}</p>")
    return "\n".join(out)
