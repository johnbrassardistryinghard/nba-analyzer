"""Basketball-Reference. Max 20 requests/minute (we use ~17 and a 24 h cache).

Daily: the season advanced page (BPM/OBPM/DBPM, VORP, WS, PER, GS, Pos, rate stats), plus for cloud runs
(no stats.nba.com) the per-game page (PTS/REB/AST/...) and the league page (team per-game, opponent per-game,
four factors). Team SRS/SOS are computed from game results instead.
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


PER_GAME = {"games": "games", "games_started": "games_started", "mp_per_g": "mp_per_g",
            "pts_per_g": "pts_pg", "trb_per_g": "reb_pg", "ast_per_g": "ast_pg", "stl_per_g": "stl_pg",
            "blk_per_g": "blk_pg", "tov_per_g": "tov_pg", "fga_per_g": "fga_pg", "fta_per_g": "fta_pg",
            "fg3a_per_g": "fg3a_pg"}


def _num(v: str | None) -> float | None:
    try:
        return float(v.replace(",", "").replace("+", "")) if v not in ("", None) else None
    except ValueError:
        return None


def _parse_player_table(page: str, table_id: str, numeric: dict[str, str]) -> pl.DataFrame:
    """One row per player from a BBRef league player table; for traded players keep the season-total row
    (2TM/3TM) but record the last team they played for."""
    doc = lhtml.fromstring(page.replace("<!--", "").replace("-->", ""))
    rows = doc.xpath(f'//table[@id="{table_id}"]/tbody/tr[not(contains(@class,"thead"))]')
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
        out[pid] = rec
        if not team.endswith("TM"):
            last_team[pid] = team
    recs = []
    for pid, rec in out.items():
        r = {"bbref_id": pid, "name": rec.get("name_display", ""), "pos": rec.get("pos", ""),
             "team_bbref": last_team.get(pid, rec.get("team_name_abbr", ""))}
        r.update({alias: _num(rec.get(k)) for k, alias in numeric.items()})
        recs.append(r)
    schema = {"bbref_id": pl.Utf8, "name": pl.Utf8, "pos": pl.Utf8, "team_bbref": pl.Utf8,
              **{alias: pl.Float64 for alias in numeric.values()}}
    return pl.DataFrame(recs, schema=schema)


def parse_advanced(page: str) -> pl.DataFrame:
    """The season advanced table (one row per player; traded players: total row, last team)."""
    return _parse_player_table(page, "advanced", {k: k for k in NUMERIC})


def parse_per_game(page: str) -> pl.DataFrame:
    """The season per-game table -> pts_pg, reb_pg, ast_pg, stl_pg, blk_pg, tov_pg, fga_pg, fta_pg, fg3a_pg."""
    return _parse_player_table(page, "per_game_stats", PER_GAME)


TEAM_SCHEMA = {"team_bbref": pl.Utf8, "games": pl.Float64, "ppg": pl.Float64, "stl_pg": pl.Float64,
               "blk_pg": pl.Float64, "fga_pg": pl.Float64, "fg3a_pg": pl.Float64, "opp_ppg": pl.Float64,
               "tov_pct": pl.Float64, "opp_tov_pct": pl.Float64, "orb_pct": pl.Float64, "drb_pct": pl.Float64,
               "ftr": pl.Float64, "opp_efg_pct": pl.Float64}


def _team_rows(doc, table_id: str) -> dict[str, dict[str, float | None]]:
    out = {}
    for tr in doc.xpath(f'//table[@id="{table_id}"]/tbody/tr[not(contains(@class,"thead"))]'):
        link = tr.xpath('./td[@data-stat="team"]/a/@href')
        if not link:
            continue
        abbr = link[0].split("/teams/")[1].split("/")[0]
        out[abbr] = {c.get("data-stat"): _num(c.text_content().strip()) for c in tr.xpath("./td")}
    return out


def parse_team_page(page: str) -> pl.DataFrame:
    """League season page -> one row per team (BBRef abbreviation), in stats.nba.com units:
    tov_pct = TOV / possessions (possessions = FGA + 0.44 FTA - ORB + TOV), rebound % and eFG% as fractions,
    ftr = FTA / FGA. BBRef rebound % run ~0.04 below stats.nba.com's, so the join does not use them."""
    doc = lhtml.fromstring(page.replace("<!--", "").replace("-->", ""))
    tm, op, adv = (_team_rows(doc, t) for t in ("per_game-team", "per_game-opponent", "advanced-team"))

    def tov_rate(r: dict, pre: str = "") -> float | None:
        try:
            poss = r[pre + "fga"] + 0.44 * r[pre + "fta"] - r[pre + "orb"] + r[pre + "tov"]
            return round(r[pre + "tov"] / poss, 4)
        except (KeyError, TypeError, ZeroDivisionError):
            return None

    def pct(v: float | None) -> float | None:
        return None if v is None else round(v / 100, 4)

    recs = []
    for abbr, t in tm.items():
        o, a = op.get(abbr, {}), adv.get(abbr, {})
        recs.append({"team_bbref": abbr, "games": t.get("g"), "ppg": t.get("pts"), "stl_pg": t.get("stl"),
                     "blk_pg": t.get("blk"), "fga_pg": t.get("fga"), "fg3a_pg": t.get("fg3a"),
                     "opp_ppg": o.get("opp_pts"), "tov_pct": tov_rate(t), "opp_tov_pct": tov_rate(o, "opp_"),
                     "orb_pct": pct(a.get("orb_pct")), "drb_pct": pct(a.get("drb_pct")),
                     "ftr": a.get("fta_per_fga_pct"), "opp_efg_pct": a.get("opp_efg_pct")})
    return pl.DataFrame(recs, schema=TEAM_SCHEMA)


