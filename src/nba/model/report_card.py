"""Report card: the predictions frozen before tip-off (snapshots/<date>/{games,props}.parquet) graded against the
ESPN box store, plus the per-game context (form, season series) shown on game previews.

Picks (one row per game, the prediction stored on the game's own day):
  pick_ok     = (final margin > 0) == (p_home >= 0.5)
  margin_err  = |margin + spread|            (spread is home-relative: -margin)
  vs market   = the side the model prefers when |model margin - market margin| >= ats_min_edge, graded against the
                market spread: win if that side covers, push on an exact line.
Props (one row per stored player prop whose game is final; players who did not take the floor are counted, not
graded): MAE vs the stored season average, share inside the stored central range, and P(over the page's default
line floor(avg) + 0.5) from the negative binomial with the configured dispersion.
"""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import polars as pl

from nba.model.props import ALL, p_over

ATS_MIN_EDGE = 0.5
PICK_BINS = [(0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 1.01)]
PROP_BINS = [(0.0, 0.35), (0.35, 0.45), (0.45, 0.55), (0.55, 0.65), (0.65, 1.01)]


def _logloss(p: np.ndarray, y: np.ndarray) -> float:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def finals(box_teams: pl.DataFrame) -> pl.DataFrame:
    """game_id, game_date, home, away, home_pts, away_pts for every final game in the box store."""
    if box_teams is None or box_teams.height == 0:
        return pl.DataFrame(schema={"game_id": pl.Utf8, "game_date": pl.Date, "home": pl.Utf8, "away": pl.Utf8,
                                    "home_pts": pl.Int64, "away_pts": pl.Int64})
    return box_teams.filter(pl.col("home")).select(
        "game_id", "game_date", pl.col("team").alias("home"), pl.col("opp").alias("away"),
        pl.col("pts").cast(pl.Int64).alias("home_pts"), pl.col("opp_pts").cast(pl.Int64).alias("away_pts"))


def own_day(stored: pl.DataFrame) -> pl.DataFrame:
    """Stored predictions made on the game's own day (one per game; a later snapshot never re-predicts)."""
    if stored is None or stored.height == 0:
        return pl.DataFrame()
    s = stored
    if "snapshot_date" in s.columns:
        s = s.filter(pl.col("snapshot_date") == pl.col("game_date"))
    return s.unique("game_id", keep="last", maintain_order=True)


def ats_result(margin: float, spread: float, mkt_spread: float | None, min_edge: float = ATS_MIN_EDGE
               ) -> tuple[str | None, str | None]:
    """(side the model prefers vs the market line: 'home'/'away' or None, result 'W'/'L'/'P' or None).
    Spreads are home-relative (home -5.5 = -5.5)."""
    if mkt_spread is None or (isinstance(mkt_spread, float) and math.isnan(mkt_spread)):
        return None, None
    edge = (-spread) - (-mkt_spread)            # model home margin minus market home margin
    if abs(edge) < min_edge:
        return None, None
    side = "home" if edge > 0 else "away"
    cover = margin + mkt_spread                  # > 0: home covered
    if cover == 0:
        return side, "P"
    return side, "W" if (cover > 0) == (side == "home") else "L"


def grade_picks(stored: pl.DataFrame, box_teams: pl.DataFrame, min_edge: float = ATS_MIN_EDGE) -> pl.DataFrame:
    """One row per final game with a stored own-day prediction."""
    s = own_day(stored)
    f = finals(box_teams)
    if s.height == 0 or f.height == 0:
        return pl.DataFrame()
    for c in ("mkt_spread", "mkt_total", "mkt_p_home"):
        if c not in s.columns:
            s = s.with_columns(pl.lit(None, dtype=pl.Float64).alias(c))
    j = s.select("game_id", "p_home", "spread", "total", "mkt_spread", "mkt_total", "mkt_p_home") \
        .join(f, on="game_id", how="inner").sort(["game_date", "game_id"])
    rows = []
    for r in j.iter_rows(named=True):
        margin = r["home_pts"] - r["away_pts"]
        side, res = ats_result(margin, r["spread"], r["mkt_spread"], min_edge)
        rows.append({**r, "margin": margin, "total_act": r["home_pts"] + r["away_pts"],
                     "fav": r["home"] if r["p_home"] >= 0.5 else r["away"],
                     "pick_ok": (margin > 0) == (r["p_home"] >= 0.5),
                     "margin_err": abs(margin + r["spread"]), "total_err": abs(r["home_pts"] + r["away_pts"]
                                                                               - r["total"]),
                     "mkt_err": None if r["mkt_spread"] is None else abs(margin + r["mkt_spread"]),
                     "ats_side": side, "ats": res})
    return pl.DataFrame(rows, schema_overrides={"mkt_spread": pl.Float64, "mkt_total": pl.Float64,
                                                "mkt_p_home": pl.Float64, "mkt_err": pl.Float64,
                                                "ats_side": pl.Utf8, "ats": pl.Utf8})


