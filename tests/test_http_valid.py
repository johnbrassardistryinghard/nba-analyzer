"""Fetcher.cached completeness checks (Dec 27: BBRef answered 200 with its advanced page minus the table)."""
import datetime as dt

import pytest

from nba.config import SourceCfg
from nba.ingest.bbref import _has_rows, parse_advanced
from nba.ingest.http import Fetcher, IncompletePage

DAY = dt.date(2026, 12, 27)
SHELL = "<html><title>2026-27 NBA Player Stats: Advanced</title><div id='info'></div></html>"


def _fetcher(tmp_path, retries=2):
    return Fetcher("bbref", SourceCfg(cloud_safe=True, requests_per_minute=1000, burst=10, max_retries=retries),
                   cache_root=tmp_path, sleep=lambda s: None)


def _ok(page: str) -> bool:
    return "<table" in page


def test_incomplete_answer_is_retried_and_not_cached(tmp_path):
    f = _fetcher(tmp_path)
    answers = iter([SHELL, "<table>rows</table>"])
    out = f.cached("advanced", {"url": "u"}, DAY, lambda: next(answers), kind="text", valid=_ok)
    assert out == "<table>rows</table>"
    files = list(tmp_path.rglob("*.txt"))
    assert len(files) == 1 and files[0].read_text(encoding="utf-8") == "<table>rows</table>"
    assert f.stats.network_calls == 2


def test_always_incomplete_raises_and_caches_nothing(tmp_path):
    f = _fetcher(tmp_path, retries=1)
    with pytest.raises(IncompletePage):
        f.cached("advanced", {"url": "u"}, DAY, lambda: SHELL, kind="text", valid=_ok)
    assert not list(tmp_path.rglob("*.txt"))
    assert f.stats.network_calls == 2


def test_incomplete_cached_copy_is_fetched_again(tmp_path):
    f = _fetcher(tmp_path)
    f.cached("advanced", {"url": "u"}, DAY, lambda: SHELL, kind="text")          # old run, no check: shell cached
    out = f.cached("advanced", {"url": "u"}, DAY, lambda: "<table>rows</table>", kind="text", valid=_ok)
    assert out == "<table>rows</table>" and f.stats.cache_hits == 0
    again = f.cached("advanced", {"url": "u"}, DAY, lambda: pytest.fail("should be cached"), kind="text", valid=_ok)
    assert again == out and f.stats.cache_hits == 1


def test_bbref_shell_page_has_no_rows():
    assert parse_advanced(SHELL).height == 0
    assert _has_rows(parse_advanced)(SHELL) is False
