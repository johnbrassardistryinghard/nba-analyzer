"""Player props: projected points, rebounds, assists, 3-pointers made and PRA for tonight, with a distribution.

From the player game log (games before tonight, minutes > 0):
  minutes  = recency-weighted average minutes, weights 0.5 ** (games ago / minutes_halflife)
  rate_s   = (sum w * stat + rate_k_min * league rate) / (sum w * minutes + rate_k_min)
             w = 0.5 ** (games ago / rate_halflife)
  mean_s   = minutes * rate_s * pace factor [* opponent defense factor for PTS and 3PM if opp_defense]
             pace factor = game pace / his team's (regressed) pace; defense = opp (regressed) drtg / league ortg
  PRA      = PTS + REB + AST
Distribution: negative binomial with variance = dispersion_s * mean (dispersion fitted by `nba games fit`);
P(over a line L) = P(X > L). Only players expected to play: injured (out) players are dropped before this.
"""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import polars as pl

from nba.config import Games, TeamOutlook

STATS = ("pts", "reb", "ast", "fg3m")
ALL = (*STATS, "pra")
DEF_STATS = ("pts", "fg3m")


# ---------------------------------------------------------------- negative binomial (mirrored in games_core.js)

def nb_pmf(mu: float, disp: float, kmax: int) -> list[float]:
    """P(X = 0..kmax) for a negative binomial with mean mu and variance disp * mu (Poisson when disp <= 1)."""
    mu = max(mu, 1e-9)
    if disp <= 1.0 + 1e-9:
        out = [math.exp(-mu)]
        for k in range(kmax):
            out.append(out[-1] * mu / (k + 1))
        return out
    p = 1.0 / disp
    r = mu / (disp - 1.0)
    out = [math.exp(r * math.log(p))]
    for k in range(kmax):
        out.append(out[-1] * (k + r) / (k + 1) * (1.0 - p))
    return out


def _kmax(mu: float, disp: float) -> int:
    return int(mu + 12 * math.sqrt(max(disp, 1.0) * max(mu, 1.0)) + 10)


def p_over(line: float, mu: float, disp: float) -> float:
    """P(X > line); a whole-number line pushes on X == line (P(over) excludes the push)."""
    k = math.floor(line)
    if k < 0:
        return 1.0
    pmf = nb_pmf(mu, disp, max(k, 0))
    return max(0.0, 1.0 - sum(pmf[: k + 1]))


def nb_quantile(q: float, mu: float, disp: float) -> int:
    pmf = nb_pmf(mu, disp, _kmax(mu, disp))
    c = 0.0
    for k, v in enumerate(pmf):
        c += v
        if c >= q:
            return k
    return len(pmf) - 1


# ---------------------------------------------------------------- form and projection

def parse_matchup(m: str) -> tuple[str, str, bool]:
    """'OKC @ SAS' -> (OKC, SAS, away); 'DET vs. BOS' -> (DET, BOS, home)."""
    if " @ " in m:
        t, o = m.split(" @ ")
        return t.strip(), o.strip(), False
    t, o = m.replace("vs.", "vs").split(" vs ")
    return t.strip(), o.strip(), True


def player_form(logs: pl.DataFrame, before: dt.date, cfg: Games) -> tuple[pl.DataFrame, dict[str, float]]:
    """Per player as of `before`: games, latest team, weighted minutes, shrunk per-minute rates, season averages."""
    g = logs.filter((pl.col("game_date") < before) & (pl.col("min") > 0))
    lg = {s: float(g[s].sum()) / max(float(g["min"].sum()), 1.0) for s in STATS}
    g = g.sort(["player_id", "game_date"], descending=[False, True]).with_columns(
        pl.int_range(pl.len()).over("player_id").alias("ago"))
    g = g.with_columns((0.5 ** (pl.col("ago") / cfg.minutes_halflife)).alias("wm"),
                       (0.5 ** (pl.col("ago") / cfg.rate_halflife)).alias("wr"))
    k = cfg.rate_k_min
    f = g.group_by("player_id").agg(
        pl.len().alias("gp"), pl.col("team_abbreviation").first().alias("team"),
        ((pl.col("wm") * pl.col("min")).sum() / pl.col("wm").sum()).alias("min_hat"),
        *[((pl.col("wr") * pl.col(s)).sum() + k * lg[s]).truediv((pl.col("wr") * pl.col("min")).sum() + k)
          .alias(f"rate_{s}") for s in STATS],
        *[pl.col(s).mean().alias(f"avg_{s}") for s in STATS],
    ).with_columns((pl.col("avg_pts") + pl.col("avg_reb") + pl.col("avg_ast")).alias("avg_pra"))
    return f, lg