def _money(cell) -> float | None:
    """Exact dollars from a contracts cell (the `csk` sort key; the text is '$1,234,567')."""
    if cell is None:
        return None
    raw = cell.get("csk") or cell.text_content().replace("$", "").replace(",", "").strip()
    try:
        return float(raw) if raw else None
    except ValueError:
        return None


CONTRACT_YEARS = 6   # BBRef lists this season (y1) and up to five more
_CONTRACT_SCHEMA = {"bbref_id": pl.Utf8, "name": pl.Utf8, "team_bbref": pl.Utf8, "salary": pl.Float64,
                    "contract_years": pl.Int64, "remain_gtd": pl.Float64,
                    **{f"y{i}": pl.Float64 for i in range(1, CONTRACT_YEARS + 1)},
                    **{f"o{i}": pl.Utf8 for i in range(1, CONTRACT_YEARS + 1)}, "dead": pl.Boolean,
                    "two_teams": pl.Boolean}


def _option(cell) -> str | None:
    """A season's option from the cell's color class: 'player', 'team' or None (no option)."""
    cls = (cell.get("class") or "") if cell is not None else ""
    return "player" if "salary-pl" in cls or "salary-et" in cls else "team" if "salary-tm" in cls else None


def _bbref_id(cell) -> str | None:
    """A player cell's BBRef id: the league page has it as an attribute, the team pages only in the link."""
    if cell is None:
        return None
    href = next(iter(cell.xpath(".//a/@href")), "")
    return cell.get("data-append-csv") or (href.rsplit("/", 1)[-1].removesuffix(".html") if "/players/" in href
                                           else None)


def _contract_row(cells: dict, player_cell, team: str, dead: bool) -> dict:
    years = [_money(cells.get(f"y{i}")) for i in range(1, CONTRACT_YEARS + 1)]
    opts = [_option(cells.get(f"y{i}")) if years[i - 1] is not None else None for i in range(1, CONTRACT_YEARS + 1)]
    return {"bbref_id": _bbref_id(player_cell), "name": player_cell.text_content().strip(),
            "team_bbref": team, "salary": years[0], "contract_years": sum(v is not None for v in years),
            "remain_gtd": _money(cells.get("remain_gtd")), "dead": dead, "two_teams": False,
            **{f"y{i}": v for i, v in enumerate(years, 1)}, **{f"o{i}": v for i, v in enumerate(opts, 1)}}


def _contract_rows(page: str, table: str, team: str | None = None) -> list[dict]:
    doc = lhtml.fromstring(page.replace("<!--", "").replace("-->", ""))
    recs = []
    for tr in doc.xpath(f'//table[@id="{table}"]/tbody/tr[not(contains(@class,"thead"))]'):
        cells = {c.get("data-stat"): c for c in tr.xpath("./th|./td")}
        pc = cells.get("player")
        if _bbref_id(pc) is None:
            continue
        tm = team or (cells["team_id"].text_content().strip() if "team_id" in cells else "")
        recs.append(_contract_row(cells, pc, tm, dead="partial_table" in (tr.get("class") or "")))
    return recs