def summarize_picks(rows: pl.DataFrame) -> dict | None:
    if rows is None or rows.height == 0:
        return None
    y = (rows["margin"] > 0).cast(float).to_numpy()
    p = rows["p_home"].to_numpy()
    out = {"n": rows.height, "first": rows["game_date"].min(), "last": rows["game_date"].max(),
           "accuracy": float(np.mean((p >= 0.5) == (y == 1))), "brier": float(np.mean((p - y) ** 2)),
           "logloss": _logloss(p, y), "margin_mae": float(rows["margin_err"].mean()),
           "total_mae": float(rows["total_err"].mean()),
           "total_bias": float((rows["total_act"] - rows["total"]).mean())}
    m = rows.filter(pl.col("mkt_spread").is_not_null())
    if m.height:
        e_mod, e_mkt = m["margin_err"].to_numpy(), m["mkt_err"].to_numpy()
        mk = {"n": m.height, "margin_mae": float(e_mod.mean()), "margin_mae_mkt": float(e_mkt.mean()),
              "closer": int((e_mod < e_mkt).sum()), "mkt_closer": int((e_mkt < e_mod).sum())}
        mt = m.filter(pl.col("mkt_total").is_not_null())
        if mt.height:
            mk["total_mae"] = float(mt["total_err"].mean())
            mk["total_mae_mkt"] = float((mt["total_act"] - mt["mkt_total"]).abs().mean())
        a = m.filter(pl.col("ats").is_not_null())
        mk["ats"] = {"w": int((a["ats"] == "W").sum()), "l": int((a["ats"] == "L").sum()),
                     "p": int((a["ats"] == "P").sum()), "skipped": m.height - a.height}
        ml = m.filter(pl.col("mkt_p_home").is_not_null())
        if ml.height:
            yy = (ml["margin"] > 0).cast(float).to_numpy()
            pm, pp = ml["mkt_p_home"].to_numpy(), ml["p_home"].to_numpy()
            mk.update({"n_ml": ml.height, "brier": float(np.mean((pp - yy) ** 2)),
                       "brier_mkt": float(np.mean((pm - yy) ** 2)), "logloss": _logloss(pp, yy),
                       "logloss_mkt": _logloss(pm, yy)})
        out["market"] = mk
    fav_p, fav_won = np.maximum(p, 1 - p), np.where(p >= 0.5, y, 1 - y)
    out["calibration"] = []
    for lo, hi in PICK_BINS:
        sel = (fav_p >= lo) & (fav_p < hi)
        out["calibration"].append({"bin": f"{lo:.0%}–{min(hi, 1):.0%}", "n": int(sel.sum()),
                                   "pred": float(fav_p[sel].mean()) if sel.any() else None,
                                   "won": float(fav_won[sel].mean()) if sel.any() else None})
    out["by_day"] = [{"date": d, "n": g.height, "right": int(g["pick_ok"].sum()),
                      "brier": float(np.mean((g["p_home"].to_numpy() - (g["margin"] > 0).cast(float).to_numpy()) ** 2))}
                     for (d,), g in rows.group_by("game_date", maintain_order=True)]
    out["by_day"].sort(key=lambda x: x["date"], reverse=True)
    return out


# ---------------------------------------------------------------- props

def prop_rows(stored_props: pl.DataFrame, box_players: pl.DataFrame, box_teams: pl.DataFrame) -> pl.DataFrame:
    """Stored props whose game is final, with the actual line (act_<stat>) and `played` (took the floor)."""
    if stored_props is None or stored_props.height == 0 or box_players is None or box_players.height == 0:
        return pl.DataFrame()
    done = set(finals(box_teams)["game_id"].to_list())
    pr = stored_props.filter(pl.col("game_id").is_in(list(done)))
    if "snapshot_date" in pr.columns:
        pr = pr.sort("snapshot_date").unique(["player_id", "game_id"], keep="first", maintain_order=True)
    b = box_players.filter(pl.col("player_id").is_not_null()).select(
        "player_id", "game_id", pl.lit(True).alias("in_box"),
        (~pl.col("dnp").fill_null(False) & (pl.col("min").fill_null(0) > 0)).alias("played"),
        *[pl.col(s).alias(f"act_{s}") for s in ("pts", "reb", "ast", "fg3m")]
    ).unique(["player_id", "game_id"]).with_columns(
        (pl.col("act_pts") + pl.col("act_reb") + pl.col("act_ast")).alias("act_pra"))
    return pr.join(b, on=["player_id", "game_id"], how="left").with_columns(
        pl.col("played").fill_null(False), pl.col("in_box").fill_null(False))


