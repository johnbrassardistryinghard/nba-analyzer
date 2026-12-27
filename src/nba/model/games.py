"""Game-by-game odds: win probability, spread and total for one game, plus the walk-forward backtest.

For a game on date d, team state comes from the snapshot of date d (stats through d-1), so every number is pre-game.
  rating        = the season sim's team rating (net per 100, regressed to the mean + a little recent form)
  pace_g        = lg_pace + k_h (pace_h - lg_pace) + k_a (pace_a - lg_pace)        k = g / (g + def_regress_games)
  margin (home) = (rating_h + adj_h - rating_a - adj_a) * pace_g / 100 + home_court
                  - b2b_points * [home on the 2nd night of a back-to-back] + b2b_points * [away on it]
  P(home win)   = Phi(margin / margin_sd)          spread (home) = -margin
  total         = pace_g * (off_h + off_a) / 100,   off_h = lg + k_h (ortg_h - lg) + k_a (drtg_a - lg)
  points        = (total +/- margin) / 2
adj = absences: minus each missing player's value (trade machine: impact over replacement at his minutes)
times the share of team games he has played (the season rating already contains the games he missed); with
team_strength on, w_players x the change in roster strength without him (model/strength.py).
"""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import polars as pl

from nba.config import Games, TeamOutlook, TeamStrength, Trade
from nba.model.sim import team_ratings
from nba.model.trade import _value