def parse_contracts(page: str) -> pl.DataFrame:
    """/contracts/players.html: one row per player and team. salary = this season (y1); y1..y6 = each season's
    salary, o1..o6 = its option ('player' | 'team' | null); contract_years = seasons left including this one;
    remain_gtd = guaranteed money left.

    A player waived by one team and signed by another is listed under both, each time with the SUM of what the two
    pay him. Those rows get two_teams = True and only the first keeps its money until `split_two_teams` replaces
    them with each team's own amounts (otherwise a payroll would count him twice)."""
    df = pl.DataFrame(_contract_rows(page, "player-contracts"), schema=_CONTRACT_SCHEMA)
    if df.is_empty():
        return df
    df = df.with_columns(two_teams=pl.len().over("bbref_id") > 1)
    return df.unique("bbref_id", keep="first", maintain_order=True)


def two_team_codes(page: str) -> dict[str, list[str]]:
    """bbref_id -> the BBRef team codes of a player listed under more than one team (or twice under one)."""
    out: dict[str, list[str]] = {}
    for r in _contract_rows(page, "player-contracts"):
        out.setdefault(r["bbref_id"], []).append(r["team_bbref"])
    return {k: sorted(set(v)) for k, v in out.items() if len(v) > 1}


def parse_team_contracts(page: str, team: str) -> pl.DataFrame:
    """/contracts/<TEAM>.html: what this team itself pays each player. dead = waived, still on the books."""
    return pl.DataFrame(_contract_rows(page, "contracts", team), schema=_CONTRACT_SCHEMA)


def split_two_teams(contracts: pl.DataFrame, codes: dict[str, list[str]], pages: dict[str, pl.DataFrame]
                    ) -> pl.DataFrame:
    """Replace a two-team player's summed row with one row per payer from the team pages. A player whose teams'
    pages are not all here (or do not list him) keeps the summed row, still marked two_teams."""
    keep, add = contracts, []
    for pid, teams in codes.items():
        rows = [pages[t].filter(pl.col("bbref_id") == pid) for t in teams if t in pages]
        if len(rows) != len(teams) or any(r.is_empty() for r in rows):
            continue
        keep = keep.filter(pl.col("bbref_id") != pid)
        add.append(pl.concat(rows).with_columns(two_teams=pl.lit(True)))
    return pl.concat([keep, *add]) if add else keep


def _has_rows(parser):
    """Completeness check for Fetcher.cached: the page parses to at least one row (Dec 27: BBRef served the
    advanced and per-game pages without their tables, and the run logged 'ok' with every BBRef column empty)."""
    return lambda page: parser(page).height > 0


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
                             kind="text", immutable=self.immutable_day is not None, valid=_has_rows(parse_advanced))
        out = {"bbref_advanced": parse_advanced(page)}
        for key, path, parser in (("bbref_per_game", f"leagues/NBA_{self.season.bbref_year}_per_game.html",
                                   parse_per_game),
                                  ("bbref_team", f"leagues/NBA_{self.season.bbref_year}.html", parse_team_page)):
            u = f"{BASE}/{path}"
            try:  # additive: fills per-game and team stats when stats.nba.com is unavailable (cloud runs)
                pg = self.f.cached(key.removeprefix("bbref_"), {"url": u}, self.immutable_day or run_date,
                                   lambda u=u: self.f.get(u).text, kind="text",
                                   immutable=self.immutable_day is not None, valid=_has_rows(parser))
                out[key] = parser(pg)
            except Exception as exc:
                log.warning("bbref %s unavailable: %s", key, exc)
        if self.immutable_day is None:  # contracts are current-season only (not for history/backfill)
            curl = f"{BASE}/contracts/players.html"
            try:  # additive: a contracts failure must not cost us the advanced table
                cpage = self.f.cached("contracts", {"url": curl}, run_date, lambda: self.f.get(curl).text, kind="text",
                                      valid=_has_rows(parse_contracts))
                out["bbref_contracts"] = self._split(parse_contracts(cpage), two_team_codes(cpage), run_date)
            except Exception as exc:
                log.warning("bbref contracts unavailable: %s", exc)
        return out

    def _split(self, contracts: pl.DataFrame, codes: dict[str, list[str]], run_date: dt.date) -> pl.DataFrame:
        """Fetch the contract page of each team that shares a player with another (about ten, once a day)."""
        pages = {}
        for tm in sorted({t for ts in codes.values() for t in ts}):
            u = f"{BASE}/contracts/{tm}.html"

            def parser(page: str, team: str = tm) -> pl.DataFrame:
                return parse_team_contracts(page, team)
            try:
                pages[tm] = parser(self.f.cached(f"contracts_{tm}", {"url": u}, run_date,
                                                 lambda u=u: self.f.get(u).text, kind="text",
                                                 valid=_has_rows(parser)))
            except Exception as exc:   # that team's shared players keep the summed amount, marked two_teams
                log.warning("bbref contracts for %s unavailable: %s", tm, exc)
        return split_two_teams(contracts, codes, pages)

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
