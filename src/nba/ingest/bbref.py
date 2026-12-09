"""Basketball-Reference. Max 20 requests/minute (we use ~17 and a 24 h cache).

Only the season advanced page is needed daily (BPM/OBPM/DBPM, VORP, WS, PER,
GS, Pos, rate stats). Team SRS/SOS are computed from game results instead.
"""

from __future__ import annotations

import datetime as dt

import polars as pl
from lxml import html as lhtml

from nba.config import Season, load_season
from nba.ingest.base import HealthResult, timed_health
from nba.ingest.http import Fetcher

BASE = "https://www.basketball-reference.com"
NUMERIC = ["age", "games", "games_started", "mp", "per", "ts_pct", "fg3a_per_fga_pct", "fta_per_fga_pct",
           "orb_pct", "drb_pct", "trb_pct", "ast_pct", "stl_pct", "blk_pct", "tov_pct", "usg_pct",
           "ows", "dws", "ws", "ws_per_48", "obpm", "dbpm", "bpm", "vorp"]


def parse_advanced(page: str) -> pl.DataFrame:
    """Parse the advanced table; for traded players keep the season-total row (2TM/3TM)
    but record the last team they played for."""
    doc = lhtml.fromstring(page.replace("<!--", "").replace("-->", ""))
    rows = doc.xpath('//table[@id="advanced"]/tbody/tr[not(contains(@class,"thead"))]')
    out: dict[str, dict] = {}
    last_team: dict[str, str] = {}
    for tr in rows:
        cells = {c.get("data-stat"): c for c in tr.xpath("./th|./td")}
        name_cell = cells.get("name_display")
        if name_cell is None or not name_cell.get("data-append-csv"):
            continue
        pid = name_cell.get("data-append-csv")
        rec = {k: c.text_content().strip() for k, c in cells.items()}
        team = rec.get("team_name_abbr", "")
        if pid in out:  # per-team split rows after a TOT row
            if not team.endswith("TM"):
                last_team[pid] = team
            continue
        rec["bbref_id"] = pid
        out[pid] = rec
        if not team.endswith("TM"):
            last_team[pid] = team
    recs = []
    for pid, rec in out.items():
        r = {"bbref_id": pid, "name": rec.get("name_display", ""), "pos": rec.get("pos", ""),
             "team_bbref": last_team.get(pid, rec.get("team_name_abbr", ""))}
        for k in NUMERIC:
            v = rec.get(k, "")
            try:
                r[k] = float(v) if v not in ("", None) else None
            except ValueError:
                r[k] = None
        recs.append(r)
    return pl.DataFrame(recs, schema_overrides={k: pl.Float64 for k in NUMERIC})


class BbrefSource:
    name = "bbref"
    cloud_safe = True

    def __init__(self, fetcher: Fetcher | None = None, season: Season | None = None,
                 immutable_day: dt.date | None = None) -> None:
        self.f = fetcher or Fetcher(self.name)
        self.season = season or load_season()
        self.immutable_day = immutable_day

    def fetch(self, run_date: dt.date, date_to: dt.date | None = None) -> dict[str, pl.DataFrame]:
        if date_to is not None:
            return {}  # BBRef pages are season-to-date only; cannot be backfilled
        url = f"{BASE}/leagues/NBA_{self.season.bbref_year}_advanced.html"
        page = self.f.cached("advanced", {"url": url}, self.immutable_day or run_date, lambda: self.f.get(url).text,
                             kind="text", immutable=self.immutable_day is not None)
        return {"bbref_advanced": parse_advanced(page)}

    def awards_voting(self, year: int) -> pl.DataFrame:
        """Actual award voting (MVP, DPOY, ROY, SMOY, MIP) from /awards/awards_<year>.html. Completed
        seasons only; cached permanently."""
        url = f"{BASE}/awards/awards_{year}.html"
        page = self.f.cached("awards", {"url": url}, dt.date(2000, 1, 1), lambda: self.f.get(url).text,
                             kind="text", immutable=True)
        doc = lhtml.fromstring(page.replace("<!--", "").replace("-->", ""))
        rows = []
        for award in ("mvp", "dpoy", "roy", "smoy", "mip"):
            for tr in doc.xpath(f'//table[@id="{award}"]/tbody/tr'):
                cells = {c.get("data-stat"): c for c in tr.xpath("./th|./td")}
                if "player" not in cells:
                    continue
                share = cells.get("award_share")
                rank = cells.get("rank")
                rows.append({"award": award, "name": cells["player"].text_content().strip(),
                             "rank": rank.text_content().strip() if rank is not None else "",
                             "share": float(share.text_content() or 0) if share is not None else None})
        return pl.DataFrame(rows, schema={"award": pl.Utf8, "name": pl.Utf8, "rank": pl.Utf8, "share": pl.Float64})

    def health(self) -> HealthResult:
        def probe():
            r = self.f.get(f"{BASE}/leagues/NBA_{self.season.bbref_year}_advanced.html")
            return f"HTTP {r.status_code}, {len(r.content) // 1024} KB"
        return timed_health(self.name, probe)
