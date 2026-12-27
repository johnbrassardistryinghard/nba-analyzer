"""R1 run guards: snapshot downgrade, no retries on client errors, site check, stale-site alarm."""

import datetime as dt
import json

import polars as pl
import pytest
import requests

from nba.config import SiteCheck, SourceCfg
from nba.ingest.http import Fetcher, retryable

D = dt.date(2026, 12, 17)
CFG = SourceCfg(cloud_safe=True, requests_per_minute=6000, burst=5, ttl_hours=24, max_retries=3)


# ---------------------------------------------------------------- snapshot downgrade
def _snap(tmp_path, coverage):
    from nba.clean.snapshot import write_snapshot
    p = pl.DataFrame({"player_id": [1], "name": ["A"]})
    t = pl.DataFrame({"team": ["BOS"]})
    return write_snapshot(D, p, t, {"coverage": coverage})


def test_partial_never_replaces_full(tmp_path, monkeypatch):
    from nba.clean.snapshot import SnapshotDowngrade, existing_coverage, guard_downgrade
    monkeypatch.setenv("NBA_ROOT", str(tmp_path))
    assert existing_coverage(D) is None
    _snap(tmp_path, "partial")
    _snap(tmp_path, "partial")                  # partial over partial: fine (a forced cloud rerun)
    _snap(tmp_path, "full")                     # full over partial: the local run upgrades the day
    assert existing_coverage(D) == "full"
    for cov in ("partial", "backfill"):
        with pytest.raises(SnapshotDowngrade, match="already has a full snapshot"):
            _snap(tmp_path, cov)
        with pytest.raises(SnapshotDowngrade):
            guard_downgrade(D, cov)             # run_update checks before touching the warehouse
    assert existing_coverage(D) == "full"       # untouched
    _snap(tmp_path, "full")                     # full over full: a rerun of the local job
    guard_downgrade(D, "partial", allow=True)   # --allow-downgrade (branch previews only)


def test_unreadable_meta_is_not_full(tmp_path, monkeypatch):
    from nba.clean.snapshot import existing_coverage
    monkeypatch.setenv("NBA_ROOT", str(tmp_path))
    d = tmp_path / "data" / "snapshots" / D.isoformat()
    d.mkdir(parents=True)
    (d / "meta.json").write_text("{not json", encoding="utf-8")
    assert existing_coverage(D) is None
    (d / "meta.json").write_text(json.dumps({"coverage": "full"}), encoding="utf-8")
    assert existing_coverage(D) == "full"


# ---------------------------------------------------------------- retries
def _http_error(status):
    r = requests.Response()
    r.status_code = status
    return requests.HTTPError(f"{status} error", response=r)


def test_retryable_by_status():
    assert not retryable(_http_error(403))      # blocked (cdn.nba.com on GitHub): fall back at once
    assert not retryable(_http_error(404))
    assert retryable(_http_error(429))          # rate limited
    assert retryable(_http_error(408))
    assert retryable(_http_error(503))
    assert retryable(ConnectionError("reset"))  # no response at all
    assert retryable(requests.Timeout("slow"))


@pytest.mark.parametrize(("status", "calls"), [(403, 1), (429, 4)])   # max_retries 3 -> 4 attempts
def test_fetcher_attempts(tmp_path, status, calls):
    f = Fetcher("t", CFG, cache_root=tmp_path, sleep=lambda s: None)
    n = {"i": 0}

    def fail():
        n["i"] += 1
        raise _http_error(status)
    with pytest.raises(requests.HTTPError):
        f.cached("ep", {}, D, fail, kind="json")
    assert n["i"] == calls and f.stats.network_calls == calls and len(f.stats.errors) == 1


# ---------------------------------------------------------------- site check
NAV = ["index.html", "games.html"]
SC = SiteCheck(min_team_pages=2, min_player_page_share=0.5, min_page_bytes=10, min_total_mb=0.0001,
               required_files=["data/players.js"])


def _docs(tmp_path, players=4, teams=2):
    docs = tmp_path / "docs"
    for rel in ("index.html", "games.html", "data/players.js"):
        (docs / rel).parent.mkdir(parents=True, exist_ok=True)
        (docs / rel).write_text("x" * 100, encoding="utf-8")
    for sub, n in (("players", players), ("teams", teams)):
        (docs / sub).mkdir(exist_ok=True)
        for i in range(n):
            (docs / sub / f"{i}.html").write_text("x" * 100, encoding="utf-8")
    return docs