def phi(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def team_inputs(teams: pl.DataFrame, outlook: TeamOutlook, cfg: Games) -> tuple[dict[str, dict], dict[str, float]]:
    """{team: {rating, k, ortg, drtg, pace, games}}, league {ortg, pace} (game-weighted means)."""
    t = teams.sort("team")
    rating, _ = team_ratings(t, outlook)
    g = t["games"].fill_null(0).to_numpy().astype(float)
    w = np.where(g > 0, g, 0.0)
    lg = {c: float(np.average(t[c].fill_null(0).to_numpy(), weights=w)) if w.sum() else
          float(t[c].fill_null(0).mean() or 0.0) for c in ("ortg", "pace")}
    out = {}
    for i, r in enumerate(t.iter_rows(named=True)):
        gi = float(r["games"] or 0)
        out[r["team"]] = {"rating": float(rating[i]), "k": gi / (gi + cfg.def_regress_games),
                          "ortg": r["ortg"] if r["ortg"] is not None else lg["ortg"],
                          "drtg": r["drtg"] if r["drtg"] is not None else lg["ortg"],
                          "pace": r["pace"] if r["pace"] is not None else lg["pace"], "games": gi}
    return out, lg


def game_line(h: dict, a: dict, lg: dict, cfg: Games, home_court: float, *, adj_h: float = 0.0,
              adj_a: float = 0.0, b2b_h: bool = False, b2b_a: bool = False, neutral: bool = False) -> dict:
    """One game from the two teams' inputs (see team_inputs). Returns margin, p_home, spread, total, pts."""
    pace = lg["pace"] + h["k"] * (h["pace"] - lg["pace"]) + a["k"] * (a["pace"] - lg["pace"])
    off_h = lg["ortg"] + h["k"] * (h["ortg"] - lg["ortg"]) + a["k"] * (a["drtg"] - lg["ortg"])
    off_a = lg["ortg"] + a["k"] * (a["ortg"] - lg["ortg"]) + h["k"] * (h["drtg"] - lg["ortg"])
    margin = (h["rating"] + adj_h - a["rating"] - adj_a) * pace / 100.0 + (0.0 if neutral else home_court)
    margin += cfg.b2b_points * (float(b2b_a) - float(b2b_h))
    total = pace * (off_h + off_a) / 100.0
    return {"margin": margin, "p_home": phi(margin / cfg.margin_sd), "spread": -margin, "total": total,
            "pts_home": (total + margin) / 2, "pts_away": (total - margin) / 2, "pace": pace}


def back_to_back(schedule: pl.DataFrame, date: dt.date) -> set[str]:
    """Teams that played the day before `date` (second night of a back-to-back)."""
    prev = schedule.filter(pl.col("game_date") == date - dt.timedelta(days=1))
    return set(prev["home"].to_list()) | set(prev["away"].to_list())


def match_injuries(players: pl.DataFrame, injuries: pl.DataFrame) -> pl.DataFrame:
    """ESPN injury rows -> player_key by normalized name (+ team); unmatched rows keep a null key."""
    from nba.clean.ids import normalize_name
    if injuries is None or injuries.height == 0:
        return pl.DataFrame(schema={"team": pl.Utf8, "name": pl.Utf8, "status": pl.Utf8, "player_key": pl.Utf8})
    norm = pl.col("name").map_elements(normalize_name, return_dtype=pl.Utf8)
    p = players.select("player_key", "team", norm.alias("_n"))
    inj = injuries.with_columns(norm.alias("_n"))
    on_team = inj.join(p, on=["_n", "team"], how="left")
    unique = p.group_by("_n").agg(pl.col("player_key").first().alias("_k"), pl.len().alias("_c")) \
        .filter(pl.col("_c") == 1).drop("_c")
    out = on_team.join(unique, on="_n", how="left").with_columns(
        pl.coalesce("player_key", "_k").alias("player_key"))
    extra = ["return_date"] if "return_date" in out.columns else []
    return out.select("team", "name", "status", "player_key", *extra)


def absence_adjust(players: pl.DataFrame, out_keys: list[str], teams_games: dict[str, float],
                   trade: Trade) -> tuple[dict[str, float], dict[str, float]]:
    """({team: rating change}, {player_key: his cost}) for players ruled out."""
    adj: dict[str, float] = {}
    cost: dict[str, float] = {}
    for r in players.filter(pl.col("player_key").is_in(out_keys)).iter_rows(named=True):
        tg = teams_games.get(r["team"]) or 0.0
        share = min(1.0, (r.get("gp") or 0) / tg) if tg else 0.0
        c = _value(r, trade) * share
        cost[r["player_key"]] = c
        adj[r["team"]] = adj.get(r["team"], 0.0) - c
    return adj, cost


def slate(date: dt.date, schedule: pl.DataFrame, teams: pl.DataFrame, players: pl.DataFrame,
          injuries: pl.DataFrame | None, lines: pl.DataFrame | None, outlook: TeamOutlook, cfg: Games,
          trade: Trade, *, roster: pl.DataFrame | None = None, strength: TeamStrength | None = None
          ) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Today's games with model lines (+ market line), and the injury list with each missing player's cost.
    With a strength roster (team_strength on) a missing player costs w_players x the change in roster strength
    (model/strength.py), else value x share of games played (absence_adjust)."""
    from nba.ingest.espn import implied_home
    T, lg = team_inputs(teams, outlook, cfg)
    day = schedule.filter(pl.col("game_date") == date).sort("game_id")
    b2b = back_to_back(schedule, date)
    inj = match_injuries(players, injuries)
    out_keys = inj.filter(pl.col("status").is_in(cfg.out_statuses) & pl.col("player_key").is_not_null())[
        "player_key"].to_list()
    if roster is not None and strength is not None:
        from nba.model.strength import strength_absences
        adj, cost = strength_absences(roster, out_keys, strength)
    else:
        adj, cost = absence_adjust(players, out_keys, {k: v["games"] for k, v in T.items()}, trade)
    inj = inj.with_columns(pl.col("player_key").replace_strict(cost, default=None, return_dtype=pl.Float64)
                           .alias("cost"), pl.col("status").is_in(cfg.out_statuses).alias("is_out"))
    mk = {(r["home"], r["away"]): r for r in (lines.iter_rows(named=True) if lines is not None else [])}
    rows = []
    for g in day.iter_rows(named=True):
        h, a = g["home"], g["away"]
        if h not in T or a not in T:
            continue
        ln = game_line(T[h], T[a], lg, cfg, outlook.home_court_points, adj_h=adj.get(h, 0.0),
                       adj_a=adj.get(a, 0.0), b2b_h=h in b2b, b2b_a=a in b2b)
        base = game_line(T[h], T[a], lg, cfg, outlook.home_court_points, b2b_h=h in b2b, b2b_a=a in b2b)
        m = mk.get((h, a), {})
        rows.append({"game_id": g["game_id"], "game_date": date, "home": h, "away": a,
                     "start": m.get("start"), "b2b_home": h in b2b, "b2b_away": a in b2b,
                     "adj_home": adj.get(h, 0.0), "adj_away": adj.get(a, 0.0),
                     "p_home": ln["p_home"], "spread": ln["spread"], "total": ln["total"],
                     "pts_home": ln["pts_home"], "pts_away": ln["pts_away"], "pace": ln["pace"],
                     "p_home_healthy": base["p_home"],
                     "provider": m.get("provider"), "mkt_spread": m.get("mkt_spread"), "mkt_total": m.get("mkt_total"),
                     "mkt_p_home": implied_home(m.get("ml_home"), m.get("ml_away"))})
    schema = {"game_date": pl.Date, "start": pl.Utf8, "provider": pl.Utf8, "mkt_spread": pl.Float64,
              "mkt_total": pl.Float64, "mkt_p_home": pl.Float64}
    games = pl.DataFrame(rows, schema_overrides=schema) if rows else pl.DataFrame()
    return games, inj


# ---------------------------------------------------------------- walk-forward backtest (nba games fit)

def backtest_games(team_snaps: dict[dt.date, pl.DataFrame], schedule: pl.DataFrame, outlook: TeamOutlook,
                   cfg: Games) -> pl.DataFrame:
    """Every final game on a date with a snapshot, predicted from that snapshot (stats through the day before).
    No injury information for past games: adj = 0."""
    fin = schedule.filter(pl.col("status") == 3)
    rows = []
    for d, teams in sorted(team_snaps.items()):
        day = fin.filter(pl.col("game_date") == d)
        if day.height == 0 or teams.height < 30 or teams["games"].fill_null(0).min() < 1:
            continue
        T, lg = team_inputs(teams, outlook, cfg)
        b2b = back_to_back(schedule, d)
        for g in day.iter_rows(named=True):
            h, a = g["home"], g["away"]
            if h not in T or a not in T:
                continue
            ln = game_line(T[h], T[a], lg, cfg, outlook.home_court_points)   # no b2b: it is fitted from residuals
            rows.append({"game_date": d, "home": h, "away": a, "margin_pred": ln["margin"],
                         "total_pred": ln["total"], "b2b_home": h in b2b, "b2b_away": a in b2b,
                         "margin": g["home_pts"] - g["away_pts"],
                         "total": g["home_pts"] + g["away_pts"],
                         "rec_home": _rec(teams, h), "rec_away": _rec(teams, a),
                         "lg_total": 2 * lg["pace"] * lg["ortg"] / 100,
                         "min_games": min(T[h]["games"], T[a]["games"])})
    return pl.DataFrame(rows) if rows else pl.DataFrame()


def _rec(teams: pl.DataFrame, t: str) -> float:
    r = teams.filter(pl.col("team") == t).row(0, named=True)
    g = (r["w"] or 0) + (r["l"] or 0)
    return (r["w"] or 0) / g if g else 0.5


def _logloss(p: np.ndarray, y: np.ndarray) -> float:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def evaluate_games(bt: pl.DataFrame, split: dt.date, cfg: Games) -> dict:
    """Score the configured model (margin_sd, b2b_points) on games from `split` on, against baselines; estimate
    the back-to-back effect and home residual on all games; show how the test log loss moves with margin_sd.
    Nothing here is tuned on the test games. Fitting margin_sd on this season's first half was tried and is
    unstable (log loss picked 7.8, the residual RMSE 17.6, depending on which early games are kept), so the
    standard 12.5-point game SD (also the season sim's) is used and the sensitivity table is reported instead."""
    te = bt.filter(pl.col("game_date") >= split)

    def b2b_x(df):
        return df["b2b_away"].cast(float).to_numpy() - df["b2b_home"].cast(float).to_numpy()

    x, resid = b2b_x(bt), bt["margin"].to_numpy() - bt["margin_pred"].to_numpy()
    xx = float((x * x).sum())
    b2b = float((x * resid).sum() / xx) if xx else 0.0
    b2b_se = float(np.std(resid - b2b * x) / math.sqrt(xx)) if xx else float("nan")

    m_te = te["margin_pred"].to_numpy() + cfg.b2b_points * b2b_x(te)
    y = (te["margin"].to_numpy() > 0).astype(float)
    p = np.array([phi(v / cfg.margin_sd) for v in m_te])
    p_rec = np.clip(0.5 + te["rec_home"].to_numpy() - te["rec_away"].to_numpy(), 0.05, 0.95)
    home_rate = float((bt.filter(pl.col("game_date") < split)["margin"].to_numpy() > 0).mean())
    slope = np.polyfit(m_te, te["margin"].to_numpy(), 1)
    res = {
        "n_all": bt.height, "n_test": te.height, "split": split, "first": bt["game_date"].min(),
        "last": bt["game_date"].max(), "margin_sd": cfg.margin_sd, "b2b_points": cfg.b2b_points,
        "b2b_est": b2b, "b2b_se": b2b_se, "b2b_games": int((x != 0).sum()),
        "home_resid": float(np.mean(resid)), "slope_test": float(slope[0]),
        "brier": float(np.mean((p - y) ** 2)), "logloss": _logloss(p, y), "accuracy": float(np.mean((p > 0.5) == y)),
        "brier_home": float(np.mean((home_rate - y) ** 2)), "logloss_home": _logloss(np.full_like(y, home_rate), y),
        "accuracy_home": float(np.mean(y == 1.0)), "home_rate": home_rate,
        "brier_rec": float(np.mean((p_rec - y) ** 2)), "logloss_rec": _logloss(p_rec, y),
        "accuracy_rec": float(np.mean((p_rec > 0.5) == y)),
        "margin_rmse": float(np.sqrt(np.mean((te["margin"].to_numpy() - m_te) ** 2))),
        "margin_rmse_zero": float(np.sqrt(np.mean(te["margin"].to_numpy() ** 2))),
        "total_mae": float(np.mean(np.abs(te["total"].to_numpy() - te["total_pred"].to_numpy()))),
        "total_mae_lg": float(np.mean(np.abs(te["total"].to_numpy() - te["lg_total"].to_numpy()))),
        "total_bias": float(np.mean(te["total"].to_numpy() - te["total_pred"].to_numpy())),
        "sd_sensitivity": [{"sd": sd, "logloss": _logloss(np.array([phi(v / sd) for v in m_te]), y)}
                           for sd in (9.0, 10.5, 12.0, 12.5, 13.0, 14.5, 16.0)],
    }
    bins = [(0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 1.01)]
    fav_p = np.maximum(p, 1 - p)
    fav_won = np.where(p >= 0.5, y, 1 - y)
    res["calibration"] = []
    for lo, hi in bins:
        sel = (fav_p >= lo) & (fav_p < hi)
        res["calibration"].append({"bin": f"{lo:.0%}–{min(hi, 1):.0%}", "n": int(sel.sum()),
                                   "pred": float(fav_p[sel].mean()) if sel.any() else None,
                                   "won": float(fav_won[sel].mean()) if sel.any() else None})
    return res


def track_record(stored: pl.DataFrame, schedule: pl.DataFrame) -> dict | None:
    """Live record of stored pre-game predictions (snapshots/<date>/games.parquet) against final scores."""
    if stored is None or stored.height == 0:
        return None
    fin = schedule.filter(pl.col("status") == 3).select(
        "game_id", (pl.col("home_pts") - pl.col("away_pts")).alias("margin"),
        (pl.col("home_pts") + pl.col("away_pts")).alias("total_act"))
    j = stored.join(fin, on="game_id", how="inner")
    if j.height == 0:
        return {"n": 0}
    y = (j["margin"] > 0).cast(float).to_numpy()
    p = j["p_home"].to_numpy()
    out = {"n": j.height, "first": str(j["game_date"].min()), "brier": float(np.mean((p - y) ** 2)),
           "accuracy": float(np.mean((p > 0.5) == y)),
           "margin_mae": float(np.mean(np.abs(j["margin"].to_numpy() + j["spread"].to_numpy()))),
           "total_mae": float(np.mean(np.abs(j["total_act"].to_numpy() - j["total"].to_numpy())))}
    m = j.filter(pl.col("mkt_spread").is_not_null() & pl.col("mkt_total").is_not_null())
    if m.height:
        err_mod = (m["margin"] + m["spread"]).abs().to_numpy()
        err_mkt = (m["margin"] + m["mkt_spread"]).abs().to_numpy()
        terr_mod = (m["total_act"] - m["total"]).abs().to_numpy()
        terr_mkt = (m["total_act"] - m["mkt_total"]).abs().to_numpy()
        out["market"] = {"n": m.height, "spread_closer": int((err_mod < err_mkt).sum()),
                         "spread_mkt_closer": int((err_mkt < err_mod).sum()),
                         "total_closer": int((terr_mod < terr_mkt).sum()),
                         "total_mkt_closer": int((terr_mkt < terr_mod).sum()),
                         "margin_mae_mkt": float(err_mkt.mean()), "margin_mae": float(err_mod.mean()),
                         "total_mae_mkt": float(terr_mkt.mean()), "total_mae": float(terr_mod.mean())}
        mp = m.filter(pl.col("mkt_p_home").is_not_null())
        if mp.height:
            yy = (mp["margin"] > 0).cast(float).to_numpy()
            out["market"]["brier_mkt"] = float(np.mean((mp["mkt_p_home"].to_numpy() - yy) ** 2))
            out["market"]["brier"] = float(np.mean((mp["p_home"].to_numpy() - yy) ** 2))
            out["market"]["n_ml"] = mp.height
    return out


def games_report(g: dict, pr: dict | None, grid: list[dict] | None) -> str:
    """reports/games.md: out-of-sample game odds and player props."""
    pct = lambda x: f"{100 * x:.1f}%"  # noqa: E731
    L = ["# Games page — out-of-sample check (game odds and player props)", "",
         f"## Game odds: {g['n_all']} games {g['first']} → {g['last']}, "
         f"scored on the {g['n_test']} from {g['split']}", "",
         "Each game is predicted from the snapshot of its own date (stats through the night before). No injury "
         "information exists for past games, so these numbers are for full-strength teams; the live page also "
         "removes players ruled out on ESPN's injury report.", "",
         "| model | Brier | log loss | picks right |", "|---|---|---|---|",
         f"| **model** (Φ(margin / {g['margin_sd']}), b2b {g['b2b_points']}) | **{g['brier']:.3f}** | "
         f"**{g['logloss']:.3f}** | {pct(g['accuracy'])} |",
         f"| better record wins (0.5 + win% difference) | {g['brier_rec']:.3f} | {g['logloss_rec']:.3f} | "
         f"{pct(g['accuracy_rec'])} |",
         f"| home team, at the first-half home win rate ({pct(g['home_rate'])}) | {g['brier_home']:.3f} | "
         f"{g['logloss_home']:.3f} | {pct(g['accuracy_home'])} |", "",
         f"- Margin: RMSE **{g['margin_rmse']:.2f}** points vs {g['margin_rmse_zero']:.2f} for \"pick'em\"; "
         f"actual vs predicted margin slope {g['slope_test']:.2f} (1 = the spread is the right size).",
         f"- Total: MAE **{g['total_mae']:.1f}** points vs {g['total_mae_lg']:.1f} for the league-average total "
         f"(bias {g['total_bias']:+.1f}). Totals carry little signal beyond the league average.",
         f"- Back-to-back: this season's estimate {g['b2b_est']:+.1f} ± {g['b2b_se']:.1f} points "
         f"({g['b2b_games']} games with one team on a second night); config keeps {g['b2b_points']}.",
         f"- Home court: home teams did {g['home_resid']:+.1f} points per game worse than the model's home edge "
         "(weights.yaml `home_court_points`; owner-approved, not changed: one season's half is noisy).", "",
         "Margin SD sensitivity (test-half log loss; the SD was not fitted: this season's first half is too small "
         "and gave 7.8 or 17.6 depending on the method):", "",
         "| SD | " + " | ".join(f"{x['sd']:g}" for x in g["sd_sensitivity"]) + " |",
         "|---|" + "---|" * len(g["sd_sensitivity"]),
         "| log loss | " + " | ".join(f"{x['logloss']:.4f}" for x in g["sd_sensitivity"]) + " |", "",
         "Calibration (favourite's probability, test half):", "",
         "| bin | games | predicted | favourite won |", "|---|---|---|---|",
         *[f"| {c['bin']} | {c['n']} | {pct(c['pred']) if c['pred'] is not None else '—'} | "
           f"{pct(c['won']) if c['won'] is not None else '—'} |" for c in g["calibration"]], ""]
    if pr:
        L += [f"## Player props: walk-forward from the game log, scored from {pr['split']} "
              f"({pr['n_test']} player-games)", "",
              "Each player-game is predicted from the player's earlier games only (games he played). The "
              "baseline is his season average to date; the 'line' for the over/under check is that average as "
              "x.5, a stand-in for a sportsbook line (none are available for past games).", "",
              "| stat | MAE model | MAE season avg | 80% range covers | Brier P(over) | Brier 50/50 | "
              "dispersion |", "|---|---|---|---|---|---|---|",
              *[f"| {s.upper()} | {v['mae']:.2f} | {v['mae_avg']:.2f} | {pct(v['coverage'])} | {v['brier']:.3f} | "
                f"{v['brier_half']:.3f} | {pr['dispersion'][s]:.2f} |" for s, v in pr["stats"].items()], "",
              "Honest reading: from box scores alone the projection is about as good as the season average "
              "(a fraction of a percent better). The real edge on props is minutes and news (who sits, "
              "who starts), which the page handles only through ESPN's injury statuses. Ranges cover a bit more "
              "than 80% because counts are whole numbers.", ""]
        p = pr["stats"]["pts"]["calibration"]
        L += ["PTS calibration (P(over the season-average line)):", "",
              "| bin | n | predicted | went over |", "|---|---|---|---|",
              *[f"| {b['bin']} | {b['n']} | {pct(b['pred']) if b['pred'] is not None else '—'} | "
                f"{pct(b['hit']) if b['hit'] is not None else '—'} |" for b in p], ""]
    if grid:
        L += ["Settings grid (MAE ratio vs season average, mean over PTS/REB/AST/3PM; chosen on the train half):",
              "", "| minutes half-life | rate half-life | rate k (min) | opp defense | train | test |",
              "|---|---|---|---|---|---|",
              *[f"| {x['minutes_halflife']} | {x['rate_halflife']} | {x['rate_k_min']} | "
                f"{'yes' if x['opp_defense'] else 'no'} | {x['train']:.4f} | {x['test']:.4f} |" for x in grid[:8]],
              f"| … worst | | | | {grid[-1]['train']:.4f} | {grid[-1]['test']:.4f} |", ""]
    return "\n".join(L)
