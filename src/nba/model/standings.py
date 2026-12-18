"""Standings from the box-score store: records, NBA tiebreakers (basic), games back, magic numbers, schedule strength.

Tiebreakers (NBA rules without "record vs playoff teams", steps 5-6 of the official list):
  two teams      1 head-to-head  2 division leader  3 division record (same division)  4 conference record
                 5 point differential per game
  three or more  1 division leader  2 head-to-head among all tied  3 division record (all one division)
                 4 conference record  5 point differential per game
When a step separates some of the tied teams, each group still tied starts again at step 1 (two-team rules if two
remain). Division leader = first in its division by the same rules (without the leader step). A tie nothing breaks
is ordered alphabetically (the league draws lots).

Magic numbers ignore tiebreakers, so a tie always counts against the team (conservative):
  clinch top k      83 - W_A - L_X   X = the other conference team with the k-th most possible wins
  elimination top k 83 - W_Y - L_A   Y = the other conference team with the k-th most wins now
(82 games; 0 or less = clinched / eliminated).
"""

from __future__ import annotations

from collections.abc import Callable
from fractions import Fraction

import polars as pl

from nba.model.gamelog import _streak

RULE_NAMES = {"h2h": "head-to-head", "div_leader": "division leader", "div": "division record",
              "conf": "conference record", "diff": "point differential", "lots": "drawing of lots"}


def _wl(w: int, lo: int) -> str:
    return f"{w}-{lo}"


def records(box_t: pl.DataFrame, teams: pl.DataFrame) -> pl.DataFrame:
    """One row per team: W, L, pct and the split records the standings show (box store team rows)."""
    meta = teams.select("team", "conference", "division")
    m = dict(zip(meta["team"], zip(meta["conference"], meta["division"], strict=True), strict=True))
    rows = []
    for t, conf, div in meta.iter_rows():
        g = box_t.filter(pl.col("team") == t).sort("game_date", "game_id")
        win = g["win"].to_list()
        home = g["home"].to_list()
        opp = g["opp"].to_list()
        same_conf = [m.get(o, (None, None))[0] == conf for o in opp]
        same_div = [m.get(o, (None, None))[1] == div for o in opp]

        def split(mask, win=win):
            w = sum(1 for x, k in zip(win, mask, strict=True) if k and x)
            return w, sum(1 for k in mask if k) - w
        w = sum(win)
        lo = len(win) - w
        hw, hl = split(home)
        aw, al = split([not h for h in home])
        cw, cl = split(same_conf)
        dw, dl = split(same_div)
        last = win[-10:]
        diff = float((g["pts"] - g["opp_pts"]).sum()) if g.height else 0.0
        rows.append({"team": t, "conference": conf, "division": div, "w": w, "l": lo,
                     "pct": w / (w + lo) if w + lo else 0.0, "home_w": hw, "home_l": hl, "away_w": aw, "away_l": al,
                     "conf_w": cw, "conf_l": cl, "div_w": dw, "div_l": dl, "l10_w": sum(last),
                     "l10_l": len(last) - sum(last), "streak": _streak(win),
                     "diff_pg": diff / len(win) if win else 0.0})
    return pl.DataFrame(rows)


def head_to_head(box_t: pl.DataFrame) -> dict[tuple[str, str], int]:
    """(team, opponent) -> wins of team against opponent."""
    g = box_t.filter(pl.col("win")).group_by("team", "opp").agg(pl.len().alias("n"))
    return {(a, b): int(n) for a, b, n in g.iter_rows()}


def _frac(w: int, lo: int) -> Fraction:
    return Fraction(w, w + lo) if w + lo else Fraction(1, 2)