def test_check_docs_passes_a_good_site(tmp_path):
    from nba.site.validate import check_docs
    assert check_docs(_docs(tmp_path), NAV, n_players=8, cfg=SC) == []   # 4 pages = 0.5 x 8: just enough


def test_check_docs_finds_each_problem(tmp_path):
    from nba.site.validate import check_docs
    docs = _docs(tmp_path, players=3, teams=1)
    (docs / "games.html").unlink()
    (docs / "data" / "players.js").write_text("", encoding="utf-8")
    problems = check_docs(docs, NAV, n_players=8, cfg=SC)
    assert problems == ["nav page games.html is missing", "data/players.js is missing or empty",
                        "1 team pages (need 2)", "3 player pages for 8 players in the snapshot"]
    (docs / "index.html").write_text("tiny", encoding="utf-8")            # 4 bytes < 10
    assert "nav page index.html is only 4 bytes" in check_docs(docs, NAV, 8, SC)
    (docs / "index.html").unlink()
    assert check_docs(docs, NAV, 8, SC) == [f"{docs}/index.html is missing"]
    assert any("MB" in m for m in check_docs(_docs(tmp_path / "b"), NAV, 8, SC.model_copy(update={"min_total_mb": 1})))


# ---------------------------------------------------------------- stale-site alarm
def test_stale_reasons_decision_table():
    from nba.validate.watchdog import stale_reasons
    games = {dt.date(2026, 12, 16), dt.date(2026, 12, 17), dt.date(2026, 12, 23), dt.date(2026, 12, 25)}
    ok = stale_reasons(dt.date(2026, 12, 17), games, True, 5.0, 20)
    assert ok == []
    assert stale_reasons(dt.date(2026, 12, 17), games, False, 5.0, 20) == ["no snapshot for 2026-12-17 on main yet"]
    assert stale_reasons(dt.date(2026, 12, 17), games, True, 29.0, 20) == [
        "the site (gh-pages) was last published 29 h ago"]
    # Dec 24: games the night before (Dec 23) -> expected even with none today
    assert stale_reasons(dt.date(2026, 12, 24), games, False, None, 20) == ["no snapshot for 2026-12-24 on main yet"]
    # Dec 20: no games yesterday or today -> nothing expected, nothing stale
    assert stale_reasons(dt.date(2026, 12, 20), games, False, 50.0, 20) == []
    assert stale_reasons(dt.date(2026, 12, 17), games, True, None, 20) == []   # gh-pages age unknown: no alarm


def test_run_update_refuses_before_any_download(tmp_path, monkeypatch):
    """A cloud-safe or backfill run on a day with a full snapshot stops before ingest (no network, no warehouse)."""
    from nba import pipeline
    from nba.clean.snapshot import SnapshotDowngrade
    monkeypatch.setenv("NBA_ROOT", str(tmp_path))
    _snap(tmp_path, "full")

    def no_ingest(*a, **k):
        raise AssertionError("ingest must not run")
    monkeypatch.setattr(pipeline, "ingest", no_ingest)
    with pytest.raises(SnapshotDowngrade):
        pipeline.run_update(D, cloud_safe_only=True)
    with pytest.raises(SnapshotDowngrade):
        pipeline.run_update(D, date_to=D - dt.timedelta(days=1))           # backfill
    with pytest.raises(AssertionError, match="ingest must not run"):        # flag given: goes on to ingest
        pipeline.run_update(D, cloud_safe_only=True, allow_downgrade=True)
    assert not (tmp_path / "data" / "warehouse").exists()


def test_cloud_run_with_no_players_stops_before_writing(tmp_path, monkeypatch):
    """Dec 27: BBRef (the cloud player base) served empty pages; the run wrote a 0-player snapshot on the runner
    and crashed later in the site build. Now it stops at once, naming each source's status."""
    import shutil
    from pathlib import Path

    from nba.ingest.http import IncompletePage
    from nba.pipeline import PipelineError, run_update
    shutil.copytree(Path(__file__).resolve().parents[1] / "config", tmp_path / "config")
    monkeypatch.setenv("NBA_ROOT", str(tmp_path))

    class EmptyBbref:
        name, cloud_safe = "bbref", True

        def fetch(self, run_date, date_to=None):
            raise IncompletePage("bbref/advanced: payload failed its completeness check")

    with pytest.raises(PipelineError, match=r"no players from any source.*bbref: FAILED: IncompletePage"):
        run_update(D, cloud_safe_only=True, offline=True, sources=[EmptyBbref()])
    assert not (tmp_path / "data" / "snapshots" / D.isoformat()).exists()
    assert not (tmp_path / "data" / "warehouse").exists()