def form_from_snapshot(players: pl.DataFrame) -> pl.DataFrame:
    """Fallback without game logs (cloud runs): season per-game averages, no 3PM. Marked approximate."""
    p = players.filter(pl.col("mpg").fill_null(0) > 0).select(
        "player_id", "team", pl.col("gp"), pl.col("mpg").alias("min_hat"),
        *[(pl.col(f"{s}_pg") / pl.col("mpg")).alias(f"rate_{s}") for s in ("pts", "reb", "ast")],
        *[pl.col(f"{s}_pg").alias(f"avg_{s}") for s in ("pts", "reb", "ast")])
    return p.with_columns(pl.lit(None, pl.Float64).alias("rate_fg3m"), pl.lit(None, pl.Float64).alias("avg_fg3m"),
                          (pl.col("avg_pts") + pl.col("avg_reb") + pl.col("avg_ast")).alias("avg_pra"))


def context(team: dict, opp: dict, lg: dict, game_pace: float) -> tuple[float, float]:
    """(pace factor, opponent defense factor) from games.team_inputs entries."""
    team_pace = lg["pace"] + team["k"] * (team["pace"] - lg["pace"])
    opp_def = lg["ortg"] + opp["k"] * (opp["drtg"] - lg["ortg"])
    return game_pace / team_pace, opp_def / lg["ortg"]


def project_row(r: dict, pace_f: float, def_f: float, cfg: Games) -> dict:
    """Means + central range + dispersion per stat for one player-game."""
    lo_q, hi_q = (1 - cfg.interval) / 2, 1 - (1 - cfg.interval) / 2
    out: dict = {}
    for s in STATS:
        rate = r.get(f"rate_{s}")
        if rate is None or r.get("min_hat") is None:
            out[s] = None
            continue
        out[s] = r["min_hat"] * rate * pace_f * (def_f if cfg.opp_defense and s in DEF_STATS else 1.0)
    out["pra"] = None if any(out[s] is None for s in ("pts", "reb", "ast")) else out["pts"] + out["reb"] + out["ast"]
    for s in ALL:
        mu = out[s]
        d = cfg.dispersion.get(s, 1.0)
        out[f"{s}_lo"] = None if mu is None else nb_quantile(lo_q, mu, d)
        out[f"{s}_hi"] = None if mu is None else nb_quantile(hi_q, mu, d)
    return out


def tonight(form: pl.DataFrame, games: list[dict], T: dict, lg: dict, cfg: Games, out_ids: set[int],
            names: dict[int, dict]) -> pl.DataFrame:
    """Props for every player on tonight's teams who is not ruled out. games: [{home, away, pace}]."""
    rows = []
    for g in games:
        for team, opp in ((g["home"], g["away"]), (g["away"], g["home"])):
            if team not in T or opp not in T:
                continue
            pace_f, def_f = context(T[team], T[opp], lg, g["pace"])
            for r in form.filter((pl.col("team") == team) & (pl.col("gp") >= cfg.min_games)).iter_rows(named=True):
                pid = r["player_id"]
                if pid in out_ids or (r["min_hat"] or 0) < 1:
                    continue
                pr = project_row(r, pace_f, def_f, cfg)
                info = names.get(pid, {})
                rows.append({"player_id": pid, "player_key": info.get("player_key"), "name": info.get("name"),
                             "team": team, "opp": opp, "game_id": g.get("game_id"), "min": r["min_hat"],
                             "gp": r["gp"], **pr, **{f"avg_{s}": r.get(f"avg_{s}") for s in ALL}})
    return pl.DataFrame(rows) if rows else pl.DataFrame()


# ---------------------------------------------------------------- walk-forward backtest (nba games fit)

