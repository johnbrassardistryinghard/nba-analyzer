"""Branch previews: mark a built docs/ as a preview and keep gh-pages' preview/ folder tidy.

Used by .github/workflows/preview.yml. A branch's site is published at
<pages root>/preview/<slug>/ ; the live site (the gh-pages root) is never touched by previews, and the
live publishers (fallback.yml, scripts/publish_pages.ps1) copy preview/ over when they force-push.

    python -m nba.site.preview slug <branch>
    python -m nba.site.preview mark <docs dir> --branch <branch> [--sha <sha>] [--live <url>]
    python -m nba.site.preview prune <preview dir> --keep <branch> [<branch> ...]
    python -m nba.site.preview index <preview dir> [--live <url>]

Plain standard library on purpose (runs before/without the project's environment).
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import re
import shutil
import sys
from pathlib import Path

LIVE_URL = "https://johnbrassardistryinghard.github.io/nba-analyzer/"
MARKER = "<!-- nba-preview -->"
_STAMP = "preview.txt"   # written into each preview folder: branch name, commit, time


def slug(branch: str) -> str:
    """Folder name for a branch: lower case, anything but a-z 0-9 . _ - becomes '-'."""
    s = re.sub(r"[^a-z0-9._-]+", "-", branch.strip().lower()).strip("-.")
    return s or "branch"


def mark_html(text: str, branch: str, sha: str = "", live: str = LIVE_URL) -> str:
    """Add noindex + a preview banner to one page. Idempotent."""
    if MARKER in text:
        return text
    b = html.escape(branch)
    short = html.escape(sha[:7])
    head = (f'{MARKER}<meta name="robots" content="noindex, nofollow">')
    bar = (f'{MARKER}<div style="position:sticky;top:0;z-index:9999;background:#f5b301;color:#111;'
           f'font:600 13px/1.4 Inter,system-ui,sans-serif;padding:6px 12px;text-align:center">'
           f'Preview of branch <code>{b}</code>{" @ " + short if short else ""}: not the live site. '
           f'<a href="{html.escape(live)}" style="color:#111;text-decoration:underline">Open the live site</a>'
           f'</div>')
    text, n = re.subn(r"(<head[^>]*>)", lambda m: m.group(1) + head, text, count=1, flags=re.I)
    if not n:
        text = head + text
    text = re.sub(r"(<title[^>]*>)", r"\1[Preview] ", text, count=1, flags=re.I)
    text, n = re.subn(r"(<body[^>]*>)", lambda m: m.group(1) + bar, text, count=1, flags=re.I)
    return text


def mark(docs: Path, branch: str, sha: str = "", live: str = LIVE_URL) -> int:
    """Mark every .html under docs/; write preview.txt. Returns pages marked."""
    n = 0
    for p in docs.rglob("*.html"):
        p.write_text(mark_html(p.read_text(encoding="utf-8"), branch, sha, live), encoding="utf-8")
        n += 1
    stamp = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M UTC")
    (docs / _STAMP).write_text(f"{branch}\n{sha}\n{stamp}\n", encoding="utf-8")
    return n


def prune(preview: Path, keep: list[str]) -> list[str]:
    """Delete preview folders whose branch is gone. Returns removed folder names."""
    if not preview.is_dir():
        return []
    wanted = {slug(b) for b in keep}
    gone = []
    for d in sorted(preview.iterdir()):
        if d.is_dir() and d.name not in wanted:
            shutil.rmtree(d)
            gone.append(d.name)
    return gone


def index(preview: Path, live: str = LIVE_URL) -> Path:
    """Write preview/index.html listing every preview folder."""
    preview.mkdir(parents=True, exist_ok=True)
    rows = []
    for d in sorted(p for p in preview.iterdir() if p.is_dir()):
        info = (d / _STAMP).read_text(encoding="utf-8").splitlines() if (d / _STAMP).exists() else []
        branch = info[0] if info else d.name
        sha = info[1][:7] if len(info) > 1 else ""
        when = info[2] if len(info) > 2 else ""
        rows.append(f'<li><a href="{html.escape(d.name)}/">{html.escape(branch)}</a> '
                    f'<small>{html.escape(sha)} · {html.escape(when)}</small></li>')
    body = "\n".join(rows) or "<li>No previews right now.</li>"
    out = preview / "index.html"
    out.write_text(
        '<!doctype html><html><head><meta charset="utf-8"><meta name="robots" content="noindex, nofollow">'
        '<title>Branch previews</title><style>body{font:15px/1.5 system-ui,sans-serif;max-width:640px;'
        'margin:40px auto;padding:0 16px}small{color:#777}</style></head><body>'
        f'<h1>Branch previews</h1><p>Test copies of the site, one per branch. '
        f'<a href="{html.escape(live)}">Live site</a></p><ul>\n{body}\n</ul></body></html>\n',
        encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="nba.site.preview")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("slug")
    s.add_argument("branch")
    m = sub.add_parser("mark")
    m.add_argument("docs", type=Path)
    m.add_argument("--branch", required=True)
    m.add_argument("--sha", default="")
    m.add_argument("--live", default=LIVE_URL)
    p = sub.add_parser("prune")
    p.add_argument("preview", type=Path)
    p.add_argument("--keep", nargs="*", default=[])
    i = sub.add_parser("index")
    i.add_argument("preview", type=Path)
    i.add_argument("--live", default=LIVE_URL)
    a = ap.parse_args(argv)
    if a.cmd == "slug":
        print(slug(a.branch))
    elif a.cmd == "mark":
        print(f"marked {mark(a.docs, a.branch, a.sha, a.live)} pages")
    elif a.cmd == "prune":
        for g in prune(a.preview, a.keep):
            print(f"removed preview/{g}")
    elif a.cmd == "index":
        print(index(a.preview, a.live))
    return 0


if __name__ == "__main__":
    sys.exit(main())
