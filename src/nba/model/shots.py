"""Shot quality: how good a shot diet is (selection) vs how well it is converted (making).

Five zones from stats.nba.com shot locations (backcourt heaves excluded): restricted area, paint (non-RA),
mid-range, corner 3, above-the-break 3. p_z = league FG% in zone z, v_z = 2 or 3.
  xefg           = sum fga_z * p_z * v_z / (2 * sum fga_z)   eFG% a league-average shooter makes on this diet
  efg_zones      = sum fgm_z * v_z / (2 * sum fga_z)          actual eFG% on the same shots (no heaves)
  shot_selection = xefg - league xefg                          + = better looks than average
  shot_making    = (efg_zones - xefg) * fga / (fga + k)        + = converts above the league rate, shrunk to 0
                   by k = making_k_fga (from the split-half reliability in reports/shot_quality.md)
  <zone>_freq    = fga_z / sum fga_z                           the diet itself
Teams get the same on offense and, with the opp_ prefix, on defense (shots allowed: lower is better).
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import polars as pl

ZONES = ("ra", "paint", "mid", "c3", "atb3")
VALUE = {"ra": 2, "paint": 2, "mid": 2, "c3": 3, "atb3": 3}
ZONE_LABEL = {"ra": "Rim", "paint": "Paint", "mid": "Mid-range", "c3": "Corner 3", "atb3": "Above-break 3"}


def has_zones(df: pl.DataFrame, prefix: str = "") -> bool:
    return all(f"{prefix}{z}_fga" in df.columns for z in ZONES)


def zone_rates(df: pl.DataFrame, prefix: str = "") -> dict[str, float]:
    """League FG% per zone (sum fgm / sum fga over the rows given) plus '_xefg', the league eFG% on these zones."""
    s = df.select([pl.col(f"{prefix}{z}_{k}").cast(pl.Float64).fill_nan(None).sum().alias(f"{z}_{k}")
                   for z in ZONES for k in ("fgm", "fga")]).row(0, named=True)
    rates = {z: (s[f"{z}_fgm"] / s[f"{z}_fga"]) if s[f"{z}_fga"] else 0.0 for z in ZONES}
    fga = sum(s[f"{z}_fga"] for z in ZONES)
    rates["_xefg"] = sum(s[f"{z}_fga"] * rates[z] * VALUE[z] for z in ZONES) / (2 * fga) if fga else float("nan")
    return rates


def shot_quality(df: pl.DataFrame, rates: dict[str, float], k: float, prefix: str = "") -> pl.DataFrame:
    """Adds {prefix}zone_fga, xefg, efg_zones, shot_selection, shot_making_raw, shot_making and <zone>_freq.
    Rows without attempts get nulls; a frame without zone columns comes back unchanged."""
    if not has_zones(df, prefix):
        return df

    def c(z: str, s: str) -> pl.Expr:
        return pl.col(f"{prefix}{z}_{s}").cast(pl.Float64).fill_nan(0.0).fill_null(0.0)

    fga = pl.sum_horizontal([c(z, "fga") for z in ZONES])
    ok = fga > 0
    xpts = pl.sum_horizontal([c(z, "fga") * (rates[z] * VALUE[z]) for z in ZONES])
    pts = pl.sum_horizontal([c(z, "fgm") * VALUE[z] for z in ZONES])
    xefg = pl.when(ok).then(xpts / (2 * fga))
    efg = pl.when(ok).then(pts / (2 * fga))
    out = df.with_columns(fga.alias(f"{prefix}zone_fga"), xefg.alias(f"{prefix}xefg"),
                          efg.alias(f"{prefix}efg_zones"),
                          *[pl.when(ok).then(c(z, "fga") / fga).alias(f"{prefix}{z}_freq") for z in ZONES])
    raw = pl.col(f"{prefix}efg_zones") - pl.col(f"{prefix}xefg")
    return out.with_columns(
        (pl.col(f"{prefix}xefg") - rates["_xefg"]).alias(f"{prefix}shot_selection"),
        raw.alias(f"{prefix}shot_making_raw"),
        (raw * pl.col(f"{prefix}zone_fga") / (pl.col(f"{prefix}zone_fga") + k)).alias(f"{prefix}shot_making"))


ZONE_COUNTS = [f"{z}_{k}" for z in ZONES for k in ("fgm", "fga")]
# model outputs derived from the zone counts (carried forward on cloud days only when no fresh counts exist)
PLAYER_SHOT_COLS = ["zone_fga", "xefg", "efg_zones", "shot_selection", "shot_making", "shot_making_raw",
                    *[f"{z}_freq" for z in ZONES]]
TEAM_SHOT_COLS = [f"{p}{c}" for p in ("", "opp_") for c in PLAYER_SHOT_COLS]


def zone_tables(shots: pl.DataFrame) -> dict[str, pl.DataFrame]:
    """Per-game shot rows (ingest/shots_espn.py) -> zone FGM/FGA totals: "players" by player_id (unmatched
    players dropped), "teams" by team (offense: every shooter, matched or not) and "teams_opp" by team (defense:
    the opponents' shots, columns prefixed opp_)."""
    sums = [pl.col(c).sum().cast(pl.Float64) for c in ZONE_COUNTS]
    return {
        "players": shots.filter(pl.col("player_id").is_not_null()).group_by("player_id").agg(sums),
        "teams": shots.group_by("team").agg(sums),
        "teams_opp": shots.group_by(pl.col("opp").alias("team")).agg(sums)
        .rename({c: f"opp_{c}" for c in ZONE_COUNTS}),
    }


def fill_zones(players: pl.DataFrame, teams: pl.DataFrame, shots: pl.DataFrame
               ) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Join ESPN zone counts where the frames have none (cloud runs; stats.nba.com zones always win).
    Players without a shot get 0 attempts, like the stats.nba.com tables."""
    if shots.height == 0:
        return players, teams
    t = zone_tables(shots)
    if not has_zones(players) and "player_id" in players.columns:
        players = players.join(t["players"].with_columns(pl.col("player_id").cast(players.schema["player_id"])),
                               on="player_id", how="left").with_columns(pl.col(ZONE_COUNTS).fill_null(0.0))
    if "team" in teams.columns:
        if not has_zones(teams):
            teams = teams.join(t["teams"], on="team", how="left")
        if not has_zones(teams, "opp_"):
            teams = teams.join(t["teams_opp"], on="team", how="left")
    return players, teams


def add_shots(players: pl.DataFrame, teams: pl.DataFrame, k: float) -> tuple[pl.DataFrame, pl.DataFrame]:
    """League zone rates come from team offense totals (exact league totals); players fall back to their own sum."""
    if has_zones(teams):
        rates = zone_rates(teams)
    elif has_zones(players):
        rates = zone_rates(players)
    else:
        return players, teams
    # teams: k scaled by ~ a rotation's share of shots would be arbitrary; team samples are big enough to skip it
    teams = shot_quality(shot_quality(teams, rates, 0.0), rates, 0.0, prefix="opp_")
    return shot_quality(players, rates, k), teams


# ---------------------------------------------------------------- out-of-sample check (nba shots)

def _wcorr(x: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    if np.std(x) == 0 or np.std(y) == 0:
        return float("nan")
    mx, my = np.average(x, weights=w), np.average(y, weights=w)
    cov = np.average((x - mx) * (y - my), weights=w)
    return float(cov / np.sqrt(np.average((x - mx) ** 2, weights=w) * np.average((y - my) ** 2, weights=w)))


def _rmse(pred: np.ndarray, y: np.ndarray, w: np.ndarray) -> float:
    return float(np.sqrt(np.average((pred - y) ** 2, weights=w)))


def split_half(first: pl.DataFrame, second: pl.DataFrame, min_fga: float, key: str = "player_id") -> dict:
    """Players with >= min_fga zone shots in both halves. Each half is scored against its own league rates
    (k = 0). Returns split-half r for selection / making / eFG, the implied making k, and whether
    first-half xefg + shrunk making predicts second-half eFG better than first-half eFG."""
    a = shot_quality(first, zone_rates(first), 0.0)
    b = shot_quality(second, zone_rates(second), 0.0)
    cols = ["zone_fga", "xefg", "efg_zones", "shot_selection", "shot_making_raw"]
    j = (a.select(key, *cols).join(b.select(key, *cols), on=key, suffix="_2")
         .filter((pl.col("zone_fga") >= min_fga) & (pl.col("zone_fga_2") >= min_fga)))
    g = {c: j[c].to_numpy().astype(float) for c in j.columns if c != key}
    n = j.height
    ones = np.ones(n)
    r = {m: _wcorr(g[m], g[f"{m}_2"], ones) for m in ("shot_selection", "shot_making_raw", "efg_zones")}
    half_fga = float(np.mean((g["zone_fga"] + g["zone_fga_2"]) / 2))
    rm = r["shot_making_raw"]
    k = half_fga * (1 - rm) / rm if 0 < rm < 1 else float("inf")
    y, w = g["efg_zones_2"], g["zone_fga_2"]
    shrunk = g["shot_making_raw"] * g["zone_fga"] / (g["zone_fga"] + k) if np.isfinite(k) else 0 * g["xefg"]
    preds = {"first-half eFG": g["efg_zones"], "first-half xeFG (selection only)": g["xefg"],
             "first-half xeFG + shrunk making": g["xefg"] + shrunk}
    pred_scores = {name: (_wcorr(p, y, w), _rmse(p, y, w)) for name, p in preds.items()}
    return {"n": n, "r": r, "half_fga": half_fga, "k": k, "pred": pred_scores}


def shots_report(res_p: dict, res_t: dict[str, dict], split: dt.date, start: dt.date, end: dt.date,
                 k_config: float) -> str:
    """res_t: {"offense": split_half(...), "defense (allowed)": split_half(...)} for teams."""
    def f(v: float, d: int = 3) -> str:
        return "—" if v is None or not np.isfinite(v) else f"{v:.{d}f}"

    L = [
        "# Shot quality — out-of-sample check", "",
        f"Split by date: games {start} … {split} vs {split + dt.timedelta(days=1)} … {end}. Each half is scored "
        "against its own league zone FG%.", "",
        f"## Players (n = {res_p['n']}, ≥ {res_p.get('min_fga', '?')} zone FGA in each half; "
        f"mean {res_p['half_fga']:.0f} FGA per half)", "",
        "| metric | split-half r |", "|---|---|",
        f"| shot selection (xeFG − league) | {f(res_p['r']['shot_selection'])} |",
        f"| shot making (eFG − xeFG, unshrunk) | {f(res_p['r']['shot_making_raw'])} |",
        f"| eFG% (zones) | {f(res_p['r']['efg_zones'])} |", "",
        f"Implied making shrinkage k = FGA·(1−r)/r = **{f(res_p['k'], 0)} FGA** "
        f"(config `shot_quality.making_k_fga` = {k_config:g}).", "",
        "### Predicting second-half eFG% (FGA-weighted)", "",
        "| predictor (first half) | r | RMSE |", "|---|---|---|",
        *[f"| {name} | {f(rv)} | {f(rmse, 4)} |" for name, (rv, rmse) in res_p["pred"].items()], "",
        "k is estimated on this same split, so the shrunk-making row is mildly in-sample; the selection-only "
        "row has no fitted parameter. Shot making is mostly noise at this sample size, which is why the site "
        "shows it shrunk.", "",
    ]
    if res_t:
        sides = list(res_t)
        L += ["## Teams (30)", "", "| metric | " + " | ".join(sides) + " |", "|---|" + "---|" * len(sides),
              *[f"| {m} | " + " | ".join(f(res_t[s]["r"][m]) for s in sides) + " |"
                for m in ("shot_selection", "shot_making_raw", "efg_zones")], ""]
    return "\n".join(L)


# ---------------------------------------------------------------- ESPN coordinates vs stats.nba.com (nba shots --espn)

def _paired(a: pl.DataFrame, b: pl.DataFrame, key: str, cols: list[str]) -> pl.DataFrame:
    return a.select(key, *cols).join(b.select(key, *cols), on=key, suffix="_nba")


def espn_agreement(espn: dict[str, pl.DataFrame], nba: dict[str, pl.DataFrame], min_fga: float) -> dict:
    """Same games, both sources. espn / nba: {"players": by player_id, "teams": by team, "teams_opp": by team with
    opp_ columns}, zone counts as in zone_tables(). Each source is scored against its own league zone rates."""
    re, rn = zone_rates(espn["teams"]), zone_rates(nba["teams"])
    league = {z: {"share_espn": _share(espn["teams"], z), "share_nba": _share(nba["teams"], z),
                  "fg_espn": re[z], "fg_nba": rn[z]} for z in ZONES}
    league["_xefg"] = {"espn": re["_xefg"], "nba": rn["_xefg"]}
    sp = shot_quality(espn["players"], re, 0.0)
    sn = shot_quality(nba["players"], rn, 0.0)
    cols = ["zone_fga", "xefg", "efg_zones", "shot_selection", "shot_making_raw",
            *[f"{z}_fga" for z in ZONES], *[f"{z}_freq" for z in ZONES]]
    j = _paired(sp, sn, "player_id", cols).filter(pl.col("zone_fga_nba") >= min_fga)
    g = {c: j[c].to_numpy().astype(float) for c in j.columns if c != "player_id"}
    ones = np.ones(j.height)
    players = {m: (_wcorr(g[m], g[f"{m}_nba"], ones), float(np.mean(np.abs(g[m] - g[f"{m}_nba"]))))
               for m in cols}
    teams = {}
    for side, key, pre in (("offense", "teams", ""), ("defense (allowed)", "teams_opp", "opp_")):
        te = shot_quality(espn[key], re, 0.0, prefix=pre)
        tn = shot_quality(nba[key], rn, 0.0, prefix=pre)
        tc = [f"{pre}{c}" for c in ("xefg", "shot_selection", "shot_making_raw", "zone_fga")]
        tj = _paired(te, tn, "team", tc)
        tg = {c: tj[c].to_numpy().astype(float) for c in tj.columns if c != "team"}
        teams[side] = {c.removeprefix(pre): (_wcorr(tg[c], tg[f"{c}_nba"], np.ones(tj.height)),
                                             float(np.mean(np.abs(tg[c] - tg[f"{c}_nba"])))) for c in tc}
    return {"league": league, "players": players, "n_players": j.height, "teams": teams,
            "fga": {"espn": float(sum(espn["teams"][f"{z}_fga"].sum() for z in ZONES)),
                    "nba": float(sum(nba["teams"][f"{z}_fga"].sum() for z in ZONES))}}


def _share(t: pl.DataFrame, z: str) -> float:
    tot = sum(float(t[f"{k}_fga"].sum()) for k in ZONES)
    return float(t[f"{z}_fga"].sum()) / tot if tot else float("nan")


def espn_out_of_sample(espn_a: dict, nba_a: dict, nba_b: dict, min_fga: float, k: float) -> dict:
    """First-half ESPN vs first-half stats.nba.com predicting second-half stats.nba.com eFG% on zone shots
    (FGA-weighted r and RMSE), players with >= min_fga zone shots in each half. Each half uses its own source's
    league rates, so the ESPN rows never see stats.nba.com data."""
    b = shot_quality(nba_b["players"], zone_rates(nba_b["teams"]), 0.0)
    out: dict[str, tuple[float, float]] = {}
    base = None
    for src, a in (("stats.nba.com", nba_a), ("ESPN", espn_a)):
        s = shot_quality(a["players"], zone_rates(a["teams"]), k)
        j = s.select("player_id", "zone_fga", "xefg", "efg_zones", "shot_making") \
            .join(b.select("player_id", pl.col("zone_fga").alias("fga2"), pl.col("efg_zones").alias("y")),
                  on="player_id").filter((pl.col("zone_fga") >= min_fga) & (pl.col("fga2") >= min_fga))
        base = base if base is not None else set(j["player_id"].to_list())
        j = j.filter(pl.col("player_id").is_in(list(base)))
        y, w = j["y"].to_numpy(), j["fga2"].to_numpy().astype(float)
        for name, p in ((f"{src} xeFG (selection only)", j["xefg"].to_numpy()),
                        (f"{src} xeFG + shrunk making", (j["xefg"] + j["shot_making"]).to_numpy()),
                        (f"{src} eFG (zones)", j["efg_zones"].to_numpy())):
            out[name] = (_wcorr(p, y, w), _rmse(p, y, w), j.height)
    y_mean = float(np.average(y, weights=w))
    out["league average (no player info)"] = (float("nan"), _rmse(np.full(len(y), y_mean), y, w), len(y))
    return out


def espn_report(agree: dict, oos: dict, *, start: dt.date, end: dt.date, split: dt.date, espn_games: int,
                min_fga: float) -> str:
    def f(v: float, d: int = 3) -> str:
        return "—" if v is None or not np.isfinite(v) else f"{v:.{d}f}"

    lg, pl_, n = agree["league"], agree["players"], agree["n_players"]
    sel_r = pl_["shot_selection"][0]
    verdict = ("**faithful stand-in**: cloud runs compute shot quality from ESPN coordinates" if sel_r >= 0.9
               else "**not close enough**: cloud runs keep carrying shot quality forward")
    L = [
        "# Shot quality from ESPN shot coordinates vs stats.nba.com", "",
        f"Games {start} … {end}: ESPN zones from {espn_games} games (data/shots/; a game that fails its box-score "
        "check is left out), stats.nba.com shot locations for every game of the same dates. Zone attempts: ESPN "
        f"{agree['fga']['espn']:,.0f}, stats.nba.com {agree['fga']['nba']:,.0f}. Zones are classified from ESPN's "
        "x/y (feet, hoop at 25, 0) with the court geometry in config/season.yaml `shot_quality.espn`. One value was "
        "set on these games: ESPN spots are whole feet, so the rim radius is 4.2 ft (it keeps the spots 1 ft across "
        "and 4 ft out), which brings ESPN's season rim share in line with stats.nba.com's; at 4.0 ft the rim share "
        "was 0.267 vs 0.279, and selection r was already 0.996.", "",
        f"Verdict (shot selection r ≥ 0.9 needed): {verdict}.", "",
        "## League zones", "",
        "| zone | share ESPN | share stats.nba.com | FG% ESPN | FG% stats.nba.com |", "|---|---|---|---|---|",
        *[f"| {ZONE_LABEL[z]} | {f(lg[z]['share_espn'])} | {f(lg[z]['share_nba'])} | {f(lg[z]['fg_espn'])} | "
          f"{f(lg[z]['fg_nba'])} |" for z in ZONES],
        f"| league xeFG | {f(lg['_xefg']['espn'])} | | {f(lg['_xefg']['nba'])} | |", "",
        f"## Players (n = {n}, ≥ {min_fga:g} zone FGA on stats.nba.com)", "",
        "| measure | r | mean abs difference |", "|---|---|---|",
        *[f"| {m} | {f(pl_[m][0])} | {f(pl_[m][1], 4 if m not in [f'{z}_fga' for z in ZONES] + ['zone_fga'] else 1)} |"
          for m in pl_], "",
        "## Teams (30)", "",
        "| side | measure | r | mean abs difference |", "|---|---|---|---|",
        *[f"| {side} | {m} | {f(v[0])} | {f(v[1], 4 if m != 'zone_fga' else 1)} |"
          for side, d in agree["teams"].items() for m, v in d.items()], "",
        f"## Out of sample: predicting second-half eFG% (stats.nba.com, games after {split})", "",
        "First half = games through the split date. ESPN predictors are built only from ESPN data (their own league "
        f"zone rates); shot making is shrunk with the configured k. Players with ≥ {min_fga / 2:g} zone FGA in each "
        "half; FGA-weighted.", "",
        "| first-half predictor | r | RMSE | players |", "|---|---|---|---|",
        *[f"| {name} | {f(v[0])} | {f(v[1], 4)} | {v[2]} |" for name, v in oos.items()], "",
    ]
    return "\n".join(L)