def backtest_props(logs: pl.DataFrame, team_snaps: dict[dt.date, pl.DataFrame], outlook: TeamOutlook,
                   cfg: Games, start: dt.date) -> pl.DataFrame:
    """Each player-game from `start` (played, minutes > 0) predicted from earlier games + that day's team snapshot.
    Lines are what a sportsbook might post: the player's season average to date, as x.5."""
    from nba.model.games import team_inputs
    played = logs.filter(pl.col("min") > 0).with_columns(
        pl.col("matchup").map_elements(lambda m: parse_matchup(m)[1], return_dtype=pl.Utf8).alias("opp"),
        pl.col("matchup").map_elements(lambda m: parse_matchup(m)[2], return_dtype=pl.Boolean).alias("home"))
    rows = []
    for d, teams in sorted(team_snaps.items()):
        if d < start:
            continue
        day = played.filter(pl.col("game_date") == d)
        if day.height == 0 or teams.height < 30:
            continue
        T, lg = team_inputs(teams, outlook, cfg)
        form, _ = player_form(logs, d, cfg)
        fm = {r["player_id"]: r for r in form.filter(pl.col("gp") >= cfg.min_games).iter_rows(named=True)}
        for g in day.iter_rows(named=True):
            r = fm.get(g["player_id"])
            t, o = g["team_abbreviation"], g["opp"]
            if r is None or t not in T or o not in T:
                continue
            pace = lg["pace"] + T[t]["k"] * (T[t]["pace"] - lg["pace"]) + T[o]["k"] * (T[o]["pace"] - lg["pace"])
            pace_f, def_f = context(T[t], T[o], lg, pace)
            pr = project_row(r, pace_f, def_f, cfg)
            act = {s: float(g[s]) for s in STATS}
            act["pra"] = act["pts"] + act["reb"] + act["ast"]
            for s in ALL:
                rows.append({"game_date": d, "player_id": g["player_id"], "stat": s, "mu": pr[s],
                             "lo": pr[f"{s}_lo"], "hi": pr[f"{s}_hi"], "avg": r[f"avg_{s}"], "y": act[s]})
    return pl.DataFrame(rows)


def fit_dispersion(bt: pl.DataFrame) -> dict[str, float]:
    """Method of moments for variance = disp * mean: disp = sum (y - mu)^2 / sum mu, per stat."""
    out = {}
    for s in ALL:
        d = bt.filter((pl.col("stat") == s) & (pl.col("mu") > 0))
        out[s] = float(((d["y"] - d["mu"]) ** 2).sum() / d["mu"].sum()) if d.height else 1.0
    return out


def evaluate_props(bt: pl.DataFrame, split: dt.date, cfg: Games) -> dict:
    """Dispersion fitted before `split`; MAE vs season-average baseline, interval coverage and P(over the
    season-average x.5 line) calibration on games from `split` on, using that dispersion."""
    tr, te = bt.filter(pl.col("game_date") < split), bt.filter(pl.col("game_date") >= split)
    disp = fit_dispersion(tr)
    lo_q, hi_q = (1 - cfg.interval) / 2, 1 - (1 - cfg.interval) / 2
    res: dict = {"split": split, "n_test": te.filter(pl.col("stat") == "pts").height, "dispersion": disp, "stats": {}}
    for s in ALL:
        d = te.filter(pl.col("stat") == s)
        mu, y, avg = d["mu"].to_numpy(), d["y"].to_numpy(), d["avg"].to_numpy()
        lo = np.array([nb_quantile(lo_q, m, disp[s]) for m in mu])
        hi = np.array([nb_quantile(hi_q, m, disp[s]) for m in mu])
        line = np.floor(avg) + 0.5
        p = np.array([p_over(ln, m, disp[s]) for ln, m in zip(line, mu, strict=True)])
        over = (y > line).astype(float)
        bins = []
        for a, b in ((0.0, 0.35), (0.35, 0.45), (0.45, 0.55), (0.55, 0.65), (0.65, 1.01)):
            sel = (p >= a) & (p < b)
            bins.append({"bin": f"{a:.0%}–{min(b, 1):.0%}", "n": int(sel.sum()),
                         "pred": float(p[sel].mean()) if sel.any() else None,
                         "hit": float(over[sel].mean()) if sel.any() else None})
        res["stats"][s] = {
            "n": int(d.height), "mae": float(np.mean(np.abs(y - mu))), "mae_avg": float(np.mean(np.abs(y - avg))),
            "bias": float(np.mean(y - mu)), "coverage": float(np.mean((y >= lo) & (y <= hi))),
            "brier": float(np.mean((p - over) ** 2)), "brier_half": float(np.mean((0.5 - over) ** 2)),
            "over_rate": float(over.mean()), "calibration": bins}
    return res


