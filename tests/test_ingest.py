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


# ---------- schedule: ESPN fallback when cdn.nba.com refuses cloud IPs ----------

def _ev(eid, date, home, away, hs=None, as_=None, state="post", completed=True, ctype="STD", stype=2):
    def sc(v):
        return None if v is None else {"value": float(v), "displayValue": str(v)}
    return {"id": eid, "date": date, "seasonType": {"type": stype},
            "competitions": [{"type": {"abbreviation": ctype},
                              "status": {"type": {"state": state, "completed": completed}},
                              "competitors": [
                                  {"homeAway": "home", "team": {"abbreviation": home}, "score": sc(hs)},
                                  {"homeAway": "away", "team": {"abbreviation": away}, "score": sc(as_)}]}]}


# Team A's payload and team B's payload both list event 1 (dedupe). Event 1 tips 00:30 UTC on Dec 10
# = 19:30 ET on Dec 9. Event 4 is the NBA Cup final (type CC) and event 5 a preseason game: both dropped.
ESPN_PAYLOADS = [
    {"events": [_ev("1", "2026-12-10T00:30Z", "GS", "NY", 110, 102),
                _ev("2", "2026-12-12T00:00Z", "BOS", "SA", state="pre", completed=False),
                _ev("4", "2026-12-12T01:30Z", "BOS", "SA", ctype="CC", state="pre", completed=False)]},
    {"events": [_ev("1", "2026-12-10T00:30Z", "GS", "NY", 110, 102),
                _ev("3", "2026-12-11T00:00Z", "UTAH", "WSH", 98, 99),
                _ev("5", "2026-10-05T23:00Z", "UTAH", "WSH", 90, 80, stype=1)]},
]


def test_parse_espn_schedule():
    from nba.ingest.nba_live import parse_espn_schedule
    g = parse_espn_schedule(ESPN_PAYLOADS)
    assert g["game_id"].to_list() == ["espn:1", "espn:3", "espn:2"]
    assert g["game_date"].to_list() == [dt.date(2026, 12, 9), dt.date(2026, 12, 10), dt.date(2026, 12, 11)]
    assert g["home"].to_list() == ["GSW", "UTA", "BOS"] and g["away"].to_list() == ["NYK", "WAS", "SAS"]
    assert g["status"].to_list() == [3, 3, 1]
    assert g["home_pts"].to_list() == [110, 98, 0] and g["away_pts"].to_list() == [102, 99, 0]
    assert g["home_id"].to_list() == [1610612744, 1610612762, 1610612738]


def test_map_game_ids():
    from nba.ingest.nba_live import SCHEDULE_SCHEMA, map_game_ids
    D9, D10, D20, D22 = (dt.date(2026, 12, d) for d in (9, 10, 20, 22))

    def row(gid, d, h, a, hp=0, ap=0, st=3):
        return {"game_id": gid, "game_date": d, "status": st, "home": h, "away": a,
                "home_id": 1, "away_id": 2, "home_pts": hp, "away_pts": ap}
    espn = pl.DataFrame([row("espn:1", D9, "GSW", "NYK", 110, 102),    # exact
                         row("espn:2", D10, "BOS", "MIA", 100, 90),     # neutral site: ref has MIA home
                         row("espn:3", D22, "LAL", "DEN", st=1),        # rescheduled from Dec 20
                         row("espn:4", D10, "CHI", "DET", 95, 97)],     # unknown to the map
                        schema=SCHEDULE_SCHEMA)
    ref = pl.DataFrame({"game_id": ["0022600001", "0022600002", "0022600003", "0022600009"],
                        "game_date": [D9, D10, D20, dt.date(2027, 3, 1)],
                        "home": ["GSW", "MIA", "LAL", "LAL"], "away": ["NYK", "BOS", "DEN", "DEN"]})
    out = map_game_ids(espn, ref).sort("game_id")
    assert out["game_id"].to_list() == ["0022600001", "0022600002", "0022600003", "espn:4"]
    swapped = out.filter(pl.col("game_id") == "0022600002").row(0, named=True)
    assert (swapped["home"], swapped["away"], swapped["home_pts"], swapped["away_pts"]) == ("MIA", "BOS", 90, 100)
    assert (swapped["home_id"], swapped["away_id"]) == (2, 1)
    assert map_game_ids(espn, None).equals(espn)


CDN_PAYLOAD = {"leagueSchedule": {"gameDates": [{"games": [
    {"gameId": "0022600001", "gameDateEst": "2026-12-09T00:00:00Z", "gameStatus": 3,
     "homeTeam": {"teamTricode": "GSW", "teamId": 1610612744, "score": 110},
     "awayTeam": {"teamTricode": "NYK", "teamId": 1610612752, "score": 102}},
    {"gameId": "0062600001", "gameDateEst": "2026-12-11T00:00:00Z", "gameStatus": 1,   # Cup final: dropped
     "homeTeam": {"teamTricode": "BOS", "teamId": 1610612738, "score": 0},
     "awayTeam": {"teamTricode": "SAS", "teamId": 1610612759, "score": 0}}]}]}}


def test_schedule_falls_back_to_espn_and_cdn_writes_map(tmp_path, monkeypatch):
    import requests

    import nba.ingest.nba_live as nl
    monkeypatch.setattr(nl, "ref_path", lambda: tmp_path / "ref" / "schedule_ids.parquet")
    monkeypatch.setattr(nl, "ESPN_TEAM_IDS", [1, 2])

    class Resp:
        def __init__(self, j):
            self.j = j

        def json(self):
            return self.j

    def cdn_403(url, **kw):
        raise requests.HTTPError("403 Client Error: Forbidden")

    def espn_get(url, **kw):
        return Resp(ESPN_PAYLOADS[int(url.split("/teams/")[1].split("/")[0]) - 1])

    # 1) CDN OK (local run): schedule from the CDN, id map written once
    cdn = Fetcher("t", CFG, cache_root=tmp_path / "c1", sleep=lambda s: None)
    monkeypatch.setattr(cdn, "get", lambda url, **kw: Resp(CDN_PAYLOAD))
    src = nl.NbaLiveSource(cdn, espn_fetcher=Fetcher("e", CFG, cache_root=tmp_path / "e1"))
    g = src.fetch(D)["schedule"]
    assert src.schedule_source == "cdn" and g["game_id"].to_list() == ["0022600001"]
    assert nl.load_ref()["game_id"].to_list() == ["0022600001"]
    assert nl.save_ref(g) is False                      # unchanged -> file not rewritten

    # 2) CDN 403 (cloud): ESPN schedule, mapped onto the NBA ids where the map knows the game
    cdn2 = Fetcher("t", CFG, cache_root=tmp_path / "c2", sleep=lambda s: None)
    monkeypatch.setattr(cdn2, "get", cdn_403)
    esp = Fetcher("e", CFG, cache_root=tmp_path / "e2", sleep=lambda s: None)
    monkeypatch.setattr(esp, "get", espn_get)
    src2 = nl.NbaLiveSource(cdn2, espn_fetcher=esp)
    g2 = src2.fetch(D)["schedule"]
    assert src2.schedule_source == "espn"
    assert g2["game_id"].to_list() == ["0022600001", "espn:3", "espn:2"]
    assert g2.filter(pl.col("status") == 3).height == 2


def test_task_xml_has_logon_trigger():
    from nba.cli import render_task_xml
    x = render_task_xml("07:00")
    assert "<LogonTrigger>" in x and "<StartBoundary>2026-12-09T07:00:00</StartBoundary>" in x
