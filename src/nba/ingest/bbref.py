"""Basketball-Reference. Max 20 requests/minute (we use ~17 and a 24 h cache).

Only the season advanced page is needed daily (BPM/OBPM/DBPM, VORP, WS, PER,
GS, Pos, rate stats). Team SRS/SOS are computed from game results instead.
"""

from __future__ import annotations

import datetime as dt
import logging

import polars as pl
from lxml import html as lhtml

from nba.config import Season, load_season
from nba.ingest.base import HealthResult, timed_health
from nba.ingest.http import Fetcher

log = logging.getLogger(__name__)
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


def _money(cell) -> float | None:
    """Exact dollars from a contracts cell (the `csk` sort key; the text is '$1,234,567')."""
    if cell is None:
        return None
    raw = cell.get("csk") or cell.text_content().replace("$", "").replace(",", "").strip()
    try:
        return float(raw) if raw else None
    except ValueError:
        return None


def parse_contracts(page: str) -> pl.DataFrame:
    """/contracts/players.html: one row per player under contract. salary = this season (y1);
    contract_years = seasons left including this one (y1..y6 with an amount); remain_gtd = guaranteed money left."""
    doc = lhtml.fromstring(page.replace("<!--", "").replace("-->", ""))
    recs = []
    for tr in doc.xpath('//table[@id="player-contracts"]/tbody/tr[not(contains(@class,"thead"))]'):
        cells = {c.get("data-stat"): c for c in tr.xpath("./th|./td")}
        pc = cells.get("player")
        if pc is None or not pc.get("data-append-csv"):
            continue
        years = [_money(cells.get(f"y{i}")) for i in range(1, 7)]
        recs.append({"bbref_id": pc.get("data-append-csv"), "name": pc.text_content().strip(),
                     "team_bbref": cells["team_id"].text_content().strip() if "team_id" in cells else "",
                     "salary": years[0], "contract_years": sum(v is not None for v in years),
                     "remain_gtd": _money(cells.get("remain_gtd"))})
    schema = {"bbref_id": pl.Utf8, "name": pl.Utf8, "team_bbref": pl.Utf8, "salary": pl.Float64,
              "contract_years": pl.Int64, "remain_gtd": pl.Float64}
    return pl.DataFrame(recs, schema=schema).unique("bbref_id", keep="first")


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
        out = {"bbref_advanced": parse_advanced(page)}
        if self.immutable_day is None:  # contracts are current-season only (not for history/backfill)
            curl = f"{BASE}/contracts/players.html"
            try:  # additive: a contracts failure must not cost us the advanced table
                cpage = self.f.cached("contracts", {"url": curl}, run_date, lambda: self.f.get(curl).text, kind="text")
                out["bbref_contracts"] = parse_contracts(cpage)
            except Exception as exc:
                log.warning("bbref contracts unavailable: %s", exc)
        return out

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