def summarize_props(rows: pl.DataFrame, dispersion: dict[str, float]) -> dict | None:
    if rows is None or rows.height == 0:
        return None
    played = rows.filter(pl.col("played"))
    sat = rows.filter(~pl.col("played"))
    out = {"n_props": rows.height, "n": played.height, "n_dnp": sat.height,
           "n_dnp_box": int(sat["in_box"].sum()) if "in_box" in sat.columns else sat.height,
           "min_dnp": float(sat["min"].mean()) if sat.height and "min" in sat.columns else None,
           "min_played": float(played["min"].mean()) if played.height and "min" in played.columns else None,
           "stats": {}}
    for s in ALL:
        d = played.filter(pl.col(s).is_not_null() & pl.col(f"act_{s}").is_not_null())
        if d.height == 0:
            continue
        mu, y = d[s].to_numpy().astype(float), d[f"act_{s}"].to_numpy().astype(float)
        st = {"n": d.height, "mae": float(np.mean(np.abs(y - mu))), "bias": float(np.mean(y - mu))}
        if f"{s}_lo" in d.columns:
            lo, hi = d[f"{s}_lo"].to_numpy().astype(float), d[f"{s}_hi"].to_numpy().astype(float)
            st["coverage"] = float(np.mean((y >= lo) & (y <= hi)))
        da = d.filter(pl.col(f"avg_{s}").is_not_null()) if f"avg_{s}" in d.columns else d.head(0)
        if da.height:
            mu_a, y_a, avg = (da[s].to_numpy().astype(float), da[f"act_{s}"].to_numpy().astype(float),
                              da[f"avg_{s}"].to_numpy().astype(float))
            line = np.floor(avg) + 0.5
            p = np.array([p_over(ln, m, dispersion.get(s, 1.0)) for ln, m in zip(line, mu_a, strict=True)])
            over = (y_a > line).astype(float)
            bins = []
            for a, b in PROP_BINS:
                sel = (p >= a) & (p < b)
                bins.append({"bin": f"{a:.0%}–{min(b, 1):.0%}", "n": int(sel.sum()),
                             "pred": float(p[sel].mean()) if sel.any() else None,
                             "hit": float(over[sel].mean()) if sel.any() else None})
            st.update({"n_line": da.height, "mae_avg": float(np.mean(np.abs(y_a - avg))),
                       "brier": float(np.mean((p - over) ** 2)), "brier_half": float(np.mean((0.5 - over) ** 2)),
                       "over_rate": float(over.mean()), "calibration": bins})
        out["stats"][s] = st
    return out


# ---------------------------------------------------------------- game context (previews)

def team_form(box_teams: pl.DataFrame, team: str, before: dt.date, n: int) -> dict:
    """A team's last n results before `before` (newest first) with record and average margin."""
    g = box_teams.filter((pl.col("team") == team) & (pl.col("game_date") < before)) \
        .sort(["game_date", "game_id"], descending=True).head(n)
    games = [{"date": r["game_date"], "opp": r["opp"], "home": bool(r["home"]), "pts": int(r["pts"]),
              "opp_pts": int(r["opp_pts"]), "win": r["pts"] > r["opp_pts"]} for r in g.iter_rows(named=True)]
    w = sum(x["win"] for x in games)
    return {"games": games, "w": w, "l": len(games) - w,
            "margin": float(np.mean([x["pts"] - x["opp_pts"] for x in games])) if games else None}


def season_series(box_teams: pl.DataFrame, home: str, away: str, through: dt.date) -> list[dict]:
    """Meetings this season on/before `through` (the game itself counts once final), oldest first, from the home
    team's side of the box store."""
    g = box_teams.filter((pl.col("team") == home) & (pl.col("opp") == away) & (pl.col("game_date") <= through)) \
        .sort(["game_date", "game_id"])
    return [{"game_id": r["game_id"], "date": r["game_date"], "home_team": home if r["home"] else away,
             "pts": int(r["pts"]), "opp_pts": int(r["opp_pts"]), "win": r["pts"] > r["opp_pts"]}
            for r in g.iter_rows(named=True)]


# ---------------------------------------------------------------- report (nba games card)

def coin_range(n: int) -> str:
    """Central 95% range of a fair coin's win rate over n trials (normal approximation)."""
    if n <= 0:
        return "—"
    h = 1.96 * math.sqrt(0.25 / n)
    return f"{100 * max(0.0, 0.5 - h):.0f}% and {100 * min(1.0, 0.5 + h):.0f}%"


