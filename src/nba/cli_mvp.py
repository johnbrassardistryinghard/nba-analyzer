"""`nba mvp ...`: fit the MVP voter model on past ballots and explain where our ranking differed."""

from __future__ import annotations

import datetime as dt

import typer
from rich.console import Console
from rich.table import Table

mvp_app = typer.Typer(help="MVP voter model: fit on real ballots, diagnose past misses.", no_args_is_help=True)
console = Console()


@mvp_app.command("fit")
def fit(first: int = typer.Option(2017, help="First season start year."),
        last: int = typer.Option(None, help="Last completed season start year (default: last season).")) -> None:
    """Fit on BBRef vote shares (leave-one-season-out CV), write config/mvp_model.yaml and
    reports/mvp_diagnostics.md."""
    import numpy as np

    from nba import paths
    from nba.config import load_season
    from nba.history import awards_voting
    from nba.model import mvp
    from nba.validate.backtest import load_seasons
    last = last or load_season().first_game_date.year - 1
    data = load_seasons(first, last)
    seasons = []
    for y, sd in data.items():
        cand = mvp.candidates(sd.players, sd.teams, season_start=y,
                              season_games=int(sd.teams["games"].max() or 82))
        seasons.append(mvp.label_season(y, cand, awards_voting(y)))
    missing = [s.year for s in seasons if s.winner < 0]
    if missing:
        console.print(f"[yellow]actual winner not among candidates in: {missing}")
    beta, cv = mvp.evaluate(seasons)
    mvp.save_model(beta, cv, [s.year for s in seasons])

    t = Table(title=f"MVP voter model — leave-one-season-out (lambda={cv.lam}, T={cv.T:.2f})")
    for c in ("season", "actual", "voter model", "P(actual)", "who deserves it"):
        t.add_column(c)
    for r in cv.by_season:
        t.add_row(r["season"], r["actual"], ("[green]" if r["hit"] else "[red]") + r["model"],
                  f"{100 * r['model_p_actual']:.0f}%" if r["model_p_actual"] is not None else "—",
                  ("[green]" if r["baseline_hit"] else "") + r["deserves"])
    console.print(t)
    n = len(cv.by_season)
    console.print(f"Voter model: winner {cv.winner_hits}/{n}, top-5 overlap {cv.top5_overlap:.2f} | "
                  f"'who deserves it': winner {cv.baseline_hits}/{n}, top-5 overlap {cv.baseline_top5:.2f}")

    lines = [f"# MVP diagnostics — {dt.date.today()}", "",
             "Why our 'who deserves it' ranking (70% Best Player + 30% Most Valuable) and the real MVP vote differ,",
             "and how well a voter model fitted to real ballots predicts the winner. All results are",
             "leave-one-season-out: each season is predicted by a model that never saw it. (The feature set",
             "itself was chosen among three candidates on these same seasons, so treat the numbers as slightly",
             "optimistic.)", "",
             "## Summary", "", "| | winner hits | top-5 overlap |", "|---|---|---|",
             f"| Voter model | {cv.winner_hits}/{n} | {cv.top5_overlap:.2f} |",
             f"| Who deserves it | {cv.baseline_hits}/{n} | {cv.baseline_top5:.2f} |", "",
             "## What voters reward (coefficients on within-season z-scores)", "",
             "| feature | weight |", "|---|---|"]
    for f, b in sorted(zip(mvp.FEATURES, beta, strict=True), key=lambda x: -abs(x[1])):
        lines.append(f"| {mvp.LABELS[f]} | {b:+.2f} |")
    lines += ["", "Positive = more of it raises a candidate's vote share, holding the rest equal. Features are",
              "correlated (Best Player, BPM and VORP overlap), so read the group, not one coefficient.", "",
              "## Season by season", "", "| season | actual | voter model | P(actual) | who deserves it |",
              "|---|---|---|---|---|"]
    for r in cv.by_season:
        pa = f"{100 * r['model_p_actual']:.0f}%" if r["model_p_actual"] is not None else "—"
        lines.append(f"| {r['season']} | {r['actual']} | {r['model']}{' ✓' if r['hit'] else ''} | {pa} | "
                     f"{r['deserves']}{' ✓' if r['baseline_hit'] else ''} |")
    lines += ["", "## Each season explained", ""]
    lines += [mvp.explain_season(s, beta) for s in seasons]
    out = paths.root() / "reports" / "mvp_diagnostics.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    console.print(f"model → {mvp.model_path()}\nreport → {out}")
    _ = np
