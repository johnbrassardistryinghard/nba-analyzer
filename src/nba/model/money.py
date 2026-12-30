"""Moneyball: what each player's season is worth in dollars, against what he is paid (2026-27).

war        = ensemble_vorp x war_per_vorp (BBRef convention 2.7); BBRef VORP where the ensemble is missing.
war_pace   = war x 82 / team games (full-season pace, so it compares with a full-season salary).
usd_per_war (the market rate) = (sum pay - N x min_salary) / sum max(war_pace, 0), over players who have
             played and have a contract: money paid above the minimum, per win above replacement. pay = salary +
             dead_salary (what a team that waived him still owes him): the league pays both for the same wins.
value_usd  = min_salary + max(war_pace, 0) x usd_per_war (replacement level costs the minimum), so over those
             players total value = total pay by construction.
surplus    = value_usd - salary (salary = what his current team pays him).
Teams: payroll is the full payroll from the contracts page (injured players included); team_value sums the
value of its contracted players who have played, so money spent on players who are not playing shows up as a
negative team_surplus. Two-way / 10-day players have no contract row and are left out of both sides.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from nba.config import Moneyball
from nba.model.scale import fseries


def _f(df: pl.DataFrame, c: str) -> np.ndarray:
    if c not in df.columns:
        return np.full(df.height, np.nan)
    return df[c].cast(pl.Float64, strict=False).fill_null(np.nan).to_numpy().astype(float)


def war_pace(p: pl.DataFrame, cfg: Moneyball, games: int = 82) -> tuple[np.ndarray, np.ndarray]:
    """(war to date, war at full-season pace)."""
    vorp = _f(p, "ensemble_vorp")
    vorp = np.where(np.isnan(vorp), _f(p, "vorp"), vorp)
    war = vorp * cfg.war_per_vorp
    tg = _f(p, "team_games")
    with np.errstate(invalid="ignore", divide="ignore"):
        pace = np.where(tg > 0, war * games / tg, np.nan)
    return war, pace


def market_rate(salary: np.ndarray, pace: np.ndarray, cfg: Moneyball) -> float:
    """Dollars per win above replacement (NaN if nobody qualifies)."""
    ok = ~np.isnan(salary) & ~np.isnan(pace)
    wins = np.maximum(pace[ok], 0).sum()
    return float((salary[ok].sum() - ok.sum() * cfg.min_salary) / wins) if wins > 0 else float("nan")


def money_report(p: pl.DataFrame, teams: pl.DataFrame, rate: float, date: str, n: int = 10) -> str:
    """reports/moneyball.md: the market rate, coverage, top bargains/overpays and descriptive correlations."""
    q = p.filter(pl.col("qualified"))
    qs = q.filter(pl.col("salary").is_not_null() & pl.col("war_pace").is_not_null())

    def r(a: str, b: str, df: pl.DataFrame) -> float:
        d = df.select(a, b).drop_nulls()
        return float(np.corrcoef(d[a].to_numpy(), d[b].to_numpy())[0, 1]) if d.height > 2 else float("nan")

    def m(v) -> str:
        return "—" if v is None else f"{'-' if v < 0 else ''}${abs(v) / 1e6:.1f}M"

    def rows(df: pl.DataFrame) -> list[str]:
        return [f"| {x['name']} | {x['team']} | {m(x['salary'])} | {m(x['value_usd'])} | {m(x['surplus'])} | "
                f"{x['war_pace']:.1f} |" for x in df.iter_rows(named=True)]
    head = ["| Player | Team | Salary | Worth | Surplus | WAR pace |", "|---|---|---:|---:|---:|---:|"]
    paid = p.filter(pl.col("salary").is_not_null() & pl.col("value_usd").is_not_null())
    ranked = q.filter(pl.col("surplus").is_not_null())
    games = int(teams["games"].median()) if "games" in teams.columns and teams.height else 0
    lines = [
        f"# Moneyball report ({date})", "",
        f"Market price of a win: **{m(rate)} per WAR** after about {games} games.",
        f"Coverage: {qs.height} of {q.height} qualified players have a 2026-27 contract on Basketball-Reference "
        "(the rest are two-way or 10-day deals).",
        f"Check: total worth {m(paid['value_usd'].sum())} = total salary {m(paid['salary'].sum())} "
        f"({paid.height} contracted players who have played).", "",
        "## How well does pay track production? (descriptive, this season only)", "",
        f"- Salary vs WAR pace, qualified players: r = {r('salary', 'war_pace', qs):.2f}",
        f"- Team payroll vs win %: r = {r('payroll', 'win_pct', teams):.2f}",
        f"- Team surplus vs win %: r = {r('team_surplus', 'win_pct', teams):.2f}. Much of this is built in: worth "
        "comes from on-court impact, which also wins games.", "",
        "**Honest limits.** This is a valuation, not a forecast, and nothing here is tested out of sample: no salary "
        "history is pulled, so we cannot check whether today's bargains stay bargains. Early-season pace is noisy, "
        "and the dollar scale rests on two conventions (WAR = VORP x 2.7; replacement level costs the minimum).", "",
        f"## Top {n} bargains", "", *head, *rows(ranked.sort("surplus", descending=True).head(n)), "",
        f"## Top {n} overpays", "", *head, *rows(ranked.sort("surplus").head(n)), "",
    ]
    return "\n".join(lines)


def add_money(p: pl.DataFrame, teams: pl.DataFrame, cfg: Moneyball, games: int = 82
              ) -> tuple[pl.DataFrame, pl.DataFrame, float]:
    """Players + war, war_pace, value_usd, surplus; teams + team_value, team_surplus, payroll_per_win, ranks;
    and the market rate ($ per WAR)."""
    salary = _f(p, "salary")
    war, pace = war_pace(p, cfg, games)
    rate = market_rate(salary + np.nan_to_num(_f(p, "dead_salary")), pace, cfg)
    value = np.where(np.isnan(pace), np.nan, cfg.min_salary + np.maximum(pace, 0) * rate)
    p = p.with_columns(fseries("war", war), fseries("war_pace", pace), fseries("value_usd", value),
                       fseries("surplus", value - salary))
    if "payroll" not in teams.columns:
        return p, teams, rate
    tv = p.filter(pl.col("salary").is_not_null() & pl.col("value_usd").is_not_null()) \
        .group_by("team").agg(pl.col("value_usd").sum().alias("team_value"))
    teams = teams.drop("team_value", "team_surplus", "payroll_per_win", "payroll_rank", "surplus_rank",
                       strict=False).join(tv, on="team", how="left")
    tg = pl.col("games") if "games" in teams.columns else pl.lit(None)
    w = pl.col("w") if "w" in teams.columns else pl.lit(None)
    teams = teams.with_columns((pl.col("team_value") - pl.col("payroll")).alias("team_surplus"),
                               pl.when(w > 0).then(pl.col("payroll") * tg / games / w).alias("payroll_per_win"))
    teams = teams.with_columns(
        pl.col("payroll").rank("ordinal", descending=True).cast(pl.Int64).alias("payroll_rank"),
        pl.col("team_surplus").rank("ordinal", descending=True).cast(pl.Int64).alias("surplus_rank"))
    return p, teams, rate
