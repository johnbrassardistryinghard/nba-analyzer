import datetime as dt

import polars as pl
import pytest

from nba.clean.ids import crosswalk, normalize_name, surrogate_id
from nba.config import SourceCfg, load_season, load_sources, load_weights
from nba.ingest.http import CacheMiss, Fetcher, TokenBucket

D = dt.date(2026, 12, 8)
CFG = SourceCfg(cloud_safe=True, requests_per_minute=6000, burst=5, ttl_hours=24, max_retries=2)


def test_real_config_files_validate():
    w = load_weights()
    for name, block in w.blocks.items():
        assert abs(sum(m.weight for m in block) - 1) < 1e-9, name
    assert load_season().season == "2026-27"
    assert not load_sources().sources["nba_stats"].cloud_safe


def test_bad_block_sum_rejected():
    from pydantic import ValidationError

    from nba.config import Weights
    raw = load_weights().model_dump()
    raw["blocks"]["team_power"][0]["weight"] = 0.9
    with pytest.raises(ValidationError, match="team_power"):
        Weights.model_validate(raw)


def test_cache_second_call_no_network(tmp_path):
    f = Fetcher("t", CFG, cache_root=tmp_path, sleep=lambda s: None)
    calls = []

    def fn():
        calls.append(1)
        return pl.DataFrame({"x": [1]})
    f.cached("ep", {"a": 1}, D, fn)
    f.cached("ep", {"a": 1}, D, fn)
    assert len(calls) == 1 and f.stats.network_calls == 1 and f.stats.cache_hits == 1
    f.cached("ep", {"a": 2}, D, fn)  # different params → new key
    assert len(calls) == 2
    off = Fetcher("t", CFG, cache_root=tmp_path, offline=True)
    assert off.cached("ep", {"a": 1}, D, lambda: 1/0)["x"].to_list() == [1]
    with pytest.raises(CacheMiss):
        off.cached("ep", {"a": 3}, D, fn)


def test_retries_then_succeeds(tmp_path):
    f = Fetcher("t", CFG, cache_root=tmp_path, sleep=lambda s: None)
    n = {"i": 0}

    def flaky():
        n["i"] += 1
        if n["i"] < 3:
            raise ConnectionError("boom")
        return {"ok": True}
    assert f.cached("ep", {}, D, flaky, kind="json") == {"ok": True}
    assert n["i"] == 3


def test_token_bucket_spacing():
    t = {"now": 0.0}
    slept = []

    def sleep(s):
        slept.append(s)
        t["now"] += s
    b = TokenBucket(requests_per_minute=60, burst=1, clock=lambda: t["now"], sleep=sleep)
    b.acquire()
    b.acquire()
    b.acquire()
    assert slept == pytest.approx([1.0, 1.0])


@pytest.mark.parametrize("raw,norm", [("Nikola Jokić", "nikola jokic"), ("Ronald Holland II", "ronald holland"),
                                      ("Jaren Jackson Jr.", "jaren jackson"), ("De'Aaron Fox", "deaaron fox"),
                                      ("Shai Gilgeous-Alexander", "shai gilgeous alexander")])
def test_normalize(raw, norm):
    assert normalize_name(raw) == norm


def test_surrogate_stable():
    assert surrogate_id("Nikola Jokić", 1995) == surrogate_id("nikola jokic", 1995) != surrogate_id("Nikola Jokić")


def test_crosswalk_team_disambiguation():
    ref = pl.DataFrame({"player_id": [1, 2, 3], "name": ["Jalen Williams", "Jalen Williams", "Luka Dončić"],
                        "team": ["OKC", "DEN", "LAL"]})
    ext = pl.DataFrame({"name": ["Jalen Williams", "Luka Doncic", "Nobody Here"], "team": ["DEN", "LAL", "BOS"]})
    out, unmatched = crosswalk(ext, ref, source="x", team_col="team")
    assert out["player_id"].to_list() == [2, 3, None]
    assert unmatched["external_name"].to_list() == ["Nobody Here"]


def test_auto_import_from_downloads(tmp_path, monkeypatch):
    import os
    import time

    from nba.ingest.csv_metrics import CsvMetricsSource, auto_import_downloads, import_file
    dl, root = tmp_path / "Downloads", tmp_path / "raw"
    dl.mkdir()
    f = dl / "LEBRON_2026-27_export.csv"
    f.write_text("Player,NBA_ID,LEBRON,O-LEBRON,D-LEBRON\nA,1,3.1,2.0,1.1\nB,2,-1.0,-0.5,-0.5\n", encoding="utf-8")
    reps = auto_import_downloads(root=root, downloads=dl)
    assert [r.metric for r in reps] == ["lebron"] and reps[0].rows == 2
    assert set(reps[0].values_found) == {"lebron", "lebron_o", "lebron_d"}
    assert auto_import_downloads(root=root, downloads=dl) == []          # nothing newer: no re-import
    old = time.time() - 3 * 86400                                       # a newer download is picked up
    os.utime(next((root / "lebron").glob("*.csv")), (old, old))
    assert len(auto_import_downloads(root=root, downloads=dl)) == 1
    t = CsvMetricsSource(root=root, auto_import=False).fetch(__import__("datetime").date(2026, 12, 9))
    assert t["metric_lebron"]["lebron"].to_list() == [3.1, -1.0]
    bad = dl / "lebron_bad.csv"
    bad.write_text("x,y\n1,2\n", encoding="utf-8")
    try:
        import_file("lebron", bad, root=root)
        raise AssertionError("expected ValueError")
    except ValueError as exc:
        assert "none of the expected" in str(exc)