class Tiebreaker:
    """Orders tied teams by the rules in the module docstring; `notes` explains every tie it settled."""

    def __init__(self, rec: pl.DataFrame, h2h: dict[tuple[str, str], int]):
        self.r = {row["team"]: row for row in rec.iter_rows(named=True)}
        self.h2h = h2h
        self.leaders: set[str] = set()
        self.notes: list[dict] = []          # {"teams": [...], "record": "15-11", "rule": ..., "detail": ...}
        self.team_note: dict[str, str] = {}
        self._record_notes = True
        self.leaders = self._division_leaders()

    # ---- rule values (higher is better), or None when the rule does not apply to this group
    def _h2h(self, group: list[str]):
        games = {t: sum(self.h2h.get((t, o), 0) + self.h2h.get((o, t), 0) for o in group if o != t) for t in group}
        if sum(games.values()) == 0:
            return None
        return {t: _frac(sum(self.h2h.get((t, o), 0) for o in group if o != t),
                         sum(self.h2h.get((o, t), 0) for o in group if o != t)) for t in group}

    def _leader(self, group: list[str]):
        return {t: int(t in self.leaders) for t in group}

    def _div(self, group: list[str]):
        if len({self.r[t]["division"] for t in group}) > 1:
            return None
        return {t: _frac(self.r[t]["div_w"], self.r[t]["div_l"]) for t in group}

    def _conf(self, group: list[str]):
        return {t: _frac(self.r[t]["conf_w"], self.r[t]["conf_l"]) for t in group}

    def _diff(self, group: list[str]):
        return {t: round(self.r[t]["diff_pg"], 6) for t in group}

    def _rules(self, n: int, leader_step: bool) -> list[tuple[str, Callable]]:
        two = [("h2h", self._h2h), ("div_leader", self._leader), ("div", self._div), ("conf", self._conf),
               ("diff", self._diff)]
        many = [("div_leader", self._leader), ("h2h", self._h2h), ("div", self._div), ("conf", self._conf),
                ("diff", self._diff)]
        rules = two if n == 2 else many
        return [r for r in rules if leader_step or r[0] != "div_leader"]

    def _detail(self, rule: str, t: str, group: list[str]) -> str:
        r = self.r[t]
        if rule == "h2h":
            w = sum(self.h2h.get((t, o), 0) for o in group if o != t)
            lo = sum(self.h2h.get((o, t), 0) for o in group if o != t)
            return _wl(w, lo)
        if rule == "div_leader":
            return "leads division" if t in self.leaders else "not a leader"
        if rule == "div":
            return _wl(r["div_w"], r["div_l"])
        if rule == "conf":
            return _wl(r["conf_w"], r["conf_l"])
        if rule == "diff":
            return f"{r['diff_pg']:+.1f}/g"
        return ""

    def order(self, group: list[str], leader_step: bool = True) -> list[str]:
        if len(group) <= 1:
            return list(group)
        for rule, fn in self._rules(len(group), leader_step):
            vals = fn(group)
            if vals is None or len(set(vals.values())) == 1:
                continue
            ordered = sorted(group, key=lambda t: (-vals[t], t))
            if self._record_notes:
                detail = ", ".join(f"{t} {self._detail(rule, t, group)}" for t in ordered)
                self.notes.append({"teams": ordered, "record": _wl(self.r[group[0]]["w"], self.r[group[0]]["l"]),
                                   "rule": RULE_NAMES[rule], "detail": detail})
                for t in group:
                    self.team_note.setdefault(t, f"tie with {', '.join(o for o in ordered if o != t)}: "
                                                 f"{RULE_NAMES[rule]} ({detail})")
            out: list[str] = []
            for v in sorted(set(vals.values()), reverse=True):
                out += self.order([t for t in ordered if vals[t] == v], leader_step)
            return out
        ordered = sorted(group)
        if self._record_notes:
            self.notes.append({"teams": ordered, "record": _wl(self.r[group[0]]["w"], self.r[group[0]]["l"]),
                               "rule": RULE_NAMES["lots"], "detail": "every rule level (alphabetical here)"})
        return ordered

    def rank(self, teams: list[str], leader_step: bool = True) -> list[str]:
        """Teams ordered by win pct, ties broken by `order`."""
        pct = {t: _frac(self.r[t]["w"], self.r[t]["l"]) for t in teams}
        out: list[str] = []
        for v in sorted(set(pct.values()), reverse=True):
            out += self.order(sorted(t for t in teams if pct[t] == v), leader_step)
        return out

    def _division_leaders(self) -> set[str]:
        self._record_notes = False
        divs: dict[str, list[str]] = {}
        for t, r in self.r.items():
            divs.setdefault(r["division"], []).append(t)
        leaders = {self.rank(ts, leader_step=False)[0] for ts in divs.values()}
        self._record_notes = True
        return leaders


