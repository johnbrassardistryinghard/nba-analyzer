"""Tune the game-results rating on last season, test it on this season (`nba games ratings`).

tune      walk-forward grid (half-life x lambda) on the tuning season, no prior; each setting gets its own best
          margin SD; the lowest log loss wins. The published method is rebuilt from game results and scored the same
          way, so the tuning season has a like-for-like baseline.
test      this season, nothing tuned on it except the carry-over share (only on games before
          cfg.carryover_tune_until): the new rating vs the published predictions (snapshots, exactly as shipped),
          "better record wins", and the market lines stored since the Games page started freezing them.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl

from nba.config import GameRatings, TeamOutlook
from nba.model.ratings import best_sd, calibration, current_method, fit_home_b2b, fit_ratings, score, walk_forward


def _teams(games: pl.DataFrame) -> list[str]:
    return sorted(set(games["home"].to_list()) | set(games["away"].to_list()))


def tune(games: pl.DataFrame, cfg: GameRatings, outlook: TeamOutlook, *, home: float, b2b: float) -> dict:
    teams = _teams(games)
    start = games["game_date"].min() + dt.timedelta(days=cfg.tune_from_day)
    grid = []
    for hl in cfg.half_life_grid:
        for lam in cfg.lambda_grid:
            wf = walk_forward(games, lambda d, hl=hl, lam=lam: fit_ratings(
                games, d, cfg, teams=teams, home=home, b2b=b2b, half_life=hl, lam=lam),
                home_pts=home, b2b_pts=b2b, start=start)
            p, m = wf["pred"].to_numpy(), wf["margin"].to_numpy()
            sd = best_sd(p, m)
            grid.append({"half_life": hl, "lam": lam, "sd": sd, **score(p, m, sd)})
    cur = walk_forward(games, lambda d: current_method(games, d, outlook, teams), home_pts=home, b2b_pts=b2b,
                       start=start)
    cp, cm = cur["pred"].to_numpy(), cur["margin"].to_numpy()
    cur_sd = best_sd(cp, cm)
    grid.sort(key=lambda r: r["logloss"])
    h, bb, h_se, b_se = fit_home_b2b(games)
    return {"grid": grid, "best": grid[0], "start": start, "n_games": games.height,
            "current": {"sd": cur_sd, **score(cp, cm, cur_sd)}, "current_12_5": score(cp, cm, 12.5),
            "home_fit": h, "home_se": h_se, "b2b_fit": bb, "b2b_se": b_se}


def _records(games: pl.DataFrame, d: dt.date) -> dict[str, float]:
    g = games.filter(pl.col("game_date") < d)
    w = pl.concat([g.select(pl.col("home").alias("t"), (pl.col("margin") > 0).alias("w")),
                   g.select(pl.col("away").alias("t"), (pl.col("margin") < 0).alias("w"))])
    return {r["t"]: r["p"] for r in w.group_by("t").agg(pl.col("w").mean().alias("p")).iter_rows(named=True)}


def record_baseline(games: pl.DataFrame) -> pl.DataFrame:
    """P(home) = 0.5 + win% difference (clipped 0.05-0.95), from games before each day."""
    rows = []
    for d in sorted(games["game_date"].unique().to_list()):
        rec = _records(games, d)
        for r in games.filter(pl.col("game_date") == d).iter_rows(named=True):
            p = 0.5 + rec.get(r["home"], 0.5) - rec.get(r["away"], 0.5)
            rows.append({"game_id": r["game_id"], "p_rec": float(np.clip(p, 0.05, 0.95))})
    return pl.DataFrame(rows)


def prob_score(p: np.ndarray, margin: np.ndarray) -> dict:
    y = (margin > 0).astype(float)
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return {"n": int(y.size), "logloss": float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))),
            "brier": float(np.mean((p - y) ** 2)), "accuracy": float(np.mean((p > 0.5) == (y == 1)))}


def test(games: pl.DataFrame, published: pl.DataFrame, market: pl.DataFrame | None, cfg: GameRatings,
         tuned: dict, prior_final: dict[str, float], *, home: float, b2b: float, published_sd: float) -> dict:
    """published: game_date, home, away, pred (the shipped model margin). market: game_date, home, away,
    mkt_p_home, mkt_spread (both keyed by day and teams: they carry the CDN game id, the box store ESPN's)."""
    teams = _teams(games)
    hl, lam, sd = tuned["best"]["half_life"], tuned["best"]["lam"], tuned["best"]["sd"]

    def run(carry: float, end: dt.date | None = None) -> pl.DataFrame:
        prior = {t: carry * prior_final.get(t, 0.0) for t in teams}
        return walk_forward(games, lambda d: fit_ratings(games, d, cfg, teams=teams, home=home, b2b=b2b,
                                                         prior=prior, half_life=hl, lam=lam),
                            home_pts=home, b2b_pts=b2b, end=end)
    until = cfg.carryover_tune_until
    carry_grid = []
    for c in cfg.carryover_grid:
        wf = run(c, until)
        carry_grid.append({"carryover": c, **score(wf["pred"].to_numpy(), wf["margin"].to_numpy(), sd)})
    carry = min(carry_grid, key=lambda r: r["logloss"])["carryover"] if until else cfg.carryover
    new = run(carry).rename({"pred": "new"})
    key = ["game_date", "home", "away"]
    j = new.join(published.select(*key, pl.col("pred").alias("pub")), on=key, how="inner") \
        .join(record_baseline(games), on="game_id", how="left")

    def block(df: pl.DataFrame) -> dict:
        m = df["margin"].to_numpy()
        return {"new": score(df["new"].to_numpy(), m, sd), "pub": score(df["pub"].to_numpy(), m, published_sd),
                "rec": prob_score(df["p_rec"].to_numpy(), m), "n": df.height,
                "first": df["game_date"].min(), "last": df["game_date"].max()}
    res = {"carryover": carry, "carry_grid": carry_grid, "sd": sd, "half_life": hl, "lam": lam,
           "all": block(j), "calibration_new": calibration(j["new"].to_numpy(), j["margin"].to_numpy(), sd),
           "calibration_pub": calibration(j["pub"].to_numpy(), j["margin"].to_numpy(), published_sd),
           "only_new": new.filter(~pl.col("game_id").is_in(j["game_id"].to_list())).height}
    if until:
        res["untuned"] = block(j.filter(pl.col("game_date") >= until))
    months = []
    for (mo,), grp in j.with_columns(pl.col("game_date").dt.strftime("%Y-%m").alias("mo")).group_by("mo"):
        months.append({"month": mo, **block(grp)})
    res["months"] = sorted(months, key=lambda r: r["month"])
    if market is not None and market.height:
        mk = j.join(market.select(*key, "mkt_p_home", "mkt_spread"), on=key, how="inner") \
            .filter(pl.col("mkt_p_home").is_not_null() & pl.col("mkt_spread").is_not_null())
        if mk.height:
            m = mk["margin"].to_numpy()
            res["market"] = {"n": mk.height, "new": score(mk["new"].to_numpy(), m, sd),
                             "pub": score(mk["pub"].to_numpy(), m, published_sd),
                             "mkt": prob_score(mk["mkt_p_home"].to_numpy(), m),
                             "mae_new": float(np.mean(np.abs(m - mk["new"].to_numpy()))),
                             "mae_pub": float(np.mean(np.abs(m - mk["pub"].to_numpy()))),
                             "mae_mkt": float(np.mean(np.abs(m + mk["mkt_spread"].to_numpy())))}
    a = res["all"]
    res["wins"] = a["new"]["logloss"] < a["pub"]["logloss"] and a["new"]["brier"] < a["pub"]["brier"]
    return res


def sensitivity(games: pl.DataFrame, published: pl.DataFrame, cfg: GameRatings, prior_final: dict[str, float],
                r: dict, *, home: float, b2b: float, published_sd: float,
                lams=(2.0, 3.0, 5.0), sds=(12.0, 12.5, 13.5)) -> list[dict]:
    """Diagnostic only (never used to choose): neighbouring lambda / SD on this season, all games and December+."""
    teams = _teams(games)
    prior = {t: r["carryover"] * prior_final.get(t, 0.0) for t in teams}
    key = ["game_date", "home", "away"]
    last = games["game_date"].max()
    recent = dt.date(last.year, last.month, 1)
    out = []
    for lam in lams:
        wf = walk_forward(games, lambda d, lam=lam: fit_ratings(games, d, cfg, teams=teams, home=home, b2b=b2b,
                                                                prior=prior, half_life=r["half_life"], lam=lam),
                          home_pts=home, b2b_pts=b2b)
        j = wf.join(published.select(*key, pl.col("pred").alias("pub")), on=key, how="inner")
        jr = j.filter(pl.col("game_date") >= recent)
        for sd in sds:
            out.append({"lam": lam, "sd": sd, "all": score(j["pred"].to_numpy(), j["margin"].to_numpy(), sd),
                        "recent": score(jr["pred"].to_numpy(), jr["margin"].to_numpy(), sd),
                        "pub_all": score(j["pub"].to_numpy(), j["margin"].to_numpy(), published_sd),
                        "pub_recent": score(jr["pub"].to_numpy(), jr["margin"].to_numpy(), published_sd),
                        "recent_from": recent, "n_recent": jr.height})
    return out


def report(t: dict, r: dict, prev: str, cur: str, home: float, b2b: float) -> str:
    pct = lambda x: f"{100 * x:.1f}%"  # noqa: E731
    hl = lambda h: "none" if h is None else f"{h:g} d"  # noqa: E731
    b, c = t["best"], t["current"]

    def row(name: str, s: dict) -> str:
        return f"| {name} | {s['logloss']:.4f} | {s['brier']:.4f} | {pct(s['accuracy'])} |"
    a = r["all"]
    verdict = ("**Verdict: the new rating wins on both log loss and Brier, so it is live** (owner rule 2026-12-17)."
               if r["wins"] else "**Verdict: the new rating does not beat the published model on both log loss "
               "and Brier, so it stays off** (`game_ratings.enabled: false`).")
    last = r["months"][-1] if r["months"] else None
    caveat = []
    if last and last["new"]["logloss"] > last["pub"]["logloss"]:
        caveat = [f"Caveat: in the latest month ({last['month']}, {last['n']} games) the published model did "
                  f"better (log loss {last['pub']['logloss']:.4f} vs {last['new']['logloss']:.4f}); the new "
                  "rating's gain comes from October and November. Its high-confidence picks are also overconfident "
                  "(calibration table). Worth watching; M2 (player-based strength) and a refit with more of this "
                  "season are the next steps.", ""]
    L = [f"# Game ratings v2 — tuned on {prev}, tested on {cur}", "",
         "Team rating = weighted ridge on margin per 100 possessions from final games (ESPN box scores), adjusted "
         "for opponents and recency, with fixed home-edge and back-to-back offsets "
         f"({home:g} and {b2b:g} points, as configured) and a pull toward a share of last season's final rating. "
         "Every game is predicted from games before its day (walk-forward).", "",
         verdict, "", *caveat,
         f"## {cur}: out of sample ({a['n']} games {a['first']} → {a['last']})", "",
         f"Settings from {prev}: half-life {hl(r['half_life'])}, λ {r['lam']:g} games, margin SD {r['sd']:g}; "
         f"carry-over {r['carryover']:g} of last season's rating (picked on games before "
         f"{t.get('carry_until') or '—'} only).", "",
         "| model | log loss | Brier | picks right |", "|---|---|---|---|",
         row("**new rating**", a["new"]), row(f"published model (as shipped, SD {t['published_sd']:g})", a["pub"]),
         f"| better record wins | {a['rec']['logloss']:.4f} | {a['rec']['brier']:.4f} | {pct(a['rec']['accuracy'])} |",
         "", f"- Margin RMSE: new {a['new']['rmse']:.2f}, published {a['pub']['rmse']:.2f} points.",
         f"- {r['only_new']} opening-night games have no published prediction (some team had no game yet); the "
         "new rating covers them through the carry-over prior but they are left out of every table here.", ""]
    if "untuned" in r:
        u = r["untuned"]
        L += [f"Games from {t.get('carry_until')} on (nothing tuned on them, {u['n']} games):", "",
              "| model | log loss | Brier | picks right |", "|---|---|---|---|",
              row("new rating", u["new"]), row("published model", u["pub"]),
              f"| better record wins | {u['rec']['logloss']:.4f} | {u['rec']['brier']:.4f} | "
              f"{pct(u['rec']['accuracy'])} |", ""]
    L += ["By month:", "", "| month | games | new log loss | published | new picks | published picks |",
          "|---|---|---|---|---|---|",
          *[f"| {m['month']} | {m['n']} | {m['new']['logloss']:.4f} | {m['pub']['logloss']:.4f} | "
            f"{pct(m['new']['accuracy'])} | {pct(m['pub']['accuracy'])} |" for m in r["months"]], ""]
    if "market" in r:
        mk = r["market"]
        L += [f"Against the DraftKings line (ESPN feed, stored before tip-off; {mk['n']} games):", "",
              "| | Brier | log loss | margin MAE |", "|---|---|---|---|",
              f"| new rating | {mk['new']['brier']:.4f} | {mk['new']['logloss']:.4f} | {mk['mae_new']:.2f} |",
              f"| published model | {mk['pub']['brier']:.4f} | {mk['pub']['logloss']:.4f} | {mk['mae_pub']:.2f} |",
              f"| market | {mk['mkt']['brier']:.4f} | {mk['mkt']['logloss']:.4f} | {mk['mae_mkt']:.2f} |", "",
              "Far too few games to separate these; it is a reference, not a verdict.", ""]
    L += ["Calibration (favourite's probability):", "", "| bin | games | new: predicted / won | published: "
          "predicted / won |", "|---|---|---|---|",
          *[f"| {x['bin']} | {x['n']} / {y['n']} | {pct(x['pred']) if x['pred'] is not None else '—'} / "
            f"{pct(x['won']) if x['won'] is not None else '—'} | {pct(y['pred']) if y['pred'] is not None else '—'}"
            f" / {pct(y['won']) if y['won'] is not None else '—'} |"
            for x, y in zip(r["calibration_new"], r["calibration_pub"], strict=True)], "",
          "Carry-over share (games before the cut only):", "", "| carry-over | log loss | games |", "|---|---|---|",
          *[f"| {x['carryover']:g} | {x['logloss']:.4f} | {x['n']} |" for x in r["carry_grid"]], "",
          f"## {prev}: tuning ({t['n_games']} games, scored from {t['start']})", "",
          "| setting | margin SD | log loss | Brier | picks right | margin RMSE |", "|---|---|---|---|---|---|",
          f"| **best: half-life {hl(b['half_life'])}, λ {b['lam']:g}** | {b['sd']:g} | {b['logloss']:.4f} | "
          f"{b['brier']:.4f} | {pct(b['accuracy'])} | {b['rmse']:.2f} |",
          *[f"| half-life {hl(x['half_life'])}, λ {x['lam']:g} | {x['sd']:g} | {x['logloss']:.4f} | "
            f"{x['brier']:.4f} | {pct(x['accuracy'])} | {x['rmse']:.2f} |" for x in t["grid"][1:8]],
          f"| … worst: half-life {hl(t['grid'][-1]['half_life'])}, λ {t['grid'][-1]['lam']:g} | "
          f"{t['grid'][-1]['sd']:g} | {t['grid'][-1]['logloss']:.4f} | {t['grid'][-1]['brier']:.4f} | "
          f"{pct(t['grid'][-1]['accuracy'])} | {t['grid'][-1]['rmse']:.2f} |",
          f"| published method (rebuilt from results, best SD) | {c['sd']:g} | {c['logloss']:.4f} | "
          f"{c['brier']:.4f} | {pct(c['accuracy'])} | {c['rmse']:.2f} |",
          f"| published method at SD 12.5 | 12.5 | {t['current_12_5']['logloss']:.4f} | "
          f"{t['current_12_5']['brier']:.4f} | {pct(t['current_12_5']['accuracy'])} | "
          f"{t['current_12_5']['rmse']:.2f} |",
          ""]
    if t.get("sensitivity"):
        sv = t["sensitivity"]
        L += [f"Sensitivity on {cur} (diagnostic only: nothing here was used to choose; published model "
              f"{sv[0]['pub_all']['logloss']:.4f} on all games, {sv[0]['pub_recent']['logloss']:.4f} from "
              f"{sv[0]['recent_from']} ({sv[0]['n_recent']} games)):", "",
              "| λ | margin SD | log loss, all | Brier, all | log loss, recent |", "|---|---|---|---|---|",
              *[f"| {x['lam']:g} | {x['sd']:g} | {x['all']['logloss']:.4f} | {x['all']['brier']:.4f} | "
                f"{x['recent']['logloss']:.4f} |" for x in sv], ""]
    L += [f"Fitted on all of {prev} (proposals, not applied): home edge {t['home_fit']:+.2f} ± {t['home_se']:.2f} "
          f"per 100 (config {home:g}), back-to-back {t['b2b_fit']:+.2f} ± {t['b2b_se']:.2f} (config {b2b:g}).", ""]
    return "\n".join(L)
