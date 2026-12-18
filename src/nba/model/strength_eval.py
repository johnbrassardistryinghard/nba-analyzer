"""Score player-based team strength against the game-results rating (`nba games strength`).

Every prediction is made from data before the game's day: M1 (ratings.fit_ratings), roster strength from mRAPM
refit on earlier stints and minutes from earlier box scores, and blend weights fitted on earlier days only
(strength.blend_walk_forward). Two views:
  games view  who actually took the floor (the Games page knows the injury report before tip-off), against M1 plus
              the Games page's absence rule (value x share of games played, from that day's snapshot)
  sim view    the healthy roster (no game-day information), against M1 alone
"""

from __future__ import annotations

import numpy as np
import polars as pl

from nba.config import TeamStrength
from nba.model.ratings import calibration, score
from nba.model.ratings_eval import prob_score
from nba.model.strength import blend_walk_forward

MODELS = {
    "m1": "game-results rating (live today)",
    "m1_abs": "game-results rating + Games page absence rule",
    "avail": "roster strength, players who took the floor",
    "roster": "roster strength, healthy roster",
    "blend_avail": "**blend: results + players who took the floor**",
    "blend_roster": "**blend: results + healthy roster**",
    "blend_roster_abs": "blend (healthy roster) + Games page absence rule",
}


def predictions(rows: pl.DataFrame, cfg: TeamStrength, *, home: float, b2b: float) -> tuple[pl.DataFrame, dict]:
    """Adds pred_<model> (home margin, points) for every model; returns the final blend weights too."""
    r = rows.sort(["game_date", "game_id"])
    k = r["pace"].to_numpy() / 100.0
    off = home - b2b * r["b2b_diff"].to_numpy()
    y = r["margin"].to_numpy().astype(float) - off
    m1, av, ro = (r[c].to_numpy() * k for c in ("m1", "s_avail", "s_roster"))
    adj = r["m1_adj"].fill_null(0.0).to_numpy() * k if "m1_adj" in r.columns else np.zeros(r.height)
    dates = r["game_date"].to_list()
    pa, wa = blend_walk_forward(np.column_stack([m1, av]), y, dates, cfg.blend_prior, cfg.blend_k)
    pr, wr = blend_walk_forward(np.column_stack([m1, ro]), y, dates, cfg.blend_prior, cfg.blend_k)
    out = r.with_columns(pl.Series("pred_m1", m1 + off), pl.Series("pred_m1_abs", m1 + adj + off),
                         pl.Series("pred_avail", av + off), pl.Series("pred_roster", ro + off),
                         pl.Series("pred_blend_avail", pa + off), pl.Series("pred_blend_roster", pr + off),
                         pl.Series("pred_blend_roster_abs", pr + adj + off))
    return out, {"avail": wa.tolist(), "roster": wr.tolist()}


def evaluate(pred: pl.DataFrame, sd: float) -> dict:
    m = pred["margin"].to_numpy()

    def block(df: pl.DataFrame) -> dict:
        mm = df["margin"].to_numpy()
        return {"n": df.height, **{k: score(df[f"pred_{k}"].to_numpy(), mm, sd) for k in MODELS}}
    res = {"all": block(pred), "first": pred["game_date"].min(), "last": pred["game_date"].max(),
           "months": [], "calibration": {k: calibration(pred[f"pred_{k}"].to_numpy(), m, sd)
                                         for k in ("m1", "blend_avail", "blend_roster")}}
    for (mo,), grp in pred.with_columns(pl.col("game_date").dt.strftime("%Y-%m").alias("_mo")).group_by("_mo"):
        res["months"].append({"month": mo, **block(grp)})
    res["months"].sort(key=lambda x: x["month"])
    if "mkt_p_home" in pred.columns:
        mk = pred.filter(pl.col("mkt_p_home").is_not_null())
        if mk.height:
            res["market"] = {**block(mk), "mkt": prob_score(mk["mkt_p_home"].to_numpy(), mk["margin"].to_numpy())}
    a = res["all"]
    res["wins_sim"] = (a["blend_roster"]["logloss"] < a["m1"]["logloss"]
                       and a["blend_roster"]["brier"] < a["m1"]["brier"])
    res["wins_games"] = (a["blend_avail"]["logloss"] < a["m1_abs"]["logloss"]
                         and a["blend_avail"]["brier"] < a["m1_abs"]["brier"])
    return res


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{100 * x:.1f}%"