def report(picks: dict | None, props: dict | None, today: dt.date) -> str:
    pct = lambda x: "—" if x is None else f"{100 * x:.1f}%"  # noqa: E731
    L = ["# Report card: stored picks and props graded against the box scores", "",
         f"Built {today}. Every prediction here was frozen before tip-off (snapshots/<date>/games.parquet and "
         "props.parquet) and is graded against the ESPN box store. Nothing is refitted from these games.", ""]
    if not picks:
        L += ["No graded games yet.", ""]
    else:
        L += [f"## Picks: {picks['n']} games, {picks['first']} → {picks['last']}", "",
              "| measure | value |", "|---|---|",
              f"| picks right | {pct(picks['accuracy'])} |", f"| Brier | {picks['brier']:.4f} |",
              f"| log loss | {picks['logloss']:.4f} |", f"| margin MAE | {picks['margin_mae']:.2f} |",
              f"| total MAE | {picks['total_mae']:.2f} (bias {picks['total_bias']:+.1f}) |", ""]
        m = picks.get("market")
        if m:
            a = m["ats"]
            L += [f"### Against the market ({m['n']} games with a stored line)", "",
                  f"- Margin MAE: model {m['margin_mae']:.2f} vs market {m['margin_mae_mkt']:.2f}; model closer in "
                  f"{m['closer']}, market closer in {m['mkt_closer']}."]
            if "total_mae" in m:
                L.append(f"- Total MAE: model {m['total_mae']:.2f} vs market {m['total_mae_mkt']:.2f}.")
            if "n_ml" in m:
                L.append(f"- Win probability on {m['n_ml']} games with a moneyline: Brier {m['brier']:.4f} vs "
                         f"{m['brier_mkt']:.4f}, log loss {m['logloss']:.4f} vs {m['logloss_mkt']:.4f}.")
            L += [f"- Model's side vs the market spread (where they differ by ≥ {ATS_MIN_EDGE} points): "
                  f"{a['w']}-{a['l']}-{a['p']} ({a['skipped']} games within {ATS_MIN_EDGE}). A record this short is "
                  "mostly noise: 52.4% is break-even at standard prices, and a coin flipped "
                  f"{a['w'] + a['l']} times lands between {coin_range(a['w'] + a['l'])} 95% of the time.", ""]
        L += ["### Calibration (favourite's probability)", "", "| bin | games | predicted | favourite won |",
              "|---|---|---|---|",
              *[f"| {c['bin']} | {c['n']} | {pct(c['pred'])} | {pct(c['won'])} |" for c in picks["calibration"]], "",
              "### By day", "", "| date | games | right | Brier |", "|---|---|---|---|",
              *[f"| {d['date']} | {d['n']} | {d['right']} | {d['brier']:.3f} |" for d in picks["by_day"]], ""]
    if props:
        L += [f"## Props: {props['n']:,} player-games graded", "",
              f"{props['n_dnp']} of {props['n_props']:,} stored props were for players who did not take the floor "
              f"({props['n_dnp_box']} listed in the box score as DNP, the rest inactive or not listed); they are not "
              "graded. The page lists props for every player with enough games who is not ruled out, so deep bench "
              f"players are included: those who sat were projected for {props['min_dnp'] or 0:.1f} minutes on "
              f"average, against {props['min_played'] or 0:.1f} for those who played.", "",
              "MAE baseline = the player's season average stored with the prop. P(over) is at the page's default "
              "line, floor(season average) + 0.5.", "",
              "| stat | n | MAE | MAE season avg | bias | in range | Brier P(over) | Brier 50/50 | went over |",
              "|---|---|---|---|---|---|---|---|---|"]
        for s, v in props["stats"].items():
            L.append(f"| {s.upper()} | {v['n']:,} | {v['mae']:.2f} | "
                     f"{v['mae_avg']:.2f} | {v['bias']:+.2f} | {pct(v.get('coverage'))} | "
                     f"{v.get('brier', float('nan')):.3f} | {v.get('brier_half', float('nan')):.3f} | "
                     f"{pct(v.get('over_rate'))} |" if "mae_avg" in v else
                     f"| {s.upper()} | {v['n']:,} | {v['mae']:.2f} | — | {v['bias']:+.2f} | "
                     f"{pct(v.get('coverage'))} | — | — | — |")
        cal = props["stats"].get("pts", {}).get("calibration")
        if cal:
            L += ["", "PTS: P(over the default line)", "", "| bin | n | predicted | went over |", "|---|---|---|---|",
                  *[f"| {b['bin']} | {b['n']} | {pct(b['pred'])} | {pct(b['hit'])} |" for b in cal]]
        L.append("")
    L += ["## Reading it", "",
          "- This is a live sample of a few weeks: a few dozen games and a couple of thousand props. The walk-forward "
          "backtests (reports/games.md, reports/team_strength.md, reports/props_box.md) cover far more games and are "
          "what settings are chosen on; this card only checks that the live pipeline behaves like them.",
          "- Each stored pick was made by the team rating that was live that morning (season net ratings until "
          "2026-12-17, game-results ratings on 12-17, the results + roster blend from 12-18); the card grades what "
          "the page actually showed.", ""]
    return "\n".join(L)
