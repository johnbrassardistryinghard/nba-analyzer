"""reports/sim.md from `nba sim backtest` (model/sim_eval.py)."""

from __future__ import annotations

import datetime as dt

import polars as pl

from nba.config import GameRatings, SimV2, TeamOutlook


def _f(x, d: int = 4) -> str:
    return "—" if x is None else f"{x:.{d}f}"


def _pct(x) -> str:
    return "—" if x is None else f"{100 * x:.1f}%"


def _ret_note(cfg: SimV2) -> str:
    if not cfg.return_dates:
        return ""
    return (" (players ruled out stay out until ESPN expects them back"
            + ("; long-absent players are added back on their date)" if cfg.rejoin_absent else
               "; long-absent players are not added back)"))


def _table(df: pl.DataFrame, cols: list[tuple[str, str, str]]) -> list[str]:
    out = ["| " + " | ".join(h for _, h, _ in cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for r in df.iter_rows(named=True):
        cells = []
        for c, _, kind in cols:
            v = r.get(c)
            cells.append(str(v) if kind == "s" else _pct(v) if kind == "%" else _f(v, int(kind)))
        out.append("| " + " | ".join(cells) + " |")
    return out


def report(*, sum25: pl.DataFrame, joint: pl.DataFrame | None, sum26: pl.DataFrame, sum_ret: pl.DataFrame | None,
           pgrid: pl.DataFrame | None, best_drift: float, cfg: SimV2, gcfg: GameRatings, outlook: TeamOutlook,
           n25: int, first25: dt.date, last25: dt.date, first26: dt.date, last26: dt.date,
           ret_dates: list[dt.date]) -> str:
    cur25 = sum25.filter(pl.col("arm") == "drift 0").row(0, named=True)
    best25 = sum25.filter(pl.col("arm") == f"drift {best_drift:g}").row(0, named=True)
    cur26 = sum26.filter(pl.col("arm") == "drift 0").row(0, named=True)
    best26 = sum26.filter(pl.col("arm") == f"drift {best_drift:g}").row(0, named=True)
    wins = best26["crps"] < cur26["crps"] and best26["logloss"] < cur26["logloss"]
    L = ["# Season sim backtest (`nba sim backtest`)", "",
         f"Generated {dt.date.today()}. The season sim (src/nba/model/sim.py) had never been scored before S22. Every "
         "prediction below uses only data from before its date; arms share the ratings and the random numbers and "
         "differ only in the sim settings.", "",
         "## Settings now live (season.yaml `sim`)", "",
         f"- **drift {cfg.drift:g}** points per 100 per √day: each team's rating takes a weekly random walk, so a game "
         "in April is less certain than tomorrow's. Picked on 2025-26 (lowest final-wins CRPS), checked on 2026-27.",
         f"- **return dates {'on' if cfg.return_dates else 'off'}**{_ret_note(cfg)}.",
         f"- **preseason prior {'on' if gcfg.preseason_weight > 0 else 'off'}** (game_ratings.preseason_weight "
         f"{gcfg.preseason_weight:g}).",
         "- Unchanged: the starting uncertainty sd = game_margin_sd / √(games + regress_games) from weights.yaml "
         f"({outlook.game_margin_sd:g}, {outlook.regress_games}); see the grid below.", "",
         "Scores: **CRPS** (continuous ranked probability score) measures the whole simulated distribution of wins "
         "against what happened, in wins; lower is better. **80% range** is the share of outcomes inside the sim's "
         "10th–90th percentile (80% if calibrated). Log loss and Brier: lower is better.", "",
         f"## 2025-26: the rest of the season from {n25} dates ({first25} … {last25}, every "
         f"{cfg.backtest.every_days} days)", "",
         "Ratings: game results only (ratings.fit_ratings, opponent and recency adjusted; no prior, 2024-25 is not on "
         "file). Outcomes: final wins and the final standings (top 6 = playoffs, top 10 = play-in; NBA tiebreakers). "
         f"The NBA Cup final is excluded (it does not count). {cfg.backtest.sims:,} sims per date.", ""]
    L += _table(sum25, [("arm", "Arm", "s"), ("crps", "Wins CRPS", "3"), ("mae", "Wins MAE", "2"),
                        ("cover80", "80% range", "%"), ("brier6", "Top-6 Brier", "4"), ("ll6", "Top-6 log loss", "4"),
                        ("brier10", "Top-10 Brier", "4"), ("ll10", "Top-10 log loss", "4"),
                        ("seed_mae", "Seed MAE", "2")])
    L += ["", f"Drift {best_drift:g} has the lowest CRPS ({best25['crps']:.3f} vs {cur25['crps']:.3f} with no drift) "
          "and "
          f"brings the 80% range to {_pct(best25['cover80'])} (from {_pct(cur25['cover80'])}: the current sim is "
          f"overconfident about final records). It is also better on top-6 (log loss {best25['ll6']:.4f} vs "
          f"{cur25['ll6']:.4f}) but slightly worse on top-10 log loss ({best25['ll10']:.4f} vs {cur25['ll10']:.4f}) "
          f"and seed MAE ({best25['seed_mae']:.2f} vs {cur25['seed_mae']:.2f}).", ""]
    if joint is not None:
        L += ["### Starting uncertainty × drift (proposal only: weights.yaml is not changed)", "",
              "The starting sd is scaled by the factor shown (weights.yaml game_margin_sd); the best 8 by CRPS:", ""]
        L += _table(joint.sort("crps").head(8), [("arm", "Arm", "s"), ("crps", "Wins CRPS", "3"),
                                                 ("cover80", "80% range", "%"), ("ll6", "Top-6 log loss", "4"),
                                                 ("ll10", "Top-10 log loss", "4")])
        top = joint.sort("crps").row(0, named=True)
        L += ["", f"Best: {top['arm']} (CRPS {top['crps']:.3f}) against {best25['crps']:.3f} for drift "
              f"{best_drift:g} with today's starting sd: a difference of "
              f"{100 * (best25['crps'] - top['crps']) / best25['crps']:.1f}%. Doubling the starting sd and adding "
              "drift do nearly the same job on one season; drift is the one that grows with the horizon, so no "
              "change to weights.yaml is proposed.", ""]
    L += [f"## 2026-27: the games played since each date ({sum26['dates'][0]} start dates, {first26} … {last26})", "",
          "Ratings: the live blend (results + roster, season.yaml team_strength weights) rebuilt for each day from "
          "earlier games only (mRAPM refit on earlier stints, minutes from earlier box scores). Scored: each team's "
          "wins from that day to the last final game (CRPS, 80% range) and every game's P(home win) by days ahead. "
          "Caveat: the blend weights were fitted on this season's games (S19), the same for every arm.", ""]
    hcols = [c for c in sum26.columns if c.startswith("ll ")]
    L += _table(sum26, [("arm", "Arm", "s"), ("crps", "Window CRPS", "4"), ("cover80", "80% range", "%"),
                        ("logloss", "Log loss", "4"), ("brier", "Brier", "4")] + [(c, c[3:], "4") for c in hcols])
    ns = {c[2:]: int(sum26[c][0]) for c in sum26.columns if c.startswith("n ") and c != "n"}
    L += ["", "Games per horizon (over all start dates, overlapping): "
          + ", ".join(f"{k} {v:,}" for k, v in ns.items()) + ".", "",
          f"Out of sample, drift {best_drift:g} {'beats' if wins else 'does not beat'} no drift: window CRPS "
          f"{best26['crps']:.4f} vs {cur26['crps']:.4f}, log loss {best26['logloss']:.4f} vs {cur26['logloss']:.4f}, "
          f"Brier {best26['brier']:.4f} vs {cur26['brier']:.4f}; the gain grows with the horizon. Larger drifts "
          "score better still on 2026-27 (its windows are at most ~9 weeks), but 2025-26's whole-season test picks "
          f"{best_drift:g}.", ""]
    if sum_ret is not None:
        L += [f"## Return dates: {len(ret_dates)} days with a cached ESPN injury report ({ret_dates[0]} … "
              f"{ret_dates[-1]})", "",
              "ESPN gives every listed player an expected return date (a structured field; no news text is stored). "
              "Three ways to use it, against the same days without it. 'Outs until return': a player ruled out today "
              "is off his team's roster rating until that date. 'Absent rejoin': a player missing more than "
              "roster_days (so not in today's roster rating) is added back on that date. Small sample: the start dates "
              "overlap and share most games.", ""]
        cols = [("arm", "Arm", "s"), ("crps", "Window CRPS", "4"), ("logloss", "Log loss", "4"),
                ("brier", "Brier", "4")] + [(c, c[3:], "4") for c in sum_ret.columns if c.startswith("ll ")] + \
               [(c, c.replace("logloss ", "Log loss "), "4") for c in sum_ret.columns if c.startswith("logloss half")]
        L += _table(sum_ret.sort("arm"), cols)
        L += ["", "Only 'outs until return' wins, on both halves of the days. Adding long-absent players back loses on "
              "both (possible reasons, not tested: minutes restrictions on return, dates that slip, absences that were "
              "not injuries). "
              "The variant was chosen on these same days (one choice out of three, no fitted values).", ""]
    if pgrid is not None:
        cur = pgrid.filter((pl.col("carryover") == gcfg.carryover) & (pl.col("preseason") == 0)).row(0, named=True)
        tuned = pgrid.sort("ll_tune").row(0, named=True)
        L += ["## Preseason prior (opening roster + age curve)", "",
              "The game-results rating (M1) starts each season from a prior. Today: carryover × last season's final "
              "rating. Tested: + preseason_weight × the opening roster's strength (last season's RAPM o + d plus the "
              "age-curve change from win_drivers.yaml surplus.aging, weighted by last season's minutes per game; "
              "opening rosters = each player's team in his first game in the season's first "
              f"{gcfg.opening_roster_days} days). Walk-forward "
              f"M1 predictions of every 2026-27 game; weights picked on games before {gcfg.carryover_tune_until} "
              "(as the carry-over was), tested on the rest.", ""]
        L += _table(pgrid.sort("ll_tune").head(6).vstack(pl.DataFrame([cur])).unique(maintain_order=True),
                    [("carryover", "Last season", "2"), ("preseason", "Preseason", "2"),
                     ("ll_tune", "Log loss (tune)", "4"), ("ll_test", "Log loss (test)", "4"),
                     ("brier_test", "Brier (test)", "4"), ("ll_all", "Log loss (all)", "4")])
        verdict = "beats" if tuned["ll_test"] < cur["ll_test"] else "loses to"
        L += ["", f"The tuned pick (last season {tuned['carryover']:g}, preseason {tuned['preseason']:g}) helps the "
              f"opening weeks a lot (log loss {tuned['ll_tune']:.4f} vs {cur['ll_tune']:.4f}) but {verdict} today's "
              f"prior after them ({tuned['ll_test']:.4f} vs {cur['ll_test']:.4f}): the prior's weight does not fade "
              "fast enough once results arrive. It stays off; a prior that fades with games played is in BACKLOG.", ""]
    L += ["## Reproduce", "", "`uv run nba sim backtest` (about 4 min; `--no-grid` skips the proposal grid). Return "
          "dates need the local ESPN cache (data/raw/espn/<date>/), so that section runs on the PC only.", ""]
    return "\n".join(L)