def mae_ratio(bt: pl.DataFrame) -> float:
    """Mean over PTS / REB / AST / 3PM of MAE(model) / MAE(season average to date): < 1 beats the average."""
    r = []
    for s in STATS:
        d = bt.filter(pl.col("stat") == s)
        r.append(float((d["y"] - d["mu"]).abs().mean() / (d["y"] - d["avg"]).abs().mean()))
    return float(np.mean(r))


def grid_search(logs: pl.DataFrame, team_snaps: dict[dt.date, pl.DataFrame], outlook: TeamOutlook, cfg: Games,
                start: dt.date, split: dt.date) -> list[dict]:
    """Recency / shrinkage / defense settings scored on the train half (chosen there) and shown on the test half."""
    import itertools
    out = []
    for mh, rh, k, od in itertools.product((3, 5, 10, 25), (15, 40, 1000), (0, 150), (False, True)):
        c = cfg.model_copy(update={"minutes_halflife": mh, "rate_halflife": rh, "rate_k_min": k, "opp_defense": od})
        bt = backtest_props(logs, team_snaps, outlook, c, start)
        out.append({"minutes_halflife": mh, "rate_halflife": rh, "rate_k_min": k, "opp_defense": od,
                    "train": mae_ratio(bt.filter(pl.col("game_date") < split)),
                    "test": mae_ratio(bt.filter(pl.col("game_date") >= split))})
    return sorted(out, key=lambda x: x["train"])


# ------------------------------------------------ box store vs stats.nba.com (nba games fit --compare-box)

def compare_sources(bt_box: pl.DataFrame, bt_nba: pl.DataFrame, split: dt.date, cfg: Games) -> dict:
    """Walk-forward props backtests from the ESPN box store and from the stats.nba.com game log, scored on the
    same test player-games (games from `split` on, dispersion fitted before it on each source's own backtest)."""
    key = ["game_date", "player_id", "stat"]
    both = bt_box.join(bt_nba.select(key), on=key).select(key)
    ev = {name: evaluate_props(bt.join(both, on=key), split, cfg) for name, bt in
          (("ESPN box store", bt_box), ("stats.nba.com", bt_nba))}
    j = bt_box.join(bt_nba, on=key, suffix="_nba").filter(pl.col("game_date") >= split)
    gap = {s: float((j.filter(pl.col("stat") == s)["mu"] - j.filter(pl.col("stat") == s)["mu_nba"]).abs().mean())
           for s in ALL}
    return {"eval": ev, "gap": gap, "n_box": bt_box.filter(pl.col("stat") == "pts").height,
            "n_nba": bt_nba.filter(pl.col("stat") == "pts").height, "split": split}


def compare_report(res: dict) -> str:
    names = list(res["eval"])
    label = {"pts": "PTS", "reb": "REB", "ast": "AST", "fg3m": "3PM", "pra": "PRA"}
    L = ["# Props from ESPN box scores vs the stats.nba.com game log", "",
         f"Walk-forward backtest (each player-game predicted from earlier games + that day's team snapshot): "
         f"{res['n_box']:,} player-games from the box store, {res['n_nba']:,} from stats.nba.com. Both are scored on "
         f"the player-games they share from {res['split']} on; dispersion is fitted on each source's games before "
         "that date. The season average to date is the baseline a sportsbook line would sit on.", "",
         "| stat | source | MAE model | MAE season avg | 80% interval coverage | Brier (over/under avg) |",
         "|---|---|---|---|---|---|"]
    for s in ALL:
        for n in names:
            v = res["eval"][n]["stats"][s]
            L.append(f"| {label[s]} | {n} | {v['mae']:.3f} | {v['mae_avg']:.3f} | {v['coverage']:.3f} | "
                     f"{v['brier']:.4f} |")
    L += ["", "Projections on the same test player-games, mean |box − stats.nba.com|: "
          + ", ".join(f"{label[s]} {res['gap'][s]:.3f}" for s in ALL) + ".", "",
          f"Test player-games: {res['eval'][names[0]]['n_test']:,}.", ""]
    return "\n".join(L)