def report(res: dict, weights: dict, cfg: TeamStrength, season: str, *, sd: float, home: float, b2b: float,
           sensitivity: list[dict] | None = None, impacts: dict | None = None, lineups: str | None = None) -> str:
    a = res["all"]
    wa, wr = weights["avail"], weights["roster"]
    live = res["wins_sim"] and res["wins_games"]
    verdict = ("**Verdict: the blend beats the live rating in both views (log loss and Brier), so it goes live** "
               "(owner rule 2026-12-17)." if live else
               "**Verdict: the blend does not beat the live rating in both views, so it stays off** "
               "(`team_strength.enabled: false`).")

    def row(k: str, s: dict) -> str:
        return f"| {MODELS[k]} | {s['logloss']:.4f} | {s['brier']:.4f} | {_pct(s['accuracy'])} | {s['rmse']:.2f} |"
    L = [f"# Player-based team strength (M2), {season}", "",
         "Team strength from players: each player's impact (mRAPM, points per 100 on the floor: this season's ridge "
         "with last season's RAPM as the prior) times his projected minutes (mean of his last "
         f"{cfg.recent_games} available games; a coach's-decision DNP counts as 0), minutes scaled to 240. "
         "Blended with the game-results rating (reports/game_ratings.md). Every game is predicted from data before "
         "its day: mRAPM refit on earlier stints, minutes from earlier box scores, blend weights fitted on earlier "
         f"days only (ridge toward {cfg.blend_prior[0]:g} / {cfg.blend_prior[1]:g} worth {cfg.blend_k:g} games). "
         f"Win probability = Φ(margin / {sd:g}), home edge {home:g}, back-to-back {b2b:g} points, as configured.", "",
         verdict, "",
         f"## Out of sample: {a['n']} games, {res['first']} → {res['last']}", "",
         "| model | log loss | Brier | picks right | margin RMSE |", "|---|---|---|---|---|",
         *[row(k, a[k]) for k in MODELS], "",
         "- **Games view** (what the Games page knows from the injury report): players who took the floor, against the "
         f"current absence rule. Blend {a['blend_avail']['logloss']:.4f} vs {a['m1_abs']['logloss']:.4f}.",
         "- **Sim view** (no game-day news): the healthy roster (appeared within "
         f"{cfg.roster_days} days), against the live rating. Blend {a['blend_roster']['logloss']:.4f} vs "
         f"{a['m1']['logloss']:.4f}.",
         f"- Blend weights fitted on every game (now live): results **{wa[0]:.3f}**, players **{wa[1]:.3f}** "
         f"(healthy-roster fit: {wr[0]:.3f} / {wr[1]:.3f}). They sum to less than 1: both ratings alone are too "
         "confident at this margin SD.", "",
         "By month (log loss):", "",
         "| month | games | results | results + absences | players (floor) | blend (floor) | blend (roster) | "
         "blend (roster) + absences |", "|---|---|---|---|---|---|---|---|",
         *[f"| {m['month']} | {m['n']} | {m['m1']['logloss']:.4f} | {m['m1_abs']['logloss']:.4f} | "
           f"{m['avail']['logloss']:.4f} | {m['blend_avail']['logloss']:.4f} | {m['blend_roster']['logloss']:.4f} | "
           f"{m['blend_roster_abs']['logloss']:.4f} |" for m in res["months"]], ""]
    if "market" in res:
        mk = res["market"]
        L += [f"Against the DraftKings line stored before tip-off ({mk['n']} games; too few to separate anything):", "",
              "| | log loss | Brier |", "|---|---|---|",
              *[f"| {MODELS[k]} | {mk[k]['logloss']:.4f} | {mk[k]['brier']:.4f} |"
                for k in ("m1", "m1_abs", "blend_avail", "blend_roster_abs")],
              f"| market | {mk['mkt']['logloss']:.4f} | {mk['mkt']['brier']:.4f} |", ""]
    cal = res["calibration"]
    L += ["Calibration (favourite's probability: predicted / won):", "",
          "| bin | results | blend (floor) | blend (roster) |", "|---|---|---|---|",
          *[f"| {x['bin']} | {x['n']}: {_pct(x['pred'])} / {_pct(x['won'])} | {y['n']}: {_pct(y['pred'])} / "
            f"{_pct(y['won'])} | {z['n']}: {_pct(z['pred'])} / {_pct(z['won'])} |"
            for x, y, z in zip(cal["m1"], cal["blend_avail"], cal["blend_roster"], strict=True)], ""]
    if sensitivity:
        L += ["## Sensitivity (diagnostic only: nothing here was used to choose the settings)", "",
              "| setting | blend (floor) log loss | blend (roster) log loss | players (floor) |", "|---|---|---|---|",
              *[f"| {s['label']} | {s['blend_avail']:.4f} | {s['blend_roster']:.4f} | {s['avail']:.4f} |"
                for s in sensitivity], ""]
    if impacts:
        L += [f"## Which player impact? Games from {impacts['from']} ({impacts['n']} games; DARKO is stored only "
              "since then; diagnostic)", "",
              "| impact | players (floor) log loss | Brier |", "|---|---|---|",
              *[f"| {k} | {v['logloss']:.4f} | {v['brier']:.4f} |" for k, v in impacts["scores"].items()], ""]
    if lineups:
        L += [lineups, ""]
    last = res["months"][-1] if res["months"] else None
    month_note = []
    if last and last["blend_avail"]["logloss"] > last["m1_abs"]["logloss"]:
        month_note = [f"- In the latest month ({last['month']}, {last['n']} games) the current absence rule did "
                      f"better in the games view (log loss {last['m1_abs']['logloss']:.4f} vs the blend's "
                      f"{last['blend_avail']['logloss']:.4f}; players alone {last['avail']['logloss']:.4f}). The "
                      "blend's gain comes from October and November. Putting the old absence rule on top of the "
                      f"healthy-roster blend does best that month ({last['blend_roster_abs']['logloss']:.4f}) but "
                      f"worse over the season ({a['blend_roster_abs']['logloss']:.4f}). Worth watching as the "
                      "weights refit."]
    L += ["## Caveats", "", *month_note,
          "- One season, about 400 games: a log-loss gap of 0.01 is meaningful but not certain.",
          "- The RAPM λ and the prior scale were chosen on this season's stints (`nba rapm fit --cv`, "
          "`nba rapm prior-test`), a small leak into the player side.",
          "- \"Players who took the floor\" uses the box score. Live, the Games page uses ESPN's injury report, which "
          "misses late scratches, so the live games view will do a little worse than this table.",
          "- Opening week has no minutes history (every player gets the default), so the first days lean on the "
          "prior weights. A preseason minutes projection is part of S22.", ""]
    return "\n".join(L)