def rank_conference(rec: pl.DataFrame, h2h: dict[tuple[str, str], int], conference: str,
                    games: int = 82) -> tuple[pl.DataFrame, list[dict]]:
    """A conference's standings (seed order) with games back, magic numbers and the tie notes."""
    conf = rec.filter(pl.col("conference") == conference)
    tb = Tiebreaker(conf, h2h)
    order = tb.rank(conf["team"].to_list())
    seeds = pl.DataFrame({"team": order, "seed": list(range(1, len(order) + 1))})
    t = conf.join(seeds, on="team").sort("seed")
    lead = t.row(0, named=True)
    t = t.with_columns((((lead["w"] - pl.col("w")) + (pl.col("l") - lead["l"])) / 2).alias("gb"),
                       pl.col("team").replace_strict(tb.team_note, default="").alias("tiebreak"),
                       pl.col("team").is_in(list(tb.leaders)).alias("div_leader"))
    return t.join(magic_numbers(t, games), on="team").sort("seed"), tb.notes


def magic_numbers(conf: pl.DataFrame, games: int = 82, spots: tuple[int, ...] = (6, 10)) -> pl.DataFrame:
    """Clinch and elimination numbers for each top-k line (module docstring); plus a standings badge."""
    w = dict(zip(conf["team"], conf["w"], strict=True))
    lo = dict(zip(conf["team"], conf["l"], strict=True))
    rows = []
    for a in conf["team"].to_list():
        others = [t for t in w if t != a]
        row: dict = {"team": a}
        for k in spots:
            if len(others) < k:
                row[f"clinch_{k}"], row[f"elim_{k}"] = 0, None
                continue
            x = sorted(others, key=lambda t: games - lo[t], reverse=True)[k - 1]
            y = sorted(others, key=lambda t: w[t], reverse=True)[k - 1]
            row[f"clinch_{k}"] = games + 1 - w[a] - lo[x]
            row[f"elim_{k}"] = games + 1 - w[y] - lo[a]
        last = max(spots)
        first = min(spots)
        row["badge"] = ("x" if row[f"clinch_{first}"] <= 0 else "pi" if row[f"clinch_{last}"] <= 0
                        else "e" if (row[f"elim_{last}"] is not None and row[f"elim_{last}"] <= 0) else "")
        rows.append(row)
    return pl.DataFrame(rows)


def remaining_sos(sched: pl.DataFrame, ratings: dict[str, float]) -> pl.DataFrame:
    """Unplayed games per team: count, home games, mean opponent rating and its rank (1 = hardest)."""
    long = pl.concat([
        sched.select(pl.col("home").alias("team"), pl.col("away").alias("opp"), pl.lit(True).alias("home")),
        sched.select(pl.col("away").alias("team"), pl.col("home").alias("opp"), pl.lit(False).alias("home"))])
    long = long.filter(pl.col("team").is_in(list(ratings)) & pl.col("opp").is_in(list(ratings)))
    long = long.with_columns(pl.col("opp").replace_strict(ratings, return_dtype=pl.Float64).alias("opp_rtg"))
    out = long.group_by("team").agg(pl.len().alias("games_left"), pl.col("home").sum().alias("home_left"),
                                    pl.col("opp_rtg").mean().alias("opp_rtg"))
    return out.with_columns(pl.col("opp_rtg").rank("ordinal", descending=True).cast(pl.Int64).alias("sos_rank")) \
        .sort("sos_rank")


def next_games(sched: pl.DataFrame, team: str, n: int = 5) -> list[dict]:
    """The team's next n unplayed games: date, opponent, home."""
    g = sched.filter((pl.col("home") == team) | (pl.col("away") == team)).sort("game_date", "game_id").head(n)
    return [{"date": r["game_date"], "opp": r["away"] if r["home"] == team else r["home"], "home": r["home"] == team}
            for r in g.iter_rows(named=True)]
