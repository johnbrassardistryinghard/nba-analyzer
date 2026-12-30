"""Offline end-to-end run: one recorded day through `run_update` and `site.build`, with the network blocked.

The fixture (tests/fixtures/e2e/<source>/<table>.parquet, made by scripts/make_e2e_fixture.py) is what each live
source parsed from a real day's downloads; the committed stores (stints, box scores, shots, ref files, posts) are
copied into a temporary NBA_ROOT. Every socket connection raises, so a stage that silently needs the network fails
here instead of in the daily job. Slow (about a minute): deselect with `-m "not e2e"`.
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
import socket
from html.parser import HTMLParser
from pathlib import Path

import polars as pl
import pytest

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "e2e"
COPY = ["config", "reports", "posts", "data/ref", "data/stints", "data/boxscores", "data/shots", "data/shots_xy"]

pytestmark = pytest.mark.e2e


class ReplaySource:
    """A live source's parsed tables for the recorded day."""
    cloud_safe = True

    def __init__(self, name: str, tables: dict[str, pl.DataFrame]):
        self.name, self.tables = name, tables

    def fetch(self, run_date: dt.date, date_to: dt.date | None = None) -> dict[str, pl.DataFrame]:
        return dict(self.tables)


def _sources() -> list[ReplaySource]:
    return [ReplaySource(d.name, {f.stem: pl.read_parquet(f) for f in sorted(d.glob("*.parquet"))})
            for d in sorted(p for p in FIXTURE.iterdir() if p.is_dir())]


class _Tables(HTMLParser):
    """(header cells, body rows) of every table.data, each cell as (class "l"?, colspan?)."""

    def __init__(self):
        super().__init__()
        self.tables, self._open = [], None

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        cls = a.get("class", "").split()
        if tag == "table" and "data" in cls and "tape" not in cls:   # the tape is centred, header and cells
            self._open = ([], [])
        elif self._open is None:
            return
        elif tag == "tr":
            self._row = []
            self._open[1].append(self._row)
        elif tag in ("th", "td"):
            self._row.append((tag, "l" in cls, "colspan" in a))

    def handle_endtag(self, tag):
        if tag == "table" and self._open is not None:
            self.tables.append(self._open[1])
            self._open = None


def _misaligned(html: str) -> list[int]:
    """Column numbers whose header is on the other side than a cell below it (first column: always left)."""
    p = _Tables()
    p.feed(html)
    bad = []
    for rows in p.tables:
        head = next((r for r in rows if r and all(c[0] == "th" for c in r)), None)
        for r in rows if head else []:
            if len(r) == len(head) and not any(c[2] for c in r):
                bad += [j for j in range(1, len(r)) if r[j][1] != head[j][1]]
    return bad


@pytest.fixture
def offline_root(tmp_path, monkeypatch):
    for rel in COPY:
        src = REPO / rel
        if src.exists():
            shutil.copytree(src, tmp_path / rel)
    (tmp_path / "data" / "snapshots").mkdir(parents=True)
    monkeypatch.setenv("NBA_ROOT", str(tmp_path))

    def blocked(*args, **kwargs):
        raise OSError("network blocked in the offline end-to-end test")
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    # every Fetcher offline: an uncached request fails at once (CacheMiss) instead of retrying with back-off
    from nba.ingest.http import Fetcher
    init = Fetcher.__init__

    def offline_init(self, *args, **kwargs):
        kwargs["offline"] = True
        init(self, *args, **kwargs)
    monkeypatch.setattr(Fetcher, "__init__", offline_init)
    return tmp_path


@pytest.mark.skipif(not FIXTURE.exists(), reason="no e2e fixture")
def test_update_and_site_offline(offline_root):
    from nba.clean.snapshot import read_snapshot
    from nba.config import SiteCheck
    from nba.pipeline import run_update
    from nba.site.build import build
    from nba.site.components import NAV, NAV_GROUPS, REDIRECTS
    from nba.site.validate import check_docs

    day = dt.date.fromisoformat((FIXTURE / "DATE").read_text(encoding="utf-8").strip())
    res = run_update(day, skip_freshness=True, sources=_sources())

    # the snapshot
    assert res.coverage == "full"
    snap = offline_root / "data" / "snapshots" / day.isoformat()
    players, teams, meta = read_snapshot(day)
    assert teams.height == 30 and players.height >= 400
    assert players["best_player"].drop_nulls().len() >= 400
    assert teams["game_rtg"].drop_nulls().len() == 30
    for kind in ("sim", "awards", "games", "props", "injuries", "sim_adj", "returns"):   # sim v2: return dates
        assert (snap / f"{kind}.parquet").exists(), kind
    returns = pl.read_parquet(snap / "returns.parquet")
    assert returns.filter(pl.col("on_roster")).height > 0 and returns["delta"].is_finite().all()
    assert meta["sim"].startswith("ok") and "return dates" in meta["sim"]
    games = pl.read_parquet(snap / "games.parquet")
    assert games.height > 0 and games["p_home"].is_between(0, 1).all()
    assert json.loads((snap / "meta.json").read_text(encoding="utf-8"))["coverage"] == "full"
    assert meta["sources"]["nba_stats"].startswith("ok")

    # the site, from that snapshot only
    out = build(out=offline_root / "docs", date=day)
    cfg = SiteCheck(min_total_mb=1.0, required_files=["site.css", "site.js", "data/players.js", "data/games.js",
                                                     "feed.xml", "page_games.js", "shotchart.js"])
    assert check_docs(out, [p for p, _ in NAV], players.height, cfg) == []
    assert len(list((out / "games").glob("*.html"))) == games.height
    html = (out / "games.html").read_text(encoding="utf-8")
    assert "page_games.js?v=" in html and "Report card" in html
    outlook = (out / "outlook.html").read_text(encoding="utf-8")
    assert "Expected returns" in outlook and "reports/sim.md" in outlook
    # shot charts (data/shots_xy/): hexes on player pages, every shot in the box files
    charted = [f for f in (out / "players").glob("*.html") if "window.SHOTHEX=" in f.read_text(encoding="utf-8")]
    assert len(charted) >= 200 and "shotchart.js?v=" in charted[0].read_text(encoding="utf-8")
    assert "shotchart.js?v=" in html
    box = sorted((out / "data" / "box").glob("*.js"))[-1].read_text(encoding="utf-8")
    assert '"s":{' in box
    # header: six items on every page; merged pages redirect; Charts holds the three views
    index = (out / "index.html").read_text(encoding="utf-8")
    assert index.count('class="navt') == len(NAV_GROUPS) == 6 and index.count('class="navm"') == 4
    for page, to in REDIRECTS.items():
        assert f"url={to}" in (out / page).read_text(encoding="utf-8")
    charts = (out / "charts.html").read_text(encoding="utf-8")
    assert [charts.count(f'data-name="{n}"') for n in ("team", "player", "build")] == [1, 1, 1]
    search = (out / "data" / "search.js").read_text(encoding="utf-8")
    assert all(f'"{n}"' in search for n in ("Most Valuable", "This Week", "Charts", "Quadrants"))
    # every server-built table: a header sits over its column
    pages = [*out.glob("*.html"), *(out / "teams").glob("*.html"), *(out / "games").glob("*.html"),
             *sorted((out / "players").glob("*.html"))[:40]]
    assert {f.name: b for f in pages if (b := _misaligned(f.read_text(encoding="utf-8")))} == {}
